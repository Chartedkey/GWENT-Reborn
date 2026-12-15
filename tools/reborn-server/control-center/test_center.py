"""Exercise the shipped SwiftUI executable with disposable launchd installations."""
from hashlib import sha256
import json
import os
from pathlib import Path
import plistlib
import socket
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

APP, SCREENS = map(Path, sys.argv[1:])
EXE = APP / "Contents/MacOS/Reborn Server"
KIT = APP / "Contents/Resources/Kit"
sys.path.insert(0, str(KIT))
from manage import Installation, LABEL, launchctl
sys.path.insert(0, str(KIT / "tools/reborn-server"))
from backups import manifest_for
from store import DATABASE


def ui(root, *args, succeeds=True):
    # AppKit treats positional paths as open-document requests at launch.
    env = {**os.environ, "REBORN_CC_TEST_ROOT": str(root),
           "REBORN_CC_TEST_COMMAND": json.dumps(list(map(str, args)))}
    print("GUI:", args[0], flush=True)
    try:
        result = subprocess.run([EXE], env=env,
                                timeout=145 if args[0] in ("backup", "restore") else 35,
                                capture_output=True, text=True)
    except subprocess.TimeoutExpired as error:
        raise AssertionError((args[0], error.stdout, error.stderr)) from error
    assert (result.returncode == 0) == succeeds, (args, result.stdout, result.stderr)
    return result.stdout.strip()


def state(root):
    return json.loads(ui(root, "state"))


def wait_for(predicate):
    for _ in range(60):
        if result := predicate():
            return result
        time.sleep(0.25)
    raise AssertionError("Server did not reach the expected state")


def free_port(server):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    config = server.read_config()
    config["port"] = port
    server.config.write_text(json.dumps(config))


def profile(server):
    return json.loads(server.engine("profile-create", uuid4(), 420001, "Тест профиля"))


def make_server(root):
    return Installation(root / "Server", root, label=LABEL + "." + root.name)


def fresh_install(root):
    server = make_server(root)
    assert not state(root)["installed"]
    ui(root, "install")
    assert os.access(server.program / "Управление.command", os.X_OK)
    assert state(root)["version"] == "M4.2.B"
    assert not state(root)["autostart"]
    free_port(server)
    mount = Path("/Volumes") / f"RebornCCUnavailable-{uuid4().hex}"
    ui(root, "set-nas", mount, mount / "Reborn")
    try:
        ui(root, "start")
        # The SwiftUI process has exited. The launch agent still serves /healthz.
        assert server.healthy()
        started = state(root)
        assert started["running"] and started["healthy"] and started["metrics"]
        assert started["nasMount"] == str(mount)
        assert ui(root, "nas") == "unavailable"
        wait_for(lambda: state(root)["snapshots"])
        player = profile(server)
        ui(root, "backup")
        backed_up = state(root)
        assert backed_up["databaseSize"] > 0 and backed_up["free"] > 0
        assert len(backed_up["snapshots"]) >= 2
        manual = next(Path(row["path"]) for row in backed_up["snapshots"] if "-manual-" in row["name"])
        manifest_for(manual)
        assert not mount.exists()
        before = (server.state / DATABASE).read_bytes()
        restored = Path(ui(root, "restore", manual).splitlines()[-1])
        assert restored.is_relative_to(server.root / "Restored")
        assert restored != server.state
        with sqlite3.connect(f"{(restored / DATABASE).as_uri()}?mode=ro", uri=True) as db:
            assert db.execute("SELECT id,nickname FROM profile").fetchall() == [(player["id"], "Тест профиля")]
        assert (server.state / DATABASE).read_bytes() == before
        # A corrupt copy must fail without changing the live database.
        bad = root / "bad"
        bad.mkdir()
        (bad / DATABASE).write_bytes(b"Invalid SQLite")
        (bad / "manifest.json").write_bytes((manual / "manifest.json").read_bytes())
        ui(root, "restore", bad, succeeds=False)
        assert json.loads(server.engine("profile-show", player["id"])) == player
        assert ui(root, "logs")
        SCREENS.mkdir(parents=True, exist_ok=True)
        ui(root, "screens", SCREENS)
        for name in ("overview", "storage", "settings", "players"):
            png = (SCREENS / f"{name}.png").read_bytes()
            assert len(png) > 10_000 and png[:8] == b"\x89PNG\r\n\x1a\n"
            assert struct.unpack_from(">II", png, 16) == (1100, 760)
        ui(root, "restart")
        assert server.healthy()
        ui(root, "autostart", "on")
        assert state(root)["autostart"]
        plist = plistlib.loads(server.login_job.read_bytes())
        assert plist["RunAtLoad"] and Path(plist["ProgramArguments"][0]).is_relative_to(server.program)
        ui(root, "stop")
        assert not state(root)["running"]
        launchctl("bootstrap", server.domain, server.login_job)
        wait_for(server.healthy)
        ui(root, "autostart", "off")
        assert not state(root)["autostart"] and server.healthy()
        ui(root, "set-nas", "", "")
        assert "nasMount" not in state(root)
        ui(root, "stop")
        assert not state(root)["healthy"]
    finally:
        server.stop()
        server.login_job.unlink(missing_ok=True)


def attach_existing(root):
    server = make_server(root)
    # This is the original unmodified M4.2.B CLI installer bundled in the kit.
    server.install()
    free_port(server)
    try:
        server.start()
        player = profile(server)
        server.engine("backup-now")
        server.stop()
        files = [server.config, server.state / DATABASE, server.logs / "server.log",
                 *sorted((server.state / "snapshots").glob("*/manifest.json"))]
        fingerprints = [sha256(path.read_bytes()).digest() for path in files]
        observed = state(root)
        assert observed["installed"] and observed["version"] == "M4.2.B" and observed["snapshots"]
        ui(root, "install", succeeds=False)
        assert [sha256(path.read_bytes()).digest() for path in files] == fingerprints
        ui(root, "start")
        assert server.healthy()
        assert json.loads(server.engine("profile-show", player["id"])) == player
        ui(root, "stop")
        assert not state(root)["running"]
    finally:
        server.stop()


for run in (fresh_install, attach_existing):
    with tempfile.TemporaryDirectory(prefix="reborn-cc-", dir=os.environ["RUNNER_TEMP"]) as folder:
        run(Path(folder).resolve())
    print(run.__name__ + " passed", flush=True)
