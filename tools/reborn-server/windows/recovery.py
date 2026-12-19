"""Offline database replacement under the same exclusive lock as service startup."""
import json
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime, timezone

from backups import DATABASE, check_database, manifest_for, restore, snapshot
from dependency_archive import ordinary
from storage_maintenance import atomic_json, sha, sync_directory
from store import connection


def checked(core, name, digest):
    if not core.bundle.fullmatch(name):
        raise ValueError("Invalid snapshot")
    folder = ordinary(core.cycle.local / name)
    if manifest_for(folder)["sha256"] != digest:
        raise ValueError("Snapshot changed")
    with connection(folder / DATABASE, read_only=True) as db:
        core.verify(db)
    return folder


def install(core, folder, digest):
    dest = core.config.database
    with TemporaryDirectory(dir=dest.parent, prefix=".offline-") as stage:
        staged = Path(stage) / DATABASE
        restore(folder, staged)
        if sha(staged) != digest:
            raise ValueError("Snapshot changed")
        # Never unlink SQLite sidecars or combine old WAL pages with another database.
        for ext in ("-wal", "-shm", "-journal"):
            if ordinary(Path(str(dest) + ext)).exists():
                raise ValueError("Database is not quiescent")
        staged.replace(ordinary(dest))
        sync_directory(dest.parent)
        check_database(dest)
        with connection(dest, read_only=True) as db:
            core.verify(db)


def journal(core):
    return ordinary(core.config.state / "full-restore.pending")


def recover(core):
    pending = journal(core)
    if pending.exists():
        entry = json.loads(pending.read_bytes())
        safety = checked(core, entry["name"], entry["sha256"])
        install(core, safety, entry["sha256"])
        pending.unlink()
        sync_directory(pending.parent)
        logging.warning("Interrupted database replacement rolled back")


def replace(core, name, digest):
    # Caller holds service.lock and SCM has stopped the host. Device configuration
    # lives outside SQLite and may not be rolled back along with profile data.
    devices = ordinary(core.config.state / "devices-v1.json")
    if devices.exists() and json.loads(devices.read_text(encoding="utf-8-sig"))["enabled"] is not False:
        raise ValueError("Disable home network first")
    if journal(core).exists() or core.vault.broken:
        raise ValueError("Pending recovery or invalid policy")
    source = checked(core, name, digest)
    dbfile = core.config.database
    with connection(dbfile) as db:
        core.verify(db)
        if db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
            raise ValueError("Working database busy")
        if db.execute("PRAGMA journal_mode=DELETE").fetchone()[0].lower() != "delete":
            raise ValueError("WAL still active")
    safety = snapshot(dbfile, core.cycle.local, datetime.now(timezone.utc).date(), manual=True)
    core.vault.pin(safety.name, True)
    checksum = manifest_for(safety)["sha256"]
    checked(core, safety.name, checksum)
    pending = journal(core)
    atomic_json(pending, dict(name=safety.name, sha256=checksum))
    try:
        install(core, source, digest)
    except Exception:
        recover(core)
        raise
    pending.unlink()
    sync_directory(pending.parent)
    logging.info("Full database restored. Pinned rollback snapshot %s", safety.name)
    return dict(name=safety.name, sha256=checksum)
