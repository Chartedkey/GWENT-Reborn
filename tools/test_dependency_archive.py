import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from urllib.error import URLError

import dependency_archive as archive


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        self.root = Path(fixture.name).resolve()
        self.install = self.root / "Установка Windows"
        self.personal = self.root / "GWENT Reborn Archive"
        self.records = [self.item(name, group) for name, group in
                        (("shared", "common"), ("win", "windows"), ("mac", "macos"))]
        self.registry = self.root / "registry.json"
        self.registry.write_text(json.dumps({"schema": 1, "components": self.records}))

    @staticmethod
    def item(name, group):
        return {"id": name, "group": group, "file": name + ".zip", "purpose": "runtime",
                "size_bytes": len(name), "sha256": hashlib.sha256(name.encode()).hexdigest(),
                "status": "published_verified", "target_url": archive.SWITCH + "common-v1/" + name,
                "source_url": "https://upstream.example/" + name}

    def run_archive(self, command, platform="windows", opener=None):
        return archive.process(SimpleNamespace(registry=self.registry, platform=platform, full=False,
                                               root=self.install, path=self.personal, command=command),
                               report=lambda _: None, open_url=opener)

    def test_merge_and_restore_without_network(self):
        def mirror(req, **_):
            return io.BytesIO(req.full_url.rsplit("/", 1)[-1].encode())
        self.assertEqual(self.run_archive("collect", opener=mirror), 0)
        self.assertEqual(self.run_archive("collect", "macos", opener=mirror), 0)
        def offline(*_, **__):
            self.fail("valid local bytes must prevent a request")
        self.assertEqual(self.run_archive("collect", "macos", opener=offline), 0)
        self.assertEqual(len(list(self.personal.rglob("shared.zip"))), 1)
        self.assertEqual(self.run_archive("download", opener=offline), 0)
        self.assertEqual(self.run_archive("check", opener=offline), 0)
        self.assertFalse((self.install / "Profiles").exists())
        self.assertFalse(list((self.personal / "Original").iterdir()))

    def test_mirror_then_origin_and_no_replace(self):
        calls = []
        def opener(request, **_):
            calls.append(request.full_url)
            if request.full_url.startswith(archive.SWITCH):
                raise URLError("unavailable")
            return io.BytesIO(request.full_url.rsplit("/", 1)[-1].encode())
        self.assertEqual(self.run_archive("download", opener=opener), 0)
        first = self.records[0]
        self.assertEqual(calls[:2], [first["target_url"], first["source_url"]])
        target = archive.archive_file(self.personal, first)
        target.parent.mkdir(parents=True)
        target.write_bytes(b"other")
        self.assertEqual(self.run_archive("export"), 1)
        self.assertEqual(target.read_bytes(), b"other")

    def test_bad_or_interrupted_stream_and_retry(self):
        first = self.records[0]
        target = archive.local_file(self.install, first)
        with self.assertRaises(ValueError):
            archive.save(io.BytesIO(b"wrong!"), target, first["size_bytes"], first["sha256"])
        class Interrupted(io.BytesIO):
            def read(self, size):
                raise ConnectionResetError("network interrupted")
        with self.assertRaises(ConnectionResetError):
            archive.save(Interrupted(b"shared"), target, first["size_bytes"], first["sha256"])
        self.assertFalse(target.exists())
        self.assertFalse(list(target.parent.iterdir()))
        archive.save(io.BytesIO(b"shared"), target, first["size_bytes"], first["sha256"])
        self.assertEqual(target.read_bytes(), b"shared")

    def test_verified_cache_export_skips_download(self):
        for item in self.records[:2]:
            source = self.install / "Cache/Downloads" / item["file"]
            source.parent.mkdir(parents=True, exist_ok=True)
            source.write_bytes(item["id"].encode())
        def offline(*_, **__):
            self.fail("cached source should prevent a request")
        self.assertEqual(self.run_archive("collect", opener=offline), 0)

    @unittest.skipIf(os.name == "nt", "Windows rename already rejects existing targets")
    def test_fallback_publish_preserves_an_existing_file(self):
        target = self.root / "archive.zip"
        first, second = self.root / "first", self.root / "second"
        first.write_bytes(b"first")
        second.write_bytes(b"second")
        archive.publish_with_lock(first, target)
        with self.assertRaises(FileExistsError):
            archive.publish_with_lock(second, target)
        self.assertEqual(target.read_bytes(), b"first")
        self.assertEqual(second.read_bytes(), b"second")

    def test_bad_pins_and_private_only_template(self):
        for name in ("../escape", "a/b", "NUL.zip", " C:", "readme. "):
            with self.assertRaises(ValueError):
                archive.safe_name(name)
        self.assertEqual(list(archive.urls(self.item("mac-template", "macos"))), [])


if __name__ == "__main__":
    unittest.main()
