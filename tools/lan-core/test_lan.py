"""Regression cases for the B1 lifecycle boundaries, over TLS and two bridges."""
import argparse
import asyncio
from contextlib import AsyncExitStack
import json
import os
from pathlib import Path
import ssl
import sqlite3
import struct
import sys
import tempfile
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from websockets.legacy.client import connect
from websockets.legacy.server import serve, WebSocketServerProtocol

# The Windows embedded interpreter deliberately omits the script directory.
sys.path.insert(0, os.environ.get("REBORN_TEST_LAN_CORE", str(Path(__file__).resolve().parent)))

from bridge import Bridge, http_adapter
from core import Refused
from gateway import Gateway, bind_address, server_context
from legacy import Legacy
from wire import load_wire

sys.path.append(str(Path(__file__).resolve().parents[1] / "lan-b0"))
from relay_probe import make_tls, bundle_join, receive_finish

A, B = "1000000000101", "1000000000102"
TOKENS = {A: "1" * 64, B: "2" * 64}
NORMAL = {"winner": "p1", "rounds": [2, 1], "reason": "completed"}


async def gameplay(sockets, wire, owner, guest):
    async def read(player):
        return await asyncio.wait_for(sockets[player].recv(), 3)

    async def ack(player, outgoing, expected):
        await sockets[player].send(outgoing)
        reply = await read(player)
        if reply[:2] == bytes((255, wire.CMD_GAME_FINISHED)):
            raise AssertionError(f"Native game channel ended with GameFinished server_error={reply[-1]}")
        assert reply[:2] == bytes((255, wire.CMD_CONFIRM_RECEIVED)), reply[:2]
        assert reply[8:] == struct.pack("<IB", expected, 0)
        return wire.get_seq(reply)

    last = {}
    native = Path(os.environ["REBORN_TEST_NATIVE_FRAMES"]) if "REBORN_TEST_NATIVE_FRAMES" in os.environ else None
    samples = json.loads(native.read_bytes()) if native else None
    stats_payload = bytes.fromhex(samples["stats"]) if samples else struct.pack("<5d", 1, 2, 3, 0.1, 0.01)
    for player in (owner, guest):
        for ping_id in range(40):
            ping = b"\xff\x15\0\xff" + struct.pack("<I", ping_id)
            await sockets[player].send(ping)
            assert await read(player) == wire.make_pong(ping)
        await sockets[player].send(wire.build_red_bundle(wire.CMD_PLAYER_TIME_REQ, struct.pack("<d", 1.0), 2))
        clock = await read(player)
        assert clock[:2] == bytes((255, wire.CMD_CURRENT_TIME_RES))
        stats = wire.build_red_bundle(7, stats_payload, 3)
        last[player] = await ack(player, stats, 3)
        assert last[player] == wire.get_seq(clock) + 1

    p1_action = bytes.fromhex(samples["game"]) if samples else b"\0" + "10;1;0;0;0;256".encode("utf-16-le")
    p2_action = b"\0" + "404;2;PRIVATE_FIXTURE".encode("utf-16-le")
    for number, (player, peer, payload) in enumerate(((owner, guest, p1_action), (guest, owner, p2_action),
                                                      (owner, guest, p1_action)), 4):
        number = 2 * number
        slot = 1 if player == owner else 2
        action = bytes((0, 0, wire.TARGET_TARGET_PLAYER, 3 - slot)) + struct.pack("<I", number) + payload
        ack_seq = await ack(player, action, number)
        assert ack_seq == last[player] + 1
        last[player] = ack_seq
        delivered = await read(peer)
        assert delivered[:4] == action[:3] + bytes((slot,))
        assert delivered[8:] == payload
        assert wire.get_seq(delivered) == last[peer] + 1
        last[peer] = wire.get_seq(delivered)
        # Client-side ACK is consumed. Sending a replay receives the cumulative
        # ACK again, without queuing a duplicate action on the other client.
        await sockets[peer].send(wire.build_confirm_received(last[peer], number))
        last[player] = await ack(player, action, number)
        self_targeted = action[:3] + bytes((slot,)) + struct.pack("<I", number + 1) + payload
        last[player] = await ack(player, self_targeted, number + 1)
        try:
            await asyncio.wait_for(sockets[peer].recv(), .06)
        except TimeoutError:
            pass
        else:
            raise AssertionError("A replay or self-targeted command reached the other client.")
    # An older eligible sequence does not move the cumulative ACK backwards.
    await ack(owner, wire.build_red_bundle(7, stats_payload, 3), 13)


