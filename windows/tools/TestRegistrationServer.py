"""Check the real HTTPS registration and login routes in a separate process."""
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from zipfile import ZipFile


@contextmanager
def backend(server, paths, output, command=(), definition=None):
    data, certs = paths
    context = ssl.create_default_context(cafile=str(certs / "fake.crt"))
    env = dict(os.environ, GWENT_CERT_DIR=str(certs), GWENT_DATA_DIR=str(data),
               GWENT_BIND_HOST="127.0.0.1", GWENT_SERVER_IP="127.0.0.1", GWENT_USE_SQLITE="1",
               PYTHONUNBUFFERED="1")
    argv = [sys.executable, "-X", "utf8", "-B"]
    argv += [*command, str(server)]
    if definition is not None:
        argv.append(str(definition))
    with output.open("w+", encoding="utf-8") as log, subprocess.Popen(argv, env=env, stdout=log, stderr=log) as process:
        try:
            stop = time.monotonic() + 15
            while time.monotonic() < stop and process.poll() is None:
                try:
                    with socket.create_connection(("127.0.0.1", 8443), 0.4) as connection:
                        with context.wrap_socket(connection, server_hostname="127.0.0.1"):
                            break
                except (ConnectionRefusedError, TimeoutError):
                    time.sleep(0.1)
            else:
                log.seek(0)
                raise RuntimeError("The packaged SQLite server did not start.\n" + log.read())

            def request(route, values=None):
                payload = json.dumps(values).encode("utf-8") if values is not None else None
                headers = {"Host": "auth.gog.com", "Content-Type": "application/json"}
                with urllib.request.urlopen(urllib.request.Request("https://127.0.0.1:8443" + route, payload, headers),
                                            context=context, timeout=5) as response:
                    return json.loads(response.read())

            yield request
        except urllib.error.HTTPError as error:
            log.seek(0)
            raise AssertionError(f"Local profile request returned {error.code}: {error.read().decode('utf-8')}\n{log.read()}") from error
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)


def main():
    package = Path(sys.argv[1]).resolve()
    # CI intentionally uses a client archive fixture. The optional argument
    # exercises the exact same recovery against a privately held real archive.
    original = Path(sys.argv[2]).resolve(strict=True) if len(sys.argv) > 2 else None
    sys.path.insert(0, str(package / "tools"))
    import local_profiles as profiles
    import selfsigned
    server = package / "runtime/ai/server/deploy/server.py"
    with tempfile.TemporaryDirectory(prefix="reborn-registration-") as directory:
        root = Path(directory)
        data, certs = root / "Profiles/ServerData", root / "certs"
        data.mkdir(parents=True)
        helper = package / "tools/profile_registration.py"
        fixture = root / "Game/Client/Gwent_Data/StreamingAssets/data_definitions"
        fixture.parent.mkdir(parents=True)
        if original is None:
            import profile_registration
            payloads = {name: b"<fixture />" for name in profile_registration.MECHANICS}
            payloads["Templates.xml"] = "".join(
                f'<Template Type="CardTemplate" Id="{900000 + rarity}" Availability="1">'
                f'<Rarity>{rarity}</Rarity><Kind>1</Kind></Template>' for rarity in (1, 2, 4, 8)
            ).encode()
            with ZipFile(fixture, "w") as archive:
                for name, content in payloads.items():
                    archive.writestr(name, content)
            pins = {name: hashlib.sha256(content).hexdigest() for name, content in payloads.items()}
            test_import = root / "fixture_pins.py"
            test_import.write_text(
                "import runpy, sys\n"
                f"entry = runpy.run_path({str(helper)!r})['run_backend']\n"
                f"entry.__globals__['MECHANICS'] = {pins!r}\n"
                "from pathlib import Path\n"
                f"entry(Path(sys.argv[1]), Path({str(fixture)!r}))\n", encoding="utf-8")
            command = (str(test_import),)
            expected_count = 16
        else:
            # Command-line entry point takes the server path followed by the archive.
            command = (str(helper),)
            fixture = original
            expected_count = 1750
        selfsigned.write(certs)

        def start(folder, log):
            return backend(server, (folder, certs), root / log, command,
                           definition=fixture if original else None)

        # First use the same registration route to make a pre-existing profile.
        with start(data, "previous.log") as request:
            previous = profiles.session_profile(data.parent, request, lambda: None, create="Before rename")
        old = root / "Profiles_old"
        data.parent.rename(old)
        snapshots = {path.relative_to(old): path.read_bytes() for path in old.rglob("*") if path.is_file()}
        data.mkdir(parents=True)
        assert not (data / "Data_definitions/Templates.xml").exists()
        assert profiles.catalog(data.parent) == {"profiles": [], "active_id": None}

        def never():
            raise AssertionError("A system username was used.")

        with start(data, "registration.log") as request:
            assert profiles.users(data.parent) == []
            first = profiles.session_profile(data.parent, request, never, create="Ведьмак-42")
            route = f"/users/{first['id']}"
            cards = request(route + "/cards")["items"]
            currencies = request(route + "/currencies")["items"]
            assert len(cards) == expected_count and currencies and first["username"] == "Ведьмак-42"
            assert first["id"] != previous["id"]
            templates = data / "Data_definitions/Templates.xml"
            with ZipFile(fixture) as archive:
                assert templates.read_bytes() == archive.read("Templates.xml")
            with closing(sqlite3.connect(data / "gwent.db")) as db, db:
                db.execute("CREATE TRIGGER reject_profile BEFORE INSERT ON users "
                           "BEGIN SELECT RAISE(ABORT,'CI forced registration failure'); END")
            try:
                profiles.session_profile(data.parent, request, never, create="Rejected profile")
            except urllib.error.HTTPError as error:
                assert error.code == 500 and b"CI forced registration failure" in error.read()
            else:
                raise AssertionError("Registration ignored the SQLite failure")
            assert [row["id"] for row in profiles.users(data.parent)] == [first["id"]]
            assert profiles.catalog(data.parent)["active_id"] == first["id"]
            with closing(sqlite3.connect(data / "gwent.db")) as db, db:
                db.execute("DROP TRIGGER reject_profile")
            request(route + "/decks", {"name": "Recovery fixture", "is_current": True})
            history = profiles.match_dir(data.parent / "History", first["id"]) / "fixture.json"
            history.write_bytes(b'{"kind":"practice"}')
            second = profiles.session_profile(data.parent, request, never, create="New-Rival")
            assert second["id"] != first["id"] and second["username"] == "New-Rival"
            profiles.select(data.parent, first["id"])

        with start(data, "login.log") as request:
            assert profiles.session_profile(data.parent, request, never) == first
            assert request(route + "/cards")["items"] == cards
            assert request(route + "/currencies")["items"] == currencies
            assert "Recovery fixture" in [deck["name"] for deck in request(route + "/decks")["items"]]
            assert history.read_bytes() == b'{"kind":"practice"}'
            profiles.select(data.parent, second["id"])
            assert profiles.session_profile(data.parent, request, never) == second
        assert snapshots == {path.relative_to(old): path.read_bytes() for path in old.rglob("*") if path.is_file()}
        assert "CI forced registration failure" in (root / "registration.log").read_text(encoding="utf-8")
    print("PASS: renamed Profiles, recovered definitions, full collection, atomic SQLite failure, real HTTPS registration on empty SQLite and for an additional profile, UTF-8 names, IDs, login after restart, preserved cards, decks, resources and history.")


if __name__ == "__main__":
    main()
