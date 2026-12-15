"""W1 host adapter. One private JSON line per command on inherited handles."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import re
import sqlite3
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import Config, HealthHandler, HealthServer, backup_worker
from backups import BackupCycle, check_database, manifest_for, restore, snapshot
from dependency_archive import ordinary
from store import (DATABASE, SCHEMA_VERSION, connection, create_profile, get_profile,
                   initialize, profile_history, record_receipt)

# Keep the Foundation v1 file/backup ABI. Windows-only additive migrations
# have their own monotonic revision, independent of PRAGMA user_version.
REVISION = 1
BUNDLE = re.compile(r"reborn-\d{4}-\d\d-\d\d(-manual-\d{6}Z-[a-f0-9]{32})?")
KEEP_DAILY, KEEP_MANUAL = 7, 5


def local_root(path):
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Absolute local state directory required")
    if os.name == "nt":
        import ctypes
        if not re.fullmatch("[A-Za-z]:", path.drive):
            raise ValueError("UNC and device paths are not supported")
        if ctypes.windll.kernel32.GetDriveTypeW(path.anchor) != 3:
            raise ValueError("A fixed local volume is required")
    return ordinary(path)


@contextmanager
def exclusive(state):
    with ordinary(state / "service.lock").open("a+b") as file:
        file.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:  # portable regression tests
                import fcntl
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ValueError("Server state is in use") from error
        yield  # close releases the lock, including on process termination


def verify_revision(db):
    if [row[0] for row in db.execute("SELECT revision FROM server_revision")] != [REVISION]:
        raise ValueError("Unsupported server revision")
    if not any(row[1:3] == ("match_uuid", 1) and not row[4]
               for row in db.execute("PRAGMA index_list('match')")) or [
            row[2] for row in db.execute("PRAGMA index_info('match_uuid')")] != ["match_id"]:
        raise ValueError("Match uniqueness constraint missing")


def prepare(config):
    path = config.database
    existing = ordinary(path).exists()
    initialize(path)
    check_database(path)
    with connection(path) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='server_revision'").fetchone():
            verify_revision(db)
        else:
            if existing:
                snapshot(path, ordinary(config.state / "pre-migration"),
                         datetime.now(timezone.utc).date(), manual=True)
                logging.info("Pre-migration snapshot verified")
            with db:
                db.execute("BEGIN IMMEDIATE")
                # A second origin must not turn the same room into a new match.
                # Abort migration on ambiguous history, never drop old receipts.
                db.execute("CREATE UNIQUE INDEX match_uuid ON match(match_id)")
                db.execute("CREATE TABLE server_revision(revision INTEGER PRIMARY KEY)")
                db.execute("INSERT INTO server_revision VALUES (?)", (REVISION,))
                verify_revision(db)
            logging.info("Applied Windows schema revision %d", REVISION)
        if db.execute("PRAGMA journal_mode=WAL").fetchone()[0].lower() != "wal":
            raise ValueError("WAL unavailable")


def prune(parent):
    latest = None
    for manual, limit in ((False, KEEP_DAILY), (True, KEEP_MANUAL)):
        verified = []
        for item in parent.iterdir():
            if not BUNDLE.fullmatch(item.name) or ("-manual-" in item.name) != manual:
                continue
            if not ordinary(item).is_dir() or {f.name for f in item.iterdir()} != {DATABASE, "manifest.json"}:
                continue
            try:
                manifest_for(item)
            except (ValueError, OSError, sqlite3.Error):
                logging.warning("Skipped invalid snapshot %s", item.name)
                continue
            stamp = ordinary(item / "manifest.json").stat().st_mtime
            latest = max(latest or stamp, stamp)
            verified.append(item)
        for item in sorted(verified, key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True)[limit:]:
            ordinary(item / DATABASE).unlink()
            ordinary(item / "manifest.json").unlink()
            item.rmdir()
            logging.info("Expired verified snapshot %s", item.name)
    return datetime.fromtimestamp(latest, timezone.utc).isoformat() if latest is not None else None


class Core:
    def __init__(self, config, single_root=False):
        self.config = config
        self.cycle = BackupCycle(config)
        self.restored = config.state / "Restored"
        if single_root:
            self.cycle.local = local_root(config.state.parent / "Backups")
            self.restored = local_root(config.state.parent / "Restored")
        self.backup_lock = threading.Lock()
        self.last_verified = None

    def daily(self):
        with self.backup_lock:
            previous = self.cycle.today
            self.cycle.snapshot_tick()
            if self.cycle.today != previous:
                self.last_verified = prune(self.cycle.local)

    def inventory(self, parent):
        # Explicit refresh only. Like rotation, ignore unknown names and never follow links.
        items = []
        if parent.exists():
            for bundle in parent.iterdir():
                if not BUNDLE.fullmatch(bundle.name):
                    continue
                row = dict(name=bundle.name, manual="-manual-" in bundle.name, valid=False,
                           restored=False, created=None, size=None, sha256=None)
                try:
                    ordinary(bundle)
                    stamp = ordinary(bundle / "manifest.json").stat().st_mtime
                    row["created"] = datetime.fromtimestamp(stamp, timezone.utc).isoformat()
                    manifest = manifest_for(bundle)
                    with connection(bundle / DATABASE, read_only=True) as db:
                        verify_revision(db)
                    row.update(valid=True, size=manifest["size"], sha256=manifest["sha256"],
                               restored=ordinary(self.restored / bundle.name).exists())
                except (OSError, ValueError, TypeError, OverflowError, sqlite3.Error):
                    logging.warning("Snapshot verification failed: %s", bundle.name)
                items.append(row)
        return dict(daily=KEEP_DAILY, manual=KEEP_MANUAL,
                    items=sorted(items, key=lambda row: row["created"] or "", reverse=True))

    def maintenance(self, action, args):
        with self.backup_lock:
            parent = ordinary(self.cycle.local)
            if action == "backup-list":
                return self.inventory(parent)
            if action == "backup":
                bundle = snapshot(self.config.database, parent, datetime.now(timezone.utc).date(), manual=True)
                logging.info("Manual snapshot verified %s", bundle.name)
                self.last_verified = prune(parent)
                return {"name": bundle.name, "sha256": manifest_for(bundle)["sha256"]}
            name = args.get("name", "")
            if not isinstance(name, str) or not BUNDLE.fullmatch(name):
                raise ValueError("Invalid snapshot name")
            target = ordinary(self.restored / name / DATABASE)
            target.parent.mkdir(parents=True, exist_ok=False)
            try:
                restore(ordinary(parent / name), target)
                with connection(target, read_only=True) as db:
                    verify_revision(db)
            except Exception:
                if not target.exists():
                    target.parent.rmdir()
                raise
            logging.info("Test restore verified %s", name)
            return {"database": str(target)}

    def command(self, request):
        if not isinstance(request, dict) or request.get("version") != 1:
            raise ValueError("Invalid protocol version")
        action, args = request["action"], request.get("args", {})
        if action in ("backup", "restore", "backup-list"):
            return self.maintenance(action, args)
        if action in ("overview", "profile-list"):
            with connection(self.config.database, read_only=True) as db:
                if action == "profile-list":
                    return [dict(row) for row in db.execute(
                        "SELECT id, installation_id, local_id, nickname FROM profile ORDER BY nickname, id")]
                verify_revision(db)
                return {"profiles": db.execute("SELECT count(*) FROM profile").fetchone()[0],
                        "database_bytes": self.config.database.stat().st_size,
                        "backup_utc": self.last_verified, "pid": os.getpid(), "host_pid": os.getppid(),
                        "schema": SCHEMA_VERSION, "revision": REVISION}
        with connection(self.config.database) as db:
            if action == "profile-create":
                return create_profile(db, args["installation_id"], args["local_id"], args["nickname"])
            if action == "profile-show":
                return get_profile(db, args["id"])
            if action == "history":
                return profile_history(db, args["id"])
            if action == "receipt":
                return record_receipt(db, **args)
            if action == "probe":
                verify_revision(db)
                return {"schema": SCHEMA_VERSION, "revision": REVISION, "pid": os.getpid()}
        raise ValueError("Unknown action")


def respond(value):
    print(json.dumps(value, separators=(",", ":")), flush=True)


def run(config, single_root=False):
    with exclusive(config.state):
        prepare(config)
        core = Core(config, single_root)
        with HealthServer(("127.0.0.1", config.port), HealthHandler) as http:
            http.config = config
            stop = threading.Event()
            health = threading.Thread(target=http.serve_forever, daemon=True)
            daily = threading.Thread(target=backup_worker, args=(core.daily, 60, stop), daemon=True)
            health.start()
            daily.start()
            logging.info("Ready at 127.0.0.1:%d", http.server_port)
            try:
                respond({"ok": True, "port": http.server_port})
                for line in sys.stdin:
                    try:
                        request = json.loads(line)
                        if request == {"action": "shutdown", "version": 1}:
                            break
                        result = core.command(request)
                        if request["action"] not in ("overview", "profile-list", "history", "backup-list"):
                            logging.info("Completed %s", request["action"])
                        respond({"ok": True, "result": result})
                    except (KeyError, TypeError, ValueError, OSError, sqlite3.Error, AttributeError) as error:
                        logging.warning("Command rejected (%s)", type(error).__name__)
                        respond({"ok": False, "error": type(error).__name__})
            finally:
                stop.set()
                http.shutdown()
                health.join()
                daily.join()
                logging.info("Core stopped")


if __name__ == "__main__":
    state = local_root(Path(sys.argv[1]))
    single_root = sys.argv[2:] == ["--single-root"]
    logs = local_root(state.parent / "Logs") if single_root else state
    handler = RotatingFileHandler(ordinary(logs / "core.log"), maxBytes=1048576,
                                  backupCount=3, encoding="utf-8")
    logging.basicConfig(handlers=[handler], level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    try:
        run(Config(state), single_root)
    except Exception:
        logging.exception("Core failed")
        raise
