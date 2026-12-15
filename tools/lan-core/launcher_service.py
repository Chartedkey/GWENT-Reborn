"""Private subprocess protocol shared by the Windows and macOS launchers."""
import argparse
import asyncio
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from datetime import datetime, timezone
import json
import logging
import os
import ssl
from pathlib import Path
import secrets
import sys
import tempfile
import threading
import time

# Windows uses an embeddable Python with an explicit module search path.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidStatusCode, WebSocketException
from websockets.legacy.server import serve

from bridge import Bridge, http_adapter
from gateway import bind_address, server_context
from legacy import Legacy
from pairing import (
    CertificateMismatch, FORMAT, HostPairing, PORT, card_pin, identity_path, new_certificate,
    pair_guest, pair_guest_code, pairing_code, player_id, remember_pin, saved_pin, server_card,
)
from wire import MAX_FRAME, load_wire

RECOVERY_LIMIT = 45
POLL_TIMEOUT = 7


def diagnostic(path, role, stage, category, initiator):
    append_diagnostic(path, f"{role} {stage} {category} initiator={initiator}")


def append_diagnostic(path, message, *, max_bytes=65536, rotate=False):
    if path is None:
        return
    line = f"{datetime.now(timezone.utc).isoformat()} {message}\n"
    try:
        # Arguments come only from the verified launcher and fixed classifications below.
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
        if path.is_symlink():
            return
        if rotate and path.is_file() and path.stat().st_size >= max_bytes:
            path.replace(path.with_suffix(path.suffix + ".1"))
        with os.fdopen(os.open(path, flags, 0o600), "a", encoding="ascii") as output:
            if output.tell() < max_bytes:
                output.write(line)
    except OSError:
        pass



@asynccontextmanager
async def local_bridge(address, port, token, cert, player, *, local_gateway=False, trace=lambda *_: None, bridge=None):
    bridge = bridge or Bridge(f"wss://{address}:{port}", token, cert, secrets.token_hex(32),
                    local_gateway=local_gateway, trace=trace)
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


def presence_failure(error):
    if isinstance(error, ssl.SSLCertVerificationError):
        return "tls_rejected", "peer_gateway", False
    if isinstance(error, InvalidStatusCode):
        return "http_rejected", "peer_gateway", error.status_code >= 500
    if isinstance(error, InvalidHandshake):
        return "handshake_failed", "transport", True
    if isinstance(error, ConnectionClosed):
        if error.rcvd and error.rcvd.code == 1008:
            return "access_rejected", "peer_gateway", False
        return "transport_closed", "peer_gateway" if error.rcvd else "transport", True
    if isinstance(error, TimeoutError):
        return "timeout", "transport", True
    if isinstance(error, OSError):
        return "socket_error", "transport", True
    return "invalid_response", "peer_gateway", False


async def bridge_status(bridge, environment, commands, role, log, get_peer_interval=2):
    async def launcher_closed():
        while await commands.get() is not None:
            pass

    failure_since = None
    stop = asyncio.create_task(launcher_closed())
    try:
        while True:
            poll = asyncio.create_task(asyncio.wait_for(bridge.request({"op": "launcher"}), POLL_TIMEOUT))
            try:
                await asyncio.wait((poll, stop), return_when=asyncio.FIRST_COMPLETED)
                if stop.done():
                    diagnostic(log, role, "end", "launcher_closed", "local_launcher")
                    return
                state = poll.result()
                if not isinstance(state, dict) or not isinstance(state.get("session"), str):
                    raise ValueError()
                if environment:
                    emit("ready", **environment)
                    diagnostic(log, role, "ready", "ok", "local_service")
                    environment = None
                if failure_since is not None:
                    diagnostic(log, role, "recovered", "ok", "local_service")
                    failure_since = None
                emit("presence", connected=state["peer_connected"], state=state["peer_state"])
            except (OSError, ValueError, TimeoutError, WebSocketException, KeyError) as error:
                category, initiator, retry = presence_failure(error)
                now = time.monotonic()
                if failure_since is None:
                    failure_since = now
                if not retry or now - failure_since >= RECOVERY_LIMIT:
                    diagnostic(log, role, "end", category, initiator if not retry else "recovery_deadline")
                    emit("disconnected", reason=category)
                    return
                diagnostic(log, role, "presence_retry", category, initiator)
                emit("reconnecting")
            finally:
                if not poll.done():
                    poll.cancel()
                    await asyncio.gather(poll, return_exceptions=True)
            done, _ = await asyncio.wait((stop,), timeout=1 if failure_since is not None else get_peer_interval)
            if done:
                diagnostic(log, role, "end", "launcher_closed", "local_launcher")
                return
    finally:
        stop.cancel()
        await asyncio.gather(stop, return_exceptions=True)


