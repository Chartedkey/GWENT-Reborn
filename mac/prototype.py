#!/usr/bin/env python3
"""Mac 0A-2. Prepare once, check routing, run one local Practice session."""
import argparse
import contextlib
from contextlib import suppress
from datetime import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import stat
import subprocess
import sqlite3
import sys
import tempfile
import unicodedata
import zipfile

import card_text
import graphics
import launch_options
try:
    import local_profiles
    import unified_profiles
    import voice_pilot
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import local_profiles
    import unified_profiles
    import voice_pilot
import overlay
import portable
import profile_registration
import support

AI = (
    "https://github.com/brittain9/gwent-ai/releases/download/v0.5.0/gwent-ai-v0.5.0.zip",
    "d4b061f6bd949a314d3d9e87ed7e6854eb4bba6f11d14761f7cb48a43629eb11",
)
UNITY = (
    "https://security-patches.unity.com/bc0977e0-21a9-4f6e-9414-4f44b242110a/winplayers/"
    "9a4698ca96b3035c16bd3f2ec27880782d21d0bd/UnityPlayerP.dll",
    "9af1cd57294d0435213661096aab7c50b6ff19ea64a95cec24045e731d9cb817",
)
AI_DLL = "054c8bfd66f2cfae2be486c8add319226aa485e3c93332474e114fe070594a26"
ARCHIVE_SIZE = 2428834206
ARCHIVE = "145cb314466fae0c8db0347875d2468f20d8281c3cee0fcdbe32758aee1235ff"
GAME = "bacc0d9774640213f698ae0400023041f8df5aba753ea595fa3b449206198231"
ORIGINAL_UNITY = "c3be8f2223a10315cc110f13a3c3899f251ab9cd9c82c98c0d3e4881e1af14c6"
PINNED_COMPONENTS = (
    "client/Gwent.exe", "client/UnityPlayer.dll", "client/version.dll",
    "client/Mods/GwentAI.dll", "client/Mods/GwentBetaRestorationMod.dll",
    "client/MelonLoader/0Harmony.dll", "client/MelonLoader/MelonLoader.dll",
    "client/Gwent_Data/StreamingAssets/Settings/config.json",
    "client/Gwent_Data/StreamingAssets/Settings/Launch.cfg",
    "client/Gwent_Data/StreamingAssets/data_definitions",
    "gwent-ai/dist/GwentBetaRestorationMod.dll", "gwent-ai/dist/host/GwentHost.exe",
    "gwent-ai/dist/host/GwentAI.dll", "gwent-ai/dist/session_net.dylib",
    "gwent-ai/dist/netprobe.exe", "gwent-ai/dist/GalaxyCommunication.exe",
    "gwent-ai/scripts/run-local.sh", "gwent-ai/scripts/local_session.py",
    "gwent-ai/scripts/reborn_mac_probe.py", "gwent-ai/platform/macos/session.sb",
    "gwent-ai/server/host_nginx.conf", "gwent-ai/.runtime/hosts",
    "gwent-ai/.runtime/certs/fake.crt", "gwent-ai/.local/nginx/sbin/nginx",
    "gwent-ai/.local/mono-x86_64/bin/mono", "gwent-ai/.local/wine-macos/bin/wine",
)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(path, expected):
    if digest(path) != expected:
        raise ValueError(f"SHA-256 mismatch: {path.name}")


def safe_extract(archive, target, required_prefix=None):
    """Reject ambiguous names and special entries before writing any file."""
    with zipfile.ZipFile(archive) as source:
        entries = source.infolist()
        if len(entries) > 40000 or sum(item.file_size for item in entries) > 10 * 1024**3:
            raise ValueError("ZIP exceeds preparation limits")
        seen = {}
        for item in entries:
            name = item.orig_filename.removesuffix("/")
            parts = name.split("/")
            if any(part in ("", ".", "..") or part.endswith((" ", "."))
                   or any(c in part for c in '\\:\x00') for part in parts):
                raise ValueError(f"Unsafe ZIP path: {name!r}")
            if required_prefix and (parts[0] != required_prefix or
                                    (len(parts) == 1 and not item.is_dir())):
                raise ValueError(f"ZIP entry outside {required_prefix}")
            mode = stat.S_IFMT(item.external_attr >> 16)
            if mode not in (0, stat.S_IFDIR if item.is_dir() else stat.S_IFREG):
                raise ValueError(f"Unsupported ZIP entry: {name!r}")
            for i in range(1, len(parts) + 1):
                prefix = "/".join(parts[:i])
                key = unicodedata.normalize("NFC", prefix).casefold()
                is_dir = i < len(parts) or item.is_dir()
                previous = seen.get(key)
                if previous and (previous[:2] != (prefix, is_dir) or
                                 previous[2] and i == len(parts)):
                    raise ValueError(f"Colliding ZIP path: {prefix!r}")
                seen[key] = (prefix, is_dir, i == len(parts) or bool(previous and previous[2]))
        for item in entries:
            path = target / item.filename
            if item.is_dir():
                path.mkdir(parents=True, exist_ok=True)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            with source.open(item) as reader, path.open("xb") as writer:
                shutil.copyfileobj(reader, writer)
            if (item.external_attr >> 16) & 0o111:
                path.chmod(0o700)


