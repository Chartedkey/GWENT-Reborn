"""Drive the signed launcher and the relay peer through both LAN roles."""
import asyncio
from contextlib import asynccontextmanager
import ipaddress
import json
import os
import signal
import socket
from pathlib import Path
import sys
import tempfile

CODE = "FA82XK9M"


@asynccontextmanager
async def child(*args):
    process = await asyncio.create_subprocess_exec(*map(str, args), stdin=asyncio.subprocess.PIPE,
                                                   stdout=asyncio.subprocess.PIPE)
    try:
        yield process
    finally:
        process.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), 12)
        except TimeoutError:
            process.kill()
            await process.wait()


async def send(process, **command):
    process.stdin.write(json.dumps(command).encode() + b"\n")
    await process.stdin.drain()


async def expect(process, key, value=None, timeout=16):
    async with asyncio.timeout(timeout):
        while line := await process.stdout.readline():
            if line.startswith(b"PASS:") and key == "swift":
                print(line.decode().strip())
                return
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if key in event and (value is None or event[key] == value):
                return event
            if event.get("event") == "error":
                reason = event.get("reason")
                known = {"certificate_mismatch", "pairing_refused", "ConnectionRefusedError", "OSError",
                         "ValueError", "TimeoutError", "FileNotFoundError", "PermissionError"}
                raise AssertionError("Peer service reported " + (reason if reason in known else "an error"))
    raise AssertionError(f"Child exited before reporting {key}")


def private_ipv4():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect(("192.168.253.254", 9))
        address = probe.getsockname()[0]
    value = ipaddress.IPv4Address(address)
    assert any(value in ipaddress.IPv4Network(cidr)
               for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
    return address


async def verify(app, work):
    address = private_ipv4()
    os.environ["REBORN_CI_LAN_ADDRESS"] = address
    resources = app / "Contents/Resources"
    python = resources / "python/bin/python3"
    binary = app / "Contents/MacOS/GWENT Reborn"
    source = app.parent / "Runtime/macOS/gwent-ai"
    # The real launch flow has already created its LAN profile directory.
    (app.parent / "Profiles/LAN").mkdir(exist_ok=True)
    # Same launcher service used by Windows test.19, executing on the macOS runner as a protocol peer.
    peer = [python, "-B", resources / "mac/lan/launcher_service.py", "--source", source,
            "--database", work / "peer.sqlite3", "--cache", work]
    async with child(binary, "--reborn-ci-lan", "host") as host, child(*peer) as guest:
        data = await expect(host, "card")
        await send(guest, command="join", address=address, invitation=CODE, player="1000000000102")
        await expect(guest, "event", "trust_required")
        await send(guest, command="trust", card=data["card"])
        await expect(guest, "event", "ready")
        await expect(host, "phase", "ready")
        await expect(host, "swift", timeout=140)
        assert await host.wait() == 0

    async with child(*peer) as host:
        await send(host, command="host", address=address, code=CODE, player="1000000000101")
        data = await expect(host, "event", "invitation")
        async with child(binary, "--reborn-ci-lan", "join", data["card"]) as guest:
            request = await expect(host, "event", "confirm_guest")
            await send(host, command="decision", request_id=request["request_id"], accept=True)
            await expect(guest, "phase", "ready")
            host.send_signal(signal.SIGSTOP)
            try:
                await asyncio.sleep(10)
            finally:
                host.send_signal(signal.SIGCONT)
            await expect(guest, "swift", timeout=140)
            assert await guest.wait() == 0

    async with child(binary, "--reborn-ci-lan", "failure") as failure:
        await expect(failure, "swift")
        assert await failure.wait() == 0


if __name__ == "__main__":
    app = Path(sys.argv[1]).resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="reborn-swift-lan-") as directory:
        try:
            asyncio.run(verify(app, Path(directory)))
        except Exception:
            log = app.parent / "Logs/macOS/lan-launcher.log"
            for file in (log, log.with_name("lan-service.log")):
                if file.is_file():
                    print(file.read_text(encoding="utf-8"), file=sys.stderr)
            raise
