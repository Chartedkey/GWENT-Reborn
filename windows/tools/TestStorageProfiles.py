"""Exercise the packaged Windows profile module with the pinned local backend."""
import os
from pathlib import Path
import runpy
import sys
import tempfile

package = Path(sys.argv.pop(1)).resolve()
os.environ["REBORN_TEST_AI"] = str(package / "runtime/ai")

# Reuse the backend regression suite with the Windows portable profile paths.
source = Path(__file__).resolve().parents[2] / "tools/test_local_profiles.py"
text = source.read_text(encoding="utf-8").replace('self.root / "runtime"', 'self.root / "Profiles"')
text = text.replace('self.runtime / "server-data"', 'self.runtime / "ServerData"')
text = text.replace('self.root / "human-games"', 'self.root / "Profiles" / "History"')
text = text.replace('        legacy, prior, new =', '''        self.assertEqual(directory, base / "ByProfile" / "42")
        legacy, prior, new =''')
text = text.replace('            collection = request(apath + "/cards")["items"]',
                    '            currencies = request(apath + "/currencies")["items"]\n'
                    '            self.assertTrue(currencies)\n'
                    '            collection = request(apath + "/cards")["items"]')
text = text.replace('            self.assertEqual(len(profiles.users(self.runtime)), 2)',
                    '            self.assertEqual(request(apath + "/currencies")["items"], currencies)\n'
                    '            self.assertEqual(len(profiles.users(self.runtime)), 2)')
text = text.replace('[sys.executable, "-B", str(Path(profiles.__file__))',
                    '[sys.executable, "-X", "utf8", "-B", str(Path(profiles.__file__))')
if (package / "tools/FirstLoginSetup.py").is_file():
    text = text.replace('                exec(compile(code, str(path), "exec"), module)', """
                import types
                from FirstLoginSetup import make_registration_atomic
                db_path = source / "db.py"
                code, db_code = make_registration_atomic(code, db_path.read_text(encoding="utf-8"))
                db_module = types.ModuleType("db")
                db_module.__file__ = str(db_path)
                with patch.dict(sys.modules, {"db": db_module}):
                    exec(compile(db_code, str(db_path), "exec"), vars(db_module))
                    exec(compile(code, str(path), "exec"), module)
""".rstrip())
    text = text.replace('            db = module["_db"]',
                        '            self.backend_module = module\n            db = module["_db"]')
    anchor = '    @contextlib.contextmanager\n    def backend(self, source):'
    assert text.count(anchor) == 1
    text = text.replace(anchor, """
    def test_native_first_login_protocol_uses_existing_backend(self):
        from FirstLoginSetup import finish_first_login
        source = Path(os.environ["REBORN_TEST_AI"]).resolve() / "server/deploy"
        definitions = self.data / "Data_definitions"
        definitions.mkdir()
        (definitions / "Templates.xml").write_text(
            '<Template Type="CardTemplate" Id="900001" Availability="1">'
            '<Rarity>1</Rarity><Kind>1</Kind></Template>'
        )
        file = self.root / "nickname"
        module = vars(profiles)
        def never():
            self.fail("A nickname derived from the OS was used.")

        with self.backend(source) as request:
            self.assertIsNone(finish_first_login(file, self.runtime, module, request, never))
            (self.root / "nickname.pending").write_text("Unused", encoding="utf-8")
            self.assertIsNone(finish_first_login(file, self.runtime, module, request, never))
            self.assertEqual(profiles.users(self.runtime), [])
            for invalid in ("", "___", "Анна\\n", "A"*41):
                file.write_text(invalid, encoding="utf-8")
                with self.assertRaises(ValueError):
                    finish_first_login(file, self.runtime, module, request, never)
            file.write_text("   Ведьмак-42  ", encoding="utf-8")
            def interrupt_collection():
                raise RuntimeError("Simulated interruption before the profile commit.")
            with patch.dict(self.backend_module, {"load_card_pool": interrupt_collection}):
                with self.assertRaises(urllib.error.HTTPError):
                    finish_first_login(file, self.runtime, module, request, never)
            self.assertEqual(profiles.users(self.runtime), [])
            self.assertFalse((self.runtime / "profile.json").exists())
            profile = finish_first_login(file, self.runtime, module, request, never)
            self.assertGreater(profile["id"], 0)
            self.assertEqual(profile["username"], "Ведьмак-42")
            user_path = f"/users/{profile['id']}"
            self.assertEqual(len(request(user_path + "/cards")["items"]), 6)
            self.assertTrue(request(user_path + "/currencies")["items"])
            with self.assertRaisesRegex(ValueError, "appeared"):
                finish_first_login(file, self.runtime, module, request, never)

        with self.backend(source) as request:
            self.assertEqual(profiles.session_profile(self.runtime, request, never), profile)
            other = profiles.session_profile(self.runtime, request, never, create="English")
            self.assertNotEqual(other["id"], profile["id"])
            profiles.select(self.runtime, profile["id"])
            self.assertEqual(profiles.session_profile(self.runtime, request, never), profile)
            self.assertEqual(len(request(user_path + "/cards")["items"]), 6)

""" + anchor)
sys.path.insert(0, str(package / "tools"))
with tempfile.TemporaryDirectory(prefix="reborn-portable-tests-") as directory:
    fixture = Path(directory) / "portable_profiles.py"
    fixture.write_text(text, encoding="utf-8")
    runpy.run_path(str(fixture), run_name="__main__")
