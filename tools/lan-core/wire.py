"""Friend Match relay using the validated Open Beta wire encoders from Gwent AI."""
import asyncio
import hashlib
import json
import logging
import struct
import time
import types

from websockets.exceptions import ConnectionClosed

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


# RedNetwork.PlayerNetworkStatistics inherits CurrentTimeRes and sends five
# doubles to Target.Server after the first clock calibration.
PLAYER_NETWORK_STATISTICS = 0x07
STATISTICS_SIZE = 8 + struct.calcsize("<5d")
# EActionID.EndGame in the original 0.9.24.3.432 client.
END_GAME_ACTION = 100
FINAL_ACTION_TIMEOUT = 15
FINAL_ACTION_IDLE = .15
RESULT_CLOSE_TIMEOUT = 15


def diagnostic_action(frame):
    if frame[:2] != b"\0\0":
        return 0
    # Native GwentCommand starts with a channel byte and a decimal ActionID
    # followed by a UTF-16LE semicolon. Never read or log its parameters.
    value = 0
    for offset in range(9, min(len(frame) - 1, 18), 2):
        char = frame[offset]
        if frame[offset + 1] != 0:
            return 0
        if char == 59:
            return value if (100 <= value <= 112 or value == 115 or 400 <= value <= 409
                             or 900 <= value <= 902) else 0
        if not 48 <= char <= 57:
            return 0
        value = value * 10 + char - 48
    return 0


def faction(deck):
    value = json.loads(deck).get("FactionId")
    if type(value) is int and value in (2, 4, 8, 16, 32):
        return value
    if type(value) is str:
        return {"monsters":2, "nilfgaard":4, "northernrealms":8, "scoiatael":16,
                "skellige":32, "2":2, "4":4, "8":8, "16":16, "32":32}.get(value.lower(), 0)
    return 0


