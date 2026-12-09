"""Run the launcher's Wine setup on macOS without the original game."""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import graphics
import overlay
import prototype


def install_fixture(root, shim):
    ai = root / "gwent-ai"
    download = root / "gwent-ai-v0.5.0.zip"
    env = prototype.launch_env()
    prototype.fetch(*prototype.AI, download, env)
    prototype.safe_extract(download, root)
    launcher = ai / "scripts/run-local.sh"
    launcher.write_text(overlay.configure_launcher(launcher.read_text()))
    script = ai / "scripts/local_session.py"
    source = overlay.configure_session(script.read_text())
    # Use the actual Wine block and cleanup, with no protected client assets.
    start = source.index('    nginx_root = RUNTIME / ("nginx-smoke"')
    end = source.index('        wine = str(wine_binary(', start)
    source = source[:start] + "    try:\n" + source[end:]
    source = overlay.replace_once(source, '        wine_command("wineboot", "-u")',
                                  '''        wine_command("wineboot", "-u")
        assert (prefix / "system.reg").is_file()
        assert (prefix / "drive_c/windows/system32/kernel32.dll").is_file()
        wine_command("cmd", "/c", "echo REBORN_DXMT_PREFIX_READY")
        print("PASS: wineserver --persistent and wineboot through run-local.sh", flush=True)
        return''')
    script.write_text(source)
    (root / "client").mkdir()
    (ai / ".runtime/home").mkdir(parents=True)
    (ai / ".runtime/hosts").write_text("127.0.0.1 localhost\n")
    (ai / ".venv/bin").mkdir(parents=True)
    (ai / ".venv/bin/python").symlink_to(sys.executable)
    (ai / "dist").mkdir(exist_ok=True)
    shutil.copyfile(shim, ai / "dist/session_net.dylib")
    return ai


def test_session(ai, implementation, env, smoke, expected_failure=False):
    with implementation.session_environment(ai, "dxmt", prototype.fetch, env) as launch:
        if not expected_failure:
            launch["GWENT_WINE_DEBUG"] = "err+all,warn+all,trace+process,trace+module,trace+loaddll,trace+seh,trace+virtual"
        result = subprocess.run(
            ["/bin/bash", ai / "scripts/run-local.sh", *(["--smoke"] if smoke else ["--windowed"])],
            cwd=ai, env=launch, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, timeout=160,
        )
    log = ai / ".runtime" / ("logs-smoke" if smoke else "logs") / "wine-setup.log"
    details = log.read_text(errors="replace") if log.exists() else ""
    if expected_failure:
        assert result.returncode and "libinotify.0.dylib" in details, result.stdout + details[-6000:]
        assert "SIGABRT" in result.stdout, result.stdout
        print("PASS: 0.1.2 reproduces the missing libinotify and SIGABRT", flush=True)
    else:
        assert not result.returncode, result.stdout + details
        assert "REBORN_DXMT_PREFIX_READY" in details, details[-6000:]
        print(result.stdout.strip(), flush=True)


def show_crash_reports():
    cache = Path.home() / "Library/Logs/DiagnosticReports"
    if not cache.is_dir():
        return
    for report in sorted(cache.glob("wine*.ips"), key=lambda path: path.stat().st_mtime)[-8:]:
        import json
        with report.open() as stream:
            header = json.loads(stream.readline())
            data = json.load(stream)
        print("Wine native crash:", header.get("app_name"), data.get("exception"), data.get("termination"))
        for thread in data.get("threads", []):
            if thread.get("triggered"):
                images = data.get("usedImages", [])
                for frame in thread.get("frames", [])[:14]:
                    image = images[frame.get("imageIndex", 0)].get("name")
                    print(image, frame.get("symbol", ""), frame.get("imageOffset"))



def check_mach_dependencies(wine):
    env = graphics.wine_library_environment(wine)
    library_dirs = [Path(folder) for folder in env["DYLD_FALLBACK_LIBRARY_PATH"].split(os.pathsep)]
    unix = library_dirs[-1]
    pending = [wine / "bin/wine", wine / "bin/wineserver", *unix.glob("*.so")]
    inspected = set()
    while pending:
        binary = pending.pop().resolve()
        if binary in inspected:
            continue
        inspected.add(binary)
        loads = subprocess.check_output(["otool", "-arch", "x86_64", "-L", binary], text=True)
        for row in loads.splitlines()[1:]:
            name = row.strip().split(" (compatibility version", 1)[0]
            if name.startswith(("/usr/lib/", "/System/Library/")):
                continue
            candidates = [folder / Path(name).name for folder in library_dirs]
            if name.startswith("@loader_path/"):
                candidates.append(binary.parent / name.removeprefix("@loader_path/"))
            elif name.startswith("@executable_path/"):
                candidates.append(wine / "bin" / name.removeprefix("@executable_path/"))
            target = next((candidate for candidate in candidates if candidate.is_file()), None)
            assert target is not None, (binary, name)
            assert target.resolve().is_relative_to(wine), (binary, target)
            pending.append(target)
    print(f"PASS: Wine and DXMT local Mach-O dependency traversal verified {len(inspected)} images")


def main():
    old, shim = map(Path, sys.argv[1:])
    spec = importlib.util.spec_from_file_location("graphics_012", old)
    legacy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(legacy)
    with tempfile.TemporaryDirectory(prefix="DXMT проверка ", dir=os.environ["RUNNER_TEMP"]) as folder:
        root = Path(folder).resolve()
        ai = install_fixture(root, shim)
        env = prototype.launch_env()
        previous = legacy.prepare_dxmt(ai, prototype.fetch, env)
        assert not (previous / "Frameworks").exists()
        original_server = prototype.digest(previous / "bin/wineserver")
        test_session(ai, legacy, env, True, expected_failure=True)
        installed = graphics.prepare_dxmt(ai, prototype.fetch, env)
        assert installed != previous
        failures = []
        for smoke in (True, False):
            try:
                test_session(ai, graphics, env, smoke)
            except AssertionError as error:
                failures.append(error)
                print(f"Wine startup failed (smoke={smoke})\n{error}", flush=True)
        if failures:
            show_crash_reports()
            raise AssertionError("Wine startup validation failed. See the session traces above.")
        assert not (ai / ".runtime/wine").exists()
        assert (ai / ".runtime/wine-dxmt/system.reg").is_file()
        assert prototype.digest(previous / "bin/wineserver") == original_server
        assert "_macdrv_functions" in subprocess.check_output(
            ["nm", "-gU", installed / "lib/wine/x86_64-unix/winemac.so"], text=True)
        check_mach_dependencies(installed)

        def no_download(*args):
            raise AssertionError("Repaired DXMT must be usable offline")

        assert graphics.prepare_dxmt(ai, no_download, env) == installed
        print("PASS: existing 0.1.2 runtime superseded automatically, with repeat offline launch available", flush=True)


if __name__ == "__main__":
    main()
