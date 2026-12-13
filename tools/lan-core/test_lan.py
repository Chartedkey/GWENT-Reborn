"""Regression cases for the B1 lifecycle boundaries, over TLS and two bridges."""
import argparse
import asyncio
from contextlib import AsyncExitStack
import json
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
from websockets.legacy.server import serve

# The Windows embedded interpreter deliberately omits the script directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from bridge import Bridge, http_adapter
from core import Refused
from gateway import Gateway, bind_address, server_context
from legacy import Legacy
from wire import load_wire

sys.path.append(str(Path(__file__).resolve().parents[1] / "lan-b0"))
from relay_probe import make_tls, bundle_join, collect_start, receive_finish

A, B = "1000000000101", "1000000000102"
TOKENS = {A: "1" * 64, B: "2" * 64}
NORMAL = {"winner": "p1", "rounds": [2, 1], "reason": "completed"}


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
    service = Gateway(database, TOKENS, wire)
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
                serve(service.handler, "127.0.0.1", 0, ssl=server_context(cert, folder / "fake.key"), close_timeout=1)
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

            http = http_adapter(peers[A][0], legacies[A], asyncio.get_running_loop())
            thread = threading.Thread(target=http.serve_forever, daemon=True)
            thread.start()
            stack.callback(http.server_close)
            stack.push_async_callback(asyncio.to_thread, http.shutdown)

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

            await presence()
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
                    for socket in sockets.values():
                        assert await asyncio.wait_for(collect_start(socket, wire), 3) == {
                            1: {"player": owner}, 2: {"player": guest},
                        }
                    if departed:
                        await sockets[owner if departed == 1 else guest].close()
                        survivor = sockets[guest if departed == 1 else owner]
                        frame = await asyncio.wait_for(survivor.recv(), 3)
                        assert frame[:2] == bytes((255, wire.CMD_GAME_FINISHED))
                        assert frame[-1] == 1
                        await asyncio.wait_for(survivor.wait_closed(), 3)
                    else:
                        message = bytes((0, wire.CMD_RELAY_CROWNS, 0, 0, 3, 0, 0, 0, 0))
                        message += json.dumps({"winner": 1, "p1": 2, "p2": 1}).encode("utf-16-le")
                        await sockets[owner].send(message)
                        for socket in sockets.values():
                            assert await asyncio.wait_for(receive_finish(socket, wire), 3) == alias
                        assert (await rpc(owner, "receipt", match_id=match, outcome=NORMAL))["status"] == "pending"
                        assert (await rpc(owner, "receipt", match_id=match, outcome=NORMAL))["status"] == "pending"
                        if owner == B:
                            assert (await rpc(guest, "receipt", match_id=match, outcome=NORMAL))["status"] == "agreed"
                        else:
                            other = dict(NORMAL, winner="p2")
                            assert (await rpc(guest, "receipt", match_id=match, outcome=other))["status"] == "conflicted"
                for _ in range(40):
                    if (await rpc(A, "status"))["room"] is None:
                        break
                    await asyncio.sleep(.05)
                assert (await rpc(A, "status"))["room"] is None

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
    print("PASS: TLS admission, busy gate, both role orders, both disconnects, rematch, durable IDs and receipts.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gwent_ai", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="reborn-b11-") as directory:
        asyncio.run(test(args.gwent_ai.resolve(), Path(directory)))
