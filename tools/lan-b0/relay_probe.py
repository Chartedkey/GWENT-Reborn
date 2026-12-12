"""Loopback-only RedBundle experiment for the pinned Gwent AI 0.5.0 relay."""
import argparse
import asyncio
from contextlib import AsyncExitStack
import hashlib
import importlib.util
import json
import logging
from pathlib import Path
import ssl
import struct
import tempfile
import types

from websockets.legacy.client import connect
from websockets.legacy.server import serve

RELAY_HASH = "2ea8c4da9beed859642d6ed1ac485b0f65939e940603ff871158a4680cc7825c"
HOST = "127.0.0.1"
ALICE = 1000000000101
BOB = 1000000000102
PAIR = "    # ── Step 2: parse ServiceIds ────────────────────────────────────────────"
WAIT = "            await my_event.wait()"


def load_relay(path, owner, guest, alternate):
    raw = path.read_bytes()
    if hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest() != RELAY_HASH:
        raise ValueError("Expected the pinned Gwent AI 0.5.0 relay source")
    source = raw.decode("utf-8").replace("\r\n", "\n")
    relay = types.ModuleType("b0_relay")
    relay.__file__ = str(path)
    if alternate:
        # Legacy invitation keys are lab role labels, never a LAN authentication mechanism.
        overlay = """
    roles = tuple((parse_player_authenticates(frame) or (None, None, None))[2]
                  for frame in (join1, join2))
    host_key, guest_key = f"host-key-{lab_owner}", f"client-key-{lab_guest}"
    if roles == (guest_key, host_key):
        ws1, ws2 = ws2, ws1
        join1, join2 = join2, join1
    elif roles != (host_key, guest_key):
        await asyncio.gather(ws1.close(code=1008), ws2.close(code=1008))
        return

"""
        if source.count(PAIR) != 1 or source.count(WAIT) != 1:
            raise ValueError("Unexpected relay overlay anchors")
        source = source.replace(PAIR, overlay + PAIR)
        source = source.replace(WAIT, WAIT.replace("await my_event.wait()", """await asyncio.wait_for(my_event.wait(), 1)
        except asyncio.TimeoutError:
            async with _lock:
                if _pending_ws is ws:
                    _pending_ws = None
                    _pending_event = None
            await ws.close(code=1008)
            return"""))
        relay.lab_owner, relay.lab_guest = owner, guest
        # The binary ServiceID may differ in the legacy Friend Match. Keep
        # the identity resolved at join for this experiment's entire session.
        anchor = "                        init_tracker[f'service_id_{src_player_id}'] = p_sid\n"
        if source.count(anchor) != 1:
            raise ValueError("Unexpected relay identity anchor")
        source = source.replace(anchor, "")
        result = "                if type_id == TYPE_GAME and cmd_id == CMD_RELAY_CROWNS:"
        if source.count(result) != 1:
            raise ValueError("Unexpected relay terminal report anchor")
        source = source.replace(result, """                if (type_id == TYPE_GAME and cmd_id == CMD_RELAY_CROWNS
                        and (src_player_id != 1 or not init_tracker.get('lobby_init_sent'))):
                    await src.close(code=1008)
                    return
""" + result)
    exec(compile(source, str(path), "exec"), relay.__dict__)
    relay.log.setLevel(logging.WARNING)
    return relay


def bundle_join(relay, key):
    # The binary ServiceID is intentionally unrelated to the local profile ID.
    payload = relay.write_string("Fixture") + struct.pack("<Q", 9) + relay.write_string(key)
    return relay.build_red_bundle(relay.CMD_PLAYER_AUTHENTICATES, payload)


async def receive(socket):
    return await asyncio.wait_for(socket.recv(), 3)


async def collect_start(socket, relay):
    decks = {}
    ready = False
    while True:
        frame = await receive(socket)
        if frame[:2] == bytes((0, relay.CMD_RELAY_DECK)):
            decks[frame[3]] = json.loads(frame[8:])
        if frame[:2] == bytes((255, relay.CMD_BROADCAST_EVENT)):
            event, = struct.unpack_from("<h", frame, 8)
            if event == relay.LOBBY_EVENT_PLAYER_READY:
                ready = True
            if event == relay.LOBBY_EVENT_LOBBY_INITIALIZED:
                assert ready
                return decks


