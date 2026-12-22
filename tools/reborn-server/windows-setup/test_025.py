"""Upgrade the released-for-testing 0.2.12 layout on a clean Windows Actions runner."""
import json
import os
from pathlib import Path
import subprocess
import sys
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
    assert version.read_text().strip() == "0.2.12.0"
    account = result("profile-create", str(uuid4()), "28", "До обновления")
    sys.path.insert(0,str(root/"App/tools/reborn-server/windows"))
    from core import connection, exchange
    from profile_contract import encode
    data = dict(cards=[], decks=[], next_card_id=1, inventory={}, experience=432,
                currencies=[dict(currency=dict(id=i,name=v),amount=42,expiration=[])
                            for i,v in enumerate(("Gold","Scraps","Powder"),1)])
    with connection(root/"Data/reborn-server.sqlite3") as db:
        assert db.execute("SELECT 1 FROM sqlite_master WHERE name='profile_event_v1'").fetchone()
        exchange(db,account["installation_id"],"28",dict(op="publish",player="28",profile=account["id"],
                 base=[0,""],data=data,digest=encode(data,28)[1]))
    sys.path.append(str(Path(__file__).resolve().parents[1]/'windows'))
    from test_progress import seed_casual
    prior = result("profile-create",str(uuid4()),"31","Casual")
    game = seed_casual(root/"Data",prior)
    assert not result("history",prior["id"])
    profiles = result("profile-list")
    name = result("backup")["name"]
    del os.environ["REBORN_CI_VOLUME"]
    # Fail the final shortcut step after new binaries are in place.
    link = root / "Reborn Server.lnk"
    link.unlink()
    link.mkdir()
    new = Path("candidate/RebornServerSetup.exe").resolve()
    assert subprocess.run([new, "--ci"], timeout=170).returncode != 0
    assert list((root / "Updates").glob("App.failed-*"))
    assert version.read_text().strip() == "0.2.12.0"
    assert result("profile-list") == profiles
    old = result("profile-view", account["id"])
    assert old["experience"] == 432 and old["Gold"] == 42 and old["revision"] == 1
    assert any(i["name"] == name and i["valid"] for i in result("backup-list")["items"])
    assert json.loads(run(cli,"health"))["status"]=="ok"
    link.rmdir()
    print("PASS forced rollback from 0.2.13 to 0.2.12 with matching ID, balance, revision and snapshot")
    run(new,"--ci")
    assert version.read_text().strip() == "0.2.13.0"
    assert result("profile-list") == profiles
    view = result("profile-view",account["id"])
    assert view["experience"] == 432 and view["Gold"] == 42 and view["revision"] == 1
    row, = result("history",prior["id"],"casual","1")["items"]
    assert row["match_id"]==game and row["xp"]==125 and row["crowns"]==2
    assert result("profile-view",prior["id"])["experience"]==125
    print("PASS existing Casual visible after rollback and upgrade without replay")
    assert result("profile-events",account["id"])["events"]
    copy = result("profile-copy",account["id"],"1")["token"]
    row, = result("history",prior["id"],"casual","1")["items"]
    assert row["match_id"]==game and row["xp"]==125 and row["crowns"]==2
    assert result("profile-view",prior["id"])["experience"]==125
    print("PASS existing Casual visible after rollback and upgrade without replay")
    assert result("profile-events",account["id"])["events"][0]["token"] == copy
    assert any(i["name"] == name and i["valid"] for i in result("backup-list")["items"])
    assert json.loads(run(cli, "health"))["status"] == "ok"
    assert (root / "Reborn Server.lnk").is_file()
    assert not (Path(os.environ["ProgramData"]) / "RebornServerW1").exists()
    print("PASS 0.2.12 -> 0.2.13, original drive, startup, profile, verified backup and shortcut")
finally:
    if cli.exists():
        run(cli, "uninstall")