async def finalization(sockets, wire, owner, guest, alias, report_first):
    p1, p2 = sockets[owner], sockets[guest]
    number = 14

    async def accept(message):
        nonlocal number
        await p1.send(message[:4] + struct.pack("<I", number) + message[8:])
        frame = await asyncio.wait_for(p1.recv(), 3)
        assert frame[1] == wire.CMD_CONFIRM_RECEIVED, frame[:2]
        assert frame[8:] == struct.pack("<IB", number, 0)
        number += 1

    async def action(action_id):
        frame = bytes((0, 0, 3, 0)) + bytes(4)
        frame += b"\0" + f"{action_id};1;PRIVATE_FIXTURE".encode("utf-16-le")
        await accept(frame)
        forwarded = await asyncio.wait_for(p2.recv(), 3)
        assert forwarded[:4] == frame[:3] + b"\1"
        assert forwarded[8:] == frame[8:]
        return wire.get_seq(forwarded)

    report = bytes((0, wire.CMD_RELAY_CROWNS, 0, 0)) + bytes(5)
    report += json.dumps({"winner": 1, "p1": 2, "p2": 1}).encode("utf-16-le")
    if report_first:
        # P2's original concession precedes P1's CrownsReport; its highest
        # received sequence is 11 after the shared gameplay fixture above.
        concede = bytes((0, 0, 4, 0)) + struct.pack("<I", 14)
        concede += b"\0" + "107;2;PRIVATE_FIXTURE".encode("utf-16-le")
        await p2.send(concede)
        forwarded = await asyncio.wait_for(p1.recv(), 3)
        assert forwarded[:4] == concede[:3] + b"\2" and forwarded[8:] == concede[8:]
        confirmation = await asyncio.wait_for(p2.recv(), 3)
        assert confirmation[1] == wire.CMD_CONFIRM_RECEIVED
        assert confirmation[8:] == struct.pack("<IB", 14, 0)
        await accept(report)
        await accept(report)  # Distinct sequence, same result.
        try:
            # The old relay emits a premature GameFinished after 0.5 seconds.
            await asyncio.wait_for(p2.recv(), .6)
        except TimeoutError:
            pass
        else:
            raise AssertionError("Normal GameFinished arrived before EndGame.")
    for action_id in (109, 103, 100, 109, 111, 111):
        last_seq = await action(action_id)
    if not report_first:
        await accept(report)
    p2_finish = await asyncio.wait_for(p2.recv(), 3)
    assert p2_finish[:2] == bytes((255, wire.CMD_GAME_FINISHED))
    assert wire.get_seq(p2_finish) == last_seq + 1 and p2_finish[-1] == 0
    assert await asyncio.wait_for(receive_finish(p1, wire), 3) == alias
    assert await action(110) == last_seq + 2  # Final notification doesn't block the channel.


async def start_frames(socket, wire, owner, guest):
    result = []
    for number in range(2, 9):
        frame = await asyncio.wait_for(socket.recv(), 3)
        assert wire.get_seq(frame) == number
        if frame[:2] == bytes((255, wire.CMD_BROADCAST_EVENT)):
            result.append(struct.unpack_from("<h", frame, 8)[0])
        else:
            assert frame[0] == 0
            slot = frame[3]
            value = json.loads(frame[8:])
            if frame[1] == wire.CMD_RELAY_DECK:
                assert value == {"player": (owner, guest)[slot - 1]}
                result.append("deck")
            else:
                assert frame[1] == wire.CMD_RELAY_INFO and value == {}
                result.append("info")
    assert result == [wire.LOBBY_EVENT_PLAYER_READY, wire.LOBBY_EVENT_LOBBY_ENTERED_BY_OTHER,
                      "deck", "deck", "info", "info", wire.LOBBY_EVENT_LOBBY_INITIALIZED]


