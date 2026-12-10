"""Profile migration and writer handoff with independent SQLite fixtures."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from app import migration
import portable


class MigrationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="Перенос C2 ")
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        target = root / "portable"
        target.mkdir()
        self.storage = portable.Storage(target)
        layout = self.storage.path("Core/macOS/layout.json")
        layout.parent.mkdir(parents=True)
        self.storage.write_json(layout, portable.LAYOUT)
        self.storage.initialize()
        self.source = root / "Mac-0A-2"
        runtime = self.source / "gwent-ai/.runtime"
        data = runtime / "server-data"
        data.mkdir(parents=True)
        self.db = data / "gwent.db"
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript("CREATE TABLE users (id INTEGER PRIMARY KEY); INSERT INTO users VALUES (29);"
                             "CREATE TABLE decks (id INTEGER, name TEXT); INSERT INTO decks VALUES (29,'fixture');")
            db.commit()
        (runtime / "profile.json").write_text('{"id":29}')
        history = self.source / "gwent-ai/data/human-games/profiles/29"
        history.mkdir(parents=True)
        (history / "match.json").write_text('{"profile_id":29}')
        self.defaults = {"tier": 3, "receiveTestBuilds": True, "unknown": "ignored"}

    def test_import_guard_and_preserved_ids(self):
        original = self.db.read_bytes()
        migration.migrate(self.storage, self.source, self.defaults)
        self.assertTrue(self.source.is_file())
        with self.assertRaises((ValueError, OSError)):
            with migration.lock_legacy(self.source):
                self.fail("Legacy path accepted a writer")
        record = migration.journal(self.storage)
        backup, _ = migration.slots(self.storage, self.source, record)
        self.assertEqual((backup / self.db.relative_to(self.source)).read_bytes(), original)
        with migration.authority(self.storage, self.source):
            with self.assertRaises(ValueError):
                with migration.lock_legacy(backup):
                    self.fail("Retired path acquired the legacy lock")
        db = self.storage.path("Profiles/ServerData/gwent.db")
        with closing(sqlite3.connect(db)) as opened:
            self.assertEqual(opened.execute("SELECT id FROM users").fetchall(), [(29,)])
            self.assertEqual(opened.execute("SELECT * FROM decks").fetchall(), [(29, "fixture")])
        self.assertTrue(self.storage.path("Profiles/History/ByProfile/29/match.json").is_file())
        self.assertIn('"tier": 3', self.storage.path("Settings/Launcher.json").read_text())
        self.source.unlink()
        with self.assertRaises(ValueError):
            migration.require_authority(self.storage, self.source)

    def test_interruption_before_atomic_handoff(self):
        with patch.object(migration.Transaction, "exchange", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                migration.migrate(self.storage, self.source, self.defaults)
        self.assertTrue(self.source.is_dir())
        with self.assertRaises(ValueError):
            migration.require_authority(self.storage, self.source)
        migration.migrate(self.storage, self.source, self.defaults)
        migration.require_authority(self.storage, self.source)

    def test_live_writer_and_existing_database_block_migration(self):
        with migration.lock_legacy(self.source):
            with self.assertRaises(ValueError):
                migration.migrate(self.storage, self.source, self.defaults)
        self.storage.path("Profiles/ServerData/gwent.db").write_bytes(b"existing progress")
        with self.assertRaises(ValueError):
            migration.migrate(self.storage, self.source, self.defaults)
        self.assertTrue(self.source.is_dir())
        self.assertIsNone(migration.journal(self.storage))
        self.assertEqual(self.storage.path("Profiles/ServerData/gwent.db").read_bytes(), b"existing progress")

    def test_import_preserves_committed_wal(self):
        with closing(sqlite3.connect(self.db)) as original:
            self.assertEqual(original.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
            original.execute("PRAGMA wal_autocheckpoint=0")
            original.execute("INSERT INTO decks VALUES (29,'after checkpoint')")
            original.commit()
            self.assertTrue(self.db.with_name("gwent.db-wal").is_file())
            captured = self.source.parent / "readable fixture"
            import shutil
            shutil.copytree(self.source, captured)
        migration.migrate(self.storage, captured, self.defaults)
        with closing(sqlite3.connect(self.storage.path("Profiles/ServerData/gwent.db"))) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM decks").fetchone(), (2,))
