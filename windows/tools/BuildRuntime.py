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

def assemble(root, cache):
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
            '        self.port = 39057 + index if sys.platform == "win32" else free_port()')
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
    replace(session, '    env.update(playtest)', '''
    # Launcher choices take precedence over a previously saved F9 setting.
    playtest.update({key: value for key, value in env.items()
                     if key in {"GWENT_AI_TIER", "GWENT_AI_DEAL"}})
    env.update(playtest)'''.lstrip("\n"))
    replace(session, '        games = paths.ROOT / "data" / "human-games"',
            '        games = Path(os.environ["REBORN_MATCHES"])')
    replace(session, '        game_exe = os.environ.get("GWENT_GAME_EXE") or str(client / "Gwent.exe")',
            '        game_exe = str(client / "Gwent.exe")')
    replace(session, '''                print(
                    "PASS: a search worker answers"
                    if endpoints
                    else "SKIP: search workers",
                    flush=True,
                )''', '''                if not endpoints:
                    raise RuntimeError("Search worker did not answer.")
                print("PASS: a search worker answers", flush=True)''')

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

    replace(session, "    busy = ports_free([*ls.BACKEND_PORTS, ls.GALAXY_PORT])",
            "    busy = ports_free([*ls.BACKEND_PORTS, ls.GALAXY_PORT, 39057])")
    replace(session, "        while True:\n            try:\n                with socket.create_connection",
            "        while True:\n            if worker.process.poll() is not None:\n"
            "                raise RuntimeError(f\"Search worker {worker.index} stopped during startup.\")\n"
            "            try:\n                with socket.create_connection")

    replace(session, "def tcp_listeners(pids):", "def tcp_listeners(pids, *, peers=False):")
    replace(session, "                TCP_TABLE_OWNER_PID_LISTENER,",
            "                5 if peers else TCP_TABLE_OWNER_PID_LISTENER,")
    replace(session, "                address = socket.inet_ntop(family, bytes(row.local_addr))",
            "                raw = bytes(row.remote_addr if peers else row.local_addr)\n"
            "                if peers and not any(raw):\n"
            "                    continue\n"
            "                address = socket.inet_ntop(family, raw)")
    replace(session, "        while game.poll() is None:",
            '''        while game.poll() is None:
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
        assemble(Path(sys.argv[1]).resolve(), Path(directory))
