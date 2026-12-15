"""Reborn Server M4.2.A command line and loopback service."""
import argparse
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import logging
import os
from pathlib import Path
import plistlib
import signal
import sqlite3
import stat
import subprocess
import sys
import threading

# Share the portable Storage E helpers without importing the game runtime.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dependency_archive import ordinary
from backups import BackupCycle, restore, snapshot
from store import DATABASE, SCHEMA_VERSION, connection, create_profile, get_profile, initialize, profile_history, record_receipt


@dataclass(frozen=True)
class Config:
    state: Path
    port: int = 18765
    backup: Path | None = None
    mount: Path | None = None
    retry_seconds: int = 60

    @property
    def database(self):
        return self.state / DATABASE


def config_path(value):
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise ValueError("Configuration paths must be absolute")
    return Path(os.path.abspath(value))


def load_config(path):
    value = json.loads(path.read_bytes())
    allowed = {"state_dir", "port", "backup_dir", "backup_mount", "backup_retry_seconds"}
    if not isinstance(value, dict) or set(value) - allowed or "state_dir" not in value:
        raise ValueError("Invalid configuration keys")
    state = ordinary(config_path(value["state_dir"]))
    backup = config_path(value["backup_dir"]) if value.get("backup_dir") is not None else None
    mount = config_path(value["backup_mount"]) if value.get("backup_mount") is not None else None
    if backup is not None and (state.is_relative_to(backup) or backup.is_relative_to(state)):
        raise ValueError("Keep the backup destination separate from server state")
    if mount is not None and (backup is None or not backup.is_relative_to(mount) or state.is_relative_to(mount)):
        raise ValueError("The backup mount must contain the backup path and exclude the working database")
    port, retry = value.get("port", 18765), value.get("backup_retry_seconds", 60)
    if type(port) is not int or not 1 <= port <= 65535 or type(retry) is not int or not 1 <= retry <= 3600:
        raise ValueError("Invalid port or backup retry interval")
    return Config(state, port, backup, mount, retry)


def validate_volume(state):
    if sys.platform == "linux":
        existing = next(path for path in (state, *state.parents) if path.exists())
        filesystem = subprocess.run(
            ["/usr/bin/stat", "-f", "-c", "%T", str(existing)],
            capture_output=True, check=True, timeout=10, text=True,
        ).stdout.strip()
        if filesystem not in {"ext2/ext3", "xfs", "btrfs", "zfs", "tmpfs", "overlayfs"}:
            raise ValueError("Server test state must be on a supported local filesystem")
        return
    if sys.platform != "darwin":
        raise ValueError("The server supports macOS and the Linux test environment")
    mount = next(path for path in (state, *state.parents) if os.path.ismount(path))
    info = plistlib.loads(subprocess.run(
        ["/usr/sbin/diskutil", "info", "-plist", str(mount)],
        capture_output=True, check=True, timeout=10,
    ).stdout)
    if str(info.get("FilesystemType", "")).lower() != "apfs" or not str(info.get("DeviceNode", "")).startswith("/dev/disk"):
        raise ValueError("Server state must be on a local APFS volume")
    if info.get("SolidState") is False:
        raise ValueError("Server state must be on an SSD")