async def run_case(root, tls, owner, guest, guest_first, alternate, orphan=False, finish=False, attempts=1, observe_disconnect=None, clock=None):
    relay = load_relay(root / "server/deploy/relay.py", owner, guest, alternate)
    if clock is not None:
        # Replace the relay module's clock only. The WebSocket transport and
        # asyncio deadlines continue using the real clocks.
        relay.time = types.SimpleNamespace(time=lambda: clock)
    match_ids = []
    # Capture relay result calls instead of sending them to any database.
    finishes = []

    def record_result(rounds_won, match, player, won):
        finishes.append((rounds_won, match, int(player), won))

    relay.trigger_broker_profile_progress = record_result
    relay.write_deck_files_for_dll_fallback = lambda **_kwargs: None

    async with serve(relay.handler, HOST, 0, ssl=tls[0], close_timeout=1) as listener:
        port = listener.sockets[0].getsockname()[1]
        url = f"wss://{HOST}:{port}"
        options = {"ssl": tls[1], "open_timeout": 3, "close_timeout": 1}
        if orphan:
            async with connect(url, **options) as abandoned:
                await asyncio.wait_for(abandoned.wait_closed(), 4)
                assert abandoned.close_code == 1008

        for _ in range(attempts):
            finishes.clear()
            async with AsyncExitStack() as stack:
                order = (guest, owner) if guest_first else (owner, guest)
                sockets = {}
                for uid in order:
                    socket = await stack.enter_async_context(connect(url, **options))
                    sockets[uid] = socket
                    role = "host" if uid == owner else "client"
                    await socket.send(bundle_join(relay, f"{role}-key-{uid}"))
                    if uid == order[0]:
                        await asyncio.wait_for(wait_for_pending(relay), 2)

                positions = {}
                for uid, socket in sockets.items():
                    frame = await receive(socket)
                    assert frame[:2] == bytes((255, relay.CMD_SETUP_PLAYERS))
                    positions[uid] = struct.unpack_from("<i", frame, 8)[0]
                p1 = owner if alternate else order[0]
                p2 = guest if p1 == owner else owner
                assert positions == {p1: 1, p2: 2}

                for uid, socket in sockets.items():
                    initialized = relay.build_player_initialized_payload("Fixture", 9, {"Deck": json.dumps({"fixture": uid}), "PlayerInfo": "{}"})
                    await socket.send(relay.build_red_bundle(relay.CMD_PLAYER_INITIALIZED, initialized))
                expected = {1: {"fixture": p1}, 2: {"fixture": p2}}
                for socket in sockets.values():
                    assert await collect_start(socket, relay) == expected

                # Both synthetic peers received both complete deck payloads.
                if finish:
                    for seq in (3, 4):
                        report = bytes((0, relay.CMD_RELAY_CROWNS, 0, 0)) + struct.pack("<I", seq)
                        report += b"\0" + json.dumps({"p1": 2, "p2": 1, "winner": 1}).encode("utf-16-le")
                        await sockets[p1].send(report)
                    notices = await asyncio.gather(*(receive_finish(socket, relay) for socket in sockets.values()))
                    assert notices[0] == notices[1]
                    match_ids.append(notices[0])
                    for _ in range(50):
                        if len(finishes) == 2:
                            break
                        await asyncio.sleep(.02)
                    assert finishes == [(2, notices[0], p1, True), (1, notices[0], p2, False)]
                else:
                    departed = p1 if observe_disconnect != 2 else p2
                    await sockets[departed].close()
                    if observe_disconnect is not None:
                        survivor = p2 if departed == p1 else p1
                        # The peer still answers a round-trip ping even though
                        # the authority/guest has explicitly closed its socket.
                        pong = await sockets[survivor].ping()
                        await asyncio.wait_for(pong, 2)
                        assert sockets[survivor].open
                        print(f"B1 observation: relay kept P{3 - observe_disconnect} connected after P{observe_disconnect} left")
    assert relay._pending_ws is None
    if not finish:
        assert not finishes
    terminal = "identical finish id, one result per profile" if finish else "disconnect without result"
    print(f"{'candidate' if alternate else 'stock'} owner={owner} guest_first={guest_first} "
          f"P1={p1} attempts={attempts}: assignment, readiness, both deck payloads, {terminal} PASS")
    return match_ids


async def receive_finish(socket, relay):
    while True:
        frame = await receive(socket)
        if frame[:2] == bytes((255, relay.CMD_GAME_FINISHED)):
            match, end = relay.read_string_from(frame, 8)
            assert not frame[end]
            return int(match)


async def wait_for_pending(relay):
    while relay._pending_ws is None:
        await asyncio.sleep(.01)


def make_tls(root, folder):
    spec = importlib.util.spec_from_file_location("selfsigned", root / "scripts/selfsigned.py")
    selfsigned = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(selfsigned)
    selfsigned.ensure(folder, hosts=("localhost",))
    cert = str(folder / "fake.crt")
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(cert, folder / "fake.key")
    trusted = ssl.create_default_context(cafile=cert)
    return server, trusted


async def confirm_tls(tls):
    async with serve(lambda socket: socket.close(), HOST, 0, ssl=tls[0]) as listener:
        address = f"wss://{HOST}:{listener.sockets[0].getsockname()[1]}"
        try:
            async with connect(address, ssl=ssl.create_default_context(), open_timeout=3):
                raise AssertionError("Untrusted TLS certificate was accepted")
        except ssl.SSLCertVerificationError:
            print("Unknown TLS certificate rejected")


async def main(root, folder):
    tls = make_tls(root, folder)
    await confirm_tls(tls)
    await run_case(root, tls, ALICE, BOB, True, False)
    await run_case(root, tls, ALICE, BOB, True, True, orphan=True, attempts=2)
    await run_case(root, tls, ALICE, BOB, False, True, finish=True)
    await run_case(root, tls, BOB, ALICE, True, True, finish=True)
    await run_case(root, tls, ALICE, BOB, True, True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gwent_ai", type=Path, help="Local extracted Gwent AI 0.5.0 package")
    arguments = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="reborn-b0-") as directory:
        asyncio.run(main(arguments.gwent_ai.resolve(), Path(directory) / "certs"))
