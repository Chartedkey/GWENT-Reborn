import hashlib
import io
import os
from pathlib import Path
import stat
import struct
import tempfile
import unittest
import zipfile

import card_text
import overlay
import prototype
import support


class PrototypeTests(unittest.TestCase):
    def archive_case(self, entries, accepts=False):
        with tempfile.TemporaryDirectory() as work:
            target = Path(work)
            data = io.BytesIO()
            with zipfile.ZipFile(data, "w") as archive:
                for name, mode in entries:
                    entry = zipfile.ZipInfo(name)
                    entry.create_system = 3
                    entry.external_attr = mode << 16
                    archive.writestr(entry, b"example")
            data.seek(0)
            if accepts:
                prototype.safe_extract(data, target, "gwent-ai")
                self.assertEqual((target / "gwent-ai/bin/check").read_bytes(), b"example")
                self.assertTrue(os.access(target / "gwent-ai/bin/check", os.X_OK))
            else:
                with self.assertRaises(ValueError):
                    prototype.safe_extract(data, target, "gwent-ai")
                self.assertFalse(any(target.iterdir()))

    def test_extract_verified_layout(self):
        self.archive_case([("gwent-ai/bin/check", stat.S_IFREG | 0o755)], accepts=True)

    def test_reject_unsafe_zip_names_and_links(self):
        for name, mode in (
            ("gwent-ai/../../outside", stat.S_IFREG), ("C:/drive", stat.S_IFREG),
            ("gwent-ai/..\\outside", stat.S_IFREG), ("gwent-ai/link", stat.S_IFLNK),
            ("stray/file", stat.S_IFREG),
        ):
            with self.subTest(name=name):
                self.archive_case([(name, mode)])

    def test_reject_case_collisions_and_shadowed_paths(self):
        for names in (("x", "X"), ("x", "x/y"), ("A/x", "a/y")):
            with self.subTest(names=names):
                self.archive_case([(f"gwent-ai/{name}", stat.S_IFREG) for name in names])

    def test_fail_closed_on_unexpected_mod(self):
        with self.assertRaisesRegex(ValueError, "Unexpected Restoration"):
            overlay.apply_tls_delta(b"wrong", {"input_sha256": "expected"})

    def test_check_patched_output(self):
        sha = lambda data: hashlib.sha256(data).hexdigest()
        manifest = {"input_sha256": sha(b"abc"), "output_sha256": sha(b"ab!"),
                    "operations": [[0, 2], "IQ=="]}
        self.assertEqual(overlay.apply_tls_delta(b"abc", manifest), b"ab!")
        with self.assertRaisesRegex(ValueError, "Patched Restoration"):
            overlay.apply_tls_delta(b"abc", manifest | {"output_sha256": sha(b"bad")})

    def test_macho_minimum_target(self):
        with tempfile.TemporaryDirectory() as work:
            binary = Path(work) / "mach"
            binary.write_bytes(struct.pack("<14I", 0xFEEDFACF, 0x01000007,
                                          3, 6, 1, 24, 0, 0, 0x32, 24, 1,
                                          15 << 16, 26 << 16, 0))
            self.assertEqual(support.macho_target(binary), (0x01000007, (15, 0, 0)))

    def test_ru_keeps_gameplay_and_fallback(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            original, localized = root / "original", root / "ru"
            with zipfile.ZipFile(original, "w") as archive:
                rows = '"cards";"100_name";"{}"\r\n"tooltips";"100_tooltip";"{}"\r\n"Menu";"OK";"{}"\r\n'
                archive.writestr(card_text.EN, '"source file";"Key";"en_us"\r\n'
                                 + rows.format("Card", "Do {0}", "OK"))
                archive.writestr(card_text.RU, '"source file";"Key";"ru_ru"\r\n'
                                 + rows.format("Карта", "", "Ладно"))
                archive.writestr("Templates.xml", b"gameplay")
            card_text.build(original, localized)
            with zipfile.ZipFile(localized) as archive:
                self.assertEqual(archive.read("Templates.xml"), b"gameplay")
                parsed = card_text.read_rows(archive, card_text.EN, "en_us")
                self.assertEqual(parsed["cards", "100_name"], "Карта")
                self.assertEqual(parsed["tooltips", "100_tooltip"], "Do {0}")
                self.assertEqual(parsed["Menu", "OK"], "OK")


if __name__ == "__main__":
    unittest.main()
