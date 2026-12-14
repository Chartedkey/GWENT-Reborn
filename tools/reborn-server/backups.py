"""Daily SQLite snapshots, resumable mirroring and offline restoration."""
from datetime import date, datetime, timezone
import json
import logging
import os
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from uuid import uuid4

from dependency_archive import ordinary
from storage_maintenance import atomic_json, sha, sqlite_snapshot, sync_directory
from store import DATABASE, SCHEMA_VERSION, connection

MANIFEST = "manifest.json"
FORMAT = 1


def copy_file(source, dest):
    with ordinary(source).open("rb") as reader, dest.open("xb") as writer:
        shutil.copyfileobj(reader, writer)
        writer.flush()
        os.fsync(writer.fileno())


def check_database(database):
    with connection(database, read_only=True) as db:
        if [row[0] for row in db.execute("PRAGMA integrity_check")] != ["ok"] or db.execute(
            "PRAGMA foreign_key_check"
        ).fetchone() is not None:
            raise ValueError("SQLite snapshot failed integrity checks")


def manifest_for(bundle):
    manifest = json.loads(ordinary(bundle / MANIFEST).read_bytes())
    db = ordinary(bundle / DATABASE)
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT or manifest.get("schema") != SCHEMA_VERSION:
        raise ValueError("Unknown backup format")
    if manifest.get("size") != db.stat().st_size or manifest.get("sha256") != sha(db):
        raise ValueError("Snapshot SHA-256 or size mismatch")
    check_database(db)
    return manifest


def staged_bundle(parent, name, fill):
    dest = ordinary(parent / name)
    with TemporaryDirectory(prefix=".staging-", dir=parent) as work:
        bundle = Path(work) / name
        bundle.mkdir(mode=0o700)
        fill(bundle)
        manifest_for(bundle)
        sync_directory(bundle)
        # One service per state directory. A nonempty destination cannot be
        # replaced by rename, including when a second service uses this mirror.
        bundle.rename(dest)
        sync_directory(parent)
    return dest


def snapshot(db, parent, today, *, manual=False):
    parent.mkdir(mode=0o700, exist_ok=True)
    name = f"reborn-{today.isoformat()}"
    if manual:
        now = datetime.now(timezone.utc).strftime("%H%M%SZ")
        name += f"-manual-{now}-{uuid4().hex}"
    dest = ordinary(parent / name)
    if dest.exists():
        saved = manifest_for(dest)
        if saved.get("utc_day") != today.isoformat():
            raise ValueError("Snapshot does not belong to this day")
        return dest

    def fill(bundle):
        database = bundle / DATABASE
        sqlite_snapshot(db, database)
        with database.open("r+b") as output:
            os.fsync(output.fileno())
        atomic_json(bundle / MANIFEST, {"format": FORMAT, "schema": SCHEMA_VERSION, "utc_day": today.isoformat(),
                                       "size": database.stat().st_size, "sha256": sha(database)})

    return staged_bundle(parent, name, fill)


def mirror(items, remote, mount=None):
    if mount is not None and not os.path.ismount(ordinary(mount)):
        raise OSError("Backup volume is not mounted")
    if not ordinary(remote).is_dir():
        raise OSError("Backup destination is unavailable")
    for item in items:
        dest = ordinary(remote / item.name)
        if dest.exists():
            if manifest_for(dest) != manifest_for(item):
                raise ValueError("Backup destination contains a different snapshot for this day")
            continue

        def fill(bundle):
            copy_file(item / DATABASE, bundle / DATABASE)
            copy_file(item / MANIFEST, bundle / MANIFEST)

        staged_bundle(remote, item.name, fill)
        logging.info("Mirrored SQLite snapshot %s", item.name)


class BackupCycle:
    def __init__(self, config):
        self.config = config
        self.local = config.state / "snapshots"
        self.today = None
        self.mirrored = ()
        self.mirror_pending = True
        self.mirror_available = False

    def snapshot_tick(self, today=None):
        today = today or datetime.now(timezone.utc).date()
        if not isinstance(today, date):
            raise ValueError("Expected UTC date")
        if self.today != today:
            snapshot(self.config.database, ordinary(self.local), today)
            self.today = today
            logging.info("Local SQLite snapshot verified for %s", today)

    def mirror_tick(self):
        if self.config.backup is None:
            return
        items = tuple(item for item in sorted(ordinary(self.local).glob("reborn-*")) if item.is_dir())
        if items == self.mirrored:
            return
        self.mirror_pending = True
        try:
            mirror(items, self.config.backup, self.config.mount)
        except (OSError, ValueError, sqlite3.Error) as error:
            logging.warning("Backup mirror pending (%s)", error)
            self.mirror_available = False
        else:
            self.mirrored = items
            self.mirror_available = True
            self.mirror_pending = False

    def tick(self, today=None):
        self.snapshot_tick(today)
        self.mirror_tick()


def restore(bundle, target):
    manifest = manifest_for(bundle)
    if any(ordinary(Path(str(target) + s)).exists() for s in ("", "-wal", "-shm", "-journal")):
        raise ValueError("Restore requires a destination without a database or SQLite sidecars")
    with TemporaryDirectory(prefix=".restore-", dir=target.parent) as stage:
        database = Path(stage) / DATABASE
        copy_file(bundle / DATABASE, database)
        if sha(database) != manifest["sha256"]:
            raise ValueError("Snapshot changed while restoring")
        check_database(database)
        # A hard link publishes the complete, verified file without clobbering
        # an unexpected destination. Staging and target are on the same volume.
        os.link(database, target)
        sync_directory(target.parent)
