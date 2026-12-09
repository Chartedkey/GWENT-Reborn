import ast
import io
from pathlib import Path
import struct
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import graphics

SOURCE = '''
def session(args, env):
    try:
        prefix = test_data / "wine" if args.smoke else RUNTIME / "wine"
        env.update(
            WINEDLLOVERRIDES="version=n,b;mscoree=n,b;" + ",".join(DXVK_DLLS) + "=n",
        )
        wine_log = (LOG_DIR / "wine-setup.log").open("w")
        env["WINEDLLOVERRIDES"] = game_overrides
        # Proton installs these native DXVK DLLs when it manages a prefix.
        for arch in DXVK_DIR:
            shutil.copy2(arch, prefix)
        if MACOS:
            pass
        service_dir = RUNTIME / "wine/drive_c/ProgramData/GOG.com/Galaxy/redists"
        service_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(
            ROOT / "dist/GalaxyCommunication.exe",
            service_dir / "GalaxyCommunication.exe",
        )
        wine_command(
            "sc", "start", "GalaxyCommunication",
            allowed=(0, 32),
        )
    finally:
        pass
'''


class GraphicsTests(unittest.TestCase):
    def test_dxmt_uses_builtin_modules_and_an_independent_prefix(self):
        rendered = graphics.dxmt_session(SOURCE)
        ast.parse(rendered)
        self.assertIn('if args.smoke else RUNTIME / "wine-dxmt"', rendered)
        self.assertIn("env.update(REBORN_DXMT_LIBRARIES)", rendered)
        self.assertIn("d3d11,dxgi,d3d10core,winemetal=b", rendered)
        self.assertIn('pending.replace(system32 / "winemetal.dll")', rendered)
        self.assertNotIn("DXVK_DIR", rendered)
        self.assertIn('service_dir = prefix / "drive_c/ProgramData/GOG.com/Galaxy/redists"', rendered)
        self.assertNotIn('RUNTIME / "wine/drive_c', rendered)
        self.assertIn('pending.replace(service_dir / "GalaxyCommunication.exe")', rendered)
        self.assertIn('"query", "GalaxyCommunication"', rendered)

    def test_renderer_environment_preserves_canonical_runtime(self):
        env = {"GWENT_SESSION_PROGRAM": "scripts/local_session.py"}
        with tempfile.TemporaryDirectory() as work:
            ai = Path(work)
            scripts = ai / "scripts"
            scripts.mkdir()
            source = scripts / "local_session.py"
            source.write_text(SOURCE, encoding="utf-8")
            with patch.object(graphics, "prepare_dxmt", return_value=ai / "isolated") as prepare:
                with graphics.session_environment(ai, "dxvk", None, env) as dxvk:
                    self.assertIs(dxvk, env)
                prepare.assert_not_called()
                with self.assertRaisesRegex(RuntimeError, "Wine failed"):
                    with graphics.session_environment(ai, "dxmt", None, env) as dxmt:
                        temporary = Path(dxmt["GWENT_SESSION_PROGRAM"])
                        self.assertTrue(temporary.exists())
                        self.assertIn("DYLD_FALLBACK_LIBRARY_PATH", temporary.read_text())
                        self.assertNotIn("DYLD_FALLBACK_LIBRARY_PATH", dxmt)
                        self.assertEqual(dxmt["GWENT_WINE_ROOT"], str(ai / "isolated"))
                        raise RuntimeError("Wine failed")
                self.assertFalse(temporary.exists())
            self.assertEqual(source.read_text(), SOURCE)
            self.assertEqual(list(scripts.iterdir()), [source])
            self.assertNotIn("GWENT_WINE_ROOT", env)

    def test_reject_wine_archive_escape(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            archive = root / "bad.tar.xz"
            with tarfile.open(archive, "w:xz") as tar:
                info = tarfile.TarInfo("wswine.bundle/../../outside")
                info.size = 3
                tar.addfile(info, io.BytesIO(b"bad"))
            with self.assertRaisesRegex(ValueError, "недопустимый путь"):
                graphics.extract_wine(archive, root / "stage")
            self.assertFalse((root / "outside").exists())

    def test_pe_machine_is_read_from_header(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "d3d11.dll"
            header = bytearray(70)
            header[:2] = b"MZ"
            struct.pack_into("<I", header, 60, 64)
            header[64:68] = b"PE\0\0"
            struct.pack_into("<H", header, 68, 0x8664)
            path.write_bytes(header)
            self.assertEqual(graphics.pe_machine(path), 0x8664)


if __name__ == "__main__":
    unittest.main()
