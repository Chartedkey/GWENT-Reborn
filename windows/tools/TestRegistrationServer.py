"""Check the real HTTPS registration and login routes in a separate process."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request


@contextmanager
def backend(server, paths, output, wrapper=None):
    data, certs = paths
    context = ssl.create_default_context(cafile=str(certs / "fake.crt"))
    env = dict(os.environ, GWENT_CERT_DIR=str(certs), GWENT_DATA_DIR=str(data),
               GWENT_BIND_HOST="127.0.0.1", GWENT_SERVER_IP="127.0.0.1", GWENT_USE_SQLITE="1")
    argv = [sys.executable, "-X", "utf8", "-B"]
    argv += [str(server)] if wrapper is None else [str(wrapper), "--serve", str(server)]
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
                raise RuntimeError("The packaged SQLite server did not start.")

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
    # Optional local-only test input. The workflow uses a synthetic card template.
    template = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    wrapper = Path(sys.argv[3]).resolve() if len(sys.argv) > 3 else None
    sys.path.insert(0, str(package / "tools"))
    import local_profiles as profiles
    import selfsigned
    server = package / "runtime/ai/server/deploy/server.py"
    with tempfile.TemporaryDirectory(prefix="reborn-registration-") as directory:
        root = Path(directory)
        data, certs = root / "Profiles/ServerData", root / "certs"
        definitions = data / "Data_definitions"
        definitions.mkdir(parents=True)
        if template is None:
            (definitions / "Templates.xml").write_text(
                '<Template Type="CardTemplate" Id="900001" Availability="1">'
                '<Rarity>1</Rarity><Kind>1</Kind></Template>', encoding="utf-8")
        else:
            shutil.copyfile(template, definitions / "Templates.xml")
        selfsigned.write(certs)

        def never():
            raise AssertionError("A system username was used.")

        with backend(server, (data, certs), root / "registration.log", wrapper) as request:
            assert profiles.users(data.parent) == []
            first = profiles.session_profile(data.parent, request, never, create="Ведьмак-42")
            route = f"/users/{first['id']}"
            cards = request(route + "/cards")["items"]
            currencies = request(route + "/currencies")["items"]
            assert cards and currencies and first["username"] == "Ведьмак-42"
            request(route + "/decks", {"name": "Recovery fixture", "is_current": True})
            history = profiles.match_dir(data.parent / "History", first["id"]) / "fixture.json"
            history.write_bytes(b'{"kind":"practice"}')
            second = profiles.session_profile(data.parent, request, never, create="New-Rival")
            assert second["id"] != first["id"] and second["username"] == "New-Rival"
            profiles.select(data.parent, first["id"])

        with backend(server, (data, certs), root / "login.log", wrapper) as request:
            assert profiles.session_profile(data.parent, request, never) == first
            assert request(route + "/cards")["items"] == cards
            assert request(route + "/currencies")["items"] == currencies
            assert "Recovery fixture" in [deck["name"] for deck in request(route + "/decks")["items"]]
            assert history.read_bytes() == b'{"kind":"practice"}'
            profiles.select(data.parent, second["id"])
            assert profiles.session_profile(data.parent, request, never) == second
    print("PASS: real HTTPS registration on empty SQLite and for an additional profile, UTF-8 names, IDs, login after restart, preserved cards, decks, resources and history.")


if __name__ == "__main__":
    main()
