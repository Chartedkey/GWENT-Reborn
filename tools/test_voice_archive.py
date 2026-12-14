"""Private voice archive regressions using one generated tone and synthetic ZIPs."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from zipfile import ZipFile

from voice_archive import IMPORT_FIELDS, encoded_csv, import_mp3, inventory, verify_zip


@unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg is required for MP3 validation")
class VoiceArchiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mp3 = subprocess.check_output(
            ["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "sine=duration=0.2",
             "-c:a", "libmp3lame", "-f", "mp3", "pipe:1"]
        )

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.folder = Path(work.name)
        self.root = self.folder / "store"

    def index(self, key, member, payload):
        return dict(language="ru", category="card", key=key, member=member, bytes=len(payload),
                    sha256=hashlib.sha256(payload).hexdigest(), source="test-export")

    def archive(self, rows, payloads):
        path = self.folder / "source.zip"
        with ZipFile(path, "w") as archive:
            archive.writestr("IMPORT.csv", encoded_csv(rows, IMPORT_FIELDS))
            for name, payload in payloads.items():
                archive.writestr(name, payload)
        return path

    def import_quietly(self, source):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return import_mp3(self.root, source, "ffmpeg")

    def test_partial_run_resumes_and_deduplicates(self):
        names = {"one": "audio/one.mp3", "two": "audio/two.mp3"}
        rows = [self.index(key, name, self.mp3) for key, name in names.items()]
        source = self.archive(rows, {names["one"]: self.mp3})
        self.assertEqual(self.import_quietly(source), 1)
        self.assertEqual(len(inventory(self.root)), 1)
        self.archive(rows, {name: self.mp3 for name in names.values()})
        self.assertEqual(self.import_quietly(source), 0)
        self.assertEqual(self.import_quietly(source), 0)
        self.assertEqual(len(inventory(self.root)), 2)
        objects = list(self.root.glob("MP3/objects/*.mp3"))
        self.assertEqual(len(objects), 1)
        self.assertEqual(objects[0].read_bytes(), self.mp3)

    def test_rejects_bad_decode_checksum_and_path(self):
        invalid = b"not an MP3"
        rows = [self.index("invalid", "invalid.mp3", invalid),
                self.index("checksum", "checksum.mp3", self.mp3),
                self.index("unsafe", "../unsafe.mp3", self.mp3)]
        source = self.archive(rows, {"invalid.mp3": invalid,
                                     "checksum.mp3": bytes(len(self.mp3)),
                                     "../unsafe.mp3": self.mp3})
        self.assertEqual(self.import_quietly(source), 3)
        self.assertEqual(inventory(self.root), {})
        self.assertEqual(list(self.root.glob("MP3/objects/*.mp3")), [])

    def test_conflicting_recording_never_overwrites(self):
        name = "voice.mp3"
        initial = self.archive([self.index("same", name, self.mp3)], {name: self.mp3})
        self.assertEqual(self.import_quietly(initial), 0)
        original = inventory(self.root)
        replacement = self.mp3 + b"\0"
        self.archive([self.index("same", name, replacement)], {name: replacement})
        self.assertEqual(self.import_quietly(initial), 1)
        self.assertEqual(inventory(self.root), original)


class VerifyVoiceArchiveTests(unittest.TestCase):
    def test_rejects_changed_archive_member(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "backup.zip"
            with ZipFile(path, "w") as archive:
                archive.writestr("Registry/index.csv", "changed")
                archive.writestr("SHA256SUMS", f"{hashlib.sha256(b'original').hexdigest()}  Registry/index.csv\n")
            with self.assertRaisesRegex(ValueError, "Checksum mismatch"):
                verify_zip(path)


if __name__ == "__main__":
    unittest.main()
