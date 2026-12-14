"""Profile adoption exercises isolated SQLite stores and the shipped profile catalog."""
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

if path := os.environ.get("REBORN_UNIFIED_TOOLS"):
    sys.path.insert(0, path)

import unified_profiles as migration
import local_profiles
import storage_maintenance


def data(currency, card, definition):
    return {"ore": currency, "xp": 800, "level": 7,
            "cards": [{"id": card, "card_definition": {"id": definition}, "state": "New"}],
            "decks": [{"id": 1, "name": f"Deck {card}", "is_current": True,
                       "user_cards": [{"id": card, "card_definition": None}]}]}


class ProfileMigration(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="Unified Данные ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.offline = migration.database(self.root, "offline")
        self.lan = migration.database(self.root, "lan")
        self.create(self.offline, 101, "Геральт", data(99999, 22, 4000))
        self.create(self.lan, 202, "Геральт", data(200, 19, 4000))
        self.receipt = self.lan.parent.parent / "Matches.sqlite3"
        with migration.connect(self.receipt) as db, db:
            db.executescript("CREATE TABLE receipts (match_id TEXT); INSERT INTO receipts VALUES ('old-match');")
        self.receipts = self.receipt.read_bytes()
        for mode, uid in (("offline", 101), ("lan", 202)):
            directory = self.root / migration.SOURCES[mode] / "History/ByProfile" / str(uid)
            migration.atomic_json(directory / "game.json", {"profile_id": uid, "mode": mode})
        (self.lan.parent / "arena_202.json").write_text('{"deck":1}')

    def create(self, path, uid, name, state):
        with migration.connect(path) as db, db:
            migration.barrier(db, False)
            db.execute("INSERT INTO users (id, username, created_date, data) VALUES (?,?,?,?)",
                       (uid, name, "synthetic", json.dumps(state)))

    def catalog(self):
        if os.environ.get("REBORN_UNIFIED_TOOLS"):
            return local_profiles.catalog(self.root / "Profiles")
        # In source the portable path replacement is performed at packaging time.
        return migration.users(self.offline)

    def test_inventory_and_decline_leave_both_databases_unchanged(self):
        previous = self.offline.read_bytes(), self.lan.read_bytes()
        inventory = migration.inventory(self.root)
        self.assertEqual([("offline", 101), ("lan", 202)],
                         [(item["source"], item["id"]) for item in inventory["profiles"]])
        with self.assertRaisesRegex(ValueError, "before connecting"):
            migration.require_lan(self.root)
        self.assertEqual(previous, (self.offline.read_bytes(), self.lan.read_bytes()))
        self.assertFalse((self.root / "Backups").exists())

    def test_offline_primary_preserves_progress_and_optional_lan_content(self):
        plan = migration.migrate(self.root, "offline", 101, "lan", 202, decks=True, history=True)
        migration.require_lan(self.root)
        self.assertEqual(migration.users(self.offline), [(101, "Геральт")])
        if os.environ.get("REBORN_UNIFIED_TOOLS"):
            self.assertEqual(self.catalog()["active_id"], 101)
        selected = migration.player(self.offline, 101)
        self.assertEqual((selected["ore"], selected["xp"], selected["level"]), (99999, 800, 7))
        self.assertEqual(selected["cards"], data(99999, 22, 4000)["cards"])
        first, imported = selected["decks"]
        self.assertEqual(first["id"], 1)
        self.assertNotEqual(first["id"], imported["id"])
        self.assertEqual(imported["user_cards"][0]["id"], 22)
        self.assertEqual(plan["identity_map"][1]["active_store_id"], 101)
        report, = (self.root / "Profiles/History/ByProfile/101").glob("import-*.json")
        self.assertEqual(json.loads(report.read_bytes())["imported_profile_id"], 202)
        self.assertEqual(self.receipt.read_bytes(), self.receipts)
        with migration.connect(self.lan) as db:
            for statement in ("DELETE FROM users", "UPDATE users SET username='changed'",
                              "INSERT INTO users (id,username,created_date) VALUES (700,'other','synthetic')"):
                with self.assertRaisesRegex(sqlite3.IntegrityError, "unified"):
                    db.execute(statement)
        # An application rollback can still write legitimate Offline progress to the same database.
        with migration.connect(self.offline) as db, db:
            db.execute("UPDATE users SET avatar_image_id='new' WHERE id=101")
        with self.assertRaisesRegex(ValueError, "already"):
            migration.migrate(self.root, "lan", 202)

    def test_lan_primary_and_wal_snapshot_with_postcommit_recovery(self):
        with migration.connect(self.lan) as db:
            self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
            db.execute("UPDATE users SET data=?", (json.dumps(data(210, 19, 4000)),))
            db.commit()
            self.assertTrue(Path(str(self.lan) + "-wal").stat().st_size)
            with self.assertRaises(InterruptedError):
                migration.migrate(self.root, "lan", 202, interrupt=self.fail_at("committed"))
            self.assertTrue(migration.migration_id(self.offline))
            with migration.connect(self.offline) as frozen:
                with self.assertRaises(sqlite3.IntegrityError):
                    frozen.execute("UPDATE users SET username='Diverged'")
            migration.recover(self.root)
            migration.recover(self.root)
        self.assertEqual(migration.users(self.offline), [(202, "Геральт")])
        self.assertEqual(migration.player(self.offline, 202)["ore"], 210)
        self.assertTrue((self.root / "Profiles/History/ByProfile/202/game.json").exists())
        self.assertTrue((self.offline.parent / "arena_202.json").exists())
        self.assertEqual(self.receipt.read_bytes(), self.receipts)
        backup, = (self.root / "Backups/UnifiedProfiles").iterdir()
        self.assertEqual(migration.player(backup / "lan/gwent.db", 202)["ore"], 210)
        manifest = json.loads((backup / "plan.json").read_bytes())
        for name, checksum in manifest["snapshot_sha256"].items():
            self.assertEqual(migration.sha(backup / name), checksum)

    def test_precommit_interruption_preserves_state_and_unfreezes_legacy(self):
        with self.assertRaises(InterruptedError):
            migration.migrate(self.root, "lan", 202, interrupt=self.fail_at("frozen"))
        migration.recover(self.root)
        self.assertEqual(migration.player(self.offline, 101)["ore"], 99999)
        self.assertEqual(migration.player(self.lan, 202)["ore"], 200)
        with migration.connect(self.lan) as db, db:
            db.execute("UPDATE users SET avatar_image_id='old-app'")
        self.assertFalse(migration.inventory(self.root)["migrated"])
        self.assertEqual(self.receipt.read_bytes(), self.receipts)

    def test_storage_restore_protects_completed_migration(self):
        platform = "macos" if sys.platform == "darwin" else "windows"
        previous = self.root / "Backups/previous.zip"
        current = self.root / "Backups/current.zip"
        storage_maintenance.backup(self.root, previous, platform)
        migration.migrate(self.root, "offline", 101)
        storage_maintenance.backup(self.root, current, platform)
        with self.assertRaisesRegex(ValueError, "predates"):
            storage_maintenance.restore(self.root, previous, platform)
        storage_maintenance.restore(self.root, current, platform)
        self.assertEqual(self.receipt.read_bytes(), self.receipts)
        self.assertTrue(migration.inventory(self.root)["migrated"])

    def test_missing_secondary_cards_skip_the_entire_deck(self):
        main = data(99999, 22, 4000)
        extra = data(200, 19, 4980)
        self.assertEqual(migration.import_decks(main, extra, 101), {"imported": [], "skipped": ["Deck 19"]})
        self.assertEqual(main, data(99999, 22, 4000))

    def test_single_offline_adoption_requires_no_migration(self):
        self.lan.unlink()
        migration.require_lan(self.root)
        self.assertFalse(migration.inventory(self.root)["migrated"])
        self.assertEqual(migration.users(self.offline), [(101, "Геральт")])
        self.assertEqual(migration.users(self.lan), [])
        with migration.connect(self.lan) as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO users (id,username,created_date) VALUES (9,'legacy','synthetic')")

    @staticmethod
    def fail_at(stage):
        def interrupt(current):
            if current == stage:
                raise InterruptedError(current)
        return interrupt


def seed_launcher_fixture(root):
    for source, uid in (("offline", 101), ("lan", 202)):
        path = migration.database(root, source)
        if path.exists():
            raise ValueError(f"Launcher fixture would overwrite a database: {path}")
        with migration.connect(path) as db, db:
            migration.barrier(db, False)
            db.execute("INSERT INTO users (id, username, created_date, data) VALUES (?,?,?,?)",
                       (uid, "Геральт", "synthetic", json.dumps(data(uid, 22, 4000))))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--seed-launcher":
        seed_launcher_fixture(Path(sys.argv[2]).resolve(strict=True))
    else:
        unittest.main()
