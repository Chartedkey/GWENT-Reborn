"""Exercise the unpacked distribution with a real LaunchAgent and local volume."""
import json
import os
from pathlib import Path
import plistlib
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

sys.dont_write_bytecode = True
kit = Path(sys.argv[1]).resolve(strict=True)
sys.path.insert(0, str(kit))
from manage import Installation, launchctl
sys.path.insert(0, str(kit / "tools/reborn-server"))
from backups import manifest_for
from storage_maintenance import atomic_json

INSTALLATION_ID = "2f55a784-a352-463b-a759-15c8b0262bd6"


def wait_for(check, description, timeout=90):
    stop = time.monotonic() + timeout
    while time.monotonic() < stop:
        if result := check():
            return result
        time.sleep(0.25)
    raise AssertionError(description)


def disk(*args):
    result = subprocess.run(["/usr/bin/hdiutil", *map(str, args)], timeout=70,
                            capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f"hdiutil {args[0]}: {result.stderr.strip() or result.stdout.strip()}")
    return result


def snapshots(directory, pattern="reborn-*"):
    return list(directory.glob(pattern))


with tempfile.TemporaryDirectory(prefix="Reborn M4.2.B ", dir=os.environ["RUNNER_TEMP"]) as folder:
    root = Path(folder).resolve()
    identifier = uuid4().hex[:12]
    volume = "RebornCI-" + identifier
    mount = Path("/Volumes") / volume
    image = root / (volume + ".dmg")
    domain = f"gui/{os.getuid()}"
    if launchctl("print", domain, check=False).returncode:
        domain = f"user/{os.getuid()}"
    server = Installation(root / "Установка Reborn", root, label="org.chartedkey.reborn-ci." + identifier, domain=domain)
    server.install()
    assert os.access(server.program / "Управление.command", os.X_OK)
    installed_python = server.program / "python/bin/python3"
    subprocess.run([installed_python, "-I", "-B", "-c",
                    "import platform, sqlite3; assert platform.machine() == 'arm64'"], check=True)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    config = server.read_config()
    config.update(port=port, backup_retry_seconds=1)
    atomic_json(server.config, config)
    remote = mount / "RebornBackups"
    server.set_nas(str(mount), str(remote))
    assert not os.path.ismount(mount)
    local_dir = server.state / "snapshots"
    try:
        server.start()
        initial_pid = re.search(r"^\s*pid = (\d+)", server.registered().stdout, re.M)[1]
        assert server.status()["healthy"]
        assert not server.status()["autostart"]
        daily, = wait_for(lambda: snapshots(local_dir), "Local daily backup when NAS is absent")
        assert "manual" not in daily.name
        manifest_for(daily)
        assert not remote.exists()

        disk("create", "-ov", "-size", "32m", "-fs", "HFS+J", "-format", "UDRW", "-volname", volume, image)
        disk("attach", "-nobrowse", image)
        remote.mkdir()
        wait_for(lambda: (remote / daily.name).is_dir(), "Mirror reconnect must copy the daily snapshot")
        assert manifest_for(remote / daily.name) == manifest_for(daily)
        disk("detach", mount)
        wait_for(lambda: not os.path.ismount(mount), "Test volume did not detach")

        player = json.loads(server.engine("profile-create", INSTALLATION_ID, 420001, "Тест профиля"))
        manual = Path(server.engine("backup-now"))
        assert manual != daily and "manual" in manual.name
        assert manifest_for(manual)["sha256"] != manifest_for(daily)["sha256"]
        assert not remote.exists()
        assert server.status()["healthy"]
        disk("attach", "-nobrowse", image)
        wait_for(lambda: (remote / manual.name).is_dir(), "Mirror reconnect must copy the new manual snapshot")
        assert manifest_for(remote / manual.name) == manifest_for(manual)

        restored = server.restore_test(remote / manual.name)
        assert restored != server.state
        with sqlite3.connect(f"{(restored / 'reborn-server.sqlite3').as_uri()}?mode=ro", uri=True) as db:
            assert db.execute("SELECT id,nickname FROM profile").fetchall() == [(player["id"], "Тест профиля")]
        db.close()

        server.autostart(True)
        with server.login_job.open("rb") as file:
            job = plistlib.load(file)
        assert job["RunAtLoad"] and job["ProgramArguments"][0] == str(installed_python)
        subprocess.run(["/usr/bin/plutil", "-lint", str(server.login_job)], check=True)
        server.restart()
        assert server.status()["healthy"]
        assert re.search(r"^\s*pid = (\d+)", server.registered().stdout, re.M)[1] != initial_pid
        assert json.loads(server.engine("profile-show", player["id"])) == player
        assert daily.is_dir() and manual.is_dir()

        server.autostart(False)
        assert not server.login_job.exists()
        server.stop()
        assert not server.status()["healthy"] and not server.status()["running"]
        assert "Reborn Server stopped" in (server.logs / "server.log").read_text()
        print(f"PASS: extracted ARM64 ZIP, offline install, LaunchAgent ({domain}), "
              "restart, NAS outage/reconnect, manual snapshot and isolated restore.")
    finally:
        server.stop()
        if os.path.ismount(mount):
            disk("detach", mount)
