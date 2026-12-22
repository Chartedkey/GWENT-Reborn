"""Disposable W4 capacity trials. No paths to existing profiles or live services."""
from contextlib import contextmanager
from datetime import date
import gc
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
from time import perf_counter
from uuid import uuid4

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
SIZES = (10_000, 25_000, 50_000, 100_000)
MAX_BYTES = 20_000_000


def check(ok, message):
    if not ok:
        raise AssertionError(message)


def rewrite(source, target, changes):
    text = source.read_text(encoding="utf-8")
    for old, new, count in changes:
        check(text.count(old) == count, "Unexpected source revision: " + source.name)
        text = text.replace(old, new)
    target.write_text(text, encoding="utf-8")


def candidate(root, adapter):
    # Stage only a temporary contract. Do not change the v1 validator on disk.
    rewrite(TOOLS / "profile_contract.py", root / "profile_contract.py", [
        ("MAX_SIZE = 1_500_000", "MAX_SIZE = 20_000_000", 1),
        ('items(data["cards"], 10000)', 'items(data["cards"], 100000)', 1)])
    actual = (adapter / "profile_contract.py").read_text()
    check(actual in ((TOOLS / "profile_contract.py").read_text(),
                     (root / "profile_contract.py").read_text()), "Different validators")
    sys.path.insert(0, str(root))
    import profile_contract as pc
    check(Path(pc.__file__).parent == root and pc.MAX_SIZE == MAX_BYTES, "Wrong contract")
    import progression
    sys.path.insert(0, str(adapter))
    import profile_sync
    import profile_recovery
    check(profile_recovery.MAX_SIZE == MAX_BYTES and profile_sync.encode is pc.encode,
          "Split contract")


def sample(size):
    import progression
    from economy import _add
    from kegs import CARDS
    data = progression._initial(42, progression.CANDIDATES[0])
    pool = sorted(CARDS)
    for i in range(len(data["cards"]), size):
        _add(data, pool[i % len(pool)] * 100 + int(i % 37 == 0))
    return data


@contextmanager
def measure(row, name):
    start = perf_counter()
    yield
    row[name + "_ms"] = round(1000 * (perf_counter() - start), 1)


def peak():
    if sys.platform == "win32":
        import ctypes as c
        from ctypes import wintypes as w
        class Memory(c.Structure):
            _fields_ = [("cb", w.DWORD), ("faults", w.DWORD), ("rss", c.c_size_t),
                        ("rest", c.c_size_t * 7)]
        info = Memory()
        info.cb = c.sizeof(info)
        check(c.windll.psapi.GetProcessMemoryInfo(w.HANDLE(-1), c.byref(info), info.cb),
              "No working set")
        return info.rss
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)


def local(root, size):
    from backups import snapshot, restore
    from profile_contract import encode, parse, project
    from profile_data import exchange, prepare_profiles
    from profile_recovery import admin
    from profile_sync import sync
    from store import initialize, connection, create_profile
    from unified_profiles import database, connect
    source = root / "state.sqlite3"
    initialize(source)
    install = str(uuid4())
    row = dict(cards=size, platform=platform.system(), python=platform.python_version())
    data = sample(size)
    with measure(row, "encode"):
        raw, digest = encode(data, 42)
    row["bytes"] = len(raw)
    with connection(source) as db:
        prepare_profiles(db)
        uid = create_profile(db, install, 42, "Test")["id"]
        upload = dict(op="publish", profile=uid, player="42", base=[0, ""], data=data, digest=digest)
        row["v1_post_bytes"] = len(json.dumps(upload).encode())
        with measure(row, "publish"):
            check(exchange(db, install, "42", upload)["head"] == [1, digest], "Publish")
        with measure(row, "copy"):
            token = admin(db, "profile-copy", uid, revision=1)["token"]
        data["currencies"][0]["amount"] += 1
        upload.update(digest=encode(data, 42)[1], base=[1, digest])
        check(exchange(db, install, "42", upload)["head"] == [2, upload["digest"]], "Edit")
        with measure(row, "restore_profile"):
            result = admin(db, "profile-restore", uid, revision=2, value=token)
            check(result == dict(revision=3, changed=True), "Restore")
        check(db.execute("SELECT payload FROM profile_state_v1 WHERE profile_id=?", (uid,)).fetchone()[0]
              == raw, "Different restored content")
    del data, upload
    gc.collect()
    dest = root / "restored.sqlite3"
    with measure(row, "backup_db"):
        bundle = snapshot(source, root / "copies", date.today(), manual=True)
    with measure(row, "restore_db"):
        restore(bundle, dest)
    with connection(dest, read_only=True) as db:
        check(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "Database integrity")
        check(db.execute("SELECT payload FROM profile_state_v1 WHERE profile_id=?", (uid,)).fetchone()[0]
              == raw, "Database round trip")

    def read(config, action, body):
        check((action, body) == ("profile", {"op": "read"}), "Unexpected write")
        with connection(dest) as db:
            return exchange(db, install, "42", dict(body, player="42"))

    client = root / "client"
    client.mkdir()
    config = dict(player="42", pin="0" * 64)
    preview = sync(client, config, "preview", read)
    with measure(row, "download"):
        check(sync(client, config, "restore", read, preview["stamp"]) == "restored", "Download")
    with measure(row, "resync"):
        check(sync(client, config, "sync", read) == "current", "Resync")
    with connect(database(client, "offline"), read_only=True) as db:
        local_data = parse(db.execute("SELECT data FROM users WHERE id=42").fetchone()[0])
        check(encode(project(local_data, 42), 42) == (raw, digest), "Adapter mismatch")
    row["peak_mib"] = round(peak() / 2**20, 1)
    return row


def boundaries(padded=False):
    from profile_contract import encode
    data = sample(100_001)
    def reject():
        try:
            encode(data, 42)
        except ValueError:
            return
        raise AssertionError("Out-of-range profile accepted")
    reject()
    data["cards"].pop()
    left = MAX_BYTES - len(encode(data, 42)[0])
    for card in data["cards"]:
        # The v1 encoder escapes each Cyrillic BMP character as six ASCII bytes.
        wide = min(left // 6, 28)
        pad = min(left - 6 * wide, 29 - wide)
        card["state"] += "я" * wide + "a" * pad
        left -= pad + 6 * wide
        if not left:
            break
    check(len(encode(data, 42)[0]) == MAX_BYTES, "Inclusivity")
    if padded:
        return data
    data["cards"][-1]["state"] += "x"
    reject()
    return dict(boundary="PASS", cards=100000, bytes=MAX_BYTES)


def main():
    adapter = Path(sys.argv[1]).resolve(strict=True)
    if len(sys.argv) == 2:
        for size in (*SIZES, 0):
            subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), str(adapter),
                            str(size)], check=True)
        return
    size = int(sys.argv[2])
    check(size in (*SIZES, 0), "Expected fixture size")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        candidate(root, adapter)
        print(json.dumps(local(root, size) if size else boundaries()), flush=True)


if __name__ == "__main__":
    main()
