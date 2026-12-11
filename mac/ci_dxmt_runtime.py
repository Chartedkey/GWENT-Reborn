"""Run macOS startup through the real Galaxy service without including GWENT."""
import importlib.util
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tarfile
import tempfile

import graphics
import overlay
import prototype
import support

DXVK_WINE = ("https://github.com/Gcenx/macOS_Wine_builds/releases/download/11.0_1/wine-stable-11.0_1-macos-x64.tar.xz",
             "b50dc50ec7f41d58b115a6b685d4d1315ba3c797bd3aa0f49213f2703cb82388")
DXVK = ("https://github.com/Gcenx/DXVK-macOS/releases/download/v1.10.3-20230507-repack/dxvk-macOS-async-v1.10.3-20230507-repack.tar.gz",
        "acd1520ad105d8ef124a09c8e11a259a5dc8bdc565ad18e0e52693f9807b2477")
SERVICE = Path("drive_c/ProgramData/GOG.com/Galaxy/redists/GalaxyCommunication.exe")
RUNNING = r"^\s*STATE\s*:\s*4\s+RUNNING\s*$"


def install_dxvk(ai, env, storage=None):
    local = ai / ".local"
    wine_archive = (storage.path("Cache/Downloads/wine-stable-11.0_1-macos-x64.tar.xz") if storage
                    else local / "wine-stable.tar.xz")
    if storage:
        storage.fetch(prototype.fetch, *DXVK_WINE, wine_archive, env)
    else:
        prototype.fetch(*DXVK_WINE, wine_archive, env)
    wine = storage.path("Runtime/macOS/Renderers/DXVK/wine-macos") if storage else local / "wine-macos"
    wine.mkdir()
    subprocess.run(["tar", "-xJf", wine_archive, "-C", wine, "--strip-components=4",
                    "Wine Stable.app/Contents/Resources/wine"], check=True, env=env)
    dxvk_archive = (storage.path("Cache/Downloads/dxvk-macOS-async-v1.10.3-20230507-repack.tar.gz") if storage
                    else local / "dxvk-macos.tar.gz")
    if storage:
        storage.fetch(prototype.fetch, *DXVK, dxvk_archive, env)
    else:
        prototype.fetch(*DXVK, dxvk_archive, env)
    with tarfile.open(dxvk_archive) as archive:
        archive.extractall(local, filter="data")
    old = local / "dxvk-macOS-async-v1.10.3-20230507-repack"
    new = storage.path("Runtime/macOS/Renderers/DXVK/dxvk-macos") if storage else local / "dxvk-macos"
    old.rename(new)
    (new / "x64").rename(new / "x86_64-windows")
    (new / "x32").rename(new / "i386-windows")


