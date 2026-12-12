import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

generator = Path(os.environ.get(
    "REBORN_TEST_ART_GENERATOR", str(Path(__file__).with_name("starter_deck_artwork.py"))
))
spec = importlib.util.spec_from_file_location("starter_deck_artwork", generator)
art = importlib.util.module_from_spec(spec)
spec.loader.exec_module(art)


class StarterDeckArtworkTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="Reborn artwork ")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.png = self.root / "Коллекция" / "starter-deck-v1.png"
        self.data = art.PNG_HEADER + b"fixture"
        self.digest = hashlib.sha256(self.data).hexdigest()

    def test_create_and_reuse_without_client(self):
        with patch.object(art, "compose", return_value=self.data) as compose:
            self.assertEqual(self.digest, art.ensure_artwork(self.root, self.png))
            self.assertEqual(self.digest, art.ensure_artwork(self.root, self.png))
        compose.assert_called_once_with(self.root)
        self.assertEqual(
            {"version": art.VERSION, "size": len(self.data), "sha256": self.digest},
            json.loads(self.png.with_suffix(".json").read_bytes()),
        )

    def test_repairs_corrupt_interrupted_or_outdated_cache(self):
        with patch.object(art, "compose", return_value=self.data) as compose:
            art.ensure_artwork(self.root, self.png)
            self.png.write_bytes(self.data + b"damage")
            art.ensure_artwork(self.root, self.png)
            self.png.with_suffix(".json").unlink()
            art.ensure_artwork(self.root, self.png)
            self.png.with_suffix(".json").write_text('{"version": 0}')
            art.ensure_artwork(self.root, self.png)
        self.assertEqual(4, compose.call_count)
        self.assertEqual(self.data, self.png.read_bytes())

    def test_unavailable_source_leaves_cache_absent(self):
        with self.assertRaisesRegex(ValueError, "No verified Open Beta"):
            art.verified_bundle(self.root)
        with patch.object(art, "compose", side_effect=ValueError("asset unavailable")):
            with self.assertRaisesRegex(ValueError, "asset unavailable"):
                art.ensure_artwork(self.root, self.png)
        self.assertFalse(self.png.exists())
        self.assertFalse(self.png.with_suffix(".json").exists())

    def test_bundle_requires_size_and_hash_and_accepts_pinned_alternative(self):
        data = b"good"
        bundles = {
            "medium": (len(data), hashlib.sha256(data).hexdigest()),
            "highuber": (len(data), hashlib.sha256(data).hexdigest()),
        }
        directory = self.root / art.BUNDLE_DIR
        directory.mkdir(parents=True)
        (directory / "medium").write_bytes(b"evil")
        with patch.object(art, "BUNDLES", bundles):
            with self.assertRaises(ValueError):
                art.verified_bundle(self.root)
            (directory / "highuber").write_bytes(data)
            self.assertEqual(data, art.verified_bundle(self.root))


if __name__ == "__main__":
    unittest.main()
