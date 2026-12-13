"""Loopback gateway adapter for an explicitly enabled original client."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
from socketserver import TCPServer
import threading
import asyncio
from contextlib import suppress
import json
from pathlib import Path
import ssl
from urllib.parse import urlsplit
from uuid import UUID

from websockets.exceptions import ConnectionClosed
from websockets.legacy.client import connect
from websockets.legacy.server import serve

from core import VERSION
from gateway import bind_address
from legacy import Legacy
from wire import MAX_FRAME


class Bridge:
    def __init__(self, remote, token, cert, local_token, *, local_gateway=False, trace=lambda *_: None):
        address = urlsplit(remote)
        if address.scheme != "wss" or address.path or address.username or address.password or address.query or address.fragment:
            raise ValueError("The gateway must be an explicit private wss://IPv4:port address.")
        bind_address(address.hostname)
        if not address.port:
            raise ValueError("The gateway port is required.")
        self.remote = remote
        self.transport = {"host": "127.0.0.1", "server_hostname": address.hostname} if local_gateway else {}
        self.headers = {"Authorization": "Bearer " + token, "X-Reborn-LAN": VERSION}
        self.tls = ssl.create_default_context(cafile=str(cert))
        self.tls.minimum_version = ssl.TLSVersion.TLSv1_2
        self.local_token = local_token
        self.trace = trace
        if len(local_token) != 64:
            raise ValueError("The local adapter token must be 256 bits encoded as hex.")

    def upstream(self, path):
        return connect(self.remote + path, ssl=self.tls, extra_headers=self.headers,
                       max_size=MAX_FRAME, max_queue=8, compression=None, open_timeout=5,
                       ping_interval=10, ping_timeout=10, close_timeout=1, **self.transport)

    async def request(self, data):
        async with self.upstream("/control") as remote:
            await remote.send(json.dumps(data))
            return json.loads(await asyncio.wait_for(remote.recv(), 6))

    async def handler(self, local):
        prefix = f"/{self.local_token}/"
        if not local.path.startswith(prefix):
            await local.close(code=1008)
            return
        route = local.path[len(prefix):]
        if route == "control":
            try:
                request = await asyncio.wait_for(local.recv(), 5)
                await local.send(json.dumps(await self.request(json.loads(request))))
            except (ValueError, OSError, asyncio.TimeoutError, ConnectionClosed):
                with suppress(ConnectionClosed):
                    await local.send('{"error":"gateway_unavailable"}')
            return
        match = None
        try:
            if not route.startswith("game/"):
                raise ValueError()
            match = str(UUID(route[5:]))
            self.trace(match, 0, "bridge_open", "")
            async with self.upstream("/game/" + match) as remote:
                async def forward(source, destination):
                    async for frame in source:
                        await destination.send(frame)

                transfers = [asyncio.create_task(forward(local, remote)),
                             asyncio.create_task(forward(remote, local))]
                try:
                    done, _ = await asyncio.wait(transfers, return_when=asyncio.FIRST_COMPLETED)
                    side = "client" if transfers[0] in done else "gateway"
                    code = local.close_code if side == "client" else remote.close_code
                    self.trace(match, 0, "bridge_closed", f"side={side} code={code}")
                finally:
                    for transfer in transfers:
                        transfer.cancel()
                    await asyncio.gather(*transfers, return_exceptions=True)
        except (ValueError, OSError, asyncio.TimeoutError, ConnectionClosed) as error:
            if match:
                self.trace(match, 0, "bridge_failed", f"reason={type(error).__name__}")
            await local.close(code=1011)


def http_adapter(bridge, legacy, loop, port=0):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            prefix = f"/{bridge.local_token}/"
            if not hmac.compare_digest(self.path[:len(prefix)].encode(), prefix.encode()):
                self.send_error(404)
                return
            route = self.path[len(prefix):]
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 4096:
                    raise ValueError()
                data = json.loads(self.rfile.read(size))
                if route == "control":
                    task = bridge.request(data)
                elif route == "legacy" and isinstance(data, list) and len(data) == 3:
                    task = legacy.route(*data)
                else:
                    self.send_error(404)
                    return
                future = asyncio.run_coroutine_threadsafe(task, loop)
                try:
                    response = future.result(timeout=7)
                except Exception:
                    future.cancel()
                    self.send_error(503)
                    return
                code, payload = response if route == "legacy" else (200, response)
                output = json.dumps(payload).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(output)))
                self.end_headers()
                self.wfile.write(output)
            except (ValueError, TimeoutError, OSError):
                self.send_error(400)

    class LoopbackHTTPServer(ThreadingHTTPServer):
        def server_bind(self):
            # HTTPServer performs a blocking reverse DNS lookup by default.
            # This listener always binds a literal local address.
            TCPServer.server_bind(self)
            self.server_name, self.server_port = self.server_address

    return LoopbackHTTPServer(("127.0.0.1", port), Handler)


async def run(args):
    bridge = Bridge(args.remote, args.token.read_text().strip(), args.cert, args.local_token.read_text().strip())
    async with serve(bridge.handler, "127.0.0.1", args.port, max_size=MAX_FRAME,
                     max_queue=8, compression=None, close_timeout=1) as listener:
        game_port = listener.sockets[0].getsockname()[1]
        legacy = Legacy(bridge, args.player, f"ws://127.0.0.1:{game_port}/{bridge.local_token}/game/")
        server = http_adapter(bridge, legacy, asyncio.get_running_loop(), args.http_port)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            print(f"LAN bridge HTTP adapter on 127.0.0.1:{server.server_port}", flush=True)
            await asyncio.Future()
        finally:
            await asyncio.to_thread(server.shutdown)
            server.server_close()
            thread.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--remote", required=True)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--http-port", type=int, default=0)
    parser.add_argument("--player", required=True)
    for name in ("cert", "token", "local-token"):
        parser.add_argument("--" + name, type=Path, required=True)
    asyncio.run(run(parser.parse_args()))