async def test(root, folder):
    make_tls(root, folder)
    cert = folder / "fake.crt"
    wire = load_wire(root / "server/deploy/relay.py")
    offline = folder / "gwent.db"
    with sqlite3.connect(offline) as unused:
        unused.execute("CREATE TABLE offline_profile (id INTEGER)")
    unused.close()
    original = offline.read_bytes()
    try:
        Gateway(offline, TOKENS, wire)
    except ValueError:
        assert offline.read_bytes() == original
    else:
        raise AssertionError("autonomous database was accepted")

    database = folder / "lan.sqlite"
    trace = []
    early_move = asyncio.Event()
    first_initialized = asyncio.Event()
    exercise_start_race = False

    def track(*event):
        trace.append(event)
        if exercise_start_race and event[1:] == (1, "player_initialized", ""):
            first_initialized.set()
        if exercise_start_race and event[1:] == (1, "frame", "type=00 command=00 seq=2"):
            early_move.set()

    class DelayedSecondClient(WebSocketServerProtocol):
        slot = 0

        async def send(self, message):
            if isinstance(message, bytes) and message[:2] == bytes((255, wire.CMD_SETUP_PLAYERS)):
                self.slot = struct.unpack_from("<i", message, 8)[0]
            if (exercise_start_race and self.slot == 2 and isinstance(message, bytes)
                    and message[:2] == bytes((255, wire.CMD_BROADCAST_EVENT))
                    and struct.unpack_from("<h", message, 8)[0] == wire.LOBBY_EVENT_LOBBY_INITIALIZED):
                await asyncio.wait_for(early_move.wait(), 2)
            await super().send(message)

    service = Gateway(database, TOKENS, wire, track)
    aliases = set()
    uuids = set()
    try:
        try:
            bind_address("0.0.0.0")
        except ValueError:
            pass
        else:
            raise AssertionError("wildcard accepted")
        async with AsyncExitStack() as stack:
            gateway = await stack.enter_async_context(
                serve(service.handler, "127.0.0.1", 0, ssl=server_context(cert, folder / "fake.key"),
                      close_timeout=1, create_protocol=DelayedSecondClient)
            )
            address = f"wss://127.0.0.1:{gateway.sockets[0].getsockname()[1]}"
            try:
                async with connect(address + "/control", ssl=ssl.create_default_context(), open_timeout=2):
                    raise AssertionError("unknown TLS certificate accepted")
            except ssl.SSLCertVerificationError:
                pass
            async with connect(address + "/control", ssl=ssl.create_default_context(cafile=str(cert))) as denied:
                await asyncio.wait_for(denied.wait_closed(), 2)
                assert denied.close_code == 1008

            peers = {}
            legacies = {}
            ports = {}
            for player in (A, B):
                bridge = Bridge(address, TOKENS[player], cert, "a" * 64 if player == A else "b" * 64)
                local = await stack.enter_async_context(serve(bridge.handler, "127.0.0.1", 0, close_timeout=1))
                ports[player] = local.sockets[0].getsockname()[1]
                prefix = f"ws://127.0.0.1:{ports[player]}/{bridge.local_token}/"
                peers[player] = (bridge, prefix)
                legacies[player] = Legacy(bridge, player, prefix + "game/")

            servers = {}
            for player in (A, B):
                server = http_adapter(peers[player][0], legacies[player], asyncio.get_running_loop())
                threading.Thread(target=server.serve_forever, daemon=True).start()
                stack.callback(server.server_close)
                stack.push_async_callback(asyncio.to_thread, server.shutdown)
                servers[player] = server
            http = servers[A]

            async def game_presence(player, state):
                # The shipped mod enters through the HTTP adapter, not the test WebSocket.
                reader, writer = await asyncio.open_connection("127.0.0.1", servers[player].server_port)
                body = json.dumps(dict(op="presence", state=state)).encode()
                key = peers[player][0].local_token
                try:
                    writer.write((f"POST /{key}/control HTTP/1.0\r\nContent-Type: application/json\r\n"
                                  f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n").encode() + body)
                    await writer.drain()
                    headers, payload = (await asyncio.wait_for(reader.read(), 4)).split(b"\r\n\r\n", 1)
                    assert headers.startswith(b"HTTP/1.0 200 ")
                    return json.loads(payload)
                finally:
                    writer.close()
                    await writer.wait_closed()

            def local_post(token, route, body):
                url = f"http://127.0.0.1:{http.server_port}/{token}/{route}"
                request = Request(url, json.dumps(body).encode(), method="POST")
                try:
                    with urlopen(request, timeout=8) as response:
                        return response.status, json.load(response)
                except HTTPError as exc:
                    return exc.code, None

            assert await asyncio.to_thread(local_post, "0" * 64, "control", {"op": "status"}) == (404, None)
            code, status = await asyncio.to_thread(local_post, "a" * 64, "control", {"op": "status"})
            assert code == 200 and status["peer"] == B
            code, _ = await asyncio.to_thread(local_post, "a" * 64, "legacy", ["GET", f"/internal/game_invitations/pending/{A}", {}])
            assert code == 200

            async def rpc(player, op, **args):
                bridge, prefix = peers[player]
                async with connect(prefix + "control") as socket:
                    await socket.send(json.dumps({"op": op, **args}))
                    return json.loads(await asyncio.wait_for(socket.recv(), 3))

            async def presence():
                for player in (A, B):
                    await rpc(player, "presence", state="menu")

            # Launcher pairing cannot stand in for a game reporting menu.
            await rpc(B, "launcher")
            first = await game_presence(A, "menu")
            assert first["peer_connected"] and first["peer_state"] == "offline"
            assert (await legacies[A].route("POST", "/invitations", {}))[0] == 409
            assert (await game_presence(B, "busy"))["peer_state"] == "menu"
            assert (await game_presence(A, "menu"))["peer_state"] == "busy"
            assert (await game_presence(B, "menu"))["peer_state"] == "menu"
            assert (await game_presence(A, "menu"))["peer_state"] == "menu"
            print("PASS: both loopback HTTP adapters over TLS, launcher-only offline -> busy -> menu.")
            code, invitation = await legacies[A].route("POST", "/invitations", {})
            assert code == 201 and (await rpc(B, "status"))["room"] is not None
            assert (await legacies[A].route("DELETE", f"/invitations/{invitation['id']}", {}))[0] == 200
            for player in (A, B):
                snapshot = await rpc(player, "status")
                assert snapshot["room"] is None and snapshot["peer_state"] == "menu"
            sid = (await rpc(A, "status"))["session"]
            await rpc(B, "presence", state="busy")
            code, _ = await legacies[A].route("POST", "/invitations", {})
            assert code == 409
            await presence()
            code, invited = await legacies[A].route("POST", "/invitations", {"game_version": "14"})
            assert code == 201
            await rpc(B, "presence", state="busy")
            assert (await rpc(A, "status"))["room"] is None
            await presence()
            code, invited = await legacies[A].route("POST", "/invitations", {})
            assert code == 201
            code, _ = await legacies[B].route("POST", f"/invitations/{invited['id']}/declination", {})
            assert code == 200 and (await rpc(A, "status"))["room"] is None
            code, cancelled = await legacies[A].route("GET", f"/invitations/{invited['id']}", {})
            assert code == 200 and cancelled["declined_by"] == [int(B)]

            for owner, departed in ((A, 1), (B, 2), (B, 0), (A, 0)):
                await presence()
                guest = B if owner == A else A
                code, invite = await legacies[owner].route("POST", "/invitations", {})
                assert code == 201 and invite["invited_user_id"] is None
                path = f"/invitations/{invite['id']}"
                assert (await legacies[guest].route("GET", f"/internal/game_invitations/pending/{guest}", {}))[1]["inv_id"] == str(invite["id"])
                assert (await legacies[guest].route("POST", path + "/acceptance", {}))[0] == 200
                _, first = await legacies[guest].route("POST", path + "/confirmation", {})
                assert first["lobby_id"] is None
                _, second = await legacies[owner].route("POST", path + "/confirmation", {})
                assert second["lobby_id"] == invite["id"]
                state = await rpc(owner, "status")
                assert state["session"] == sid
                room = state["room"]
                match, alias = room["match_id"], room["game_id"]
                assert match not in uuids and alias not in aliases and 0 < alias < 2**31
                uuids.add(match)
                aliases.add(alias)

                exercise_start_race = departed == 1 and not os.environ.get("REBORN_TEST_BASELINE")
                async with AsyncExitStack() as game:
                    sockets = {}
                    for participant in (guest, owner):
                        _, native = await legacies[participant].route("GET", path, {})
                        socket = await game.enter_async_context(connect(native["endpoint"], close_timeout=1))
                        sockets[participant] = socket
                        await socket.send(bundle_join(wire, "ignored-local-key"))
                    for slot, player in enumerate((owner, guest), 1):
                        frame = await asyncio.wait_for(sockets[player].recv(), 3)
                        assert frame[:2] == bytes((255, wire.CMD_SETUP_PLAYERS))
                        assert struct.unpack_from("<i", frame, 8)[0] == slot
                        payload = wire.build_player_initialized_payload("Fixture", 9, {
                            "Deck": json.dumps({"player": player}), "PlayerInfo": "{}",
                        })
                        await sockets[player].send(wire.build_red_bundle(wire.CMD_PLAYER_INITIALIZED, payload))
                        if exercise_start_race and slot == 1:
                            await asyncio.wait_for(first_initialized.wait(), 2)
                    await start_frames(sockets[owner], wire, owner, guest)
                    if exercise_start_race:
                        # P1 has already received LobbyInitialized. Make it
                        # send a gameplay frame before P2 receives that event.
                        early_packet = bytes((0, 0, wire.TARGET_TARGET_PLAYER, 2)) + struct.pack("<I", 2)
                        early_packet += b"\0" + "10;1;0;0;0;256".encode("utf-16-le")
                        await sockets[owner].send(early_packet)
                    await start_frames(sockets[guest], wire, owner, guest)
                    if exercise_start_race:
                        forwarded = await asyncio.wait_for(sockets[guest].recv(), 3)
                        confirmation = await asyncio.wait_for(sockets[owner].recv(), 3)
                        assert forwarded[8:] == early_packet[8:] and forwarded[3] == 1
                        assert wire.get_seq(forwarded) == 9
                        assert confirmation[:2] == bytes((255, wire.CMD_CONFIRM_RECEIVED))
                        assert confirmation[8:] == struct.pack("<IB", 2, 0)
                    await gameplay(sockets, wire, owner, guest)
                    if departed:
                        if departed == 1:
                            report = bytes((0, wire.CMD_RELAY_CROWNS, 0, 0, 14, 0, 0, 0, 0))
                            report += '{"winner": 1}'.encode("utf-16-le")
                            await sockets[owner].send(report)
                            response = await asyncio.wait_for(sockets[owner].recv(), 3)
                            assert response[1] == wire.CMD_CONFIRM_RECEIVED
                        await sockets[owner if departed == 1 else guest].close()
                        survivor = sockets[guest if departed == 1 else owner]
                        frame = await asyncio.wait_for(survivor.recv(), 3)
                        assert frame[:2] == bytes((255, wire.CMD_GAME_FINISHED))
                        assert frame[-1] == 1
                        await asyncio.wait_for(survivor.wait_closed(), 3)
                    else:
                        await finalization(sockets, wire, owner, guest, alias, report_first=owner == B)
                        result = dict(NORMAL, reason="conceded") if owner == B else NORMAL
                        assert (await rpc(owner, "receipt", match_id=match, outcome=result))["status"] == "pending"
                        assert (await rpc(owner, "receipt", match_id=match, outcome=result))["status"] == "pending"
                        if owner == B:
                            assert (await rpc(guest, "receipt", match_id=match, outcome=result))["status"] == "agreed"
                        else:
                            other = dict(NORMAL, winner="p2")
                            assert (await rpc(guest, "receipt", match_id=match, outcome=other))["status"] == "conflicted"
                for _ in range(40):
                    if (await rpc(A, "status"))["room"] is None:
                        break
                    await asyncio.sleep(.05)
                assert (await rpc(A, "status"))["room"] is None

        assert all(any(e[0] == match and e[2] == "room_end" for e in trace) for match in uuids)
        assert all(any(e[0] == match and e[1] == 2 and e[2] == "action_forward" and "action=404" in e[3]
                       for e in trace) for match in uuids)
        assert not any(token in str(trace) for token in (*TOKENS.values(), "Fixture", "PRIVATE_FIXTURE", "ignored-local-key"))
        rows = service.session.db.execute("SELECT status FROM match WHERE id IN (%s)" % ",".join("?" * len(uuids)), tuple(uuids))
        assert sorted(row[0] for row in rows) == ["aborted", "aborted", "agreed", "conflicted"]
        assert service.session.db.execute("SELECT COUNT(*) FROM receipt").fetchone()[0] == 4
    finally:
        service.session.db.close()

    restarted = Gateway(database, TOKENS, wire)
    try:
        try:
            restarted.session.dispatch(A, {"op": "receipt", "match_id": next(iter(uuids)), "outcome": NORMAL})
        except Refused as error:
            assert str(error) == "unknown_result"
        else:
            raise AssertionError("ended session accepted an old receipt")
        for player in (A, B):
            restarted.session.dispatch(player, {"op": "presence", "state": "menu"})
        assert restarted.session.dispatch(A, {"op": "invite"})["room"]["game_id"] > max(aliases)
    finally:
        restarted.session.db.close()
    print("PASS: native clock/telemetry, ordered lobby, game commands in both directions, cumulative ACKs, duplicate suppression, ordered EndGame and normal/error GameFinished, rematch and receipts.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gwent_ai", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="reborn-b11-") as directory:
        asyncio.run(test(args.gwent_ai.resolve(), Path(directory)))
