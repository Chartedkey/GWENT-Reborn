import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import portable


class PortableTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="Гвинт test ")
        self.addCleanup(temporary.cleanup)
        self.storage = portable.Storage(Path(temporary.name).resolve())
        marker = self.storage.path("Core/macOS/layout.json")
        marker.parent.mkdir(parents=True)
        marker.write_text(json.dumps(portable.LAYOUT))
        self.storage.initialize()

    def test_paths_and_symlink_validation(self):
        storage = self.storage
        storage.ai.mkdir()
        storage.client.mkdir()
        storage.bind(create=True)
        storage.bind()
        link = storage.ai / ".runtime/wine"
        self.assertEqual(link.resolve(), storage.path("Runtime/macOS/Prefixes/DXVK"))
        link.unlink()
        link.symlink_to(storage.path("Runtime/macOS/Prefixes/DXMT"))
        with self.assertRaises(ValueError):
            storage.bind()
        with self.assertRaises(ValueError):
            storage.path("Game/../Settings")

    def test_import_digest_and_size(self):
        storage = self.storage
        source = storage.path("Cache/input")
        target = storage.path("Original/Archives/input")
        source.write_bytes(b"correct")
        digest = hashlib.sha256(b"correct").hexdigest()
        with self.assertRaises(ValueError):
            storage.persist(source, target, digest, 1)
        self.assertFalse(target.exists())
        with self.assertRaises(ValueError):
            storage.persist(source, target, "0" * 64, 7)
        self.assertFalse(target.exists())
        storage.persist(source, target, digest, 7)
        self.assertEqual(target.read_bytes(), b"correct")
        source.write_bytes(b"badfile")
        with self.assertRaises(ValueError):
            storage.persist(source, target, digest, 7)
        source.write_bytes(b"correct")
        target.write_bytes(b"tamper!")
        with self.assertRaises(ValueError):
            storage.persist(source, target, digest, 7)
        self.assertEqual(target.read_bytes(), b"tamper!")

    def test_move_reuses_the_bundled_python(self):
        old = self.storage.root
        home = self.storage.path("GWENT Reborn.app/Contents/Resources/python/bin")
        home.mkdir(parents=True)
        (home / "python3.12").write_text("bundled interpreter fixture")
        venv = self.storage.path("Runtime/macOS/gwent-ai/.venv")
        binary = venv / "bin"
        binary.mkdir(parents=True)
        (binary / "python").symlink_to(home / "python3.12")
        (binary / "python3").symlink_to("python")
        (binary / "python3.12").symlink_to("python")
        (venv / "pyvenv.cfg").write_text(f"home = {home}\ninclude-system-site-packages = false\n")
        moved = old / "movable"
        moved.mkdir()
        for part in ("Runtime", "GWENT Reborn.app"):
            (old / part).rename(moved / part)
        displaced = portable.Storage(moved)
        displaced.rebind_python()
        new_bin = displaced.path("Runtime/macOS/gwent-ai/.venv/bin")
        self.assertEqual((new_bin / "python3").resolve(),
                         displaced.path("GWENT Reborn.app/Contents/Resources/python/bin/python3.12"))
        self.assertTrue((new_bin.parent / "pyvenv.cfg").read_text().startswith(
            f"home = {moved}/GWENT Reborn.app/Contents/Resources/python/bin\n"))
