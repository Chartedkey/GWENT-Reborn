"""Exercise both runtime paths with real Wine, TLS and SCM; the client is a fixture."""
import os
import hashlib
import json
import sqlite3
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile
from unittest.mock import patch

import card_text
import ci_dxmt_runtime as ci
import graphics
import overlay
import portable
import prototype


def test_profile_creation(storage):
    # Exercise the launcher runtime's actual temporary session overlay and
    # native Python backend. Profile creation exits before starting Wine.
    from importlib.util import module_from_spec, spec_from_file_location
    spec = spec_from_file_location("packaged_local_profiles", os.environ["REBORN_CI_PROFILE_MODULE"])
    profiles = module_from_spec(spec)
    spec.loader.exec_module(profiles)
    prototype.local_profiles = profiles
    directory = storage.path("Profiles")
    templates = directory / "ServerData/Data_definitions/Templates.xml"
    client_archive = storage.work / card_text.DEFINITIONS
    payloads = {filename: b"<fixture/>" for filename in card_text.MECHANICS}
    payloads["Templates.xml"] = "".join(
        f'<Template Type="CardTemplate" Id="{900000 + rarity}" Availability="1">'
        f'<Rarity>{rarity}</Rarity><Kind>1</Kind></Template>' for rarity in (1, 2, 4, 8)
    ).encode()
    client_archive.parent.mkdir(exist_ok=True, parents=True)
    with ZipFile(client_archive, "w") as archive:
        for name, payload in payloads.items():
            archive.writestr(name, payload)
    fixture_hashes = {name: hashlib.sha256(payload).hexdigest() for name, payload in payloads.items()}

    def create(name, lan=False):
        prototype.session(storage.work, False, 0, "profile-create", create_profile=name, storage=storage, lan=lan)
        home = storage.path("Profiles/LAN") if lan else directory
        uid = profiles.catalog(home)["active_id"]
        assert uid > 0 and profiles.cached(home)["username"] == name
        return uid

    script = storage.ai / "scripts/local_session.py"
    fixture = script.read_bytes()
    # The SCM fixture removes the normal game launch block. Registration must
    # exercise the actual session script and return before reaching that block.
    with ZipFile(storage.work / "gwent-ai-v0.5.0.zip") as archive:
        original = archive.read("gwent-ai/scripts/local_session.py").decode("utf-8")
    database = directory / "ServerData/gwent.db"
    try:
        script.write_text(overlay.configure_session(original), encoding="utf-8")
        with patch.dict(card_text.MECHANICS, fixture_hashes):
            previous = create("Previous profile")
            saved = directory.with_name("Profiles_old")
            directory.rename(saved)
            old_files = {p.relative_to(saved): p.read_bytes() for p in saved.rglob("*") if p.is_file()}
            storage.initialize()
            storage.bind()
            assert profiles.catalog(directory) == {"profiles": [], "active_id": None}
            assert not templates.exists()
            first = create("Ведьмак-42")
            assert templates.read_bytes() == payloads["Templates.xml"]
            assert first != previous
            with sqlite3.connect(database) as db:
                db.execute("CREATE TRIGGER reject_profile BEFORE INSERT ON users "
                           "BEGIN SELECT RAISE(ABORT,'CI forced registration failure'); END")
            try:
                create("Rejected profile")
            except ValueError:
                assert any("CI forced registration failure" in log.read_text()
                           for log in storage.path("Logs/macOS/Sessions").glob("*-profile-create/server.log"))
            else:
                raise AssertionError("Registration succeeded despite the SQLite insert failure")
            assert [row["id"] for row in profiles.users(directory)] == [first]
            assert profiles.catalog(directory)["active_id"] == first
            with sqlite3.connect(database) as db:
                db.execute("DROP TRIGGER reject_profile")
            second = create("New Rival")
            profile_files = ("profile.json", "profiles.json", "ServerData/gwent.db")
            offline = {name: (directory / name).read_bytes() for name in profile_files}
            lan_id = create("Друг-Local", lan=True)
            assert lan_id not in (first, second)
            lan_dir = storage.path("Profiles/LAN")
            assert profiles.catalog(lan_dir)["active_id"] == lan_id
            assert (lan_dir / "ServerData/Data_definitions/Templates.xml").read_bytes() == payloads["Templates.xml"]
            assert offline == {name: (directory / name).read_bytes() for name in profile_files}
            print("PASS: real registration backend creates a separate LAN profile and leaves offline files unchanged")
            assert old_files == {p.relative_to(saved): p.read_bytes() for p in saved.rglob("*") if p.is_file()}
    finally:
        script.write_bytes(fixture)
    assert first != second
    assert {row["id"] for row in profiles.users(directory)} == {first, second}
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as db:
        collections = [json.loads(data) for (data,) in db.execute("SELECT data FROM users")]
    for data in collections:
        assert len(data["cards"]) == 16 and data["decks"] and data["currencies"]
    profiles.select(directory, first)
    assert profiles.catalog(directory)["active_id"] == first
    print("PASS: real local TLS backend, renamed Profiles, recovered definitions, full fixture collection, "
          "atomic failure, EN/RU names, stable IDs and preserved Profiles_old")


