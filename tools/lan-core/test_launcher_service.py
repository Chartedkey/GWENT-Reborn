"""Exercise the packaged launcher process through its private JSON pipe."""
import asyncio
import json
from pathlib import Path
import signal
import socket
import sys
import tempfile
from urllib.request import ProxyHandler, Request, build_opener


async def send(process, **message):
    process.stdin.write(json.dumps(message).encode() + b"\n")
    await process.stdin.drain()


async def expect(process, event, **values):
    async with asyncio.timeout(20):
        while line := await process.stdout.readline():
            message = json.loads(line)
            if message["event"] in ("error", "disconnected", "expired", "rejected"):
                raise AssertionError(f"Unexpected LAN service status: {message['event']}")
            if message["event"] == event and all(message.get(key) == value for key, value in values.items()):
                return message
    raise AssertionError(f"Missing LAN service event: {event}")


def status(local):
    base = f"http://127.0.0.1:{local['port']}/{local['token']}/control"
    opener = build_opener(ProxyHandler({}))
    request = Request(base, b'{"op":"status"}', method="POST")
    with opener.open(request, timeout=8) as result:
        return json.load(result)


async def test(service, source, folder):
    args = [sys.executable, "-E", "-s", "-B"]
    if sys.platform == "darwin":
        args += ["-c", "import faulthandler,runpy,signal,sys;"
                         "faulthandler.register(signal.SIGUSR1);"
                         "sys.argv.pop(0);runpy.run_path(sys.argv[0],run_name='__main__')"]
    args += [str(service), "--source", str(source), "--cache", str(folder)]
    for saved in (False, True):
        print(f"Testing {'returning' if saved else 'first-time'} guest", flush=True)
        processes = []
        try:
            for side in ("host", "guest"):
                processes.append(await asyncio.create_subprocess_exec(
                    *args, "--state", str(folder / side / "LAN"),
                    "--database", str(folder / (side + ".sqlite3")), stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE, stderr=None if sys.platform == "darwin" else asyncio.subprocess.DEVNULL))
            host, guest = processes
            ids = ("1000000000101", "1000000000102")
            await send(host, command="host", address="127.0.0.1", player=ids[0], code="d6k9xq")
            invitation = await expect(host, "invitation", code="D6K9XQ")
            if saved:
                assert prior_card == invitation["card"]
            prior_card = invitation["card"]
            await send(guest, command="join", address="127.0.0.1", player=ids[1], invitation="d6k9xq")
            if not saved:
                await expect(guest, "trust_required")
                assert not (folder / "host.sqlite3").exists()
                await send(guest, command="trust", card=invitation["card"])
            approval = await expect(host, "confirm_guest", player=ids[1])
            await send(host, command="decision", request_id=approval["request_id"], accept=True)
            host_local, guest_local = await asyncio.gather(expect(host, "ready"), expect(guest, "ready"))
            await asyncio.gather(expect(host, "presence", connected=True), expect(guest, "presence", connected=True))
            for local, peer in zip((host_local, guest_local), ids[::-1]):
                state = await asyncio.to_thread(status, local)
                assert state["peer"] == peer and state["peer_state"] == "offline" and state["room"] is None
            assert host_local["port"] != guest_local["port"]
        except TimeoutError:
            if sys.platform == "darwin":
                for process in processes:
                    if process.returncode is None:
                        process.send_signal(signal.SIGUSR1)
                await asyncio.sleep(.2)
            raise
        finally:
            had_failure = sys.exc_info()[0] is not None
            for process in processes:
                process.stdin.close()
            try:
                exits = await asyncio.wait_for(asyncio.gather(*(process.wait() for process in processes)), 15)
            except TimeoutError:
                for process in processes:
                    if process.returncode is None:
                        process.kill()
                await asyncio.gather(*(process.wait() for process in processes))
                if not had_failure:
                    raise
            else:
                if not had_failure:
                    assert all(code == 0 for code in exits)
        for port in (17443, host_local["port"], guest_local["port"]):
            with socket.socket() as probe:
                probe.settimeout(.5)
                assert probe.connect_ex(("127.0.0.1", port)) != 0
    assert (folder / "host.sqlite3").is_file() and not (folder / "guest.sqlite3").exists()


if __name__ == "__main__":
    service, source = (Path(arg).resolve(strict=True) for arg in sys.argv[1:])
    with tempfile.TemporaryDirectory(prefix="LAN launchers ") as directory:
        asyncio.run(test(service, source, Path(directory)))
    print("PASS: first-use TLS card, remembered pin and host certificate, independent play and listener cleanup.")