def install_fixture(root, archive, uv, env, storage=None):
    ai = root / "gwent-ai"
    download = root / "gwent-ai-v0.5.0.zip"
    prototype.fetch(*prototype.AI, download, env)
    prototype.safe_extract(download, root, "gwent-ai")
    overlay.apply(ai)
    support.install(archive, ai, root / "support")
    if storage:
        storage.client.mkdir()
        storage.bind(create=True)
        overlay.portable_scripts(ai)
    install_dxvk(ai, env, storage)
    venv = ai / ".venv"
    subprocess.run([uv, "venv", "--python", sys.executable, venv], check=True)
    wheel = os.environ.get("REBORN_CI_WHEEL")
    archive_options = ["--offline", "--no-index", "--find-links", str(Path(wheel).parent)] if wheel else []
    subprocess.run([uv, "pip", "install", "--python", venv / "bin/python",
                    *archive_options, "-r", ai / "server/requirements.txt"], check=True)
    if wheel:
        print("PASS: backend Python dependencies installed offline from the verified wheel", flush=True)
    script = ai / "scripts/local_session.py"
    source = script.read_text()
    # Synthetic Settings bytes are enough for nginx. Use actual SQLite,
    # broker, relay, TLS, netprobe, and SCM; exclude the client and AI workers.
    resources = root / "client/Gwent_Data/resources.assets"
    resources.parent.mkdir(parents=True)
    resources.write_text("<Settings><GameVersion>14</GameVersion><LogicVersion>1</LogicVersion><Secret>CIFixture</Secret></Settings>")
    runtime = ai / ".runtime"
    (runtime / "home").mkdir(parents=True, exist_ok=True)
    (runtime / "server-data/Data_definitions").mkdir(parents=True)
    hosts = runpy.run_path(str(ai / "server/gog_hosts.py"))["GOG_HOSTS"]
    (runtime / "hosts").write_text("127.0.0.1 localhost " + " ".join(hosts) + "\n::1 localhost\n")
    maker = runpy.run_path(str(ai / "scripts/selfsigned.py"))
    maker["ensure"](runtime / "certs", hosts=(*hosts, "localhost"))
    # The fixture has no card data. Keep profile registration on the real API.
    source = overlay.replace_once(
        source, '            profile = request("/register", {"username": name, "full_collection": True})',
        '            profile = request("/register", {"username": name, "full_collection": False})',
    )
    source = overlay.replace_once(source, "            smoke()\n", '''            name = f"CI-{time.time_ns()}"
            profile = request("/register", {"username": name, "full_collection": False})
            assert request("/login", {"username": name, "id": profile["id"]})["id"] == profile["id"]
''')
    source = overlay.replace_once(source, "            wait_port(GALAXY_PORT)", """            wait_port(GALAXY_PORT)
            from reborn_mac_probe import verify_tls
            verify_tls(HTTPS_PORT, 8443)""")
    # Leave the actual service setup untouched. Query SCM also for the stock DXVK path.
    start = source.index("        session.game_environment(args, env)")
    end = source.index('    finally:\n        if "wineserver" in locals():', start)
    source = source[:start] + r'''        status = subprocess.check_output(
            [wine, r"C:\windows\system32\sc.exe", "query", "GalaxyCommunication"],
            env=env, timeout=15, text=True,
        )
        print(status, flush=True)
        assert re.search(r"^\s*STATE\s*:\s*4\s+RUNNING\s*$", status, re.MULTILINE), status
        assert (prefix / "system.reg").is_file()
        assert (prefix / "drive_c/windows/system32/kernel32.dll").is_file()
        print("PASS: GalaxyCommunication reports SERVICE_RUNNING in " + prefix.name, flush=True)
        if os.environ.get("REBORN_CI_WINDOW_AREAS"):
            env["REBORN_MAC_WORK_AREAS"] = os.environ["REBORN_CI_WINDOW_AREAS"]
            if os.environ.get("REBORN_CI_WINDOW_MANUAL"):
                env["REBORN_MAC_WINDOW_CLIENT_WIDTH"] = "640"
            helper = ROOT.parent / "RebornWindow.exe"
            fixture = ROOT.parent / "fixture with spaces.exe"
            result = subprocess.run(
                [wine, str(helper), wine_path(fixture), "-screen-fullscreen", "0"],
                env=env, cwd=fixture.parent, text=True, capture_output=True, timeout=30,
            )
            print(result.stdout + result.stderr, flush=True)
            assert result.returncode == 0 and "Maximized frame verified." in result.stdout, result
''' + source[end:]
    script.write_text(source)
    return ai


def test_session(ai, implementation, env, renderer, smoke=False, expected_failure=False, storage=None):
    if storage:
        logs = Path(tempfile.mkdtemp(prefix=renderer + "-", dir=storage.path("Logs/macOS/Sessions")))
        env = env | {"REBORN_MAC_RUN_LOGS": str(logs)}
        def fetch(url, expected, target, env):
            storage.fetch(prototype.fetch, url, expected, target, env)
        context = implementation.session_environment(ai, renderer, fetch, env, storage=storage)
    else:
        logs = ai / ".runtime" / ("logs-smoke" if smoke else "logs")
        context = implementation.session_environment(ai, renderer, prototype.fetch, env)
    with context as launch:
        result = subprocess.run(
            ["/bin/bash", ai / "scripts/run-local.sh", *(["--smoke"] if smoke else ["--windowed", "--workers", "0"])],
            cwd=ai, env=launch, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, timeout=185,
        )
    log_root = logs
    details = "\n".join(f"{log.name}:\n{log.read_text(errors='replace')[-4000:]}"
                        for log in sorted(log_root.glob("*.log")))
    if expected_failure:
        assert result.returncode and "sc.exe failed (2)" in result.stdout, result.stdout + details
        assert not (ai / ".runtime/wine-dxmt" / SERVICE).exists()
        print("PASS: 0.1.3 reproduced error 2 against its own DXMT prefix", flush=True)
    else:
        assert not result.returncode, result.stdout + details
        assert "TLS accepts the installation certificate" in result.stdout, result.stdout
        if not smoke:
            assert re.search(RUNNING, result.stdout, re.MULTILINE), result.stdout
            assert "SERVICE_RUNNING" in result.stdout
        else:
            assert "accepts connections in Wine" in result.stdout, result.stdout
        print(result.stdout.strip(), flush=True)