def run(command, *, cwd, env):
    subprocess.run(command, cwd=cwd, env=env, check=True)


def fetch(url, expected, target, env):
    if target.exists():
        verify(target, expected)
        return
    file, name = tempfile.mkstemp(prefix=".download-", dir=target.parent)
    os.close(file)
    pending = Path(name)
    try:
        run(["/usr/bin/curl", "-fsSL", "--proto", "=https", "--proto-redir", "=https",
             "--connect-timeout", "20", "--max-time", "900", "--output", str(pending), url],
            cwd=target.parent, env=env)
        verify(pending, expected)
        pending.replace(target)
    finally:
        pending.unlink(missing_ok=True)


@contextlib.contextmanager
def voice_session(storage, mode):
    if not storage:
        yield
        return
    assets = Path(__file__).with_name("session-assets")
    module = assets / voice_pilot.DLL
    if mode == "disabled" and not voice_pilot.needs_cleanup(storage.root):
        yield
        return
    try:
        # Keep assets tied to the signed application, including when cleaning
        # up a previous interrupted session.
        verify(module, json.loads((assets / "manifest.json").read_text())["voice_sha256"])
        voice_pilot.attach(storage.root, module, mode)
    except (OSError, ValueError, KeyError) as exc:
        raise ValueError(f"REBORN_VOICE_C1 {exc}") from exc
    try:
        yield
    finally:
        if mode != "disabled":
            try:
                voice_pilot.cleanup(storage.root, module)
            except (OSError, ValueError) as exc:
                raise ValueError(f"REBORN_VOICE_C1 {exc}") from exc


def launch_env(difficulty="hard"):
    env = {key: value for key, value in os.environ.items()
           if key in ("HOME", "USER", "LOGNAME", "TMPDIR", "LANG", "TERM") or key.startswith("LC_")}
    return env | {
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        "PYTHONDONTWRITEBYTECODE": "1", "GWENT_AI_TIER": difficulty,
        "GWENT_AI_THINK_MS": "20000", "GWENT_AI_COACH": "0",
        "GWENT_AI_EMOTES": "0", "GWENT_AI_ARENA": "0",
        "GWENT_WORKER_RUNTIME": "mono",
        "GWENT_SESSION_PROGRAM": "scripts/local_session.py",
    }


def component_manifest(root, boundary=None):
    paths = [root / name for name in PINNED_COMPONENTS]
    # The game inherits the native plugins and managed gameplay assemblies.
    # Record them as well as shipped D3D replacements and Python server code.
    for folder in ("client/Gwent_Data/Managed", "client/Gwent_Data/Plugins",
                   "gwent-ai/.local/dxvk-macos", "gwent-ai/server/deploy"):
        paths.extend(path for path in (root / folder).rglob("*")
                     if path.suffix.lower() in (".dll", ".exe", ".py") and path.is_file())
    manifest = {}
    for path in paths:
        if not path.resolve().is_relative_to(boundary or root):
            raise ValueError(f"Component resolves outside the private workspace: {path.name}")
        manifest[path.relative_to(root).as_posix()] = digest(path)
    return manifest


