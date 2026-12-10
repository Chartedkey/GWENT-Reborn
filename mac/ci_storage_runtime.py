"""Exercise both runtime paths with real Wine, TLS and SCM; the client is a fixture."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import ci_dxmt_runtime as ci
import graphics
import portable
import prototype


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