@contextmanager
def lock(state, name, *, shared=False):
    import fcntl  # POSIX entry point only. Windows uses a separate state lock.
    path = ordinary(state / name)
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, "r+") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise ValueError("Expected a regular lock file")
        try:
            fcntl.flock(handle, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("Server state is in use") from error
        yield


class HealthServer(HTTPServer):
    timeout = 0.25

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(2)
        return connection, address


class HealthHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass  # The health listener has no access to player data.

    def do_GET(self):
        valid_hosts = {"127.0.0.1", f"127.0.0.1:{self.server.server_port}", "localhost",
                       f"localhost:{self.server.server_port}"}
        if self.headers.get("Host") not in valid_hosts or self.path != "/healthz":
            self.send_error(404)
            return
        try:
            with connection(self.server.config.database, read_only=True) as db:
                db.execute("SELECT id FROM profile LIMIT 1").fetchone()
            status = 200
            body = {"status": "ok", "schema": SCHEMA_VERSION}
        except (OSError, sqlite3.Error, ValueError):
            logging.warning("Health probe could not read the database")
            status = 503
            body = {"status": "unavailable"}
        data = (json.dumps(body) + "\n").encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def backup_worker(action, interval, stop):
    while not stop.is_set():
        try:
            action()
        except (OSError, ValueError, sqlite3.Error) as error:
            logging.error("Backup task %s failed (%s)", action.__name__, error)
        stop.wait(interval)


def serve(config):
    with lock(config.state, "service.lock"), connection(config.database) as db:
        db.execute("PRAGMA journal_mode=WAL")
        with HealthServer(("127.0.0.1", config.port), HealthHandler) as server:
            server.config = config
            stop = threading.Event()
            for signum in (signal.SIGINT, signal.SIGTERM):
                signal.signal(signum, lambda *_: stop.set())
            cycle = BackupCycle(config)
            actions = [cycle.snapshot_tick]
            if config.backup is not None:
                actions.append(cycle.mirror_tick)
            workers = [
                threading.Thread(target=backup_worker, args=(action, config.retry_seconds, stop),
                                 daemon=True, name=action.__name__) for action in actions
            ]
            for worker in workers:
                worker.start()
            logging.info("Reborn Server listening on 127.0.0.1:%s", server.server_port)
            try:
                while not stop.is_set():
                    server.handle_request()
            finally:
                stop.set()
                for worker in workers:
                    worker.join(timeout=2)
                    if worker.is_alive():
                        logging.warning("Backup task %s is blocked; staging data is inactive", worker.name)
                logging.info("Reborn Server stopped")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("init", "serve", "backup", "backup-now"):
        commands.add_parser(name)
    commands.add_parser("restore").add_argument("snapshot", type=Path)
    create = commands.add_parser("profile-create")
    create.add_argument("installation")
    create.add_argument("local_id", type=int)
    create.add_argument("nickname")
    for action in ("profile-show", "history"):
        commands.add_parser(action).add_argument("profile_id")
    commands.add_parser("test-receipt").add_argument("file", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        config = load_config(args.config)
        validate_volume(config.state)
        if args.action in ("init", "restore"):
            config.state.mkdir(mode=0o700, parents=True, exist_ok=True)
        if config.state.stat().st_mode & 0o077:
            raise ValueError("Server state must be private (chmod 700)")
        exclusive = args.action in ("init", "restore", "backup")
        with lock(config.state, "state.lock", shared=not exclusive):
            if args.action == "init":
                initialize(config.database)
            elif args.action == "restore":
                restore(ordinary(args.snapshot.absolute()), config.database)
                logging.info("Verified SQLite snapshot restored")
            elif args.action == "serve":
                serve(config)
            elif args.action == "backup-now":
                with connection(config.database, read_only=True):
                    path = snapshot(config.database, ordinary(config.state / "snapshots"),
                                    datetime.now(timezone.utc).date(), manual=True)
                logging.info("Manual SQLite snapshot verified")
                print(path)
            elif args.action == "backup":
                with connection(config.database, read_only=True):
                    cycle = BackupCycle(config)
                    cycle.tick()
                if config.backup is not None and not cycle.mirror_available:
                    return 2
            else:
                with connection(config.database) as db:
                    if args.action == "profile-create":
                        result = create_profile(db, args.installation, args.local_id, args.nickname)
                        logging.info("Local profile request committed")
                    elif args.action == "profile-show":
                        result = get_profile(db, args.profile_id)
                    elif args.action == "history":
                        result = profile_history(db, args.profile_id)
                    else:
                        with args.file.open("rb") as source:
                            data = source.read(16385)
                        if len(data) > 16384:
                            raise ValueError("Test receipt file exceeds 16 KiB")
                        body = json.loads(data)
                        fields = {"origin_id", "match_id", "p1", "p2", "reporter", "outcome"}
                        if not isinstance(body, dict) or body.keys() != fields:
                            raise ValueError("Invalid test receipt fields")
                        result = record_receipt(db, **body)
                        logging.info("Test receipt processed with status %s", result["status"])
                    print(json.dumps(result, ensure_ascii=False))
    except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError) as error:
        logging.error("%s", error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