def assert_authoritative_components(root):
    ai = root / "gwent-ai"
    client = root / "client"
    verify(client / "Gwent.exe", GAME)
    verify(client / "UnityPlayer.dll", UNITY[1])
    patched = json.loads(Path(__file__).with_name("restoration-tls.delta.json").read_text())
    for path in (ai / "dist/GwentBetaRestorationMod.dll", client / "Mods/GwentBetaRestorationMod.dll"):
        verify(path, patched["output_sha256"])
    for path in (client / "Mods/GwentAI.dll", ai / "dist/GwentAI.dll",
                 ai / "dist/host/GwentAI.dll", ai / "dist/host-core/GwentAI.dll"):
        verify(path, AI_DLL)
    card_text.verify_mechanics(root / card_text.DEFINITIONS)


def require_ready(root, ready, boundary=None):
    if not ready.is_file():
        raise ValueError("Prepare the prototype first.")
    assert_authoritative_components(root)
    if json.loads(ready.read_text()) != component_manifest(root, boundary):
        raise ValueError("Prepared component hashes or paths changed. Inspect the private workspace.")


def configure_profiles(text, storage=None):
    base = "Profiles"
    profile_root = f"Path({str(storage.path(base))!r})" if storage else "RUNTIME"
    history = f"Path({str(storage.path(base + '/History'))!r})" if storage else 'ROOT / "data" / "human-games"'
    text = overlay.replace_once(text, "            profile = session_profile(RUNTIME, args.username)", f'''
            import runpy
            profiles = runpy.run_path({str(Path(local_profiles.__file__).resolve())!r})
            profile_root = {profile_root}
            create_profile = os.environ.get("REBORN_CREATE_PROFILE")
            if create_profile is None and not profiles["users"](profile_root):
                raise ValueError("Сначала создайте локальный профиль в лаунчере.")
            profile = profiles["session_profile"](profile_root, request, default_username, create_profile)
            if create_profile is not None:
                return'''.lstrip("\n"))
    text = overlay.replace_once(text, "        session.game_environment(args, env)", f'''
        session.game_environment(args, env)
        games = profiles["match_dir"]({history}, profile["id"])
        previous_reports = set(games.glob("*.json"))
        env["GWENT_GAMES_DIR"] = wine_path(games)'''.lstrip("\n"))
    return overlay.replace_once(text, "        session.finish(args)", '''
        if "previous_reports" in locals():
            profiles["record_profile"](games, previous_reports, profile["id"])
        session.finish(args)'''.lstrip("\n"))


def reports(root, storage=None):
    runtime = root / "gwent-ai" / ".runtime"
    uid = local_profiles.cached(storage.path("Profiles") if storage else runtime).get("id")
    if type(uid) is not int or uid <= 0:
        return set()
    directory = (storage.path(f"Profiles/History/ByProfile/{uid}") if storage else
                 root / "gwent-ai" / "data" / "human-games" / "profiles" / str(uid))
    return set(directory.glob("*.json"))


