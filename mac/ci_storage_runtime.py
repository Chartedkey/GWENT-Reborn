"""Exercise both runtime paths with real Wine, TLS and SCM; the client is a fixture."""
import os
import json
import sqlite3
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile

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
    templates.write_text('<Template Type="CardTemplate" Id="900001" Availability="1">'
                         '<Rarity>1</Rarity><Kind>1</Kind></Template>', encoding="utf-8")
    assert profiles.catalog(directory) == {"profiles": [], "active_id": None}

    def create(name):
        prototype.session(storage.work, False, 0, "profile-create", create_profile=name, storage=storage)
        uid = profiles.catalog(directory)["active_id"]
        assert uid > 0 and profiles.cached(directory)["username"] == name
        return uid

    script = storage.ai / "scripts/local_session.py"
    fixture = script.read_bytes()
    # The SCM fixture removes the normal game launch block. Registration must
    # exercise the actual session script and return before reaching that block.
    with ZipFile(storage.work / "gwent-ai-v0.5.0.zip") as archive:
        original = archive.read("gwent-ai/scripts/local_session.py").decode("utf-8")
    try:
        script.write_text(overlay.configure_session(original), encoding="utf-8")
        first = create("Ведьмак-42")
        second = create("New Rival")
    finally:
        script.write_bytes(fixture)
    assert first != second
    assert {row["id"] for row in profiles.users(directory)} == {first, second}
    database = directory / "ServerData/gwent.db"
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as db:
        data = json.loads(db.execute("SELECT data FROM users WHERE id=?", (first,)).fetchone()[0])
    assert len(data["cards"]) == 6 and data["decks"] and data["currencies"]
    profiles.select(directory, first)
    assert profiles.catalog(directory)["active_id"] == first
    print("PASS: launcher registration through actual local TLS backend, EN/RU names, stable IDs, full fixture collection and selection")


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
