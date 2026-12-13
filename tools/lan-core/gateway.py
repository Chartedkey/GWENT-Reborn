"""Authenticated TLS endpoint for one confirmed two-player LAN session."""
import argparse
import asyncio
import hmac
import ipaddress
import json
from pathlib import Path
import ssl
import time

from websockets.exceptions import ConnectionClosed
from websockets.legacy.server import serve

from core import Refused, Session, VERSION
from wire import MAX_FRAME, load_wire, run_room

NETWORKS = tuple(ipaddress.IPv4Network(value) for value in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def bind_address(value):
    address = ipaddress.IPv4Address(value)
    if address == ipaddress.IPv4Address("127.0.0.1") or any(address in net for net in NETWORKS):
        return str(address)
    raise ValueError("Select an explicit private IPv4 interface or 127.0.0.1.")


class Gateway:
    def __init__(self, path, credentials, wire, trace=lambda *_: None):
        if len(credentials) != 2 or len(set(credentials.values())) != 2 or any(
            len(token) != 64 or any(c not in "0123456789abcdef" for c in token)
            for token in credentials.values()
        ):
            raise ValueError("Supply two distinct 256-bit lowercase hex admission tokens.")
        self.credentials = credentials
        self.session = Session(path, tuple(credentials))
        self.wire = wire
        self.trace = trace

    async def handler(self, socket):
        headers = socket.request_headers.get_all("Authorization")
        protocol = socket.request_headers.get_all("X-Reborn-LAN")
        token = headers[0].removeprefix("Bearer ") if len(headers) == 1 and headers[0].startswith("Bearer ") else ""
        player = next((p for p, value in self.credentials.items() if hmac.compare_digest(token.encode(), value.encode())), None)
        if not player or protocol != [VERSION]:
            await socket.close(code=1008, reason="admission_or_version")
            return
        try:
            if socket.path == "/control":
                request = await asyncio.wait_for(socket.recv(), 5)
                if not isinstance(request, str) or len(request) > 4096:
                    raise Refused("bad_request")
                body = json.loads(request)
                if not isinstance(body, dict):
                    raise Refused("bad_request")
                old_room = self.session.room
                try:
                    result = self.session.dispatch(player, body)
                finally:
                    if old_room and old_room is not self.session.room:
                        await asyncio.gather(*(peer.close(code=1008) for peer in old_room.sockets.values()),
                                             return_exceptions=True)
                await socket.send(json.dumps(result))
            elif socket.path.startswith("/game/"):
                await self.game(socket, player)
            else:
                raise Refused("unknown_route")
        except Refused as error:
            if socket.path == "/control":
                await socket.send(json.dumps({"error": str(error)}))
            else:
                await socket.close(code=1008, reason=str(error))
        except (ValueError, asyncio.TimeoutError):
            await socket.close(code=1008, reason="invalid_request")
        except ConnectionClosed:
            pass

    async def game(self, socket, player):
        session = self.session
        session.expire()
        room = session.require_room(socket.path.removeprefix("/game/"))
        if room.phase != "joining" or player in room.sockets:
            raise Refused("room_unavailable")
        frame = await asyncio.wait_for(socket.recv(), 8)
        if not isinstance(frame, bytes) or not self.wire.is_join(frame):
            raise Refused("expected_native_join")
        if session.room is not room or room.phase != "joining" or player in room.sockets:
            raise Refused("room_unavailable")
        slot = room.players.index(player) + 1
        room.sockets[player] = socket
        self.trace(room.uuid, slot, "joined", "")
        if set(room.sockets) == set(room.players):
            room.phase = "playing"
            room.task = asyncio.create_task(run_room(session, room, self.wire, self.trace))
        try:
            while room.task is None:
                remaining = room.deadline - time.monotonic()
                if remaining <= 0 or session.room is not room:
                    await socket.close(code=1008, reason="join_expired")
                    return
                try:
                    await asyncio.wait_for(socket.wait_closed(), min(remaining, .25))
                    return
                except asyncio.TimeoutError:
                    pass
            await socket.wait_closed()
        finally:
            self.trace(room.uuid, slot, "gateway_socket_closed", f"code={socket.close_code}")
            if room.task is None:
                self.trace(room.uuid, slot, "room_end", "stage=join reason=peer_closed_or_join_timeout")
                session.close_room(room)


def server_context(cert, key):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert, key)
    return context


async def run(args):
    # A control process provisions these credentials after explicit consent.
    # An admission token is never echoed by the gateway.
    credentials = json.loads(args.confirmed.read_text(encoding="utf-8"))
    gateway = Gateway(args.database, credentials, load_wire(args.relay))
    try:
        async with serve(gateway.handler, bind_address(args.bind), args.port,
                         ssl=server_context(args.cert, args.key),
                         max_size=MAX_FRAME, max_queue=8, ping_interval=10, ping_timeout=10,
                         close_timeout=1, compression=None):
            print(f"LAN gateway listening on {args.bind}:{args.port}", flush=True)
            await asyncio.Future()
    finally:
        if gateway.session.room and gateway.session.room.task:
            gateway.session.room.task.cancel()
            await asyncio.gather(gateway.session.room.task, return_exceptions=True)
        gateway.session.db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=17443)
    for name in ("database", "confirmed", "relay", "cert", "key"):
        parser.add_argument("--" + name, type=Path, required=True)
    asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    main()