def game_trace(path, role):
    log = path.with_name("lan-game.log") if path else None

    def trace(match, slot, event, detail):
        # The match is a canonical UUID. Details contain only fixed labels,
        # numeric header fields and a socket code, never a payload or path.
        player = f"P{slot}" if slot else "local"
        append_diagnostic(log, f"match={match} role={role} player={player} stage={event} {detail}".rstrip(),
                          max_bytes=512 * 1024, rotate=True)

    return trace


async def host(args, data, commands, scratch):
    address = bind_address(data["address"])
    code = pairing_code(data["code"]) if data.get("code") else None
    directory = identity_path(args.state, "Hosts", address) if args.state else scratch
    fingerprint = await asyncio.to_thread(new_certificate, args.source / "scripts/selfsigned.py", directory,
                                          address, persistent=args.state is not None)
    certificate = directory / "fake.crt"
    trace = game_trace(args.diagnostics, "host")
    enrollment = HostPairing(args.database, load_wire(args.source / "server/deploy/relay.py"),
                             data["player"], fingerprint, code=code, trace=trace)
    context = server_context(certificate, directory / "fake.key")
    try:
        async with AsyncExitStack() as listeners:
            for interface in dict.fromkeys((address, "127.0.0.1")):
                await listeners.enter_async_context(serve(
                    enrollment.handler, interface, PORT, ssl=context, max_size=MAX_FRAME,
                    max_queue=8, ping_interval=10, ping_timeout=10, close_timeout=1, compression=None
                ))
            diagnostic(args.diagnostics, "host", "listener", "private_and_loopback", "local_service")
            emit("invitation", address=address, invitation=enrollment.invitation, code=enrollment.code,
                 card=server_card(address, fingerprint))
            pending = None
            while enrollment.gateway is None:
                if enrollment.pending and enrollment.pending[0] != pending:
                    pending = enrollment.pending[0]
                    emit("confirm_guest", request_id=pending, player=enrollment.pending[1])
                try:
                    choice = await asyncio.wait_for(commands.get(), .25)
                except asyncio.TimeoutError:
                    if enrollment.attempts == 0:
                        emit("attempts_exhausted")
                        return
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
            async with local_bridge(address, PORT, enrollment.host_token, certificate, data["player"],
                                    local_gateway=True, trace=trace) as local:
                await bridge_status(*local, commands, "host", args.diagnostics)
    finally:
        await enrollment.close()


async def guest(args, data, commands, scratch):
    address = bind_address(data["address"])
    invitation = data["invitation"].strip()
    long_invitation = FORMAT.fullmatch(invitation)
    if long_invitation:
        fingerprint = long_invitation[1]
        pairing = pair_guest(address, PORT, invitation, data["player"])
    else:
        code = pairing_code(invitation)
        fingerprint = saved_pin(args.state, address) if args.state else None
        if data.get("replace_trust") or not fingerprint:
            emit("trust_required")
            choice = await asyncio.wait_for(commands.get(), 180)
            if choice is None or choice.get("command") != "trust":
                return
            fingerprint = card_pin(choice.get("card"), address)
        pairing = pair_guest_code(address, PORT, code, fingerprint, data["player"])
    enrollment = asyncio.create_task(pairing)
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
    async with local_bridge(address, PORT, token, file, data["player"],
                            trace=game_trace(args.diagnostics, "guest")) as local:
        if args.state:
            remember_pin(args.state, address, fingerprint)
        await bridge_status(*local, commands, "guest", args.diagnostics)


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
    role = "unknown"
    try:
        data = await inbox.get()
        if data is None:
            return
        player_id(data.get("player"))
        role = {"host": "host", "join": "guest"}.get(data.get("command"), "unknown")
        diagnostic(args.diagnostics, role, "start", "ok", "local_launcher")
        with tempfile.TemporaryDirectory(prefix="lan-", dir=args.cache) as directory:
            scratch = Path(directory)
            if data.get("command") == "linked":
                from linked import linked
                await linked(args, data, inbox, scratch, emit, local_bridge, game_trace(args.diagnostics, "linked"))
            elif data.get("command") == "host":
                await host(args, data, inbox, scratch)
            elif data.get("command") == "join":
                await guest(args, data, inbox, scratch)
            else:
                raise ValueError("Invalid launcher request.")
    except (OSError, ValueError, TimeoutError, WebSocketException, KeyError) as error:
        # Never output arguments from transport/OS failures, which could contain
        # certificate material or protected local endpoint paths.
        if isinstance(error, CertificateMismatch):
            reason, initiator = "certificate_mismatch", "peer_gateway"
        elif isinstance(error, ConnectionClosed):
            reason, initiator = "pairing_refused", "peer_gateway" if error.rcvd else "transport"
        else:
            reason, initiator, _ = presence_failure(error)
        diagnostic(args.diagnostics, role, "setup_failed", reason, initiator)
        emit("error", reason=reason)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Verified Gwent AI distribution")
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--state", type=Path)
    parser.add_argument("--diagnostics", type=Path)
    asyncio.run(run(parser.parse_args()))
