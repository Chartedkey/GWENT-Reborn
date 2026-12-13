"""Private-IPv4 endurance test with an actual gateway transport interruption."""
import argparse
import asyncio
from contextlib import contextmanager, asynccontextmanager
import ctypes
import ipaddress
import json
from pathlib import Path
import signal
import socket
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_launcher_service import send, status


def private_ipv4():
    # A UDP bind selects the configured interface without sending a datagram.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect(("192.168.253.254", 9))
        address = probe.getsockname()[0]
    value = ipaddress.IPv4Address(address)
    assert any(value in ipaddress.IPv4Network(cidr)
               for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
    return address


@contextmanager
def suspended(process):
    if sys.platform == "win32":
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        native = ctypes.WinDLL("ntdll")
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        native.NtSuspendProcess.argtypes = native.NtResumeProcess.argtypes = [wintypes.HANDLE]
        handle = kernel.OpenProcess(0x0800, False, process.pid)
        if not handle:
            raise OSError("Unable to open the test child for suspension")
        try:
            assert native.NtSuspendProcess(handle) == 0
            try:
                yield
            finally:
                assert native.NtResumeProcess(handle) == 0
        finally:
            kernel.CloseHandle(handle)
    else:
        process.send_signal(signal.SIGSTOP)
        try:
            yield
        finally:
            process.send_signal(signal.SIGCONT)


@asynccontextmanager
async def child(python, service, source, folder, role, legacy=False):
    diagnostics = [] if legacy else ["--diagnostics", str(folder / f"{role}.log")]
    process = await asyncio.create_subprocess_exec(
        str(python), "-B", str(service), "--source", str(source), "--cache", str(folder),
        "--database", str(folder / f"{role}.sqlite"), *diagnostics,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
    try:
        yield process
    finally:
        process.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), 15)
        except TimeoutError:
            process.kill()
            await process.wait()
            raise


async def expect(process, event, timeout=16, connected=None):
    async with asyncio.timeout(timeout):
        while line := await process.stdout.readline():
            data = json.loads(line)
            if data.get("event") == event and (connected is None or data.get("connected") is connected):
                return data
            if data.get("event") in ("error", "rejected", "disconnected", "expired"):
                raise AssertionError(f"Unexpected service stage while waiting for {event}")
    raise AssertionError(f"Service exited before {event}")


async def session(service, source, folder, address, host_id, guest_id, dwell, legacy):
    python = sys.executable
    async with child(python, service, source, folder, "host", legacy) as host, child(
            python, service, source, folder, "guest", legacy) as guest:
        await send(host, command="host", address=address, player=host_id, code="H5YX9D")
        invite = await expect(host, "invitation")
        assert invite["address"] == address
        await send(guest, command="join", address=address, player=guest_id, invitation="H5YX9D")
        await expect(guest, "trust_required")
        await send(guest, command="trust", card=invite["card"])
        approval = await expect(host, "confirm_guest")
        await send(host, command="decision", request_id=approval["request_id"], accept=True)
        host_local, guest_local = await asyncio.gather(expect(host, "ready"), expect(guest, "ready"))
        started = asyncio.get_running_loop().time()
        original = (await asyncio.to_thread(status, guest_local))["session"]
        await asyncio.gather(expect(host, "presence", connected=True), expect(guest, "presence", connected=True))
        with suspended(host):
            if legacy:
                await expect(guest, "disconnected", timeout=18)
            else:
                await expect(guest, "reconnecting", timeout=14)
        if legacy:
            assert await asyncio.wait_for(guest.wait(), 10) == 0
            print("PASS: the accepted implementation exited after one interrupted post-ready poll.")
            return

        await asyncio.gather(expect(host, "presence", connected=True), expect(guest, "presence", connected=True))
        checks = 0
        for local in (host_local, guest_local):
            assert (await asyncio.to_thread(status, local))["session"] == original
        while asyncio.get_running_loop().time() - started < dwell:
            await asyncio.gather(expect(host, "presence", connected=True), expect(guest, "presence", connected=True))
            for local in (host_local, guest_local):
                assert (await asyncio.to_thread(status, local))["session"] == original
            assert host.returncode is None and guest.returncode is None
            checks += 1
        assert checks >= max(0, dwell // 5 - 3)
    log = (folder / "guest.log").read_text(encoding="ascii")
    assert "presence_retry" in log and "recovered" in log and "initiator=local_launcher" in log
    host_log = (folder / "host.log").read_text(encoding="ascii")
    assert "private_and_loopback" in host_log
    for secret in (*[host_local["token"], guest_local["token"]], "H5YX9D"):
        assert secret not in log and secret not in host_log
    print(f"PASS: both peers live for {dwell}s after ready on private IPv4, {checks} polls, resumed same session.")


async def main(args, folder):
    address = private_ipv4()
    for iteration in range(1 if args.legacy else 2):
        joined = folder / str(iteration)
        joined.mkdir()
        players = ("1000000000101", "1000000000102")
        if iteration:
            players = players[::-1]
        await session(args.service, args.source, joined, address, *players, args.seconds, args.legacy)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("service", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("--seconds", type=int, default=120)
    parser.add_argument("--legacy", action="store_true")
    with tempfile.TemporaryDirectory(prefix="lan-stability-") as directory:
        asyncio.run(main(parser.parse_args(), Path(directory)))
