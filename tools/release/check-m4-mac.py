"""Exercise the published release using the updater from macOS test.21."""
from hashlib import sha256
from pathlib import Path
import sqlite3
import sys

root = Path(sys.argv[1]).resolve()
resources = root / "GWENT Reborn.app/Contents/Resources/mac"
sys.path[:0] = [str(resources), str(resources / "app")]
import portable
import portable_updates as update

old, new = "mac-v0.1.8-test.21", "mac-v0.1.8-test.22"
storage = portable.Storage(root)
storage.initialize()
db = storage.path("Profiles/ServerData/gwent.db")
lan = storage.path("Profiles/LAN/Matches.sqlite3")
old_lan = storage.path("Profiles/LAN/ServerData/gwent.db")
old_lan.parent.mkdir(parents=True, exist_ok=True)
for path in (db, old_lan, lan):
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE fixture (id INTEGER PRIMARY KEY, payload TEXT)")
        connection.execute("INSERT INTO fixture VALUES (257, 'profile, collection, resources and history')")
    connection.close()
samples = {"Settings/Launcher.json": b'{"receiveTests": true}',
           "Original/Archives/input.fixture": b"Original client fixture",
           "Game/Client/prepared.fixture": b"Prepared game fixture",
           "Dependencies/Archives/input.fixture": b"Dependencies fixture",
           "Runtime/macOS/Prefixes/DXMT/user.reg": b"DXMT fixture",
           "Runtime/macOS/Prefixes/DXVK/user.reg": b"DXVK fixture"}
for name, value in samples.items():
    path = storage.path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(value)
paths = [db, lan, old_lan, *map(storage.path, samples)]
before = {path: sha256(path.read_bytes()).digest() for path in paths}

assert update.find_release(old, allow_tests=False) is None
release = update.find_release(old, allow_tests=True)
assert release is not None and release[0] == new, release
versions = update.Versions(storage)


def verify(tag):
    assert update.identity(versions.app, versions.app)["tag"] == tag
    assert {path: sha256(path.read_bytes()).digest() for path in paths} == before
    for path in (db, old_lan, lan):
        with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db_connection:
            assert db_connection.execute("SELECT id FROM fixture").fetchall() == [(257,)]


with storage.exclusive():
    verify(old)
    versions.install(release)
    verify(new)
    versions.rollback()
    verify(old)
    versions.install(update.find_release(old, allow_tests=True))
    verify(new)
    downloads = {path.name[65:] for path in storage.path("Updates/Packages").iterdir()}
    assert downloads == {update.MANIFEST, update.COMPONENT}, downloads
print("PASS: public macOS test.21 -> test.22, rollback and reupdate using signed component; both profile DBs, LAN receipts, settings and prepared data preserved.")
