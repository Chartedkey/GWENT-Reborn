from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import storage_maintenance as e


class Interrupted(BaseException):
    pass


class StorageMaintenanceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.space = Path(temp.name).resolve()
        self.root = self.space / "Действующая игра"
        self.root.mkdir()
        registry = patch.object(e, "read_windows_player", return_value={})
        registry.start()
        self.addCleanup(registry.stop)
        self.write_prefs_mock = patch.object(e, "write_windows_player")
        self.write_prefs_mock.start()
        self.addCleanup(self.write_prefs_mock.stop)
        db_path = self.root / e.DB
        db_path.parent.mkdir(parents=True)
        self.db = sqlite3.connect(db_path)
        self.addCleanup(self.db.close)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT, ore INTEGER);
            CREATE TABLE decks(owner INTEGER, name TEXT); CREATE TABLE collection(owner INTEGER, card INTEGER);
            INSERT INTO users VALUES(17,'Tester',44);
            INSERT INTO decks VALUES(17,'Monsters'); INSERT INTO collection VALUES(17,301);""")
        self.db.commit()
        self.put("Profiles/profile.json", '{"id":17,"username":"Tester"}')
        self.put("Profiles/profiles.json", '[{"id":17,"username":"Tester"}]')
        self.put("Profiles/History/ByProfile/17/match.json", '{"mode":"casual"}')
        self.put("Settings/Launcher.json", '{"Difficulty":2}')
        self.put("Settings/AI/Windows/env", "export GWENT_AI_THINK_MS=15000\n")
        self.put("Settings/AI/Windows/env.registered", "export GWENT_AI_THINK_MS=20000\n")
        self.put(e.rival_history("windows"), '{"schema":1,"games":[{"result":"win"}]}')
        self.put("Game/Client/UserData/MelonPreferences.cfg", "volume = 0.3")
        self.put("Original/Archives/client.zip", "original fixture")
        self.put("Profiles/ServerData/Data_definitions/generated.json", "{}")

    def put(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data, encoding="utf-8")
        return path

    def ore(self):
        with closing(sqlite3.connect(self.root / e.DB)) as db:
            return db.execute("SELECT ore FROM users WHERE id=17").fetchone()[0]

    def test_backup_copies_committed_wal_and_restores_as_a_single_generation(self):
        self.assertTrue((self.root / (e.DB + "-wal")).is_file())
        archive = self.space / "backup.zip"
        e.backup(self.root, archive, "windows")
        with ZipFile(archive) as handle:
            manifest = json.loads(handle.read("manifest.json"))
            self.assertEqual(manifest["profile_ids"], [17])
            self.assertNotIn(e.DB + "-wal", handle.namelist())
            self.assertNotIn("Original/Archives/client.zip", handle.namelist())
        self.db.execute("UPDATE users SET ore=99")
        self.db.commit()
        self.db.close()
        self.put("Profiles/History/ByProfile/17/match.json", '{"mode":"practice"}')
        self.put("Settings/Launcher.json", '{"Difficulty":1}')
        self.put("Settings/AI/Windows/env.registered", "export GWENT_AI_THINK_MS=5000\n")
        self.put(e.rival_history("windows"), '{"schema":1,"games":[]}')
        previous = e.restore(self.root, archive, "windows")
        self.assertTrue(previous.is_file())
        self.assertEqual(self.ore(), 44)
        with closing(sqlite3.connect(self.root / e.DB)) as db:
            self.assertEqual(db.execute("SELECT * FROM decks").fetchall(), [(17,"Monsters")])
            self.assertEqual(db.execute("SELECT * FROM collection").fetchall(), [(17,301)])
        self.assertEqual((self.root / "Profiles/History/ByProfile/17/match.json").read_text(), '{"mode":"casual"}')
        self.assertEqual((self.root / "Profiles/ServerData/Data_definitions/generated.json").read_text(), "{}")
        self.assertEqual((self.root / "Settings/Launcher.json").read_text(), '{"Difficulty":2}')
        self.assertEqual((self.root / "Settings/AI/Windows/env.registered").read_text(),
                         "export GWENT_AI_THINK_MS=20000\n")
        self.assertEqual(json.loads((self.root / e.rival_history("windows")).read_bytes())["games"],
                         [{"result":"win"}])

    def test_interruption_rolls_back_before_a_new_session(self):
        archive = self.space / "backup.zip"
        e.backup(self.root, archive, "windows")
        self.db.execute("UPDATE users SET ore=99")
        self.db.commit()
        self.db.close()
        def fail():
            raise Interrupted()
        with self.assertRaises(Interrupted):
            e.restore(self.root, archive, "windows", fail)
        self.assertTrue((self.root / e.TX / "pending.json").is_file())
        e.recover(self.root, "windows")
        e.recover(self.root, "windows")
        self.assertEqual(self.ore(), 99)

    def test_bad_zip_and_bad_profile_ids_have_no_effect(self):
        archive = self.space / "backup.zip"
        e.backup(self.root, archive, "windows")
        for alteration in ("wrong-hash", "invalid-selection"):
            bad = self.space / (alteration + ".zip")
            with ZipFile(archive) as good, ZipFile(bad, "w") as out:
                files = {name: good.read(name) for name in good.namelist()}
                name = "Profiles/profile.json"
                files[name] = b'{"id":99,"username":"Tester"}'
                if alteration == "invalid-selection":
                    manifest = json.loads(files["manifest.json"])
                    manifest["files"][name] = {"size": len(files[name]), "sha256": e.hashlib.sha256(files[name]).hexdigest()}
                    files["manifest.json"] = json.dumps(manifest)
                for name, value in files.items():
                    out.writestr(name, value)
            with self.assertRaises(ValueError):
                e.restore(self.root, bad, "windows")
            self.assertEqual(self.ore(), 44)
            self.assertFalse((self.root / e.TX).exists())

    def fixture_program(self, name):
        candidate = self.space / name
        core = candidate / "Core/Windows/0.3.3-test.6"
        core.mkdir(parents=True)
        (candidate / "GWENT Reborn.exe").write_bytes(b"fixture")
        for file in ("GWENT-Reborn.exe", "GWENT-Reborn.dll", "Core.dll"):
            (core / file).write_text(file)
        (core / "REBORN-VERSION").write_text("0.3.3-test.6")
        receipt = core / "SHA256SUMS"
        receipt.write_text("".join(f"{e.sha(path)}  {path.name}\n" for path in sorted(core.iterdir())))
        (candidate / e.CORE_FILE).write_text("0.3.3-test.6\n" + e.sha(receipt) + "\n")
        return candidate

    def test_cleanup_refuses_data_and_preserves_active_installation(self):
        self.assertFalse(e.classify(self.root, self.root, "windows")["safe"])
        personal = self.space / "GWENT Reborn Archive"
        personal.mkdir()
        self.assertFalse(e.classify(self.root, personal, "windows")["safe"])
        candidate = self.fixture_program("старый клиент")
        data = candidate / "Original/client.zip"
        data.parent.mkdir()
        data.write_bytes(b"unique")
        self.assertFalse(e.classify(self.root, candidate, "windows")["safe"])
        with self.assertRaises(ValueError):
            e.quarantine(self.root, candidate, "windows")
        self.assertEqual(data.read_bytes(), b"unique")

    def test_quarantine_is_reversible_and_never_overwrites(self):
        candidate = self.fixture_program("копия программы")
        self.assertTrue(e.classify(self.root, candidate, "windows")["safe"])
        self.assertTrue(candidate.exists())  # Declining after inspection does nothing.
        key = e.quarantine(self.root, candidate, "windows")
        self.assertFalse(candidate.exists())
        self.assertEqual(e.quarantined(self.root)[0]["id"], key)
        candidate.mkdir()
        with self.assertRaises(ValueError):
            e.undo_quarantine(self.root, key)
        candidate.rmdir()
        e.undo_quarantine(self.root, key)
        self.assertTrue(candidate.is_dir())

    def test_mac_playerprefs_only_and_migration_decision(self):
        data = self.put("Runtime/macOS/Prefixes/DXVK/user.reg",
                        'WINE REGISTRY Version 2\n[Software\\\\CDProjektRED\\\\Gwent] 10\n"volume"=dword:00000004\n\n[Other] 10\n"x"=dword:00000005\n')
        configured = self.put("Settings/Launcher.json", '{"legacyDecision":"original","difficulty":"hard"}')
        archive = self.space / "mac.zip"
        self.db.close()
        e.backup(self.root, archive, "macos")
        with ZipFile(archive) as handle:
            self.assertNotIn(data.relative_to(self.root).as_posix(), handle.namelist())
        configured.write_text('{"legacyDecision":"keep","difficulty":"easy"}')
        data.write_text(data.read_text().replace("00000004", "00000006").replace("00000005", "00000009"))
        e.restore(self.root, archive, "macos")
        self.assertIn("00000004", data.read_text())
        self.assertIn("00000009", data.read_text())
        self.assertEqual(json.loads(configured.read_text()), {"legacyDecision":"keep","difficulty":"hard"})


if __name__ == "__main__":
    unittest.main()
