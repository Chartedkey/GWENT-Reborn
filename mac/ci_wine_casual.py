"""Run the packaged session overlay with a real Wine child, without a game or profiles."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile

sys.path.insert(0, sys.argv[1])
import prototype
import overlay
import launch_options


def probe(root):
    ai = root / "gwent-ai"
    client = root / "client"
    scripts = ai / "scripts"
    for folder in (client, scripts / "lib", ai / ".venv/bin", ai / ".runtime/home", ai / "dist"):
        folder.mkdir(parents=True)
    (ai / ".venv/bin/python").symlink_to(sys.executable)
    prototype.verify(Path(sys.argv[2]), prototype.AI[1])
    with ZipFile(sys.argv[2]) as source:
        for name in ("scripts/lib/playtest-env.sh", "dist/session_net.dylib"):
            (ai / name).write_bytes(source.read("gwent-ai/" + name))
        stock = source.read("gwent-ai/dist/GwentAI.dll")
        for name in launch_options.AI_PATHS:
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(stock)
        launcher = source.read("gwent-ai/scripts/run-local.sh").decode()
        (scripts / "run-local.sh").write_text(overlay.configure_launcher(launcher))
        original = overlay.configure_session(source.read("gwent-ai/scripts/local_session.py").decode())

    # Keep the actual game start call. Replace backend setup and the Windows
    # executable only. The command interpreter checks the inherited environment
    # in Windows, not the values in the parent launching Wine.
    call = original[original.index("        game = start("):original.index('        print(\n            f"Launching Gwent')]
    fixture = r'''import os, subprocess
from pathlib import Path
CLIENT = Path.cwd().parent / "client"
wine = str(Path(os.environ["GWENT_WINE_ROOT"]) / "bin/wine")
def wine_path(path):
    return "Z:" + str(path).replace("/", chr(92))
def start(name, command, env, cwd):
    assert command[0] == wine and len(command) == 2
    if env.get("REBORN_LAN_HTTP"):
        env["WINEDLLOVERRIDES"] = "version=n,b;mscoree,mshtml,winemenubuilder=d"
        env["WINEDEBUG"] = "+loaddll"
        run = subprocess.run(command, cwd=cwd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=90)
        print("Native MelonLoader proxy probe exit:", run.returncode, flush=True)
        if command[1].isascii():
            assert run.returncode == 0, "native proxy failed to load marker or see Mods and credentials"
            assert b'bootstrap.dll" at ' in run.stderr.lower()
        else:
            assert run.returncode == 22, "expected missing bootstrap in the Unicode control"
    else:
        assert command == [wine, str(CLIENT / "Gwent.exe")] or command[1].isascii()
    return subprocess.Popen([wine, "cmd.exe", "/d", "/c", "probe.bat"],
                            cwd=cwd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
def run():
    if False:
            profile = session_profile(RUNTIME, args.username)
            start(name, command, env)
    if False:
        session.game_environment(args, env)
        session.finish(args)
    else:
        env = os.environ.copy()
        env["WINEDEBUG"] = "-all"
        env["WINEDLLOVERRIDES"] = "mscoree,mshtml,winemenubuilder=d"
''' + call + '''
        code = game.wait(timeout=100)
        if code in (11, 12, 13):
            raise RuntimeError("Wine environment missing or incorrect, check " + str(code))
        if code != 0:
            raise RuntimeError("Wine child failed with status " + str(code))
run()
'''
    (scripts / "local_session.py").write_text(fixture)
    for name in ("Gwent.exe", "version.dll", "MelonLoader/Dependencies/Bootstrap.dll"):
        (client / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(sys.argv[3]) / Path(name).name, client / name)
    (client / "Gwent_Data").mkdir()
    (client / "Gwent_Data/globalgamemanagers").touch()
    registry = json.loads((Path(sys.argv[1]) / "preservation-registry.json").read_bytes())
    component = next(c for c in registry["components"] if c["id"] == "mac-dxvk-wine")
    package = Path(sys.argv[3]) / component["file"]
    prototype.fetch(component["source_url"], component["sha256"], package, prototype.launch_env())
    wine = ai / ".local/wine-macos"
    wine.mkdir(parents=True)
    subprocess.run(["tar", "-xJf", package, "-C", wine, "--strip-components=4",
                    "Wine Stable.app/Contents/Resources/wine"], check=True)
    # Deliberately keep synthetic credentials in the parent for the offline case.
    os.environ.update(REBORN_LAN_HTTP="48777", REBORN_LAN_LOCAL_TOKEN="a" * 64)
    for lan in (False, True):
        checks = ['@echo off', 'if not "%GWENT_AI_CASUAL%"=="1" exit /b 11']
        for code, key in enumerate(("REBORN_LAN_HTTP", "REBORN_LAN_LOCAL_TOKEN"), 12):
            expected = os.environ[key] if lan else ""
            checks.append(f'if not "%{key}%"=="{expected}" exit /b {code}')
        marker = client / "env-verified.txt"
        marker.unlink(missing_ok=True)
        checks.append("echo verified>env-verified.txt")
        (client / "probe.bat").write_bytes(("\r\n".join(checks) + "\r\nexit /b 0\r\n").encode())
        lan_mod = client / "Mods/RebornLan.dll"
        assets = launch_options.RESOURCES
        with launch_options.lan_adapter(root, root, lan), launch_options.patched_ai(root):
            for name in launch_options.AI_PATHS:
                assert (root / name).read_bytes() == (assets / "GwentAI.dll").read_bytes()
            assert lan_mod.exists() == lan
            if lan:
                assert lan_mod.read_bytes() == (assets / "RebornLan.dll").read_bytes()
            try:
                prototype.session(root, False, 0, "wine-env", display="game", lan=lan)
            finally:
                # The Wine prefix is private to this one test.
                subprocess.run([wine / "bin/wineserver", "-w"], timeout=60, check=True,
                               env=prototype.launch_env() | {"WINEPREFIX": str(ai / ".runtime/wine"),
                                                             "HOME": str(ai / ".runtime/home")})
        assert all((root / name).read_bytes() == stock for name in launch_options.AI_PATHS)
        assert marker.read_text().strip() == "verified"
        assert not lan_mod.exists()
        if lan and hasattr(launch_options, "loader_path"):
            logs = (ai / ".runtime/reborn-logs").rglob("session.log")
            assert any("[Casual] wine_short_path" in log.read_text() and
                       "Native MelonLoader proxy probe exit: 0" in log.read_text() for log in logs)
            print("PASS: actual 0.5.7 proxy reached marker Bootstrap.dll in Wine with a Unicode install path.")
        assert not any(os.environ["REBORN_LAN_LOCAL_TOKEN"] in log.read_text(errors="replace")
                       for log in (ai / ".runtime/reborn-logs").rglob("*.log"))
        print("PASS: Wine child environment", "LAN" if lan else "offline", flush=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="Wine Casual Игрок 日本 ") as folder:
        probe(Path(folder).resolve())
