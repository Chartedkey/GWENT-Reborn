"""Exercise the unpacked arm64 package with local files and profile fixtures."""
import hashlib
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

root, resources = map(Path, sys.argv[1:])
sys.path.insert(0, str(resources / "mac"))

import local_profiles
import portable
import prototype


def main():
    storage = portable.Storage(root.resolve())
    identity = storage.path("Integrity/Installation.json").read_bytes()
    storage.initialize()
    assert storage.path("Integrity/Installation.json").read_bytes() == identity
    assert all(storage.path(name).is_dir() for name in portable.DIRECTORIES)
    entry = storage.dependencies()["dxvk-macOS-async-v1.10.3-20230507-repack.tar.gz"]
    interpreter = resources / "python/bin/python3"
    script = resources / "mac/prototype.py"

    def run(*args, expected=0):
        result = subprocess.run([interpreter, "-B", script, "--portable", "--root", root.resolve(), *args],
                                capture_output=True, text=True, timeout=60)
        assert result.returncode == expected, result.stdout + result.stderr
        return result

    with tempfile.TemporaryDirectory(dir=storage.path("Cache/Staging")) as directory:
        archive = Path(directory) / entry["file"]
        prototype.fetch(entry["source_url"], entry["sha256"], archive, prototype.launch_env())
        good = archive.read_bytes()
        archive.write_bytes(bytes([good[0] ^ 1]) + good[1:])
        assert "SHA-256 mismatch" in run("import-dependencies", archive, expected=1).stderr
        assert not storage.archive_for(entry).exists()
        archive.write_bytes(good)
        run("import-dependencies", archive.parent)
        stored = storage.archive_for(entry)
        run("import-dependencies", archive)
        assert prototype.digest(stored) == entry["sha256"]
        assert stored.read_bytes() == good

        # Exact byte copy, size pin and resume without a protected game archive.
        source = Path(directory) / "original.zip"
        source.write_bytes(b"fixture")
        target = storage.path(f"Original/Archives/{portable.ARCHIVE_NAME}")
        storage.persist(source, target, hashlib.sha256(b"fixture").hexdigest(), 7)
        assert target.read_bytes() == b"fixture"
        target.unlink()

    storage.client.mkdir()
    storage.ai.mkdir()
    storage.bind(create=True)
    storage.bind()
    dxvk = storage.path("Runtime/macOS/Prefixes/DXVK")
    dxmt = storage.path("Runtime/macOS/Prefixes/DXMT")
    (dxvk / "system.reg").write_text("DXVK fixture")
    assert not (dxmt / "system.reg").exists()
    (dxmt / "system.reg").write_text("DXMT fixture")
    assert (storage.ai / ".runtime/wine/system.reg").read_text() == "DXVK fixture"
    assert (storage.ai / ".runtime/wine-dxmt/system.reg").read_text() == "DXMT fixture"

    profiles = storage.path("Profiles")
    with sqlite3.connect(profiles / "ServerData/gwent.db") as db:
        db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT)")
        db.executemany("INSERT INTO users VALUES (?, ?)", [(17, "Test A"), (29, "Test B")])
    for uid in (17, 29, 17):
        run("profiles", "--select", str(uid))
        assert local_profiles.catalog(profiles)["active_id"] == uid
    history = local_profiles.match_dir(storage.path("Profiles/History"), 17)
    assert history == storage.path("Profiles/History/ByProfile/17")
    settings = storage.path("Settings/Launcher.json")
    portable.Storage.write_json(settings, {"tier": 2})
    storage.initialize()
    assert '"tier": 2' in settings.read_text()
    print("PASS: signed portable package, correct and corrupted imports, stable identity, isolated paths and persistent profile selection")


if __name__ == "__main__":
    main()
