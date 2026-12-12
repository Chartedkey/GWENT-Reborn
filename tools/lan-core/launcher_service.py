"""Private subprocess protocol shared by the Windows and macOS launchers."""
import argparse
import asyncio
from contextlib import asynccontextmanager, suppress
import json
import logging
from pathlib import Path
import secrets
import sys
import tempfile
import threading
import time

# Windows uses an embeddable Python with an explicit module search path.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from websockets.exceptions import ConnectionClosed, WebSocketException
from websockets.legacy.server import serve

from bridge import Bridge, http_adapter
from gateway import bind_address, server_context
from legacy import Legacy
from pairing import HostPairing, PORT, new_certificate, pair_guest, player_id
from wire import MAX_FRAME, load_wire


@asynccontextmanager
async def local_bridge(address, port, token, cert, player):
    bridge = Bridge(f"wss://{address}:{port}", token, cert, secrets.token_hex(32))
    async with serve(bridge.handler, "127.0.0.1", 0, max_size=MAX_FRAME, max_queue=8,
                     close_timeout=1, compression=None) as listener:
        game_port = listener.sockets[0].getsockname()[1]
        legacy = Legacy(bridge, player, f"ws://127.0.0.1:{game_port}/{bridge.local_token}/game/")
        server = http_adapter(bridge, legacy, asyncio.get_running_loop())
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield bridge, {"port": server.server_port, "token": bridge.local_token}
        finally:
            await asyncio.to_thread(server.shutdown)
            server.server_close()
            thread.join()


def emit(event, **details):
    # This stream is a private pipe, never a diagnostic log.
    print(json.dumps({"event": event, **details}, ensure_ascii=True), flush=True)


async def bridge_status(bridge, environment, commands, get_peer_interval=2):
    while True:
        try:
            state = await bridge.request({"op": "launcher"})
            if "session" not in state:
                raise ValueError()
            if environment:
                emit("ready", **environment)
                environment = None
            emit("presence", connected=state["peer_connected"], state=state["peer_state"])
        except (OSError, ValueError, TimeoutError, WebSocketException):
            emit("disconnected")
            return
        try:
            if await asyncio.wait_for(commands.get(), get_peer_interval) is None:
                return
        except asyncio.TimeoutError:
            pass


async def host(args, data, commands, scratch):
    address = bind_address(data["address"])
    fingerprint = await asyncio.to_thread(new_certificate, args.source / "scripts/selfsigned.py", scratch, address)
    enrollment = HostPairing(args.database, load_wire(args.source / "server/deploy/relay.py"),
                             data["player"], fingerprint)
    context = server_context(scratch / "fake.crt", scratch / "fake.key")
    try:
        async with serve(enrollment.handler, address, PORT, ssl=context, max_size=MAX_FRAME,
                         max_queue=8, ping_interval=10, ping_timeout=10, close_timeout=1, compression=None):
            emit("invitation", address=address, invitation=enrollment.invitation)
            pending = None
            while enrollment.gateway is None:
                if enrollment.pending and enrollment.pending[0] != pending:
                    pending = enrollment.pending[0]
                    emit("confirm_guest", request_id=pending, player=enrollment.pending[1])
                try:
                    choice = await asyncio.wait_for(commands.get(), .25)
                except asyncio.TimeoutError:
                    if time.monotonic() >= enrollment.expires:
                        emit("expired")
                        return
                    continue
                if choice is None:
                    return
                if choice.get("command") == "decision" and type(choice.get("accept")) is bool:
                    enrollment.decide(choice.get("request_id"), choice["accept"])
                    if not choice["accept"]:
                        emit("rejected")
                        return
            async with local_bridge(address, PORT, enrollment.host_token, scratch / "fake.crt", data["player"]) as local:
                await bridge_status(*local, commands)
    finally:
        await enrollment.close()


async def guest(data, commands, scratch):
    address = bind_address(data["address"])
    enrollment = asyncio.create_task(pair_guest(address, PORT, data["invitation"], data["player"]))
    command = asyncio.create_task(commands.get())
    try:
        await asyncio.wait((enrollment, command), return_when=asyncio.FIRST_COMPLETED)
        if command.done():
            return
        token, certificate = enrollment.result()
    finally:
        for task in (enrollment, command):
            task.cancel()
        await asyncio.gather(enrollment, command, return_exceptions=True)
    file = scratch / "server.crt"
    file.write_text(certificate, encoding="ascii")
    async with local_bridge(address, PORT, token, file, data["player"]) as local:
        await bridge_status(*local, commands)


async def run(args):
    # The pinned relay configures root logging on import. Keep diagnostics
    # away from the launchers' private JSON stdout channel.
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    loop = asyncio.get_running_loop()
    inbox = asyncio.Queue()

    def read():
        try:
            for line in sys.stdin:
                if len(line) > 4096:
                    return
                data = json.loads(line)
                if not isinstance(data, dict):
                    return
                loop.call_soon_threadsafe(inbox.put_nowait, data)
        except (OSError, ValueError):
            pass
        finally:
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(inbox.put_nowait, None)

    threading.Thread(target=read, daemon=True).start()
    try:
        data = await inbox.get()
        if data is None:
            return
        player_id(data.get("player"))
        with tempfile.TemporaryDirectory(prefix="lan-", dir=args.cache) as directory:
            scratch = Path(directory)
            if data.get("command") == "host":
                await host(args, data, inbox, scratch)
            elif data.get("command") == "join":
                await guest(data, inbox, scratch)
            else:
                raise ValueError("Invalid launcher request.")
    except (OSError, ValueError, TimeoutError, WebSocketException, KeyError) as error:
        # Never output arguments from transport/OS failures, which could contain
        # certificate material or protected local endpoint paths.
        if isinstance(error, ConnectionClosed):
            emit("error", reason="pairing_refused")
        else:
            emit("error", reason=type(error).__name__)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Verified Gwent AI distribution")
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    asyncio.run(run(parser.parse_args()))
