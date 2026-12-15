from datetime import datetime, timedelta, timezone
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile


MODULE = Path(os.environ.get("REBORN_DIAGNOSTIC_MODULE", Path(__file__).with_name("diagnostic_export.py")))
SPEC = importlib.util.spec_from_file_location("diagnostic_export", MODULE)
diagnostics = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(diagnostics)
TIME = datetime(2026, 12, 14, tzinfo=timezone.utc)
ID = "9addd1c7-ec07-4c36-9db7-e0bbc979c425"
SECRET = "NEVER-EXPORT-example-private-payload"


class ExportTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="reborn diagnostic тест ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    def create(self, target, content):
        path = self.root / target
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def snapshot(self, platform, version):
        archive = diagnostics.export(self.root, platform, version, now=TIME)
        self.assertEqual(archive.parent, self.root / "Cache/DiagnosticExports")
        self.assertRegex(archive.name, diagnostics.EXPORT_NAME)
        with ZipFile(archive) as package:
            self.assertIsNone(package.testzip())
            manifest = json.loads(package.read("manifest.json"))
            payload = "".join(package.read(item["name"]).decode() for item in manifest["files"])
        self.assertEqual(manifest["version"], version)
        self.assertEqual(manifest["platform"], platform)
        self.assertEqual(manifest["collected_at"], TIME.isoformat())
        self.assertNotIn(SECRET, payload + json.dumps(manifest))
        self.assertNotIn("Bearer", payload)
        self.assertNotIn("PRIVATE KEY", payload)
        return archive, manifest, payload

    def test_pre_match_without_melon_log(self):
        self.create("Logs/macOS/Sessions/lan/lan-client.log",
                    f"2026-12-15T18:24:16.0000000Z [Casual] poll_menu\n[Casual] poll_transport\n"
                    f"[Casual] poll_error /{SECRET}/control\n")
        _, _, data = self.snapshot("macOS", "0.1.8-test.24")
        self.assertIn("source=casual event=poll_menu", data)
        self.assertIn("source=casual event=poll_transport", data)
        self.assertNotIn("poll_error", data)

    def test_casual_events_are_enumerated(self):
        self.create("Game/Client/MelonLoader/Latest.log",
                    f"[12:01:02.000] [GwentAI] [Casual] ui_hooks_ok\n[Casual] {SECRET}\n"
                    f"[Casual] peer_busy token={SECRET}\n[Reborn LAN Core] [Casual] peer_offline\n")
        for platform in ("macOS", "Windows"):
            _, _, data = self.snapshot(platform, "0.3.3-test.29")
            self.assertIn("source=casual event=ui_hooks_ok", data)
            self.assertIn("source=casual event=peer_offline", data)
            self.assertNotIn("peer_busy", data)

    def test_windows_while_log_is_open(self):
        self.create("Logs/Windows/lan-client.log.1",
                    f"2026-12-13T21:24:11.456Z match={ID} execute_begin action=404 sender=2 "
                    f"target=0 paused=False password={SECRET}\n")
        worker = self.create("Logs/Windows/logs/worker-1.log", f"22:13:04 ERROR Worker failed {SECRET}\n")
        self.create("Logs/Windows/logs/relay.log", f"22:14:04 INFO connection closed bearer {SECRET}\n")
        self.create("Logs/Windows/logs/server.log", "22:14:04 INFO Server ready")
        self.create("Game/Client/MelonLoader/Latest.log", f"[22:03:04.007] MelonLoader initialized {SECRET}\n")
        self.create("Profiles/ServerData/gwent.db", SECRET)
        self.create("Settings/LAN/Hosts/fake.key", SECRET)
        self.create("Logs/Windows/private.pem", "-----BEGIN PRIVATE KEY-----\n" + SECRET)
        before = worker.read_bytes()
        with worker.open("a", encoding="utf-8") as active:
            _, manifest, payload = self.snapshot("Windows", "0.3.3-test.24")
            self.assertFalse(active.closed)
        self.assertEqual(worker.read_bytes(), before)
        self.assertEqual(len(manifest["files"]), 5)
        for expected in ("event=execute_begin", "action=404", "sender=2", "paused=False",
                         "worker-1", "source=melonloader", "source=relay"):
            self.assertIn(expected, payload)

    def test_mac_sessions_and_rotated_logs(self):
        self.create("Logs/macOS/Sessions/20261213-220000-play/session.log",
                    f"2026-12-13 22:03:04 macOS runtime started {SECRET}")
        self.create("Logs/macOS/Sessions/20261213-220000-play/lan-client.log",
                    f"2026-12-13T22:03:04Z match={ID} send_begin action=404 local=2 "
                    f"targetPlayer=1 file={SECRET}\n")
        self.create("Logs/macOS/lan-game.log.1",
                    f"2026-12-13T22:03:04Z match={ID} role=host player=P2 stage=action_forward "
                    f"action=404 seq=8 out=12 to=P1 stamp=2 token={SECRET}\n")
        outside = self.create(f"{SECRET}.log", "ERROR This is outside approved sources")
        try:
            (self.root / "Logs/macOS/linked.log").symlink_to(outside)
        except OSError:
            pass
        _, manifest, payload = self.snapshot("macOS", "0.1.8-test.19")
        self.assertEqual(len(manifest["files"]), 3)
        self.assertIn("event=send_begin action=404 local=2 targetPlayer=1", payload)
        self.assertIn("event=action_forward action=404 seq=8 out=12 to=P1 stamp=2", payload)
        self.assertNotIn("outside", payload)

    def test_empty_export_and_retention(self):
        previous, manifest, _ = self.snapshot("macOS", "0.1.8-test.19")
        self.assertEqual(manifest["files"], [])
        expired = (TIME - timedelta(days=8)).timestamp()
        os.utime(previous, (expired, expired))
        unrelated = self.create("Cache/DiagnosticExports/manual.zip", SECRET)
        source = self.create("Logs/old.log", "game terminated")
        for path in (unrelated, source):
            os.utime(path, (expired, expired))
        fresh, manifest, _ = self.snapshot("macOS", "0.1.8-test.19")
        self.assertFalse(previous.exists())
        self.assertTrue(fresh.exists())
        self.assertTrue(unrelated.exists())
        self.assertTrue(source.exists())
        self.assertEqual(len(manifest["files"]), 1)


if __name__ == "__main__":
    unittest.main()
