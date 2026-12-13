"""Drive the installed WinForms launcher in both roles without opening the game."""
import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/lan-core"))
from test_lan_stability import child, expect, private_ipv4, send, suspended


@asynccontextmanager
async def launcher(core, role, address, *card):
    process = await asyncio.create_subprocess_exec(
        core / "GWENT-Reborn.exe", "--lan-stability-self-test", role, address, *card,
        stdout=asyncio.subprocess.PIPE)
    try:
        yield process
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()


async def wait_launcher(process, field):
    async with asyncio.timeout(148 if field == "done" else 20):
        while line := await process.stdout.readline():
            if field == "done" and line.startswith(b"PASS:"):
                assert await process.wait() == 0
                print(line.decode().strip())
                return
            try:
                data = json.loads(line)
            except ValueError:
                continue
            if field in data:
                return data[field]
    raise AssertionError(f"Launcher exit before {field}")


async def main(core, folder):
    address = private_ipv4()
    (core.parents[2] / "Profiles/LAN").mkdir(exist_ok=True)
    service, source = core / "tools/lan/launcher_service.py", core / "runtime/ai"
    async with launcher(core, "host", address) as app, child(sys.executable, service, source, folder, "guest") as guest:
        card = await wait_launcher(app, "card")
        await send(guest, command="join", address=address, player="1000000000102", invitation="H5YX9D")
        await expect(guest, "trust_required")
        await send(guest, command="trust", card=card)
        await expect(guest, "ready")
        await wait_launcher(app, "phase")
        await wait_launcher(app, "done")

    async with child(sys.executable, service, source, folder, "host") as host:
        await send(host, command="host", address=address, player="1000000000101", code="H5YX9D")
        invitation = await expect(host, "invitation")
        async with launcher(core, "join", address, invitation["card"]) as app:
            approval = await expect(host, "confirm_guest")
            await send(host, command="decision", request_id=approval["request_id"], accept=True)
            await wait_launcher(app, "phase")
            with suspended(host):
                await asyncio.sleep(10)
            await wait_launcher(app, "done")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="reborn-winforms-lan-") as directory:
        asyncio.run(main(Path(sys.argv[1]).resolve(strict=True), Path(directory)))