def main():
    old, archive, uv, *window = map(Path, sys.argv[1:])
    spec = importlib.util.spec_from_file_location("graphics_013", old)
    legacy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(legacy)
    with tempfile.TemporaryDirectory(prefix="DXMT проверка ", dir=os.environ["RUNNER_TEMP"]) as folder:
        root = Path(folder).resolve()
        env = prototype.launch_env()
        ai = install_fixture(root, archive, uv, env)
        tests = Path(__file__).resolve().parents[1] / "tools/test_local_profiles.py"
        subprocess.run([sys.executable, "-B", tests, "-v"], check=True,
                       env={**os.environ, "REBORN_TEST_AI": str(ai)})
        installed = graphics.prepare_dxmt(ai, prototype.fetch, env)
        test_session(ai, graphics, env, "dxmt", smoke=True)
        assert subprocess.check_output(["nm", "-gU", installed / "lib/wine/x86_64-unix/winemac.so"],
                                       text=True).find("_macdrv_functions") >= 0
        test_session(ai, graphics, env, "dxvk")
        dxvk = ai / ".runtime/wine"
        dxmt = ai / ".runtime/wine-dxmt"
        original = ai / "dist/GalaxyCommunication.exe"
        assert not dxmt.exists()
        assert prototype.digest(dxvk / SERVICE) == prototype.digest(original)
        legacy_digest = prototype.digest(dxvk / SERVICE)
        test_session(ai, legacy, env, "dxmt", expected_failure=True)
        failed = dxmt.with_name("wine-dxmt-before-repair")
        dxmt.rename(failed)
        test_session(ai, graphics, env, "dxmt")
        assert prototype.digest(dxmt / SERVICE) == prototype.digest(original)
        dxmt.rename(dxmt.with_name("wine-dxmt-clean-tested"))
        failed.rename(dxmt)
        saved = dxmt / "drive_c/users/reborn-ci-preserved.txt"
        saved.write_text("existing prefix")
        profile = (ai / ".runtime/profile.json").read_bytes()
        test_session(ai, graphics, env, "dxmt")
        assert prototype.digest(dxmt / SERVICE) == prototype.digest(original)
        assert saved.read_text() == "existing prefix"
        if window:
            assets, launcher = window
            for name in ("RebornWindow.exe", "fixture with spaces.exe"):
                shutil.copyfile(assets / name, root / name)
            areas = subprocess.check_output([launcher, "--reborn-ci-work-areas"], text=True).strip()
            assert areas, "The ARM64 runner has no AppKit screen for the Wine fixture."
            # Overlay test insets onto the real geometry to exercise a Dock
            # larger than whatever is installed on the hosted runner.
            artificial = []
            for area in areas.split(";"):
                values = list(map(int, area.split(",")))
                assert len(values) == 8, values
                values[4:] = [max(a, b) for a, b in zip(values[4:], (80, 27, 60, 100))]
                artificial.append(",".join(map(str, values)))
            env["REBORN_CI_WINDOW_AREAS"] = ";".join(artificial)
        test_session(ai, graphics, env, "dxvk")
        assert prototype.digest(dxvk / SERVICE) == legacy_digest
        if window:
            env["REBORN_CI_WINDOW_MANUAL"] = "1"
        test_session(ai, graphics, env, "dxmt")
        assert saved.read_text() == "existing prefix"
        assert (ai / ".runtime/profile.json").read_bytes() == profile
        print("PASS: fresh and repaired DXMT prefixes, repeat launches and DXVK round trip", flush=True)


if __name__ == "__main__":
    main()
