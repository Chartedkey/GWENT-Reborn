"""Upgrade the released-for-testing 0.2.2 layout on a clean Windows Actions runner."""
import json
import os
from pathlib import Path
import subprocess
from uuid import uuid4

assert os.name == "nt" and os.environ.get("GITHUB_ACTIONS") == "true"
volume = Path(os.environ["RUNNER_TEMP"]).anchor
assert volume.lower() != Path(os.environ["SystemRoot"]).anchor.lower()
root = Path(volume) / "Reborn Server"
assert not root.exists()
cli = root / "App/RebornServer.exe"


def run(*cmd):
    return subprocess.check_output(cmd, timeout=150).decode("utf-8-sig").strip()


def result(*args):
    return json.loads(run(cli, *args))["result"]


try:
    os.environ["REBORN_CI_VOLUME"] = volume
    run(Path("original/candidate/RebornServerSetup.exe").resolve(), "--ci")
    version = root / "App/server-version.txt"
    assert version.read_text().strip() == "0.2.2.0"
    account = result("profile-create", str(uuid4()), "28", "До обновления")
    name = result("backup")["name"]
    del os.environ["REBORN_CI_VOLUME"]
    run(Path("candidate/RebornServerSetup.exe").resolve(), "--ci")
    assert version.read_text().strip() == "0.2.3.0"
    assert result("profile-list") == [account]
    assert any(i["name"] == name and i["valid"] for i in result("backup-list")["items"])
    assert json.loads(run(cli, "health"))["status"] == "ok"
    assert (root / "Reborn Server.lnk").is_file()
    assert not (Path(os.environ["ProgramData"]) / "RebornServerW1").exists()
    print("PASS 0.2.2 -> 0.2.3, original drive, startup, profile, verified backup and shortcut")
finally:
    if cli.exists():
        run(cli, "uninstall")
