"""Loopback-only transfer through disposable copies of the .NET proof host and adapter."""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import secrets
import shutil
import subprocess
import sys
import tempfile
from uuid import uuid4

from capacity import TOOLS, SIZES, boundaries, candidate, check, measure, peak, rewrite, sample


def stage(root, adapter, server, *, integration=False):
    candidate(root, adapter)
    tools = root / "tools"
    host = tools / "reborn-server"
    proof, windows = host / "proof-link", host / "windows"
    proof.mkdir(parents=True)
    windows.mkdir()
    for filename in ("dependency_archive.py", "storage_maintenance.py"):
        shutil.copyfile(TOOLS / filename, tools / filename)
    shutil.copyfile(root / "profile_contract.py", tools / "profile_contract.py")
    for filename in ("profile_data.py", "profile_recovery.py", "backups.py", "store.py"):
        shutil.copyfile(TOOLS / "reborn-server" / filename, host / filename)
    for filename in ("server.py", "windows/core.py", "windows/vault.py", "windows/recovery.py",
                     "proof-link/Program.cs", "proof-link/Test.csproj"):
        shutil.copyfile(server / filename, host / filename)
    rewrite(server / "windows/DeviceLink.cs", windows / "DeviceLink.cs", [
        ("2_000_000", "24_000_000", 2),
        ("limit.CancelAfter(10000);", "limit.CancelAfter(30000);", 1)])
    worker = windows / "core.py"
    if integration:
        directory = tools / "w4-lab"
        directory.mkdir()
        for filename in ("progression.py", "delivery.py", "economy.py", "kegs.py", "matches.py",
                         "quests.py", "rewards.py", "candidates.json", "pool.json", "w4_core.py"):
            shutil.copyfile(Path(__file__).with_name(filename), directory / filename)
        worker = directory / "w4_core.py"
        rewrite(server / "proof-link/Program.cs", proof / "Program.cs", [
            ("return Task.FromResult(true);",
             'return Save(report);', 1),
            ('var devices=new DeviceLink',
             'async Task<bool> Save(object report) => (await Command("friend-result",report))'
             '.GetProperty("ok").GetBoolean();\n        var devices=new DeviceLink', 1)])
    lan = adapter / "lan-core"
    linked = lan / "linked.py"
    if "24_000_000 if op == 'profile'" in linked.read_text(encoding="utf-8"):
        # Check the shipped adapter verbatim, not a larger test-only limit.
        shutil.copyfile(linked, root / "linked.py")
    else:
        timeout = (("tls.settimeout(4)", "tls.settimeout(30)", 1)
                   if "def _verified(" in linked.read_text(encoding="utf-8")
                   else ("timeout=4)", "timeout=30 if op == 'profile' else 4)", 1))
        rewrite(linked, root / "linked.py", [
            ("2_000_000 if op == 'profile'", "24_000_000 if op == 'profile'", 1),
            timeout,
            ("json.dumps(dict(body, player=config['player']))",
             "json.dumps(dict(body, player=config['player']), separators=(',', ':'))", 1)])
    sys.path[:0] = [str(root), str(lan)]
    subprocess.run(["dotnet", "build", str(proof / "Test.csproj"), "-c", "Release",
                    "-o", str(root / "out"), "--disable-build-servers", "-p:NuGetAudit=false"],
                   cwd=root, check=True, timeout=180)
    return ["dotnet", str(root / "out/Test.dll"), sys.executable, str(worker)]


@contextmanager
def listener(command, root, *, paired=False):
    from linked import request
    # macOS /var is a symlink. Pass the resolved temporary directory to .NET.
    proc = subprocess.Popen(command, cwd=root, env=dict(os.environ, TMPDIR=str(root)),
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            text=True, encoding="utf-8")
    def admin(op, value=""):
        proc.stdin.write(json.dumps(dict(op=op, value=value)) + "\n")
        proc.stdin.flush()
        result = json.loads(proc.stdout.readline())
        check(result["ok"], "Failed: " + op)
        return result["result"]
    try:
        # Never connect until the new listener confirms ownership of this port.
        admin("enable", "127.0.0.1")
        address, pin, ticket = admin("invite")["card"].split()[-3:]
        check(address == "127.0.0.1", "Non-local listener")
        config = dict(player="42", address=address, pin=pin, token=secrets.token_hex(32))
        device = sha256(bytes.fromhex(config["token"])).hexdigest()
        request(config, "enroll", dict(name="Synthetic", nickname="Test",
                                      installation=str(uuid4()), ticket=ticket))
        check(admin("status")["pending"]["id"] == device, "Unexpected pending owner")
        admin("approve", device)
        admin("sync-on", device)
        if paired:
            address, pin, ticket = admin("invite")["card"].split()[-3:]
            check(address == config["address"] and pin == config["pin"], "Wrong test host")
            peer = dict(config, player="43", token=secrets.token_hex(32))
            device = sha256(bytes.fromhex(peer["token"])).hexdigest()
            request(peer, "enroll", dict(name="Peer", nickname="Other",
                                         installation=str(uuid4()), ticket=ticket))
            check(admin("status")["pending"]["id"] == device, "Unexpected peer")
            admin("approve", device)
            admin("sync-on", device)
            yield config, peer
        else:
            yield config
    finally:
        proc.stdin.close()
        try:
            proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            raise
        proc.stdout.close()
        check(proc.returncode == 0, "Proof host failed")


def trial(root, command, size, padded=False):
    from linked import request
    from profile_sync import sync
    from profile_contract import encode, parse, project
    from unified_profiles import TABLES, database, connect
    stats = dict(cards=size, platform=platform.system())
    src, dst = root / "source", root / "target"
    src.mkdir()
    dst.mkdir()
    data = boundaries(padded=True) if padded else sample(size)
    raw, digest = encode(data, 42)
    stats["bytes"] = len(raw)
    del raw
    with connect(database(src, "offline")) as db, db:
        for name, columns in TABLES.items():
            db.execute(f"CREATE TABLE {name} ({columns})")
        db.execute("INSERT INTO users(id,username,created_date,data) VALUES(42,'Test','test',?)",
                   (json.dumps(data),))
    del data
    with listener(command, root) as config:
        with measure(stats, "adopt"):
            check(sync(src, config, "adopt", request) == "published", "Transfer failed")
        preview = sync(dst, config, "preview", request)
        with measure(stats, "restore"):
            check(sync(dst, config, "restore", request, preview["stamp"]) == "restored", "Restore")
        with measure(stats, "repeat"):
            check(sync(dst, config, "sync", request) == "current", "Duplicate or stale state")
        with connect(database(dst, "offline"), read_only=True) as db:
            saved = parse(db.execute("SELECT data FROM users WHERE id=42").fetchone()[0])
            check(encode(project(saved, 42), 42)[1] == digest, "Snapshot mismatch")
        stats["client_peak_mib"] = round(peak() / 2**20, 1)
    print("CAPACITY " + json.dumps(stats), flush=True)


if __name__ == "__main__":
    adapter = Path(sys.argv[1]).resolve(strict=True)
    server = Path(sys.argv[2]).resolve(strict=True) if len(sys.argv) > 2 else TOOLS / "reborn-server"
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        command = stage(base, adapter, server)
        for size in SIZES:
            with tempfile.TemporaryDirectory(dir=base) as directory:
                trial(Path(directory), command, size)
        with tempfile.TemporaryDirectory(dir=base) as directory:
            trial(Path(directory), command, SIZES[-1], padded=True)
