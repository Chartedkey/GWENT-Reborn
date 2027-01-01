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
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "w4"))
import service_progress as progress
import casual_roster
from match_history import history
import recovery
from vault import Vault
from profile_recovery import admin
from profile_data import exchange, prepare_profiles, profile_view
from store import (DATABASE, SCHEMA_VERSION, connection, create_profile, get_profile,
                   initialize, insert_receipt, record_receipt, uuid_text)

# Keep the Foundation v1 file/backup ABI. Windows-only additive migrations
# have their own monotonic revision, independent of PRAGMA user_version.
REVISION = 1
BUNDLE = re.compile(r"reborn-\d{4}-\d\d-\d\d(-manual-\d{6}Z-[a-f0-9]{32})?")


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
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='w4_heads'").fetchone():
                snapshot(path, ordinary(config.state / "pre-migration"),
                         datetime.now(timezone.utc).date(), manual=True)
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
        # Optional extension. W1 files and snapshots stay readable in both directions.
        db.execute("""CREATE TABLE IF NOT EXISTS friend_v1 (
            match_id TEXT PRIMARY KEY NOT NULL REFERENCES match(match_id),
            received TEXT NOT NULL, seconds INTEGER NOT NULL, f1 INTEGER NOT NULL,
            f2 INTEGER NOT NULL, disputed INTEGER NOT NULL DEFAULT 0)""")
        prepare_profiles(db)
        progress.w4.prepare(db)
        casual_roster.prepare(db)
        if db.execute("PRAGMA journal_mode=WAL").fetchone()[0].lower() != "wal":
            raise ValueError("WAL unavailable")


def friend_result(db, *, match_id, first, second, side, winner, reason, a, b, f1, f2, seconds,
                  finished_ms=None, historical=False):
    finished = datetime.now(timezone.utc)
    if finished_ms is not None:
        if type(finished_ms) is not int or not 1577836800000 <= finished_ms <= finished.timestamp()*1000 + 300000:
            raise ValueError("Invalid match end")
        finished = datetime.fromtimestamp(finished_ms / 1000, timezone.utc)
    # first / second are resolved from approved devices in the service, never from the packet.
    uuid_text(match_id)
    if (type(side) is not int or side not in (1, 2) or
            any(type(f) is not int or f not in (0, 2, 4, 8, 16, 32) for f in (f1, f2)) or
            type(seconds) is not int or not 0 <= seconds <= 86400 or
            reason not in ("completed", "conceded") or
            any(type(v) is not int or not 0 <= v <= 2 for v in (a, b)) or
            (reason == "completed" and (max(a, b) != 2 or
                winner != ("draw" if a == b else "p1" if a > b else "p2"))) or
            (reason == "conceded" and winner not in ("p1", "p2"))):
        raise ValueError("Invalid Friend Match")
    with db:
        db.execute("BEGIN IMMEDIATE")
        players = []
        for device in (first, second):
            row = db.execute("SELECT id FROM profile WHERE installation_id=? AND local_id=?",
                             (uuid_text(device["installation"]), device["player"])).fetchone()
            if not row:
                raise ValueError("Unbound participant")
            players.append(row[0])
        if db.execute("""SELECT 1 FROM match LEFT JOIN friend_v1 USING(match_id)
                         WHERE match.match_id=? AND friend_v1.match_id IS NULL""", (match_id,)).fetchone():
            raise ValueError("Legacy match")
        if historical and not all(progress.active(db, uid) for uid in players):
            raise ValueError("Unbound W4 participants")
        result = insert_receipt(db, origin_id=first["installation"], match_id=match_id,
                                p1=players[0], p2=players[1], reporter=players[side-1],
                                outcome=dict(winner=winner, rounds=[a,b], reason=reason))
        db.execute("""INSERT INTO friend_v1(match_id, received, seconds, f1, f2)
                      VALUES(?,?,?,?,?) ON CONFLICT(match_id) DO UPDATE SET disputed=1
                      WHERE seconds<>excluded.seconds OR f1<>excluded.f1 OR f2<>excluded.f2""",
                   (match_id, finished.isoformat(), seconds, f1, f2))
        settlement = progress.settle(db, match_id, players, side, winner, reason, a, b, f1, f2, seconds)
        if db.execute("SELECT disputed FROM friend_v1 WHERE match_id=?", (match_id,)).fetchone()[0] and not settlement:
            db.execute("UPDATE match SET status='conflicted' WHERE match_id=?", (match_id,))
            result["status"] = "conflicted"
        elif settlement and settlement["warnings"]:
            logging.warning("Friend match secondary metadata mismatch")
    return result


