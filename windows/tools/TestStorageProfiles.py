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
sys.path.insert(0, str(package / "tools"))
with tempfile.TemporaryDirectory(prefix="reborn-portable-tests-") as directory:
    fixture = Path(directory) / "portable_profiles.py"
    fixture.write_text(text, encoding="utf-8")
    runpy.run_path(str(fixture), run_name="__main__")