def session(root, check, workers, stage, difficulty="hard", renderer="dxvk",
            speed="stock", pace="original", display="windowed", width=1280, height=720, work_areas="",
            desktop_width=0, client_width=0, create_profile=None, storage=None, lan=False, voice_mode="disabled"):
    ai = root / "gwent-ai"
    log_root = storage.path("Logs/macOS/Sessions") if storage else ai / ".runtime/reborn-logs"
    log_root.mkdir(mode=0o700, exist_ok=True)
    started = datetime.now().timestamp()
    label = f"{datetime.now().astimezone():%Y%m%d-%H%M%S}-{os.getpid()}"
    logs = Path(tempfile.mkdtemp(prefix=label + "-", suffix="-" + stage, dir=log_root))
    env = storage_env(storage, difficulty) | {"REBORN_MAC_RUN_LOGS": str(logs)}
    if voice_mode != "disabled":
        env["REBORN_VOICE_C11_MODE"] = voice_mode
    fetch_asset = (lambda url, sha, path, env: storage.fetch(fetch, url, sha, path, env)) if storage else fetch
    command = ["/bin/bash", str(ai / "scripts/run-local.sh")]
    transform = None
    if check:
        command += ["--smoke"]
    elif create_profile is not None:
        env["REBORN_CREATE_PROFILE"] = create_profile
        def transform(source):
            source = configure_profiles(source, storage)
            return overlay.replace_once(
                source, '            start(name, command, env)',
                f'''            if name == "server":
                command = [sys.executable, "-B", {str(Path(profile_registration.__file__).resolve())!r}, command[1]]
            start(name, command, env)''')
    else:
        env["GWENT_AI_CASUAL"] = "1"
        env.update(launch_options.overrides(speed, pace, display, width, height, work_areas,
                                            desktop_width, client_width))
        command += ["--workers", str(workers)]
        if display in ("windowed", "maximized"):
            command.append("--windowed")
        def transform(source):
            return launch_options.configure_game(configure_profiles(source, storage), display, lan=lan)
    if lan:
        base_transform = transform
        if not check and create_profile is None:
            port = os.environ.get("REBORN_LAN_HTTP", "")
            token = os.environ.get("REBORN_LAN_LOCAL_TOKEN", "")
            if not port.isascii() or not port.isdecimal() or not 1 <= int(port) <= 65535 or (
                    len(token) != 64 or set(token) - set("0123456789abcdef")):
                raise ValueError("Активное LAN-подключение не подтверждено.")
            env.update(REBORN_LAN_HTTP=port, REBORN_LAN_LOCAL_TOKEN=token)
            client_log = str(logs / "lan-client.log")

        def transform(source):
            if base_transform:
                source = base_transform(source)
            if not check and create_profile is None:
                helper = str(Path(__file__).with_name("lan") / "backend.py")
                source = overlay.replace_once(source, "        session.game_environment(args, env)",
                    f"        session.game_environment(args, env)\n"
                    f"        env['REBORN_LAN_CLIENT_LOG'] = wine_path(Path({client_log!r}))")
                source = overlay.replace_once(source, '            start(name, command, env)',
                    f'''            if name == "server":
                command = [sys.executable, "-B", {helper!r}, command[1]]
            start(name, command, env)''')
            return source

    if voice_mode != "disabled":
        base_transform = transform
        voice_pack = str(storage.path("Game/Client/Plugins/RebornVoice.C1"))

        def transform(source):
            return overlay.replace_once(base_transform(source), "        session.game_environment(args, env)",
                f"        session.game_environment(args, env)\n"
                f"        env['REBORN_VOICE_C11_PACK'] = wine_path(Path({voice_pack!r}))")

    playing = not check and create_profile is None
    client = root / "client"
    short = playing and display == "game" and (lan or not str(client).isascii() or len(str(client)) > 160)
    with (launch_options.loader_path(client, short) as game_exe, (logs / "session.log").open("w") as log,
          graphics.session_environment(ai, renderer, fetch_asset, env, transform, storage) as env):
        if game_exe:
            env["REBORN_MAC_GAME_EXE"] = game_exe
        if playing and lan:
            env["GWENT_WINE_DEBUG"] = "+loaddll"
            log.write("[Casual] wine_mods_verified\n")
        print(f"Графический слой: {renderer.upper()}. Журналы: {logs}", flush=True)
        log.write(f"Renderer: {renderer.upper()}\n")
        if create_profile is not None:
            data = (storage.path("Profiles/ServerData")
                    if storage else ai / ".runtime/server-data")
            print("Checking the local server card definitions.", file=log, flush=True)
            try:
                profile_registration.recover_definitions(root / card_text.DEFINITIONS,
                                                         ai / "server/deploy", data / "Data_definitions")
            except (OSError, ValueError, zipfile.BadZipFile):
                import traceback
                traceback.print_exc(file=log)
                raise
        for args in (["/usr/bin/sw_vers"], ["/usr/sbin/sysctl", "-n", "hw.memsize"]):
            subprocess.run(args, stdout=log, stderr=subprocess.STDOUT, check=True)
        log.flush()
        child = subprocess.Popen(command, cwd=ai, env=env, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True, errors="replace", start_new_session=True)
        handlers = {}

        def stop(signum, _frame):
            if child.poll() is None:
                child.send_signal(signum)

        try:
            for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
                handlers[sig] = signal.signal(sig, stop)
            with child.stdout as output:
                for line in output:
                    print(line, end="", flush=True)
                    log.write(line)
                    log.flush()
            if code := child.wait():
                detail = failure_detail([*sorted(logs.glob("worker-*.log")), logs / "game.log", logs / "server.log", logs / "session.log"])
                raise ValueError(detail or f"Игровой процесс завершился с кодом {code}. Журнал: {logs / 'session.log'}")
        finally:
            for sig, previous in handlers.items():
                signal.signal(sig, previous)
            if child.poll() is None:
                child.terminate()
                child.wait()
            if not check:
                with suppress(OSError):
                    graphics.capture_unity_log(ai, renderer, logs, started)
            if playing:
                with suppress(OSError):
                    events, warning = launch_options.loader_report(client, logs, started, lan)
                    for event in events:
                        log.write(f"[Casual] {event}\n")
                    if warning:
                        print(warning, flush=True)