def prune(parent, vault):
    latest = None
    for manual, limit in ((False, vault.policy["daily"]), (True, vault.policy["manual"])):
        verified = []
        for item in parent.iterdir():
            if not BUNDLE.fullmatch(item.name) or ("-manual-" in item.name) != manual:
                continue
            if not ordinary(item).is_dir() or {f.name for f in item.iterdir()} != {DATABASE, "manifest.json"}:
                continue
            try:
                digest = manifest_for(item)["sha256"]
            except (ValueError, OSError, sqlite3.Error):
                logging.warning("Skipped invalid snapshot %s", item.name)
                continue
            stamp = ordinary(item / "manifest.json").stat().st_mtime
            latest = max(latest or stamp, stamp)
            if not vault.retain(item, digest):
                verified.append(item)
        for item in sorted(verified, key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True)[limit:]:
            ordinary(item / DATABASE).unlink()
            ordinary(item / "manifest.json").unlink()
            item.rmdir()
            logging.info("Expired verified snapshot %s", item.name)
    return datetime.fromtimestamp(latest, timezone.utc).isoformat() if latest is not None else None


class Core:
    bundle = BUNDLE
    verify = staticmethod(verify_revision)
    prepare = staticmethod(prepare)

    def __init__(self, config, single_root=False):
        self.config = config
        self.cycle = BackupCycle(config)
        self.restored = config.state / "Restored"
        if single_root:
            self.cycle.local = local_root(config.state.parent / "Backups")
            self.restored = local_root(config.state.parent / "Restored")
        self.backup_lock = threading.Lock()
        self.last_verified = None
        self.vault = Vault(self)
        self.outcome = None

    def daily(self, now=None):
        with self.backup_lock:
            previous = self.cycle.today
            now = now or datetime.now()
            if now.strftime("%H:%M") < self.vault.policy["time"]:
                if self.last_verified is None and self.cycle.local.is_dir():
                    self.last_verified = prune(self.cycle.local, self.vault)
                return
            self.cycle.snapshot_tick(now.date())
            if self.cycle.today != previous:
                self.last_verified = prune(self.cycle.local, self.vault)
                self.vault.signal.set()

    def inventory(self, parent):
        # Explicit refresh only. Like rotation, ignore unknown names and never follow links.
        items = []
        if parent.exists():
            for bundle in parent.iterdir():
                if not BUNDLE.fullmatch(bundle.name):
                    continue
                row = dict(name=bundle.name, pinned=bundle.name in self.vault.policy["pins"], manual="-manual-" in bundle.name, valid=False,
                           restored=False, created=None, size=None, sha256=None)
                try:
                    ordinary(bundle)
                    stamp = ordinary(bundle / "manifest.json").stat().st_mtime
                    row["created"] = datetime.fromtimestamp(stamp, timezone.utc).isoformat()
                    manifest = manifest_for(bundle)
                    with connection(bundle / DATABASE, read_only=True) as db:
                        verify_revision(db)
                    row.update(valid=True, sent=self.vault.policy["sent"].get(bundle.name)==manifest["sha256"], size=manifest["size"], sha256=manifest["sha256"],
                               restored=ordinary(self.restored / bundle.name).exists())
                except (OSError, ValueError, TypeError, OverflowError, sqlite3.Error):
                    logging.warning("Snapshot verification failed: %s", bundle.name)
                items.append(row)
        return dict(**self.vault.info(),
                    items=sorted(items, key=lambda row: row["created"] or "", reverse=True))

    def maintenance(self, action, args):
        with self.backup_lock:
            parent = ordinary(self.cycle.local)
            if action == "backup-config":
                self.vault.configure(args)
                if parent.is_dir():
                    self.last_verified = prune(parent, self.vault)
                return self.vault.info()
            if action == "backup-status":
                return self.vault.info()
            if action == "backup-list":
                return self.inventory(parent)
            if action == "backup":
                bundle = snapshot(self.config.database, parent, datetime.now(timezone.utc).date(), manual=True)
                logging.info("Manual snapshot verified %s", bundle.name)
                self.last_verified = prune(parent, self.vault)
                self.vault.signal.set()
                return {"name": bundle.name, "sha256": manifest_for(bundle)["sha256"]}
            name = args.get("name", "")
            if not isinstance(name, str) or not BUNDLE.fullmatch(name):
                raise ValueError("Invalid snapshot name")
            if action == "backup-pin":
                recovery.checked(self, name, args["sha256"])
                if type(args["pinned"]) is not bool:
                    raise ValueError("Expected boolean")
                self.vault.pin(name, args["pinned"])
                return {"pinned": args["pinned"]}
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
        if action in ("backup", "restore", "backup-list", "backup-config", "backup-status", "backup-pin"):
            return self.maintenance(action, args)
        if action == "restore-outcome":
            if self.outcome and self.outcome[0] == args.get("nonce"):
                return self.outcome[1]
            raise ValueError("Restore not confirmed")
        if action in ("bots-list", "bots-save"):
            with connection(self.config.database, read_only=action == "bots-list") as db:
                return casual_roster.command(db, action, args)
        if action == "history":
            with connection(self.config.database, read_only=True) as db:
                return history(db, args["id"], args.get("mode", "all"), args.get("page"))
        if action in ("overview", "profile-list"):
            with connection(self.config.database, read_only=True) as db:
                if action == "profile-list":
                    return [dict(row) if row["label"] else {k: row[k] for k in row.keys() if k != "label"}
                            for row in db.execute("""SELECT p.*, l.label FROM profile p
                                LEFT JOIN profile_label_v1 l ON l.profile_id=p.id ORDER BY p.nickname,p.id""")]
                verify_revision(db)
                return {"profiles": db.execute("SELECT count(*) FROM profile").fetchone()[0],
                        "database_bytes": self.config.database.stat().st_size,
                        "backup_utc": self.last_verified, "pid": os.getpid(), "host_pid": os.getppid(),
                        "schema": SCHEMA_VERSION, "revision": REVISION}
        with connection(self.config.database) as db:
            if action in ("profile-events", "profile-copy", "profile-restore", "profile-label"):
                protected = progress.active(db, args["id"])
                if protected and action in ("profile-copy", "profile-restore"):
                    raise ValueError("Restore the complete W4 database including reward history")
                result = admin(db, action, **args)
                if protected and action == "profile-events":
                    result["w4"] = True
                return result
            if action == "profile-view":
                db.execute("BEGIN")
                return progress.describe(db, args["id"], profile_view(db, args["id"]))
            if action == "profile-sync":
                body = args["body"]
                if body.get("op") == "w4.4":
                    try:
                        return progress.Service(self).profile(**args)
                    except (OverflowError, IndexError) as error:
                        raise ValueError("Invalid W4 command") from error
                return exchange(db, **args)
            if action == "profile-create":
                return create_profile(db, args["installation_id"], args["local_id"], args["nickname"])
            if action == "profile-show":
                return get_profile(db, args["id"])
            if action == "friend-result":
                return friend_result(db, **args)
            if action == "receipt":
                return record_receipt(db, **args)
            if action == "probe":
                verify_revision(db)
                return {"schema": SCHEMA_VERSION, "revision": REVISION, "pid": os.getpid()}
        raise ValueError("Unknown action")


