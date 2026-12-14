"""Portable pilot delivery and diagnostics with synthetic audio bytes."""
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, os.environ.get("REBORN_VOICE_TOOLS", str(Path(__file__).parent)))

import diagnostic_export
import voice_pilot


class VoicePilotTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.module = self.root / "program.dll"
        self.module.write_bytes(b"fixture dll")
        self.pack = self.root / "private.zip"
        payload = {name: name.encode() for name in voice_pilot.AUDIO}
        pins = {name: (len(data), hashlib.sha256(data).hexdigest()) for name, data in payload.items()}
        replacement = patch.object(voice_pilot, "AUDIO", pins)
        replacement.start()
        self.addCleanup(replacement.stop)
        payload["SHA256SUMS"] = "".join(f"{digest}  {name}\n" for name, (_, digest) in pins.items()).encode()
        with ZipFile(self.pack, "w") as archive:
            for name, data in payload.items():
                archive.writestr(name, data)

    def test_import_stage_and_recover_all_modes(self):
        dll, directory = voice_pilot.targets(self.root)
        voice_pilot.attach(self.root, self.module, "disabled")
        self.assertFalse(dll.exists())
        self.assertFalse(directory.exists())
        voice_pilot.import_pack(self.root, self.pack)
        voice_pilot.import_pack(self.root, self.pack)
        for mode in ("en-wem", "ru-pcm"):
            with voice_pilot.session(self.root, self.module, mode):
                self.assertEqual(dll.parent.name, "Plugins")
                self.assertEqual(dll.read_bytes(), self.module.read_bytes())
                self.assertEqual((directory / "MODE").read_text().strip(), mode)
            self.assertFalse(voice_pilot.needs_cleanup(self.root))
        voice_pilot.attach(self.root, self.module, "ru-pcm")
        voice_pilot.attach(self.root, self.module, "disabled")
        self.assertFalse(voice_pilot.needs_cleanup(self.root))
        self.assertTrue((self.root / "Dependencies" / voice_pilot.NAME).is_dir())
        self.assertFalse((dll.parent.parent / "Mods").exists())

    def test_refuses_missing_invalid_or_unowned_files(self):
        dll, directory = voice_pilot.targets(self.root)
        with self.assertRaises(FileNotFoundError):
            voice_pilot.attach(self.root, self.module, "en-wem")
        self.assertFalse(voice_pilot.needs_cleanup(self.root))
        with ZipFile(self.pack, "a") as archive:
            archive.writestr("../foreign", "bad")
        with self.assertRaises(ValueError):
            voice_pilot.import_pack(self.root, self.pack)
        dll.parent.mkdir(parents=True)
        dll.write_bytes(b"unowned")
        with self.assertRaises(ValueError):
            voice_pilot.cleanup(self.root, self.module)
        self.assertEqual(dll.read_bytes(), b"unowned")
        self.assertFalse(directory.exists())

    def test_export_preserves_post_and_finish_without_free_text(self):
        path = self.root / "Game/Client/MelonLoader/Latest.log"
        path.parent.mkdir(parents=True)
        template = "[20:00:00.001] [RebornVoice_C.1] [Voice C.1] "
        fields = "request=1 key=CIRI_CIRILLA_01040512 source=ru_pcm codec=1 event=777 playing_id=42"
        path.write_text(template + "post " + fields + " result=accepted token=SECRET\n"
                        + template + "finished " + fields + " secret=SECRET\n", encoding="utf-8")
        for platform in ("Windows", "macOS"):
            result = diagnostic_export.export(self.root, platform, "0.3.3-test.26", now=datetime.now(timezone.utc))
            with ZipFile(result) as exported:
                combined = "".join(exported.read(name).decode() for name in exported.namelist() if name.endswith(".log"))
            for entry in ("event=post", "event=finished", "playing_id=42", "result=accepted",
                          "key=CIRI_CIRILLA_01040512", "voice_source=ru_pcm", "codec=1", "wwise_event=777"):
                self.assertIn(entry, combined)
            self.assertNotIn("SECRET", combined)


if __name__ == "__main__":
    unittest.main()
