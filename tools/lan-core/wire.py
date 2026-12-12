"""Friend Match relay using the validated Open Beta wire encoders from Gwent AI."""
import asyncio
import hashlib
import json
import logging
import struct
import time
import types

from core import Refused

RELAY_HASH = "2ea8c4da9beed859642d6ed1ac485b0f65939e940603ff871158a4680cc7825c"
MAX_FRAME = 128 * 1024


def load_wire(path):
    source = path.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(source).hexdigest() != RELAY_HASH:
        raise ValueError("Expected the pinned Gwent AI 0.5.0 relay source.")
    api = types.ModuleType("reborn_lan_wire")
    api.__file__ = str(path)
    exec(compile(source, str(path), "exec"), api.__dict__)
    api.log = logging.getLogger("lan.wire")
    api.write_deck_files_for_dll_fallback = lambda **_: None
    return api


async def run_room(session, room, wire):
    sockets = [room.sockets[player] for player in room.players]
    counters = [{"val": 1, "lock": asyncio.Lock()} for _ in sockets]
    tracker = {"ws1": sockets[0], "ws2": sockets[1], "ctr1": counters[0], "ctr2": counters[1]}
    ready = asyncio.Event()
    started = asyncio.Event()
    terminal = asyncio.Event()
    notified = set()
    lock = asyncio.Lock()

    async def send(slot, build):
        counter = counters[slot - 1]
        async with counter["lock"]:
            counter["val"] += 1
            await sockets[slot - 1].send(build(counter["val"]))

    async def pipe(slot, socket):
        other = 3 - slot
        async for message in socket:
            if not isinstance(message, bytes) or len(message) < 8:
                raise Refused("bad_frame")
            if wire.is_ping(message):
                await socket.send(wire.make_pong(message))
                continue
            if wire.is_confirm_received(message):
                continue
            if wire.is_time_req(message):
                if len(message) != 16:
                    raise Refused("bad_clock_frame")
                now = time.time()
                sent, = struct.unpack_from("<d", message, 8)
                await send(slot, lambda seq: wire.build_current_time_res(sent, now, time.time(), seq))
                continue
            if wire.is_player_initialized(message):
                initialized = wire.parse_player_initialized(message)
                params = initialized[2] if initialized else {}
                if not params.get("Deck") or not params.get("PlayerInfo"):
                    raise Refused("missing_native_deck_or_player_info")
                for name in ("Deck", "PlayerInfo"):
                    if not isinstance(json.loads(params[name]), dict):
                        raise Refused("bad_player_metadata")
                async with lock:
                    if f"params_{slot}" in tracker:
                        continue
                    tracker[f"params_{slot}"] = {name: params[name] for name in ("Deck", "PlayerInfo")}
                    if f"params_{other}" in tracker:
                        await wire._send_lobby_init_sequence(tracker)
                        ready.set()
                continue
            if not ready.is_set():
                raise Refused("match_not_ready")
            await started.wait()
            kind, command, target, dest = message[:4]
            received = wire.get_seq(message)
            if kind != wire.TYPE_GAME:
                raise Refused("unexpected_frame")
            if command in (wire.CMD_RELAY_DECK, wire.CMD_RELAY_INFO):
                raise Refused("server_only_frame")
            if command == wire.CMD_RELAY_CROWNS:
                if slot != 1:
                    raise Refused("not_authority")
                outcome = json.loads(message[9:].decode("utf-16-le"))
                if not isinstance(outcome, dict) or outcome.get("winner") not in (1, 2, 3):
                    raise Refused("bad_crown_report")
                if not room.finished:
                    session.finish_room(room)
                    # The stock relay waits for the outcome screen to subscribe.
                    await asyncio.sleep(.5)
                    for participant in (1, 2):
                        await send(participant, lambda seq: wire.build_game_finished(str(room.alias), seq))
                        notified.add(participant)
                    terminal.set()
            elif not room.finished and not (target == wire.TARGET_TARGET_PLAYER and dest == slot):
                def forward(seq):
                    rewritten = bytearray(message)
                    struct.pack_into("<I", rewritten, 4, seq)
                    rewritten[3] = slot
                    return bytes(rewritten)
                await send(other, forward)
            await send(slot, lambda seq: wire.build_confirm_received(received, seq))

    workers = []
    error = False
    try:
        roster = {1: int(room.owner), 2: int(room.guest)}
        for slot, socket in enumerate(sockets, 1):
            payload = wire.build_setup_players_payload(slot, roster, "")
            await socket.send(wire.build_red_bundle(wire.CMD_SETUP_PLAYERS, payload))
            workers.append(asyncio.create_task(pipe(slot, socket)))
        gate = asyncio.create_task(ready.wait())
        try:
            done, _ = await asyncio.wait([gate, *workers], timeout=15, return_when=asyncio.FIRST_COMPLETED)
            if gate not in done or any(worker in done for worker in workers):
                error = True
            else:
                started.set()
                async def linger():
                    await terminal.wait()
                    await asyncio.sleep(4)

                close_after_result = asyncio.create_task(linger())
                try:
                    await asyncio.wait([*workers, close_after_result], return_when=asyncio.FIRST_COMPLETED)
                finally:
                    close_after_result.cancel()
                    await asyncio.gather(close_after_result, return_exceptions=True)
        finally:
            gate.cancel()
            await asyncio.gather(gate, return_exceptions=True)
    finally:
        for worker in workers:
            worker.cancel()
        results = await asyncio.gather(*workers, return_exceptions=True)
        if any(isinstance(result, Refused) for result in results):
            error = True
        for slot in (1, 2):
            if slot in notified:
                continue
            try:
                async with asyncio.timeout(1):
                    await send(slot, lambda seq: wire.build_game_finished(str(room.alias), seq, not room.finished))
            except Exception:
                pass
        await asyncio.gather(*(socket.close(code=1011 if error else 1000) for socket in sockets),
                             return_exceptions=True)
        session.close_room(room)
