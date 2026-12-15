"""Destructive only to the W1 processes on a fresh, disposable Actions runner."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
from uuid import uuid4

kit = Path(sys.argv[1])
exe = kit / "RebornServer.exe"
state = Path(os.environ["ProgramData"]) / "RebornServerW1"
service = "RebornServerW1"
installed = Path(os.environ["ProgramFiles"]) / "Reborn Server W1"
assert os.environ.get("GITHUB_ACTIONS") == "true" and os.name == "nt"
assert not state.exists() and not installed.exists()


def call(*args, fail=False):
    result = subprocess.run([exe, *args], capture_output=True, timeout=60)
    if (result.returncode != 0) != fail:
        raise RuntimeError((args, result.returncode, result.stdout, result.stderr))
    return result.stdout.decode("utf-8-sig").strip()


def result(*args):
    return json.loads(call(*args))["result"]


def host_pid():
    return int(subprocess.check_output(
        ["powershell.exe", "-NoProfile", "-Command",
         f"(Get-CimInstance Win32_Service -Filter \"Name='{service}'\").ProcessId"]))


def exited(pid):
    return str(pid) not in subprocess.check_output(
        ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"]).decode(errors="replace")


def crash_recovery(host=False):
    child = result("probe")["pid"]
    parent = host_pid()
    assert parent > 0 and child > 0
    subprocess.run(["taskkill", "/F", "/PID", str(parent if host else child)], check=True)
    deadline = time.monotonic() + 65
    while time.monotonic() < deadline:
        time.sleep(2)
        if json.loads(call("status"))["status"] != "Running":
            continue
        try:
            if result("probe")["pid"] != child and host_pid() != parent and exited(child):
                assert json.loads(call("health"))["status"] == "ok"
                print("PASS SCM recovery after killing", "host" if host else "Python")
                return
        except RuntimeError:
            pass
    raise AssertionError("SCM recovery timed out")


def test():
    assert not json.loads(call("status"))["installed"]
    call("install")
    status = json.loads(call("status"))
    assert status["startup"] == "Automatic" and status["status"] == "Stopped", status
    call("start")
    assert json.loads(call("health"))["status"] == "ok"
    first = result("probe")
    assert first["revision"] == 1 and first["schema"] == 1
    assert json.loads(call("status"))["status"] == "Running"
    print("PASS installation, Automatic SCM configuration, loopback health without GUI")
    local = str(2**63 - 1)
    one, two = str(uuid4()), str(uuid4())
    a = result("profile-create", one, local, "Тест Windows")
    b = result("profile-create", two, local, "Test Mac")
    assert a["id"] != b["id"] and a["local_id"] == b["local_id"] == int(local)
    assert result("profile-create", one, local, "Тест Windows") == a
    call("profile-create", one, local, "Overwrite", fail=True)
    assert result("profile-show", b["id"]) == b
    payload = dict(origin_id=one, match_id=str(uuid4()), p1=a["id"], p2=b["id"], reporter=a["id"],
                   outcome={"winner": "p1", "rounds": [2, 1], "reason": "completed"})
    file = kit.parent / "test-result.json"

    def send():
        file.write_text(json.dumps(payload))
        return result("receipt", str(file))["status"]

    assert send() == send() == "pending"
    payload["reporter"] = b["id"]
    assert send() == send() == "agreed"
    payload["origin_id"] = two
    file.write_text(json.dumps(payload))
    call("receipt", str(file), fail=True)
    assert len(result("history", a["id"])) == len(result("history", b["id"])) == 1
    print("PASS two installations, signed 64-bit IDs, paired receipts and replay protection")
    bundle = result("backup")["name"]
    payload["origin_id"] = one
    payload["outcome"] = {"winner": "p2", "rounds": [0, 2], "reason": "completed"}
    assert send() == "conflicted"
    restored = Path(result("restore", bundle)["database"])
    assert restored.is_relative_to(state / "Restored")
    with sqlite3.connect(restored.as_uri() + "?mode=ro", uri=True) as db:
        assert db.execute("SELECT status FROM match").fetchall() == [("agreed",)]
        assert db.execute("SELECT count(*) FROM receipt").fetchone() == (2,)
    db.close()
    call("restore", bundle, fail=True)
    assert result("history", a["id"])[0]["status"] == "conflicted"
    print("PASS restored earlier snapshot separately, late dispute preserved in live data")
    call("restart")
    assert exited(first["pid"]) and result("profile-show", a["id"]) == a
    call("stop")
    assert json.loads(call("status"))["status"] == "Stopped"
    call("health", fail=True)
    call("start")
    assert "Core stopped" in call("logs")
    print("PASS graceful stop and restart, logs, CLI exits independently")
    crash_recovery()
    crash_recovery(host=True)
    assert result("profile-show", b["id"]) == b
    assert result("history", b["id"])[0]["status"] == "conflicted"
    call("uninstall")
    assert not json.loads(call("status"))["installed"]
    assert (state / "reborn-server.sqlite3").is_file()
    print("PASS uninstall preserves database")
    subprocess.run([installed / exe.name, "install"], check=True)
    call("start")
    assert result("profile-show", a["id"]) == a
    assert result("profile-show", b["id"]) == b
    call("uninstall")
    print("PASS re-register retained installation, both IDs preserved")


try:
    test()
finally:
    if state.exists():
        print(call("logs"))
    if json.loads(call("status"))["installed"]:
        call("uninstall")
