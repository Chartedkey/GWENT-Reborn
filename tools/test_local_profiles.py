"""Profile regression tests with synthetic data and an optional pinned backend."""
import contextlib
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import local_profiles as profiles


class LocalProfilesTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.runtime = self.root / "runtime"
        self.data = self.runtime / "server-data"
        self.data.mkdir(parents=True)
        self.db = self.data / "gwent.db"

    def test_scoped_history_records_new_files_only(self):
        base = self.root / "human-games"
        directory = profiles.match_dir(base, 42)
        legacy, prior, new = base / "legacy.json", directory / "prior.json", directory / "new.json"
        for path in (legacy, prior, new):
            path.write_bytes(b'{"kind":"practice"}')
        profiles.record_profile(directory, {prior}, 42)
        self.assertEqual(json.loads(new.read_text())["profile_id"], 42)
        self.assertEqual(legacy.read_bytes(), b'{"kind":"practice"}')
        self.assertEqual(prior.read_bytes(), b'{"kind":"practice"}')
        self.assertNotEqual(profiles.match_dir(base, 43), directory)

    def test_missing_database_does_not_replace_cached_identity(self):
        saved = self.runtime / "profile.json"
        saved.write_text('{"id":42,"username":"Alpha"}')
        with self.assertRaisesRegex(ValueError, "Restore the saved database"):
            profiles.session_profile(self.runtime, None, lambda: "New")
        self.assertEqual(saved.read_text(), '{"id":42,"username":"Alpha"}')

    @unittest.skipUnless(os.environ.get("REBORN_TEST_AI"), "requires pinned upstream runtime source")
    def test_real_backend_profiles_and_recovery(self):
        source = Path(os.environ["REBORN_TEST_AI"]).resolve() / "server/deploy"
        definitions = self.data / "Data_definitions"
        definitions.mkdir()
        (definitions / "Templates.xml").write_text(
            '<Template Type="CardTemplate" Id="900001" Availability="1">'
            '<Rarity>1</Rarity><Kind>1</Kind></Template>'
        )
        with self.backend(source) as request:
            a = profiles.session_profile(self.runtime, request, lambda: "Alpha")
            apath = f"/users/{a['id']}"
            request(apath + "/decks", {"name": "Alpha fixture deck", "is_current": True})
            for file in ("profile.json", "profiles.json"):
                (self.runtime / file).unlink()
            self.assertEqual(profiles.session_profile(self.runtime, request, lambda: "Unused"), a)
            b = profiles.session_profile(self.runtime, request, None, create="Beta")
            self.assertNotEqual(a["id"], b["id"])
            bpath = f"/users/{b['id']}"
            collection = request(apath + "/cards")["items"]
            first_card = collection[0]["id"]
            request(apath + f"/cards/{first_card}/mill", {})
            self.assertEqual(len(request(apath + "/cards")["items"]), 5)
            self.assertEqual(len(request(bpath + "/cards")["items"]), 6)
            self.assertNotIn("Alpha fixture deck", [x["name"] for x in request(bpath + "/decks")["items"]])
            with self.assertRaisesRegex(ValueError, "already exists"):
                profiles.session_profile(self.runtime, request, None, create="ALPHA")

        # A new backend and process read the same persistent IDs and decks.
        with self.backend(source) as request:
            self.assertEqual(profiles.session_profile(self.runtime, request, None), b)
            for file in ("profile.json", "profiles.json"):
                (self.runtime / file).unlink()
            with self.assertRaisesRegex(ValueError, "Select one"):
                profiles.session_profile(self.runtime, request, None)
            output = subprocess.check_output(
                [sys.executable, "-B", str(Path(profiles.__file__)), str(self.runtime), "--select", str(a["id"])],
                text=True,
            )
            self.assertEqual(json.loads(output)["active_id"], a["id"])
            self.assertEqual(profiles.session_profile(self.runtime, request, None), a)
            self.assertIn("Alpha fixture deck", [x["name"] for x in request(apath + "/decks")["items"]])
            self.assertEqual(len(request(apath + "/cards")["items"]), 5)
            self.assertEqual(len(profiles.users(self.runtime)), 2)

    @contextlib.contextmanager
    def backend(self, source):
        from http.server import HTTPServer
        path = source / "server.py"
        code, separator, _ = path.read_text(encoding="utf-8").partition(
            'server = ThreadedHTTPServer((BIND_HOST, 8443), GwentHandler)'
        )
        self.assertTrue(separator)
        env = dict(GWENT_USE_SQLITE="1", GWENT_DATA_DIR=str(self.data),
                   GWENT_BIND_HOST="127.0.0.1", GWENT_SERVER_IP="127.0.0.1")
        module = dict(__file__=str(path), __name__="reborn_test_server")
        sys.path.insert(0, str(source))
        with patch.dict(os.environ, env):
            try:
                exec(compile(code, str(path), "exec"), module)
            finally:
                sys.path.pop(0)
            db = module["_db"]
            try:
                with HTTPServer(("127.0.0.1", 0), module["GwentHandler"]) as backend:
                    def serve():
                        try:
                            backend.serve_forever()
                        finally:
                            db._get_conn().close()
                    thread = threading.Thread(target=serve)
                    thread.start()

                    def request(route, data=None):
                        conn = http.client.HTTPConnection("127.0.0.1", backend.server_port, timeout=5)
                        try:
                            conn.request("GET" if data is None else "POST", route,
                                         body=json.dumps(data) if data is not None else None,
                                         headers={"Content-Type": "application/json"})
                            response = conn.getresponse()
                            content = response.read()
                            if response.status >= 400:
                                raise urllib.error.HTTPError(route, response.status, response.reason, {}, None)
                            return json.loads(content)
                        finally:
                            conn.close()

                    try:
                        yield request
                    finally:
                        backend.shutdown()
                        thread.join()
            finally:
                db._get_conn().close()
                db._local.conn = None


if __name__ == "__main__":
    unittest.main()