def respond(value):
    print(json.dumps(value, separators=(",", ":")), flush=True)


def run(config, single_root=False, request_restore=None):
    with exclusive(config.state):
        core = Core(config, single_root)
        recovery.recover(core)
        if request_restore:
            name, digest, nonce = request_restore
            try:
                result = recovery.replace(core, name, digest)
                core.outcome = (nonce, result)
            except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as error:
                logging.error("Full restore rejected (%s)", type(error).__name__)
                recovery.recover(core)
        prepare(config)
        with HealthServer(("127.0.0.1", config.port), HealthHandler) as http:
            http.config = config
            stop = threading.Event()
            health = threading.Thread(target=http.serve_forever, daemon=True)
            daily = threading.Thread(target=backup_worker, args=(core.daily, 60, stop), daemon=True)
            health.start()
            daily.start()
            worker = threading.Thread(target=core.vault.work, args=(stop,), daemon=True)
            worker.start()
            logging.info("Ready at 127.0.0.1:%d", http.server_port)
            try:
                respond({"ok": True, "port": http.server_port})
                for line in sys.stdin:
                    try:
                        request = json.loads(line)
                        if request == {"action": "shutdown", "version": 1}:
                            break
                        result = core.command(request)
                        if request["action"] not in ("bots-list", "overview", "profile-list", "profile-view", "profile-events", "history", "backup-list", "backup-status"):
                            logging.info("Completed %s", request["action"])
                        respond({"ok": True, "result": result})
                    except (KeyError, TypeError, ValueError, OSError, sqlite3.Error, AttributeError, IndexError, OverflowError) as error:
                        logging.warning("Command rejected (%s)", type(error).__name__)
                        respond({"ok": False, "error": type(error).__name__})
            finally:
                stop.set()
                core.vault.signal.set()
                worker.join(timeout=1)
                http.shutdown()
                health.join()
                daily.join()
                logging.info("Core stopped")


if __name__ == "__main__":
    state = local_root(Path(sys.argv[1]))
    single_root = "--single-root" in sys.argv[2:]
    logs = local_root(state.parent / "Logs") if single_root else state
    handler = RotatingFileHandler(ordinary(logs / "core.log"), maxBytes=1048576,
                                  backupCount=3, encoding="utf-8")
    logging.basicConfig(handlers=[handler], level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    try:
        run(Config(state), single_root, sys.argv[-3:] if "--apply" in sys.argv[2:] else None)
    except Exception:
        logging.exception("Core failed")
        raise
