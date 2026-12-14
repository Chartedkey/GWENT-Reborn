"""Local JSON bridge from SwiftUI to the M4.2.B installation manager."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

KIT = Path(__file__).resolve().parent
sys.path.insert(0, str(KIT))
from manage import Installation, LABEL
from dependency_archive import ordinary
from storage_maintenance import sha

sys.path.insert(0, str(KIT / "tools/reborn-server"))
from store import DATABASE
from backups import MANIFEST


def installation():
    home = Path.home().resolve()
    root = home / "Library/Application Support/Reborn Server"
    if test := os.environ.get("REBORN_CC_TEST_ROOT"):
        temp = Path(os.environ["RUNNER_TEMP"]).resolve()
        target = Path(test).resolve()
        if os.environ.get("CI") != "true" or temp not in target.parents or not target.name.startswith("reborn-cc-"):
            raise ValueError("Invalid Control Center test root")
        home = target
        root = target / "Server"
        return Installation(root, home, label=LABEL + "." + target.name)
    return Installation(root, home)


def profile_version(server):
    digest_path = KIT / "SERVER-SOURCE.json"
    provenance = json.loads(digest_path.read_bytes())
    for name, digest in provenance["files"].items():
        candidate = ordinary(server.program / "tools/reborn-server" / name)
        if not candidate.is_file() or sha(candidate) != digest:
            return None
    return provenance["version"]


def snapshots(path):
    if not ordinary(path).is_dir():
        return []
    found = []
    for folder in path.glob("reborn-*"):
        try:
            manifest = ordinary(folder / MANIFEST)
            record = json.loads(manifest.read_bytes())
            source = ordinary(folder / DATABASE)
            if (record.get("format") != 1 or record.get("schema") != 1
                or type(record.get("size")) is not int or record["size"] != source.stat().st_size
                or not re.fullmatch(r"[a-f0-9]{64}", record.get("sha256", ""))):
                continue
            found.append({"path": str(folder), "name": folder.name, "size": record["size"],
                          "created": manifest.stat().st_mtime})
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    return sorted(found, key=lambda row: (row["created"], row["name"]), reverse=True)


def metrics(pid):
    if not pid:
        return None
    result = subprocess.run(["/bin/ps", "-p", pid, "-o", "etime=", "-o", "%cpu=", "-o", "rss="],
                            timeout=2, capture_output=True, text=True)
    fields = result.stdout.split()
    if result.returncode or len(fields) != 3:
        return None
    try:
        return {"uptime": fields[0], "cpu": float(fields[1]), "ram": int(fields[2]) * 1024}
    except ValueError:
        return None


def overview(server):
    program = ordinary(server.program)
    installed = program.is_dir()
    dest = ordinary(server.state / DATABASE)
    database = dest.stat().st_size if dest.is_file() else None
    # Prefer the nearest existing path on the same volume before installation.
    path = next(part for part in (server.state, *server.state.parents) if part.exists())
    response = {
        "installed": installed, "state": str(server.state), "database": str(dest),
        "databaseSize": database, "free": shutil.disk_usage(path).free,
        "snapshotsPath": str(server.state / "snapshots"), "snapshots": snapshots(server.state / "snapshots"),
        "running": False, "healthy": False, "autostart": False, "port": None,
        "version": None, "metrics": None, "nasPath": None, "nasMount": None,
    }
    if installed:
        value = server.read_config()
        status = server.status()
        match = re.search(r"^\s*pid = ([1-9]\d*)\s*$", server.registered().stdout, re.M)
        response.update(running=status["running"], healthy=status["healthy"], autostart=status["autostart"],
                        version=profile_version(server), metrics=metrics(match[1] if match else None),
                        nasPath=value.get("backup_dir"), nasMount=value.get("backup_mount"), port=value["port"])
    return response


def nas_status(server):
    if not ordinary(server.program).is_dir():
        return "disabled"
    value = server.read_config()
    location = value.get("backup_dir")
    mount = value.get("backup_mount")
    if not location:
        return "disabled"
    try:
        if mount and not os.path.ismount(ordinary(Path(mount))):
            return "unavailable"
        return "available" if ordinary(Path(location)).is_dir() else "unavailable"
    except (OSError, ValueError):
        return "unavailable"


def run(server, action, args):
    if action == "overview":
        return overview(server)
    if action == "nas":
        return nas_status(server)
    if action == "install":
        server.install()
        return "Сервер установлен."
    if action in ("start", "stop", "restart"):
        {"start": server.start, "stop": server.stop, "restart": server.restart}[action]()
        return {"start": "Сервер запущен.", "stop": "Сервер остановлен.", "restart": "Сервер перезапущен."}[action]
    if action == "autostart" and len(args) == 1 and args[0] in ("on", "off"):
        server.autostart(args[0] == "on")
        return "Настройка автозапуска сохранена."
    if action == "set-nas" and len(args) == 2:
        server.set_nas(*args)
        return "Настройка NAS применится после перезапуска."
    if action == "backup":
        return server.engine("backup-now")
    if action == "restore" and len(args) == 1:
        return str(server.restore_test(args[0]))
    if action == "logs":
        try:
            with redirect_stdout(io.StringIO()) as buffer:
                server.journal()
                return buffer.getvalue()
        except FileNotFoundError:
            return ""
    raise ValueError("Неизвестная команда управления.")


def main():
    os.umask(0o077)
    try:
        action, *args = sys.argv[1:]
        data = run(installation(), action, args)
        print(json.dumps({"value": data}, ensure_ascii=False))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(json.dumps({"error": (getattr(error, "stderr", None) or str(error)).strip()}, ensure_ascii=False))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