async def run_room(session, room, wire, trace=lambda *_: None):
    sockets = [room.sockets[player] for player in room.players]
    counters = [1, 1]
    outgoing = [asyncio.Lock(), asyncio.Lock()]
    initialized = {}
    ready = asyncio.Event()
    report_received = asyncio.Event()
    end_game_forwarded = asyncio.Event()
    authority_traffic = asyncio.Event()
    last_authority_send = 0.0
    notified = set()
    started = None
    stage = "setup"
    reason = "gateway_stopped"
    end_slot = 0

    def record(event, slot=0, detail=""):
        trace(room.uuid, slot, event, detail)

    async def send(slot, build):
        index = slot - 1
        async with outgoing[index]:
            counters[index] += 1
            await sockets[index].send(build(counters[index]))

    async def initialize():
        nonlocal stage, started
        stage = "initializing"
        for slot in (1, 2):
            await send(slot, lambda seq: wire.build_broadcast_event(wire.LOBBY_EVENT_PLAYER_READY, bundle_id=seq))
            record("player_ready", slot)
            await send(slot, lambda seq: wire.build_broadcast_event(
                wire.LOBBY_EVENT_LOBBY_ENTERED_BY_OTHER, bundle_id=seq))
            for key, build in (("Deck", wire.build_deck_push), ("PlayerInfo", wire.build_info_push)):
                for source in (slot, 3 - slot):
                    await send(slot, lambda seq: build(source, initialized[source][key], seq))
        # Both sockets receive their metadata before either is told to start.
        for slot in (1, 2):
            await send(slot, lambda seq: wire.build_broadcast_event(
                wire.LOBBY_EVENT_LOBBY_INITIALIZED, bundle_id=seq))
            record("lobby_initialized", slot)
        stage = "playing"
        started = time.monotonic()
        ready.set()

    async def pipe(slot, socket):
        nonlocal stage, last_authority_send
        other = 3 - slot
        highest = 0
        traced = 0
        async for message in socket:
            if not isinstance(message, bytes) or len(message) < 8:
                raise Refused("bad_frame")
            kind, command, target, dest = message[:4]
            received = wire.get_seq(message)
            action = diagnostic_action(message)
            if action:
                record("action_in", slot, f"action={action} seq={received} target={target} targetPlayer={dest}")
            elif traced < 32:
                record("frame", slot, f"type={kind:02x} command={command:02x} seq={received}")
                traced += 1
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
                if slot in initialized:
                    continue
                metadata = wire.parse_player_initialized(message)
                params = metadata[2] if metadata else {}
                if not params.get("Deck") or not params.get("PlayerInfo"):
                    raise Refused("missing_native_deck_or_player_info")
                try:
                    if not all(isinstance(json.loads(params[key]), dict) for key in ("Deck", "PlayerInfo")):
                        raise ValueError()
                except ValueError:
                    raise Refused("bad_player_metadata") from None
                initialized[slot] = {key: params[key] for key in ("Deck", "PlayerInfo")}
                record("player_initialized", slot)
                if len(initialized) == 2:
                    await initialize()
                continue
            if kind == wire.TYPE_INTERNAL and command == PLAYER_NETWORK_STATISTICS:
                if len(message) != STATISTICS_SIZE:
                    raise Refused("bad_network_statistics")
                # The destination of this native telemetry is the server. It
                # needs a cumulative ACK and has no gameplay payload to relay.
                highest = max(highest, received)
                await send(slot, lambda seq: wire.build_confirm_received(highest, seq))
                continue
            if kind != wire.TYPE_GAME:
                record("unexpected_frame", slot, f"type={kind:02x} command={command:02x} seq={received}")
                raise Refused("unexpected_frame")
            if command in (wire.CMD_RELAY_DECK, wire.CMD_RELAY_INFO):
                raise Refused("server_only_frame")
            if len(initialized) != 2:
                raise Refused("match_not_ready")
            await ready.wait()
            replay = received != 0 and received <= highest
            highest = max(highest, received)
            forwarded_end = False
            if command == wire.CMD_RELAY_CROWNS:
                if slot != 1:
                    raise Refused("not_authority")
                if not replay and not report_received.is_set():
                    try:
                        outcome = json.loads(message[9:].decode("utf-16-le"))
                        if (not isinstance(outcome, dict) or type(outcome.get("winner")) is not int
                                or outcome["winner"] not in (1, 2, 3)):
                            raise ValueError()
                    except ValueError:
                        raise Refused("bad_crown_report") from None
                    await send(slot, lambda seq: wire.build_confirm_received(highest, seq))
                    record("outcome_report", slot)
                    stage = "finalizing"
                    report_received.set()
                    continue
            elif not replay and not (target == wire.TARGET_TARGET_PLAYER and dest == slot):
                def forward(seq):
                    rewritten = bytearray(message)
                    struct.pack_into("<I", rewritten, 4, seq)
                    rewritten[3] = slot
                    if action:
                        record("action_forward", slot, f"action={action} seq={received} out={seq} to=P{other} stamp={slot}")
                    return bytes(rewritten)
                await send(other, forward)
                if slot == 1:
                    last_authority_send = time.monotonic()
                    authority_traffic.set()
                    forwarded_end = action == END_GAME_ACTION
            elif action:
                drop = "duplicate" if replay else "self_target"
                record("action_drop", slot, f"action={action} seq={received} reason={drop}")
            await send(slot, lambda seq: wire.build_confirm_received(highest, seq))
            if action:
                record("action_ack", slot, f"action={action} seq={received} cumulative={highest}")
            if forwarded_end:
                end_game_forwarded.set()

    async def finalize():
        nonlocal stage
        await report_received.wait()
        try:
            async with asyncio.timeout(FINAL_ACTION_TIMEOUT):
                await end_game_forwarded.wait()
                # EndGame may be followed by status and timer bundles. Drain
                # the authority's burst on the same live relay before notifying.
                while (remaining := last_authority_send + FINAL_ACTION_IDLE - time.monotonic()) > 0:
                    authority_traffic.clear()
                    try:
                        await asyncio.wait_for(authority_traffic.wait(), remaining)
                    except TimeoutError:
                        pass
                # This uses the same ordered P2 stream as EndGame. WebSocket
                # delivery and native dispatch therefore preserve their order.
                session.finish_room(room)
                stage = "finished"
                for slot in (2, 1):
                    await send(slot, lambda seq: wire.build_game_finished(str(room.alias), seq))
                    notified.add(slot)
                    record("game_finished", slot, "status=0")
                # Only after both normal GameFinished sends. Never copy deck contents.
                if session.summaries is not None and started is not None:
                    if len(session.summaries) >= 32:
                        session.summaries.pop(next(iter(session.summaries)))
                    session.summaries[room.uuid] = dict(p1=room.owner, p2=room.guest,
                        f1=faction(initialized[1]["Deck"]), f2=faction(initialized[2]["Deck"]),
                        seconds=int(time.monotonic()-started))
        except TimeoutError:
            return "finalization_timeout"
        except ConnectionClosed:
            return "peer_closed"
        # Let native lobby exit close the channel first. The timeout only
        # reclaims rooms when neither client closes its connection.
        await asyncio.sleep(RESULT_CLOSE_TIMEOUT)
        return "result_sent"

    workers = []
    wait_ready = asyncio.create_task(ready.wait())
    wait_result = None
    try:
        roster = {1: int(room.owner), 2: int(room.guest)}
        for slot, socket in enumerate(sockets, 1):
            payload = wire.build_setup_players_payload(slot, roster, "")
            await socket.send(wire.build_red_bundle(wire.CMD_SETUP_PLAYERS, payload))
            record("setup_players", slot)
            workers.append(asyncio.create_task(pipe(slot, socket)))
        done, _ = await asyncio.wait([wait_ready, *workers], timeout=15, return_when=asyncio.FIRST_COMPLETED)
        if wait_ready in done and not any(worker in done for worker in workers):
            wait_result = asyncio.create_task(finalize())
            done, _ = await asyncio.wait([*workers, wait_result], return_when=asyncio.FIRST_COMPLETED)
        reason = wait_result.result() if wait_result in done else "initialization_timeout"
        for slot, worker in enumerate(workers, 1):
            if worker not in done:
                continue
            end_slot = slot
            failure = worker.exception()
            if isinstance(failure, Refused):
                reason = str(failure)
            elif failure is not None:
                reason = type(failure).__name__
            else:
                reason = "peer_closed"
            break
    finally:
        tasks = [wait_ready, *workers]
        if wait_result is not None:
            tasks.append(wait_result)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        record("room_end", end_slot, f"stage={stage} reason={reason} finished={int(room.finished)}")
        for slot in (1, 2):
            if slot in notified or sockets[slot - 1].closed:
                continue
            try:
                async with asyncio.timeout(1):
                    await send(slot, lambda seq: wire.build_game_finished(str(room.alias), seq, not room.finished))
            except Exception:
                pass
        await asyncio.gather(*(socket.close(code=1000 if room.finished else 1011) for socket in sockets),
                             return_exceptions=True)
        session.close_room(room)
