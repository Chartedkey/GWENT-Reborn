"""Assemble the x64 offline runtime from hash-pinned distribution files."""
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile

BASE = Path(__file__).resolve().parents[1]
LOCK = json.loads((BASE / "security/runtime-lock.json").read_text(encoding="utf-8"))
WORKER_PORT_START = 39057

def fetch(item, cache):
    target = cache / item["file"]
    if not target.is_file():
        with urllib.request.urlopen(item["url"], timeout=60) as response, target.open("xb") as output:
            shutil.copyfileobj(response, output)
    with target.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != item["sha256"]:
            raise ValueError(f"SHA-256 mismatch: {target.name}")
    return target

def destination(root, name):
    parts = PurePosixPath(name).parts
    if not parts or PurePosixPath(name).is_absolute() or any(
        p in {"..", "."} or ":" in p or "\\" in p for p in parts
    ):
        raise ValueError(f"Unsafe runtime archive entry: {name}")
    return root.joinpath(*parts)

def expand(archive, root, prefix="", wheel=False):
    with zipfile.ZipFile(archive) as source:
        for entry in source.infolist():
            if entry.is_dir():
                continue
            if (entry.external_attr >> 16) & 0xF000 == stat.S_IFLNK:
                raise ValueError(f"Unexpected symlink in {archive.name}")
            if not entry.filename.startswith(prefix):
                raise ValueError(f"Missing prefix in {archive.name}")
            name = entry.filename[len(prefix):]
            # UnityPy imports the MIT Python wrapper for audio conversion.
            # The proprietary FMOD runtime is unnecessary for deck extraction.
            if wheel and name.startswith("fmod_toolkit/libfmod/"):
                continue
            head, _, tail = name.partition("/")
            if wheel and head.endswith(".data"):
                kind, _, relative = tail.partition("/")
                if kind not in {"purelib", "platlib"}:
                    raise ValueError(f"Unsupported wheel layout in {archive.name}: {name}")
                name = relative
            path = destination(root, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            with source.open(entry) as data, path.open("xb") as output:
                shutil.copyfileobj(data, output)

def extract_tpk(archive, site):
    with tarfile.open(archive, "r:gz") as source:
        for entry in source.getmembers():
            _, _, name = entry.name.partition("/")
            if not entry.isfile():
                continue
            if name == "LICENSE":
                name = "tpk_ar/LICENSE"
            if not name.startswith("tpk_ar/"):
                continue
            path = destination(site, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            with source.extractfile(entry) as data, path.open("xb") as output:
                shutil.copyfileobj(data, output)

def replace(path, old, new):
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise ValueError(f"Upstream anchor changed in {path.name}")
    path.write_text(text.replace(old, new), encoding="utf-8", newline="\n")

def assemble(root, cache, storage_b2=False):
    python = root / "python"
    site = python / "site-packages"
    ai = root / "ai"
    expand(fetch(LOCK["python"], cache), python)
    expand(fetch(LOCK["dotnet"], cache), root / "dotnet")
    expand(fetch(LOCK["ai"], cache), ai, "gwent-ai/")
    for item in LOCK["wheels"]:
        expand(fetch(item, cache), site, wheel=True)
    extract_tpk(fetch(LOCK["tpk"], cache), site)
    (python / "python313._pth").write_text(
        "python313.zip\n.\nsite-packages\n../ai/scripts\n../ai/server/deploy\n../ai\n", encoding="ascii"
    )
    patch = BASE / "security/gwent-ai-v0.5.0-windows.patch"
    paths = ai / "scripts/windows_paths.py"
    play = ai / "scripts/windows_play.py"
    session = ai / "scripts/windows_session.py"
    for script in (paths, play, session):
        script.write_bytes(script.read_bytes().replace(b"\r\n", b"\n"))
    subprocess.run(["git", "init", "--quiet"], cwd=ai, check=True)
    subprocess.run(["git", "apply", "--whitespace=nowarn", "-"], cwd=ai, check=True,
                   input=patch.read_bytes().replace(b"\r\n", b"\n"))
    shutil.rmtree(ai / ".git")
    replace(ai / "scripts/local_session.py", "        self.port = free_port()",
            f'        self.port = {WORKER_PORT_START} + index if sys.platform == "win32" else free_port()')
    native = ai / "platform/windows/session_net.c"
    replace(native, "#include <wchar.h>", """#include <wchar.h>
#ifdef _MSC_VER
#include <intrin.h>
#define __builtin_return_address(n) _ReturnAddress()
#endif""")
    replace(native, "static INT WSAAPI hook_getaddrinfo(",
            (BASE / "Network/loopback.inc").read_text(encoding="utf-8") +
            "\nstatic INT WSAAPI hook_getaddrinfo(")
    replace(native, "    if (entry < 0) return real_getaddrinfo(node, service, hints, result);",
            "    if (entry < 0) return !node || local_literal_a(node) ? "
            "real_getaddrinfo(node, service, hints, result) : EAI_NONAME;")
    replace(native, "    if (entry < 0) return real_GetAddrInfoW(node, service, hints, result);",
            "    if (entry < 0) return !node || local_literal_w(node) ? "
            "real_GetAddrInfoW(node, service, hints, result) : EAI_NONAME;")
    replace(native, "    if (entry < 0) return real_gethostbyname(name);",
            "    if (entry < 0) {\n"
            "        if (name && local_literal_a(name)) return real_gethostbyname(name);\n"
            "        WSASetLastError(WSAHOST_NOT_FOUND);\n"
            "        return NULL;\n    }")
    replace(native, "    TARGET(bind, 0),",
            "    TARGET(bind, 0),\n    TARGET(connect, 0),\n    TARGET(WSAConnect, 0),\n"
            "    TARGET(sendto, 0),\n    TARGET(WSASendTo, 0),")
    replace(native, '    real_bind = (bind_fn)(void *)GetProcAddress(ws2, "bind");',
            '    real_bind = (bind_fn)(void *)GetProcAddress(ws2, "bind");\n' +
            "".join(f'    real_{name} = ({name}_fn)(void *)GetProcAddress(ws2, "{name}");\n'
                    for name in ("connect", "WSAConnect", "sendto", "WSASendTo")))
    replace(session, '"127.0.0.1 " + " ".join(paths.gog_hosts())',
            '"127.0.0.1 localhost " + " ".join(paths.gog_hosts())')
    replace(paths, 'VENV_PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"',
            'VENV_PYTHON = ROOT.parent / "python" / "python.exe"')
    replace(paths, 'import json', 'import json\nimport os')
    replace(paths, 'SERVER_DATA = RUNTIME / "server-data"',
            'SERVER_DATA = (Path(os.environ["REBORN_PROFILES"]) / "ServerData"\n'
            '               if "REBORN_PROFILES" in os.environ else RUNTIME / "server-data")')
    if storage_b2:
        # The portable launcher supplies the current verified client path.
        # Keep setup state and its client backup key independent of the drive letter.
        replace(paths, '    return json.loads(STATE.read_text(encoding="utf-8"))',
                '    state = json.loads(STATE.read_text(encoding="utf-8"))\n'
                '    if state.get("client") == "@reborn/client":\n'
                '        state["client"] = os.environ["REBORN_CLIENT_DIR"]\n'
                '    return state')
        replace(paths, '    STATE.write_text(json.dumps(state,',
                '    state = dict(state)\n'
                '    if "REBORN_CLIENT_DIR" in os.environ and state.get("client"):\n'
                '        if Path(state["client"]).resolve() != Path(os.environ["REBORN_CLIENT_DIR"]).resolve():\n'
                '            raise ValueError("Unexpected portable client path")\n'
                '        state["client"] = "@reborn/client"\n'
                '    STATE.write_text(json.dumps(state,')
        for line in ('    key = str(Path(client).resolve())', '    key = str(Path(CLIENT).resolve())'):
            replace(play, line, line.replace(' = ', ' = "@reborn/client" if "REBORN_CLIENT_DIR" in os.environ else ', 1))
        replace(play, '    key = hashlib.sha256(str(Path(client).resolve()).lower().encode("utf-8")).hexdigest()[:16]',
                '    key = "reborn-portable" if "REBORN_CLIENT_DIR" in os.environ else '
                'hashlib.sha256(str(Path(client).resolve()).lower().encode("utf-8")).hexdigest()[:16]')
    replace(session, '    return paths.RUNTIME / "settings" / "env"',
            '    return Path(os.environ["REBORN_AI_SETTINGS"]) if "REBORN_AI_SETTINGS" in os.environ else paths.RUNTIME / "settings" / "env"')
    replace(session, 'dir=paths.RUNTIME)', 'dir=os.environ.get("REBORN_SESSION_CACHE", paths.RUNTIME))')
    replace(session, 'ls.LOG_DIR = paths.RUNTIME / ("logs-smoke" if args.smoke else "logs")',
            'ls.LOG_DIR = Path(os.environ.get("REBORN_LOGS", paths.RUNTIME)) / ("logs-smoke" if args.smoke else "logs")')
    replace(session, 'nginx_root = paths.RUNTIME / ("nginx-smoke" if args.smoke else "nginx")',
            'nginx_root = Path(os.environ.get("REBORN_SESSION_CACHE", paths.RUNTIME)) / ("nginx-smoke" if args.smoke else "nginx")')
    replace(play, '    if not paths.VENV_PYTHON.is_file():\n'
            '        subprocess.run([sys.executable, "-m", "venv", str(ROOT / ".venv")], check=True)\n'
            '    try:\n'
            '        venv_run("-m", "pip", "install", "--quiet", "--disable-pip-version-check",\n'
            '                 "--only-binary", "lz4", "-r", ROOT / "server" / "requirements.txt", *paths.UNITYPY,\n'
            '                 capture_output=True, text=True)\n'
            '    except subprocess.CalledProcessError as error:\n'
            '        say("A prebuilt lz4 wheel for this Python was not found. Use Python 3.10 to 3.14 (64-bit): "\n'
            '            + WINGET_PYTHON)\n'
            '        say(error.stdout + error.stderr)\n'
            '        raise\n'
            '    say("  .venv: ready")',
            '    if not paths.VENV_PYTHON.is_file():\n'
            '        raise SystemExit("Packaged Python runtime is missing.")')
    for script, anchor in (
        ("pinned.py", '    say(f"  downloading {url}")\n'),
        ("host_core_deps.py", '    say(f"  downloading {url}")\n'),
    ):
        # Keep upstream verification of downloaded-package and member hashes.
        path = ai / "scripts" / script
        text = path.read_text(encoding="utf-8")
        start = text.index(anchor)
        end = text.find("\n\ndef ", start)
        if end == -1:
            end = len(text)
        path.write_text(text[:start] + '    raise SystemExit(f"Absent or invalid offline dependency: {path.name}")\n'
                        + text[end:], encoding="utf-8", newline="\n")
    replace(session, '    "GWENT_AI_COACH",\n    "GWENT_AI_COACH_HINT_S",\n', '')
    replace(session, '    env.update(playtest)', '''
    # Launcher choices take precedence over a previously saved F9 setting.
    playtest.update({key: value for key, value in env.items()
                     if key in {"GWENT_AI_TIER", "GWENT_AI_DEAL", "GWENT_AI_CASUAL"}})
    env.update(playtest)
    env["GWENT_AI_COACH"] = "0"
    if "GWENT_REBORN_CLOCK_MS" in env:
        print(f"Launcher search base: {env['GWENT_REBORN_CLOCK_MS']} ms (adaptive ceiling x1.5)", flush=True)'''.lstrip("\n"))
    replace(session, '        profile = ls.session_profile(paths.RUNTIME, args.username)', '''
        import runpy
        profiles = runpy.run_path(os.environ["REBORN_PROFILE_MODULE"])
        profile = profiles["session_profile"](Path(os.environ.get("REBORN_PROFILES", paths.RUNTIME)), ls.request, ls.default_username,
                                               os.environ.get("REBORN_CREATE_PROFILE"))
        if "REBORN_CREATE_PROFILE" in os.environ:
            return'''.lstrip("\n"))
    replace(session, '        games = paths.ROOT / "data" / "human-games"',
            '        games = profiles["match_dir"](Path(os.environ["REBORN_MATCHES"]), profile["id"])\n'
            '        previous_reports = set(games.glob("*.json"))')
    replace(session, '    finally:\n        stop_all()\n        if test_data:',
            '    finally:\n        stop_all()\n'
            '        if "previous_reports" in locals():\n'
            '            profiles["record_profile"](games, previous_reports, profile["id"])\n'
            '        if test_data:')
    replace(session, '        game_exe = os.environ.get("GWENT_GAME_EXE") or str(client / "Gwent.exe")',
            '        game_exe = str(client / "Gwent.exe")')
    replace(session, '''                print(
                    "PASS: a search worker answers"
                    if endpoints
                    else "SKIP: search workers",
                    flush=True,
                )''', '''                if not endpoints:
                    raise RuntimeError("Search worker did not answer.")
                print(f"PASS: {args.workers} search worker(s) ready", flush=True)''')
    replace(session, "start_workers(1, playtest, ls.LOG_DIR, worker_job)",
            "start_workers(args.workers, playtest, ls.LOG_DIR, worker_job)")

    replace(session,
            '            if endpoints:\n                game_env["GWENT_SEARCH_WORKERS"] = endpoints',
            '            if not endpoints:\n                raise RuntimeError("Search worker did not answer.")\n'
            '            game_env["GWENT_SEARCH_WORKERS"] = endpoints')
    replace(session, '        display = (', '''        import ssl
        tls = ssl.create_default_context(cafile=str(paths.CERTS / "fake.crt"))
        with socket.create_connection(("127.0.0.1", ls.HTTPS_PORT), timeout=5) as raw:
            with tls.wrap_socket(raw, server_hostname="127.0.0.1"):
                pass
        pids = {process.pid for process in ls.PROCESSES} | {worker.process.pid for worker in ls.WORKERS}
        listeners = tcp_listeners(pids | child_pids(pids))
        if not listeners or not set(listeners) <= {"127.0.0.1", "[::1]"}:
            raise RuntimeError("Local services did not bind exclusively to loopback.")
        display = (''')
    replace(session, '            print(f"Gwent exited with {game.returncode}", flush=True)',
            '            raise RuntimeError(f"Gwent exited with {game.returncode}; see {ls.LOG_DIR}.")')
    replace(session, '        elif game.returncode:', '            raise RuntimeError("Game network routing failed.")\n'
            '        elif game.returncode:')

    replace(session, '        with socket.socket() as probe:\n            try:',
            '        with socket.socket() as probe:\n'
            '            if sys.platform == "win32":\n'
            '                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)\n'
            '            try:')
    replace(session, "def check_ports():\n    busy = ports_free([*ls.BACKEND_PORTS, ls.GALAXY_PORT])",
            f"""def check_ports(count):
    if count not in (0, 1, 2, 4, 6):
        raise ValueError(f"Unsupported search worker count: {{count}}")
    worker_ports = range({WORKER_PORT_START}, {WORKER_PORT_START} + count)
    busy = ports_free([*ls.BACKEND_PORTS, ls.GALAXY_PORT, *worker_ports])""")
    replace(session, '    check_ports()\n', '')
    replace(session, '    test_data = None\n',
            '    check_ports(args.workers if args.smoke or not args.stock_ai else 0)\n    test_data = None\n')
    replace(session, '''    for worker in ls.WORKERS:
        while True:
            try:
                with socket.create_connection(("127.0.0.1", worker.port), timeout=0.5):
                    break
            except OSError:
                if worker.process.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError(
                        f"Search worker {worker.index} did not start; see {log_dir}\\\\worker-{worker.index}.log"
                    )
                time.sleep(0.2)''',
            '''    for worker in ls.WORKERS:
        require_search_worker(worker, deadline, log_dir)
    for worker in ls.WORKERS:
        if worker.process.poll() is not None:
            raise RuntimeError(f"Search worker {worker.index} stopped during startup.")''')
    replace(session, 'def start_workers(count, playtest, log_dir, job):', '''def search_worker_ready(worker):
    endpoint = ("127.0.0.1", worker.port)
    if tcp_listeners({worker.process.pid}, port=worker.port) != [endpoint[0]]:
        return False
    try:
        with socket.create_connection(endpoint, timeout=0.1):
            return worker.process.poll() is None
    except OSError:
        return False


def require_search_worker(worker, deadline, log_dir):
    while worker.process.poll() is None and time.monotonic() < deadline:
        if search_worker_ready(worker):
            return
        time.sleep(0.2)
    raise RuntimeError(
        f"Search worker {worker.index} did not open its loopback port {worker.port}; "
        f"see {log_dir / f'worker-{worker.index}.log'}"
    )


def start_workers(count, playtest, log_dir, job):''')
    replace(session, '''                if worker_job and worker.process.pid != pid:
                    worker_job.add(worker.process.pid)''', '''                if worker.process.pid != pid:
                    if worker_job:
                        worker_job.add(worker.process.pid)
                    restarting[worker.index] = time.monotonic() + 120
                elif worker.process.poll() is not None:
                    raise RuntimeError(f"Search worker {worker.index} exhausted its restart attempts; see {ls.LOG_DIR}.")
                if worker.index in restarting:
                    if search_worker_ready(worker):
                        del restarting[worker.index]
                    elif time.monotonic() >= restarting[worker.index]:
                        raise RuntimeError(f"Search worker {worker.index} did not reopen port {worker.port}.")''')

    replace(session, "def tcp_listeners(pids):", "def tcp_listeners(pids, *, peers=False, port=None):")
    replace(session, "            if row.pid in pids:",
            "            if row.pid in pids and (port is None or socket.ntohs(row.local_port & 0xFFFF) == port):")
    replace(session, "                TCP_TABLE_OWNER_PID_LISTENER,",
            "                5 if peers else TCP_TABLE_OWNER_PID_LISTENER,")
    replace(session, "                address = socket.inet_ntop(family, bytes(row.local_addr))",
            "                raw = bytes(row.remote_addr if peers else row.local_addr)\n"
            "                if peers and not any(raw):\n"
            "                    continue\n"
            "                address = socket.inet_ntop(family, raw)")
    replace(session, "        while game.poll() is None:",
            '''        restarting = {}
        while game.poll() is None:
            members = {game.pid} | {process.pid for process in ls.PROCESSES} | {
                worker.process.pid for worker in ls.WORKERS}
            members |= child_pids(members)
            for address in tcp_listeners(members, peers=True):
                import ipaddress
                peer = ipaddress.ip_address(address.strip("[]"))
                if not (getattr(peer, "ipv4_mapped", None) or peer).is_loopback:
                    raise RuntimeError("A session process opened a non-loopback TCP connection.")''')

    downloads = ai / ".local/downloads"
    nuget = downloads / "nuget"
    nuget.mkdir(parents=True)
    for name in ("melon", "nginx"):
        source = fetch(LOCK[name], cache)
        shutil.copyfile(source, downloads / source.name)
    for item in LOCK["nuget"]:
        source = fetch(item, cache)
        shutil.copyfile(source, nuget / source.name)

if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="reborn-runtime-") as directory:
        assemble(Path(sys.argv[1]).resolve(), Path(directory), "--storage-b2" in sys.argv[2:])