def failure_detail(paths):
    for path in paths:
        if not path.is_file():
            continue
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - 32768))
            lines = stream.read().decode(errors="replace").splitlines()
        for line in reversed(lines):
            if any(word in line.lower() for word in ("does not match", "exception:",
                   "address already in use", "permission denied", "fatal", "error:", "failed",
                   "did not start", "runtimeerror:")):
                return line.strip()[:360]
    return None


def discover_archive(folder):
    directories = [folder]
    if folder.name == "GWENT Reborn":
        directories.append(folder.parent)
    for directory in directories:
        for path in sorted(directory.iterdir()):
            try:
                if (path.suffix.lower() == ".zip" and path.is_file() and
                        path.stat().st_size == ARCHIVE_SIZE and digest(path) == ARCHIVE):
                    return path.resolve()
            except OSError:
                continue
    return None


def storage_env(storage, difficulty="hard"):
    env = launch_env(difficulty)
    if storage:
        home = str(storage.path("Runtime/macOS/Home"))
        env.update(HOME=home, REBORN_MAC_HOME=home, TMPDIR=str(storage.path("Cache/Sessions")),
                   REBORN_BOOTSTRAP_PYTHON=sys.executable,
                   REBORN_DXVK_WINE=str(storage.path("Runtime/macOS/Renderers/DXVK/wine-macos")),
                   REBORN_DXVK_LIBS=str(storage.path("Runtime/macOS/Renderers/DXVK/dxvk-macos")))
    return env


def stage_portable(storage, archive, env, support_archive):
    staging = storage.path("Cache/Staging/prepare")
    marker = storage.path("Integrity/Imports/macOS-staging")
    if not marker.exists():
        if storage.ai.exists() or storage.client.exists():
            raise ValueError("An existing game or runtime needs inspection before a new import.")
        if staging.exists():
            shutil.rmtree(staging)
        staging.mkdir(mode=0o700)
        downloads = storage.path("Cache/Downloads")
        release, unity = downloads / "gwent-ai-v0.5.0.zip", downloads / "UnityPlayerP.dll"
        storage.fetch(fetch, *AI, release, env)
        storage.fetch(fetch, *UNITY, unity, env)
        print("Распаковка проверенного оригинального архива…", flush=True)
        safe_extract(release, staging, "gwent-ai")
        safe_extract(archive, staging / "client")
        work = staging / "client"
        verify(work / "Gwent.exe", GAME)
        verify(work / "UnityPlayer.dll", ORIGINAL_UNITY)
        shutil.copyfile(unity, work / "UnityPlayer.dll")
        ai = staging / "gwent-ai"
        overlay.apply(ai)
        overlay.portable_scripts(ai)
        support.install(support_archive, ai, staging / "support")
        marker.parent.mkdir(mode=0o700, exist_ok=True)
        storage.write_json(marker, {"archive": ARCHIVE})
    if json.loads(marker.read_text()) != {"archive": ARCHIVE}:
        raise ValueError("Invalid preparation transaction.")
    for name, destination in (("gwent-ai", storage.ai), ("client", storage.client)):
        source = storage.path(f"Cache/Staging/prepare/{name}")
        if source.exists() and not destination.exists():
            source.rename(destination)
        elif source.exists() or not destination.is_dir():
            raise ValueError("Incomplete preparation; inspect the installation logs.")
    storage.bind(create=True)
    imported = storage.path("Integrity/Imports/macOS-client.json")
    storage.write_json(imported, {"archive": ARCHIVE})
    marker.unlink()
    if staging.exists():
        shutil.rmtree(staging)