def main():
    support, uv, *template = map(Path, sys.argv[1:])
    with tempfile.TemporaryDirectory(prefix="Гвинт runtime ", dir=os.environ["RUNNER_TEMP"]) as folder:
        root = Path(folder).resolve()
        storage = portable.Storage(root)
        marker = storage.path("Core/macOS/layout.json")
        marker.parent.mkdir(parents=True)
        storage.write_json(marker, portable.LAYOUT)
        storage.initialize()
        env = prototype.storage_env(storage)
        ai = ci.install_fixture(storage.work, support, uv, env, storage)
        ci.test_session(ai, graphics, env, "dxvk", smoke=True, storage=storage)
        if os.environ.get("REBORN_CI_PROFILE_MODULE"):
            test_profile_creation(storage)
        if os.environ.get("REBORN_CI_LAN_SERVICE"):
            service = Path(os.environ["REBORN_CI_LAN_SERVICE"])
            subprocess.run([sys.executable, "-B", os.environ["REBORN_CI_LAN_TEST"], service, ai], check=True)
        ci.test_session(ai, graphics, env, "dxvk", storage=storage)
        dxvk = storage.path("Runtime/macOS/Prefixes/DXVK")
        dxmt = storage.path("Runtime/macOS/Prefixes/DXMT")
        original = prototype.digest(ai / "dist/GalaxyCommunication.exe")
        assert prototype.digest(dxvk / ci.SERVICE) == original
        assert not (dxmt / ci.SERVICE).exists()
        ci.test_session(ai, graphics, env, "dxvk", storage=storage)
        tests = Path(__file__).resolve().parents[1] / "tools/test_local_profiles.py"
        subprocess.run([sys.executable, "-B", tests, "-v"], check=True,
                       env={**os.environ, "REBORN_TEST_AI": str(ai)})
        if template:
            storage.import_dependencies(template[0])
            ci.test_session(ai, graphics, env, "dxmt", smoke=True, storage=storage)
            ci.test_session(ai, graphics, env, "dxmt", storage=storage)
            assert prototype.digest(dxmt / ci.SERVICE) == original
            assert prototype.digest(dxvk / ci.SERVICE) == original
            ci.test_session(ai, graphics, env, "dxmt", storage=storage)
            print("PASS: verified DXMT, independent service prefixes and repeat launches")
        else:
            print("SKIPPED DXMT runtime: the pinned Template-1.0.26.tar.xz is unavailable to this runner.")
        storage.bind()
        print("PASS: portable DXVK TLS, GalaxyCommunication and repeat runtime startup")


if __name__ == "__main__":
    main()
