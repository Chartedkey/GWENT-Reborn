"""Integration and invariants for the isolated foundation."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import json
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, ProxyHandler, Request
from uuid import uuid4

from server import Config, load_config
from backups import BackupCycle, manifest_for, restore, snapshot
from store import DATABASE, connection, create_profile, initialize, profile_history, record_receipt

ENTRY = Path(__file__).with_name("server.py")
HTTP = build_opener(ProxyHandler({}))


def uuid():
    return str(uuid4())


class Foundation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.state = self.root / "state"
        self.state.mkdir(mode=0o700)
        self.db = self.state / DATABASE
        initialize(self.db)
        self.installation = uuid()
        self.id_a = (1 << 63) - 1
        self.id_b = 98765432101
        with connection(self.db) as db:
            self.a = create_profile(db, self.installation, self.id_a, "Ведьмак")
            self.b = create_profile(db, self.installation, self.id_b, "Witcher")

    def receipt(self, **changes):
        return {"origin_id": uuid(), "match_id": uuid(), "p1": self.a["id"], "p2": self.b["id"],
                "reporter": self.a["id"], "outcome": {"winner": "p1", "rounds": [2, 1], "reason": "completed"}} | changes

    def process(self, profile):
        with connection(self.db) as db:
            return record_receipt(db, **profile)["status"]

    def test_scoped_profile_and_identity(self):
        with connection(self.db) as db:
            other = create_profile(db, uuid(), self.id_a, self.a["nickname"])
            self.assertNotEqual(other["id"], self.a["id"])
            self.assertEqual(create_profile(db, self.installation, self.id_a, self.a["nickname"]), self.a)
            with self.assertRaisesRegex(ValueError, "already"):
                create_profile(db, self.installation, self.id_a, "Duplicate")
        receipt = self.receipt()
        self.process(receipt)
        with connection(self.db) as db:
            self.assertEqual(len(profile_history(db, self.a["id"])), 1)
            self.assertEqual(len(profile_history(db, self.b["id"])), 1)
            self.assertEqual(profile_history(db, other["id"]), [])
        with self.assertRaisesRegex(ValueError, "participant"):
            self.process(receipt | {"reporter": other["id"]})

    def test_concurrent_retries_and_conflicting_outcome(self):
        packet = self.receipt()
        with ThreadPoolExecutor(max_workers=6) as pool:
            self.assertEqual(set(pool.map(self.process, [packet] * 18)), {"pending"})
        peer = packet | {"reporter": self.b["id"]}
        self.assertEqual(self.process(peer), "agreed")
        self.assertEqual(self.process(peer), "agreed")
        with connection(self.db) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM match").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM receipt").fetchone()[0], 2)
        conflict = peer | {"outcome": {"winner": "p2", "rounds": [1, 2], "reason": "completed"}}
        self.assertEqual(self.process(conflict), "conflicted")
        self.assertEqual(self.process(peer), "conflicted")
        with self.assertRaisesRegex(ValueError, "different participants"):
            self.process(packet | {"p1": packet["p2"], "p2": packet["p1"]})

    def test_aborted_match_and_two_origins(self):
        packet = self.receipt(outcome={"winner": None, "rounds": [0, 0], "reason": "disconnect"})
        self.assertEqual(self.process(packet), "pending")
        self.assertEqual(self.process(packet | {"reporter": self.b["id"]}), "aborted")
        self.assertEqual(self.process(packet | {"origin_id": uuid()}), "pending")
        with connection(self.db) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM match").fetchone()[0], 2)

    def test_backup_copies_live_wal_and_preserves_receipts_after_restore(self):
        packet = self.receipt()
        day = date(2026, 12, 14)
        with connection(self.db) as live:
            live.execute("PRAGMA wal_autocheckpoint=0")
            self.process(packet)
            self.assertEqual(self.process(packet | {"reporter": self.b["id"]}), "agreed")
            self.assertGreater(Path(str(self.db) + "-wal").stat().st_size, 0)
            bundle = snapshot(self.db, self.state / "snapshots", day)
        self.assertEqual(bundle, snapshot(self.db, bundle.parent, day))
        self.assertEqual(manifest_for(bundle)["utc_day"], day.isoformat())
        recovered = self.root / "restored.sqlite3"
        restore(bundle, recovered)
        with connection(recovered) as db:
            self.assertEqual(profile_history(db, self.a["id"])[0]["status"], "agreed")
            self.assertEqual(db.execute("SELECT local_id FROM profile WHERE id=?", (self.a["id"],)).fetchone()[0],
                             self.id_a)
            self.assertEqual(record_receipt(db, **packet)["status"], "agreed")
            self.assertEqual(db.execute("SELECT count(*) FROM receipt").fetchone()[0], 2)
        with self.assertRaisesRegex(ValueError, "destination"):
            restore(bundle, recovered)
        with (bundle / DATABASE).open("ab") as stream:
            stream.write(b"altered")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            restore(bundle, self.root / "invalid.sqlite3")
        self.assertFalse((self.root / "invalid.sqlite3").exists())

    def test_daily_mirror_outage_restart_and_retry(self):
        destination = self.root / "nas" / "snapshots"
        config = Config(self.state, backup=destination)
        first = BackupCycle(config)
        day = date(2026, 12, 14)
        with self.assertLogs(level="WARNING"):
            first.tick(day)
        self.assertTrue(first.mirror_pending)
        local = self.state / "snapshots"
        bundle, = local.iterdir()
        local_manifest = manifest_for(bundle)
        self.assertFalse(destination.exists())
        destination.mkdir(parents=True)
        recovered = BackupCycle(config)
        recovered.tick(day)
        self.assertFalse(recovered.mirror_pending)
        self.assertEqual(manifest_for(destination / bundle.name), local_manifest)
        tomorrow = date(2026, 12, 15)
        recovered.tick(tomorrow)
        recovered.tick(tomorrow)
        self.assertEqual(len(list(local.iterdir())), 2)
        self.assertEqual(len(list(destination.iterdir())), 2)

    def test_blocked_mirror_does_not_delay_next_local_snapshot(self):
        destination = self.root / "mirror"
        destination.mkdir()
        cycle = BackupCycle(Config(self.state, backup=destination))
        entered, release = threading.Event(), threading.Event()

        def blocked(*_):
            entered.set()
            self.assertTrue(release.wait(5))

        cycle.snapshot_tick(date(2026, 12, 14))
        with patch("backups.mirror", side_effect=blocked), ThreadPoolExecutor() as pool:
            worker = pool.submit(cycle.mirror_tick)
            try:
                self.assertTrue(entered.wait(2))
                cycle.snapshot_tick(date(2026, 12, 15))
                self.assertEqual(len(list((self.state / "snapshots").glob("reborn-*"))), 2)
            finally:
                release.set()
            worker.result(timeout=5)
        cycle.mirror_tick()
        self.assertEqual(len(list(destination.glob("reborn-*"))), 2)

    def test_missing_mount_does_not_write_to_fallback(self):
        mount = self.root / "not-mounted"
        mirror = mount / "backup"
        mirror.mkdir(parents=True)
        cycle = BackupCycle(Config(self.state, backup=mirror, mount=mount))
        with self.assertLogs(level="WARNING"):
            cycle.tick(date(2026, 12, 14))
        self.assertEqual(list(mirror.iterdir()), [])
        self.assertEqual(len(list((self.state / "snapshots").iterdir())), 1)

    def test_initialization_interruption_leaves_no_active_database(self):
        target = self.root / "interrupted.sqlite3"
        with patch("store.os.link", side_effect=OSError("interrupted")), self.assertRaises(OSError):
            initialize(target)
        self.assertFalse(target.exists())
        initialize(target)
        with connection(target, read_only=True) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM profile").fetchone()[0], 0)

    def test_unknown_database_and_schema_are_rejected(self):
        foreign = self.root / "foreign.sqlite3"
        with sqlite3.connect(foreign) as db:
            db.execute("CREATE TABLE unrelated (value TEXT)")
        db.close()
        before = foreign.read_bytes()
        with self.assertRaisesRegex(ValueError, "Reborn Server database"):
            initialize(foreign)
        self.assertEqual(foreign.read_bytes(), before)
        with connection(self.db) as db:
            db.execute("PRAGMA user_version=9")
        with self.assertRaisesRegex(ValueError, "schema"):
            with connection(self.db):
                pass

    def test_config_excludes_backup_paths_that_contain_state(self):
        config = self.root / "settings.json"
        config.write_text(json.dumps({"state_dir": str(self.state), "backup_dir": str(self.root)}))
        with self.assertRaisesRegex(ValueError, "separate"):
            load_config(config)

    def test_process_health_stop_restart_and_cli_guard(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}/healthz"
        config = self.root / "config.json"
        mirror = self.root / "test-mirror"
        config.write_text(json.dumps({"state_dir": str(self.state), "port": port, "backup_retry_seconds": 1,
                                      "backup_dir": str(mirror)}))
        command = [sys.executable, "-B", str(ENTRY), "--config", str(config)]

        def invoke(*args):
            return subprocess.run(command + list(args), capture_output=True, text=True, timeout=15)

        created = None
        for boot in range(2):
            process = subprocess.Popen(command + ["serve"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                for _ in range(100):
                    if process.poll() is not None:
                        self.fail(process.stderr.read())
                    try:
                        with HTTP.open(url, timeout=1) as response:
                            self.assertEqual(json.load(response), {"status": "ok", "schema": 1})
                        break
                    except URLError:
                        time.sleep(0.1)
                else:
                    self.fail("Server failed to start")
                with self.assertRaises(HTTPError) as wrong_host:
                    HTTP.open(Request(url, headers={"Host": "example.invalid"}), timeout=1)
                self.assertEqual(wrong_host.exception.code, 404)
                self.assertEqual(invoke("init").returncode, 1)
                current = invoke("profile-show", self.a["id"])
                self.assertEqual(current.returncode, 0, current.stderr)
                self.assertEqual(json.loads(current.stdout), self.a)
                if boot == 0:
                    reply = invoke("profile-create", self.installation, "921", "Тест CLI")
                    self.assertEqual(reply.returncode, 0, reply.stderr)
                    created = json.loads(reply.stdout)
                    # Allow the live backup worker to retry after restoration
                    # of the destination, without restarting the server.
                    for _ in range(100):
                        if list((self.state / "snapshots").glob("reborn-*")):
                            break
                        time.sleep(0.1)
                    else:
                        self.fail("Server did not make its local snapshot")
                    self.assertFalse(mirror.exists())
                    mirror.mkdir()
                    for _ in range(100):
                        if list(mirror.glob("reborn-*")):
                            break
                        time.sleep(0.1)
                    else:
                        self.fail("Server did not retry its mirror")
                else:
                    reply = invoke("profile-show", created["id"])
                    self.assertEqual(reply.returncode, 0, reply.stderr)
                    self.assertEqual(json.loads(reply.stdout), created)
                with self.assertRaises(HTTPError) as private:
                    HTTP.open(url.replace("healthz", "profiles"), timeout=1)
                self.assertEqual(private.exception.code, 404)
            finally:
                process.terminate()
                _, logs = process.communicate(timeout=10)
            self.assertEqual(process.returncode, 0, logs)
            self.assertIn("Reborn Server stopped", logs)
        local, = (self.state / "snapshots").glob("reborn-*")
        remote, = mirror.glob("reborn-*")
        self.assertEqual(manifest_for(local), manifest_for(remote))
        with self.assertRaises(URLError):
            HTTP.open(url, timeout=1)


if __name__ == "__main__":
    unittest.main()