def prepare(root, archive, ready, storage=None):
    transactions = storage.transactions if storage else None
    boundary = storage.root if storage else None
    if storage:
        selected = storage.path(f"Original/Archives/{portable.ARCHIVE_NAME}")
        storage.persist(archive, selected, ARCHIVE, ARCHIVE_SIZE)
        archive = selected
    else:
        verify(archive, ARCHIVE)
    if ready.exists():
        card_text.recover(root, transactions)
        require_ready(root, ready, boundary)
        print("The original archive and prepared installation are already verified.")
        return
    env = storage_env(storage)
    imported = storage.path("Integrity/Imports/macOS-client.json") if storage else root / "launcher-client-imported"
    support_archive = Path(os.environ.get("REBORN_MAC_SUPPORT", Path(__file__).with_name("support"))) / "runtime.tar.xz"
    if imported.is_file() or (not storage and (root / "gwent-ai").is_dir() and (root / "client").is_dir()):
        verify(root / "client/Gwent.exe", GAME)
        verify(root / "client/UnityPlayer.dll", UNITY[1])
        print("Продолжается подготовка уже импортированной копии…", flush=True)
    elif storage:
        stage_portable(storage, archive, env, support_archive)
    else:
        for name in ("gwent-ai", "client"):
            if (root / name).exists():
                raise ValueError("Incomplete preparation. Preserve its logs and use a new REBORN_MAC_ROOT.")
        if not support_archive.is_file():
            raise ValueError("Use the Mac 0A-2 CI artifact containing mac/support/runtime.tar.xz.")
        cache = root / "downloads"
        cache.mkdir(mode=0o700, exist_ok=True)
        release, unity = cache / "gwent-ai-v0.5.0.zip", cache / "UnityPlayerP.dll"
        print("Downloading verified upstream and Unity components…", flush=True)
        fetch(*AI, release, env)
        fetch(*UNITY, unity, env)
        with tempfile.TemporaryDirectory(prefix="stage-", dir=root) as scratch:
            staging = Path(scratch)
            print("Importing the verified local archive…", flush=True)
            safe_extract(release, staging, "gwent-ai")
            safe_extract(archive, staging / "client")
            work = staging / "client"
            verify(work / "Gwent.exe", GAME)
            verify(work / "UnityPlayer.dll", ORIGINAL_UNITY)
            shutil.copyfile(unity, work / "UnityPlayer.dll")
            overlay.apply(staging / "gwent-ai")
            support.install(support_archive, staging / "gwent-ai", staging / "support")
            for name in ("gwent-ai", "client"):
                (staging / name).rename(root / name)
        imported.touch()
    ai = root / "gwent-ai"
    print("Preparing the upstream macOS runtime…", flush=True)
    with contextlib.ExitStack() as temporary:
        if storage:
            storage.bind()
            storage.seed_downloads(fetch, env)
            registry = Path(__file__).with_name("preservation-registry.json")
            if registry.is_file():
                from urllib.request import build_opener
                from dependency_archive import HTTPSOnly, fetch as fetch_preserved, registry as read_registry
                wheel = next(item for item in read_registry(registry) if item["id"] == "websockets-mac")
                saved = storage.archive_for(wheel)
                if not saved.exists():
                    fetch_preserved(wheel, saved, build_opener(HTTPSOnly()).open)
                isolated = Path(temporary.enter_context(tempfile.TemporaryDirectory(
                    prefix="wheel-", dir=storage.path("Cache/Staging"))))
                storage.persist(saved, isolated / saved.name, wheel["sha256"], wheel["size_bytes"])
                env |= {"UV_NO_INDEX": "1", "UV_FIND_LINKS": str(isolated)}
        prepare_log = storage.path("Logs/macOS/prepare.log") if storage else root / "prepare.log"
        with prepare_log.open("w") as log:
            print(f"Setup log: {log.name}", flush=True)
            result = subprocess.run(["/bin/bash", "scripts/setup.sh", "--play", "--prebuilt"],
                                    cwd=ai, env=env, stdout=log, stderr=subprocess.STDOUT)
            if result.returncode:
                detail = failure_detail([prepare_log])
                raise ValueError(detail or f"Подготовка завершилась с кодом {result.returncode}. См. prepare.log.")
    assert_authoritative_components(root)
    session(root, True, 1, "prepare-check", storage=storage)
    if storage:
        storage.import_dependencies(storage.path("Cache/Downloads"))
        storage.write_json(ready, component_manifest(root, boundary))
    else:
        pending = ready.with_suffix(".part")
        pending.write_text(json.dumps(component_manifest(root), indent=2, sort_keys=True) + "\n")
        pending.replace(ready)
        imported.unlink(missing_ok=True)


@contextlib.contextmanager
def exclusive(root):
    with (root / "prototype.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("A preparation or game session already holds this workspace.") from exc
        yield


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--portable", action="store_true")
    parser.add_argument("--lan-profile", action="store_true", help=argparse.SUPPRESS)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("prepare").add_argument("archive", type=Path)
    commands.add_parser("check")
    commands.add_parser("init")
    commands.add_parser("import-dependencies").add_argument("source", type=Path)
    diagnostics = commands.add_parser("export")
    diagnostics.add_argument("output", type=Path, nargs="?")
    diagnostics.add_argument("--version")
    profile_tools = commands.add_parser("profiles")
    profile_tools.add_argument("--select", type=int)
    commands.add_parser("profile-sync").add_argument("operation", nargs=argparse.REMAINDER)
    commands.add_parser("profile-unify").add_argument("operation", nargs=argparse.REMAINDER)
    new_profile = commands.add_parser("profile-create")
    new_profile.add_argument("--first", action="store_true")
    new_profile.add_argument("username")
    commands.add_parser("discover").add_argument("folder", type=Path)
    play = commands.add_parser("play")
    play.add_argument("--difficulty", choices=("easy", "normal", "hard", "impossible"), default="hard")
    play.add_argument("--workers", type=int, choices=[1, 2, 4, 6], default=1)
    play.add_argument("--speed", choices=launch_options.CLOCKS, default="stock")
    play.add_argument("--pace", choices=("original", "fast"), default="original")
    play.add_argument("--display", choices=("game", "windowed", "maximized", "fullscreen"), default="game")
    play.add_argument("--width", type=int, choices=range(1, 1281), default=1280, metavar="1..1280")
    play.add_argument("--height", type=int, choices=range(1, 721), default=720, metavar="1..720")
    play.add_argument("--work-areas", default="", help=argparse.SUPPRESS)
    play.add_argument("--desktop-width", type=int, choices=launch_options.DESKTOP_WIDTHS, default=0,
                      help=argparse.SUPPRESS)
    play.add_argument("--window-client-width", type=launch_options.manual_width, default=0,
                      help=argparse.SUPPRESS)
    play.add_argument("--renderer", choices=("dxvk", "dxmt"), default="dxvk")
    play.add_argument("--profile-sync", action="store_true")
    play.add_argument("--voice-pilot", choices=voice_pilot.MODES, default="disabled")
    commands.add_parser("voice-import").add_argument("archive", type=Path)
    play.add_argument("--ru", action="store_true", help="use original Russian card texts for this session")
    args = parser.parse_args()
    if platform.system() != "Darwin" or os.geteuid() == 0:
        parser.error("Use run.command on macOS as a regular user.")
    try:
        storage = portable.Storage(args.root) if args.portable else None
        if args.action == "play" and args.voice_pilot != "disabled" and not storage:
            raise ValueError("REBORN_VOICE_C1 Пилоту требуется переносимая установка.")
        lan = args.lan_profile
        if lan and (not storage or args.action not in ("profiles", "profile-create", "play")):
            raise ValueError("LAN profile requires a portable game session.")
        if args.action in ("init", "import-dependencies", "export", "voice-import"):
            if not storage:
                raise ValueError("This operation requires a Storage C.1 installation.")
            if args.action == "init":
                run(["/usr/bin/codesign", "--verify", "--deep", "--strict",
                     str(storage.path("GWENT Reborn.app"))], cwd=storage.root, env=launch_env())
                storage.initialize()
            elif args.action == "import-dependencies":
                with storage.exclusive():
                    print(f"Проверено и сохранено архивов: {storage.import_dependencies(args.source)}")
            elif args.action == "voice-import":
                with storage.exclusive():
                    voice_pilot.import_pack(storage.root, args.archive.absolute())
                    print("Частный пакет Voice C.1 проверен и сохранён.")
            else:
                storage.diagnostic(args.output, args.version)
            return
        if args.action == "profile-sync":
            import profile_sync
            from app.migration import authority
            if not storage or len(args.operation) not in (2,3):
                raise ValueError("Portable profile required")
            with storage.exclusive(), authority(storage):
                print(json.dumps(profile_sync.command(storage.root,*args.operation)))
            return
        if args.action == "profile-unify":
            if not storage:
                raise ValueError("This operation requires portable storage.")
            from app.migration import authority
            with storage.exclusive(), authority(storage):
                unified_profiles.main(["--root", str(storage.root), *args.operation])
            return
        if args.action == "discover":
            candidate = storage.path(f"Original/Archives/{portable.ARCHIVE_NAME}") if storage else None
            if candidate is None or not candidate.is_file():
                candidate = discover_archive(args.folder.resolve())
            print(json.dumps(str(candidate) if candidate else None), flush=True)
            return
        if args.action not in ("profiles", "profile-create") and subprocess.run(
            ["/usr/bin/arch", "-x86_64", "/usr/bin/true"], capture_output=True
        ).returncode:
            parser.exit(1, "REBORN_ROSETTA\n")
        root = storage.work if storage else args.root.resolve(strict=True)
        ready = storage.ready if storage else root / "ready.json"
        transactions = storage.transactions if storage else None
        boundary = storage.root if storage else None
        from app.migration import authority
        with (storage.exclusive() if storage else exclusive(root)), authority(storage):
            if storage:
                unified_profiles.recover(storage.root)
                if lan:
                    try:
                        unified_profiles.require_lan(storage.root)
                    except ValueError as exc:
                        raise ValueError(f"REBORN_PROFILE_MODE {exc}") from exc
            if storage and ready.exists():
                storage.bind()
                storage.rebind_python()
            runtime = storage.path("Profiles") if storage else root / "gwent-ai" / ".runtime"
            if args.action == "profiles":
                if args.select is not None:
                    local_profiles.select(runtime, args.select)
                print(json.dumps(local_profiles.catalog(runtime), ensure_ascii=True))
                return
            launch_options.recover(root, transactions, boundary)
            if args.action == "prepare":
                prepare(root, args.archive.absolute(), ready, storage)
            else:
                card_text.recover(root, transactions)
                require_ready(root, ready, boundary)
                renderer = args.renderer if args.action == "play" else "dxvk"
                # Neither profile registration nor the smoke check should load
                # a pilot left by an interrupted launcher.
                with voice_session(storage, "disabled"):
                    pass
                if args.action == "profile-create":
                    if args.first and local_profiles.users(runtime):
                        raise ValueError("Локальный профиль уже существует. Нажмите «Играть» снова.")
                    session(root, False, 0, "profile-create", create_profile=args.username, storage=storage, lan=lan)
                    return
                if args.action == "play":
                    catalog = local_profiles.catalog(runtime)
                    if not catalog["profiles"]:
                        raise ValueError("Сначала создайте локальный профиль в лаунчере.")
                    if catalog["active_id"] is None:
                        raise ValueError("Сначала выберите локальный профиль в лаунчере.")
                    if lan and os.environ.get("REBORN_LAN_PROFILE_ID") != str(catalog["active_id"]):
                        raise ValueError("REBORN_PROFILE_MODE Активный профиль изменился. Подключитесь к LAN заново.")
                    if args.profile_sync and lan:
                        import profile_sync
                        result = profile_sync.command(storage.root,catalog["active_id"])
                        if result["code"] in ("conflict","local-changed","diverged","wrong-server","identity-conflict"):
                            raise ValueError("REBORN_SYNC_CONFLICT")
                session(root, True, 1, "check", renderer=renderer, storage=storage, lan=lan)
                if args.action == "play":
                    before = reports(root, storage)
                    with launch_options.lan_adapter(root, boundary, lan), launch_options.patched_ai(root, transactions, boundary), (
                        card_text.localized(root, transactions) if args.ru else contextlib.nullcontext()
                    ), voice_session(storage, "disabled" if lan else args.voice_pilot):
                        session(root, False, args.workers, "practice", args.difficulty, renderer,
                                args.speed, args.pace, args.display, args.width, args.height, args.work_areas,
                                args.desktop_width, args.window_client_width, storage=storage, lan=lan,
                                voice_mode="disabled" if lan else args.voice_pilot)
                    if args.profile_sync and lan:
                        result = profile_sync.command(storage.root,catalog["active_id"])
                        print("PROFILE_SYNC",result["code"],flush=True)
                    added = len(reports(root, storage) - before)
                    print(f"New match reports: {added}. Local history is grouped by profile ID.")
    except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
        parser.exit(1, f"Mac 0A-2: {exc}\n")


if __name__ == "__main__":
    main()
