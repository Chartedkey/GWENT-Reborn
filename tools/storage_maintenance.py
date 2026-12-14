"""Private backups, transactional restores and reversible Storage E cleanup."""
import argparse
import base64
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import uuid
from zipfile import ZIP_DEFLATED, ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dependency_archive import local_path, ordinary, publish

FORMAT = 1
MAX_BYTES = 16 * 1024**3
DB = "Profiles/ServerData/gwent.db"
TX = "Backups/Transactions/StorageE"
PLAYER_KEY = r"Software\CDProjektRED\Gwent"
WINE_PREFS = re.compile(rb"(?im)^\[Software\\\\CDProjektRED\\\\Gwent\][^\r\n]*\r?\n(?:(?!^\[).*(?:\r?\n|$))*")
REG_TYPES = {1, 2, 3, 4, 7, 11}
EMPTY_DIRS = {"Backups", "Cache", "Dependencies", "Game", "Integrity", "Logs", "Original",
              "Profiles", "Runtime", "Settings", "Updates"}
CORE_FILE = "Core/active-version"
MAC_LAYOUT = {"layout": 1, "platform": "macos-arm64"}
PREF_FILE = "PlayerPreferences.json"


def path_at(root, name):
    return ordinary(root.joinpath(*PurePosixPath(name).parts))


def walk(path):
    if not ordinary(path).exists():
        return
    if path.is_file():
        yield path
        return
    if not path.is_dir():
        raise ValueError(f"Unsupported filesystem object: {path}")
    for child in sorted(path.iterdir()):
        yield from walk(child)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def sync_directory(path):
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as pending:
        temporary = Path(pending.name)
        try:
            pending.write(json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8") + b"\n")
            pending.flush()
            os.fsync(pending.fileno())
            pending.close()
            temporary.replace(path)
            sync_directory(path.parent)
        finally:
            temporary.unlink(missing_ok=True)


def scopes(platform):
    return (DB, "Profiles/profile.json", "Profiles/profiles.json",
            "Profiles/History/Legacy", "Profiles/History/ByProfile", "Settings/Launcher.json",
            ai_settings(platform), "Game/Client/UserData/MelonPreferences.cfg", rival_history(platform))


def ai_settings(platform):
    return "Settings/AI/" + ("Windows" if platform == "windows" else "macOS")


def rival_history(platform):
    return ("Runtime/Windows/ai/.runtime/playtest/rivals.json" if platform == "windows"
            else "Settings/AI/macOS/rivals.json")


def permitted(name, platform):
    if "\\" in name or ":" in name or any(ord(char) < 32 for char in name):
        return False
    parts = name.split("/")
    if any(not part or part in {".", ".."} or part.endswith((".", " ")) or
           re.match(r"^(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(?:\.|$)", part, re.I) for part in parts):
        return False
    if name in {DB, PREF_FILE, "Profiles/profile.json", "Profiles/profiles.json",
                "Settings/Launcher.json", "Game/Client/UserData/MelonPreferences.cfg"}:
        return True
    if name.startswith(("Profiles/History/Legacy/", "Profiles/History/ByProfile/")):
        return name.endswith(".json")
    return name in {ai_settings(platform) + "/env", ai_settings(platform) + "/env.registered", rival_history(platform)}


def profiles(tree):
    database = tree / DB
    users = {}
    if database.exists():
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("Invalid SQLite snapshot")
            if db.execute("SELECT type FROM sqlite_master WHERE name='users'").fetchone() != ("table",):
                raise ValueError("Missing SQLite users table")
            for uid, username in db.execute("SELECT id, username FROM users"):
                if type(uid) is not int or uid <= 0 or not isinstance(username, str) or uid in users:
                    raise ValueError("Invalid persistent profile ID")
                users[uid] = username
    for name in ("profile.json", "profiles.json"):
        path = tree / "Profiles" / name
        if not path.exists():
            continue
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        rows = [data] if name == "profile.json" else data
        if not isinstance(rows, list) or any(
            not isinstance(row, dict) or type(row.get("id")) is not int
            or row["id"] not in users or users[row["id"]] != row.get("username") for row in rows
        ) or len(rows) != len({row["id"] for row in rows}):
            raise ValueError(f"Profile IDs in {name} disagree with SQLite")
    history = tree / "Profiles/History/ByProfile"
    if history.exists() and any((not item.name.isdecimal() or int(item.name) not in users)
                                for item in history.iterdir()):
        raise ValueError("Match history refers to a profile absent from SQLite")
    return sorted(users)


def sqlite_snapshot(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("-wal", "-shm", "-journal"):
        ordinary(source.with_name(source.name + suffix))
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=5)) as current:
        with closing(sqlite3.connect(target)) as backup:
            current.backup(backup)
            backup.execute("PRAGMA journal_mode=DELETE")


def read_player(root, platform):
    if platform == "windows":
        return read_windows_player() if os.name == "nt" else {}
    result = {}
    for mode in ("DXVK", "DXMT"):
        path = path_at(root, f"Runtime/macOS/Prefixes/{mode}/user.reg")
        if path.is_file():
            if match := WINE_PREFS.search(path.read_bytes()):
                result[mode] = match[0].decode("utf-8")
    return result


def read_windows_player():
    import winreg
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, PLAYER_KEY)
    except FileNotFoundError:
        return {}
    result = {}
    with key:
        for index in range(winreg.QueryInfoKey(key)[1]):
            name, value, kind = winreg.EnumValue(key, index)
            if kind not in REG_TYPES:
                raise ValueError("Unsupported Unity PlayerPrefs value")
            result[name] = [kind, base64.b64encode(value).decode() if kind == 3 else value]
    return result


def validate_player(data, platform):
    if not isinstance(data, dict) or len(data) > 5000 or len(json.dumps(data)) > 2 * 1024**2:
        raise ValueError("Invalid PlayerPrefs")
    if platform == "windows":
        names = set()
        for name, row in data.items():
            if not isinstance(row, list) or len(row) != 2 or type(row[0]) is not int or "\0" in name:
                raise ValueError("Invalid Unity registry value")
            kind, value = row
            valid = ((kind in {1, 2, 3} and isinstance(value, str) and "\0" not in value)
                     or (kind in {4, 11} and type(value) is int and 0 <= value < 2 ** (32 if kind == 4 else 64))
                     or (kind == 7 and isinstance(value, list)
                         and all(isinstance(part, str) and "\0" not in part for part in value)))
            if not valid or name.casefold() in names:
                raise ValueError("Invalid Unity registry value")
            names.add(name.casefold())
            if kind == 3:
                base64.b64decode(value, validate=True)
    elif any(mode not in {"DXVK", "DXMT"} or not isinstance(section, str)
             or not WINE_PREFS.fullmatch(section.encode("utf-8")) or "\0" in section
             for mode, section in data.items()):
        raise ValueError("Invalid Wine PlayerPrefs section")


def write_windows_player(values):
    if os.name != "nt":
        return
    import winreg
    previous = read_windows_player()
    if not (previous or values):
        return
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, PLAYER_KEY, 0, winreg.KEY_SET_VALUE) as key:
        for name in previous:
            if name.casefold() not in {value.casefold() for value in values}:
                winreg.DeleteValue(key, name)
        for name, (kind, value) in values.items():
            winreg.SetValueEx(key, name, 0, kind, base64.b64decode(value) if kind == 3 else value)
        winreg.FlushKey(key)


def collect(root, tree, platform):
    for scope in scopes(platform):
        for source in walk(path_at(root, scope)):
            name = source.relative_to(root).as_posix()
            if permitted(name, platform):
                dest = tree / name
                if name == DB:
                    sqlite_snapshot(source, dest)
                else:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source, dest)
    prefs = read_player(root, platform)
    validate_player(prefs, platform)
    atomic_json(tree / PREF_FILE, prefs)
    return profiles(tree)


def backup(root, output, platform):
    from unified_profiles import recover as recover_profiles
    recover_profiles(root)
    ordinary(output.parent)
    if output.exists() or output == root or (root in output.parents and
            (not output.is_relative_to(root / "Backups") or
             output.is_relative_to(root / "Backups/Transactions") or
             output.is_relative_to(root / "Backups/Quarantine"))):
        raise ValueError("Choose a new ZIP outside the live data, or in Backups")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        temp = Path(temp)
        tree = temp / "snapshot"
        ids = collect(root, tree, platform)
        manifest = {"schema": FORMAT, "date": datetime.now(timezone.utc).isoformat(), "platform": platform,
                    "profile_ids": ids, "files": {}}
        package = temp / "backup.zip"
        with ZipFile(package, "x", ZIP_DEFLATED, compresslevel=3) as archive:
            for path in walk(tree):
                name = path.relative_to(tree).as_posix()
                manifest["files"][name] = {"size": path.stat().st_size, "sha256": sha(path)}
                archive.write(path, name)
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        with package.open("r+b") as output_stream:
            os.fsync(output_stream.fileno())
        unpack(package, temp / "verified", platform)
        publish(package, output)


def settings(path, platform):
    if not path.exists():
        return
    # Treat archived environment assignments as data. Never load shell syntax.
    text = path.read_text(encoding="utf-8-sig")
    if any(not re.fullmatch(r"(?:export\s+)?GWENT_[A-Z0-9_]+=(?:[\w.,:+ /-]*|'[\w.,:+ /-]*'|\"[\w.,:+ /-]*\")", line.strip(), re.ASCII)
           for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")):
        raise ValueError(f"Invalid AI settings: {path.name}")


def unpack(source, tree, platform):
    ordinary(source)
    with ZipFile(source) as archive:
        entries = archive.infolist()
        names = {entry.filename for entry in entries}
        if (len(entries) > 100000 or len(entries) != len({name.casefold() for name in names})
                or "manifest.json" not in names or len(names) != len(entries)
                or sum(item.file_size for item in entries) > MAX_BYTES):
            raise ValueError("Invalid backup ZIP entries")
        info = archive.getinfo("manifest.json")
        if info.file_size > 32*1024**2:
            raise ValueError("Backup manifest too large")
        manifest = json.loads(archive.read(info))
        if (manifest["schema"] != FORMAT or manifest["platform"] != platform
                or set(manifest["files"]) != names - {"manifest.json"} or PREF_FILE not in names):
            raise ValueError("Incompatible backup format or platform")
        datetime.fromisoformat(manifest["date"])
        for name, expected in manifest["files"].items():
            entry = archive.getinfo(name)
            if (not permitted(name, platform) or entry.is_dir() or stat.S_ISLNK(entry.external_attr >> 16)
                    or entry.file_size != expected["size"] or not re.fullmatch(r"[a-f0-9]{64}", expected["sha256"])):
                raise ValueError(f"Invalid backup member: {name}")
            dest = path_at(tree, name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(entry) as data, dest.open("xb") as output:
                shutil.copyfileobj(data, output)
                output.flush()
                os.fsync(output.fileno())
            if dest.stat().st_size != expected["size"] or sha(dest) != expected["sha256"]:
                raise ValueError(f"SHA-256 mismatch: {name}")
    if profiles(tree) != manifest["profile_ids"]:
        raise ValueError("Backup profile IDs do not agree with SQLite")
    preferences = tree / "Settings/Launcher.json"
    if preferences.exists() and not isinstance(json.loads(preferences.read_text(encoding="utf-8-sig")), dict):
        raise ValueError("Invalid launcher settings")
    for name in ("env", "env.registered"):
        settings(tree / ai_settings(platform) / name, platform)
    ledger = tree / rival_history(platform)
    if ledger.exists() and not isinstance(json.loads(ledger.read_bytes()), dict):
        raise ValueError("Invalid local rivals history")
    validate_player(json.loads((tree / PREF_FILE).read_bytes()), platform)


def live_metadata(root, tree, platform):
    new = tree / "Settings/Launcher.json"
    if platform != "macos":
        return
    old = path_at(root, "Settings/Launcher.json")
    current = json.loads(old.read_bytes()) if old.exists() else {}
    saved = json.loads(new.read_bytes()) if new.exists() else {}
    if "legacyDecision" in current:
        saved["legacyDecision"] = current["legacyDecision"]
    else:
        saved.pop("legacyDecision", None)
    if saved or new.exists():
        atomic_json(new, saved)


def wine_operations(root, transaction, prefs):
    result = []
    for mode in ("DXVK", "DXMT"):
        name = f"Runtime/macOS/Prefixes/{mode}/user.reg"
        path = path_at(root, name)
        if not path.is_file():
            if mode in prefs:
                raise ValueError(f"Prepare the {mode} Wine prefix before restoring its PlayerPrefs")
            continue
        data = path.read_bytes()
        match = WINE_PREFS.search(data)
        replacement = prefs.get(mode, "").encode("utf-8")
        if match:
            old_section = match[0]
            updated = data[:match.start()] + replacement + data[match.end():]
        elif replacement:
            old_section = b""
            updated = data + b"\n" + replacement + b"\n"
        else:
            continue
        if replacement == old_section:
            continue
        stage = path_at(transaction / "next", name)
        stage.parent.mkdir(parents=True, exist_ok=True)
        with stage.open("xb") as stream:
            stream.write(updated)
            stream.flush()
            os.fsync(stream.fileno())
        result.append(name)
    return result


def move(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    source.replace(target)
    sync_directory(source.parent)
    if source.parent != target.parent:
        sync_directory(target.parent)


def rollback(root, platform, transaction, record):
    if (record.get("schema") != FORMAT or record.get("platform") != platform
            or not isinstance(record.get("files"), dict)):
        raise ValueError("Invalid pending restore journal")
    wine_files = {f"Runtime/macOS/Prefixes/{mode}/user.reg" for mode in ("DXVK", "DXMT")}
    for name, had_original in reversed(tuple(record["files"].items())):
        allowed = (permitted(name, platform) and name != PREF_FILE or
                   name in {DB + "-wal", DB + "-shm", DB + "-journal"} or
                   platform == "macos" and name in wine_files)
        if not allowed or type(had_original) is not bool:
            raise ValueError("Invalid restore journal file")
        current = path_at(root, name)
        saved = path_at(transaction / "old", name)
        staged = path_at(transaction / "next", name)
        if saved.exists():
            move(saved, current)
        elif not had_original and not staged.exists() and current.exists():
            current.unlink()
            sync_directory(current.parent)
    if platform == "windows":
        settings = json.loads((transaction / "windows-before.json").read_bytes())
        validate_player(settings, platform)
        write_windows_player(settings)


def recover(root, platform):
    transaction = path_at(root, TX)
    journal = path_at(transaction, "pending.json")
    if journal.exists():
        record = json.loads(journal.read_bytes())
        rollback(root, platform, transaction, record)
        journal.unlink()
        sync_directory(transaction)
    if transaction.is_dir():
        # No journal means staging never committed or recovery already finished.
        list(walk(transaction))
        shutil.rmtree(transaction)


def restore(root, source, platform, after_file=lambda: None):
    from unified_profiles import database, freeze, migration_id, recover as recover_profiles, users as profile_users
    recover_profiles(root)
    recover(root, platform)
    transaction = path_at(root, TX)
    transaction.mkdir(parents=True)
    stage = path_at(transaction, "next")
    journal = path_at(transaction, "pending.json")
    previous = root / "Backups" / f"Before-restore-{uuid.uuid4().hex}.zip"
    try:
        unpack(source, stage, platform)
        current_migration = migration_id(path_at(root, DB))
        incoming_migration = migration_id(path_at(stage, DB))
        if current_migration is not None and current_migration != incoming_migration:
            raise ValueError("This backup predates profile unification or belongs to a different migration")
        if incoming_migration and not current_migration:
            legacy = database(root, "lan")
            if profile_users(legacy):
                raise ValueError("A unified backup cannot replace an installation with separate LAN profiles")
            freeze(legacy, True)
        client_config = "Game/Client/UserData/MelonPreferences.cfg"
        if (stage / client_config).is_file() and not path_at(root, "Game/Client").is_dir():
            raise ValueError("Prepare the target game before restoring client settings")
        backup(root, previous, platform)
        live_metadata(root, stage, platform)
        prefs = json.loads((stage / PREF_FILE).read_bytes())
        names = {path.relative_to(stage).as_posix() for path in walk(stage)} - {PREF_FILE}
        names.update(DB + suffix for suffix in ("-wal", "-shm", "-journal"))
        for scope in scopes(platform):
            names.update(path.relative_to(root).as_posix() for path in walk(path_at(root, scope))
                         if permitted(path.relative_to(root).as_posix(), platform))
        if platform == "macos":
            names.update(wine_operations(root, transaction, prefs))
        else:
            atomic_json(transaction / "windows-before.json", read_player(root, platform))
        touched = {name: path_at(root, name).exists() for name in sorted(names)}
        atomic_json(journal, {"schema": FORMAT, "platform": platform, "files": touched})
        for name, exists in touched.items():
            dest = path_at(root, name)
            incoming = path_at(stage, name)
            if exists:
                move(dest, path_at(transaction / "old", name))
            if incoming.is_file():
                move(incoming, dest)
            after_file()
        if platform == "windows":
            write_windows_player(prefs)
        journal.unlink()
        sync_directory(transaction)
    except Exception:
        recover(root, platform)
        raise
    recover(root, platform)
    return previous


def legacy_paths(platform):
    if platform == "windows":
        return [local_path(Path(os.environ.get("LOCALAPPDATA", Path.home())) / "GWENT-Reborn")]
    base = Path.home() / "Library/Application Support/GWENT-Reborn"
    if not base.is_dir():
        return []
    return [local_path(base / "Mac-0A-2"), *sorted(base.glob("Mac-0A-2.import-*"))]


def overlaps(first, second):
    return first == second or first.is_relative_to(second) or second.is_relative_to(first)


def manifest_package(core):
    manifest = path_at(core, "SHA256SUMS")
    known = {}
    for line in manifest.read_text(encoding="ascii").splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
        if not match:
            raise ValueError("Invalid program receipt")
        sha256, name = match.groups()
        if name.casefold() in known or ".." in name.split("/") or "\\" in name:
            raise ValueError("Invalid program receipt path")
        known[name.casefold()] = sha256
    paths = {path.relative_to(core).as_posix().casefold(): path for path in walk(core) if path != manifest}
    if not {"gwent-reborn.exe", "gwent-reborn.dll", "core.dll"}.issubset(known):
        raise ValueError("Missing game launcher files")
    if known.keys() != paths.keys() or any(sha(paths[name]) != expected for name, expected in known.items()):
        raise ValueError("Program folder contains extra or modified files")


def program_tree(candidate, app=None):
    """Count ordinary files without traversing links. Only in-bundle links are accepted."""
    for child in sorted(candidate.iterdir()):
        info = child.lstat()
        if stat.S_ISLNK(info.st_mode):
            if app is None or not child.is_relative_to(app):
                raise ValueError(f"Unexpected link: {child}")
            link = Path(os.readlink(child))
            lexical = Path(os.path.abspath(child.parent / link))
            if link.is_absolute() or not lexical.is_relative_to(app):
                raise ValueError(f"Link leaves the application: {child}")
        elif getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError(f"Unexpected reparse point: {child}")
        elif stat.S_ISDIR(info.st_mode):
            yield from program_tree(child, app)
        elif stat.S_ISREG(info.st_mode):
            yield child
        else:
            raise ValueError(f"Unexpected filesystem object: {child}")


def classify(root, candidate, platform):
    import plistlib
    result = {"name": candidate.name, "version": None, "path": str(candidate), "size": None,
              "user_data": "unknown", "safe": False, "reason": "Not a recognized installation"}
    if not candidate.exists():
        return result
    if overlaps(root, candidate):
        result["reason"] = "Active installation"
        return result
    if not candidate.is_dir():
        result["reason"] = "Migration barrier or non-directory"
        return result
    known = legacy_paths(platform)
    if any(overlaps(legacy, candidate) for legacy in known):
        result["reason"] = "Former installation or migration authority"
        result["user_data"] = "possible"
        try:
            result["size"] = sum(path.stat().st_size for path in walk(candidate))
        except (OSError, ValueError):
            pass
        return result
    try:
        marker_name = "GWENT Reborn.exe" if platform == "windows" else "Core/macOS/layout.json"
        if not path_at(candidate, marker_name).is_file():
            result["reason"] = "Missing the expected installation marker"
            return result
        app = path_at(candidate, "GWENT Reborn.app") if platform == "macos" else None
        files = list(program_tree(candidate, app))
        result["size"] = sum(path.stat().st_size for path in files)
        protected = [path for path in files if path.relative_to(candidate).parts[0] in EMPTY_DIRS]
        result["user_data"] = "possible" if protected else "none"
        if platform == "windows":
            entry = path_at(candidate, "GWENT Reborn.exe")
            if not entry.is_file():
                return result
            core_file = path_at(candidate, CORE_FILE)
            rows = core_file.read_text(encoding="ascii").splitlines()
            version = rows[0]
            if not re.fullmatch(r"\d+\.\d+\.\d+(?:-test\.\d+)?", version):
                return result
            core = path_at(candidate, f"Core/Windows/{version}")
            if (not (core / "REBORN-VERSION").is_file() or
                    (core / "REBORN-VERSION").read_text(encoding="ascii").strip() != version):
                return result
            result["version"] = version
            if len(rows) != 2 or rows[1] != sha(core / "SHA256SUMS"):
                result["reason"] = "Version pointer has rollback or is invalid"
                return result
            if any(path not in {entry, core_file} and not path.is_relative_to(core) for path in files):
                result["reason"] = "Installation also contains local data, archives or rollback files"
                return result
            manifest_package(core)
        else:
            marker = path_at(candidate, "Core/macOS/layout.json")
            if json.loads(marker.read_bytes()) != MAC_LAYOUT:
                return result
            info = plistlib.loads(path_at(app, "Contents/Info.plist").read_bytes())
            if info.get("CFBundleIdentifier") != "com.chartedkey.gwent-reborn":
                return result
            result["version"] = info.get("RebornReleaseTag")
            if any(path != marker and not path.is_relative_to(app) for path in files):
                result["reason"] = "Installation also contains local data, archives or rollback files"
                return result
            subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", app],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        result["safe"], result["reason"] = True, "Verified program files only"
    except (OSError, ValueError, IndexError, subprocess.SubprocessError) as error:
        result["reason"] = f"Cannot verify safely: {error}"
    return result


def quarantine(root, candidate, platform):
    report = classify(root, candidate, platform)
    if not report["safe"]:
        raise ValueError(report["reason"])
    backup(root, root / "Backups" / f"Before-quarantine-{uuid.uuid4().hex}.zip", platform)
    if classify(root, candidate, platform) != report:
        raise ValueError("Candidate changed since inspection")
    key = uuid.uuid4().hex
    target = candidate.with_name(f".GWENT-Reborn-quarantine-{key}")
    ledger = path_at(root, f"Backups/Quarantine/{key}.json")
    atomic_json(ledger, {"source": str(candidate), "stored": str(target), "version": report["version"]})
    publish(candidate, target)
    return key


def undo_quarantine(root, key):
    if not re.fullmatch(r"[a-f0-9]{32}", key):
        raise ValueError("Invalid quarantine ID")
    ledger = path_at(root, f"Backups/Quarantine/{key}.json")
    value = json.loads(ledger.read_bytes())
    original, stored = map(local_path, (value["source"], value["stored"]))
    if (overlaps(root, original) or stored != original.with_name(f".GWENT-Reborn-quarantine-{key}")
            or original.exists() or not stored.is_dir()):
        raise ValueError("Quarantine original path is occupied or record is invalid")
    publish(stored, original)
    ledger.unlink()


def quarantined(root):
    directory = path_at(root, "Backups/Quarantine")
    if not directory.is_dir():
        return []
    result = []
    for ledger in sorted(directory.glob("*.json")):
        record = json.loads(ordinary(ledger).read_bytes())
        stored = local_path(record["stored"])
        if stored.is_dir():
            result.append({"id": ledger.stem, "path": record["source"], "version": record["version"]})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--platform", choices=("windows", "macos"), required=True)
    parser.add_argument("command", choices=("recover", "backup", "restore", "scan", "inspect",
                                             "quarantine", "quarantined", "undo-quarantine"))
    parser.add_argument("path", nargs="?")
    args = parser.parse_args()
    root = local_path(args.root)
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        from contextlib import nullcontext
        lock = nullcontext()
        if args.platform == "macos" and sys.platform == "darwin":
            from portable import Storage
            from app.migration import authority
            from contextlib import ExitStack
            lock = ExitStack()
        with lock:
            if args.platform == "macos" and sys.platform == "darwin":
                storage = Storage(root)
                lock.enter_context(storage.exclusive())
                lock.enter_context(authority(storage))
                if args.command == "quarantine":
                    import prototype
                    prototype.require_ready(storage.work, storage.path("Integrity/Prepared/macOS.json"), storage.root)
            command = args.command
            if command != "recover" and path_at(root, TX + "/pending.json").exists():
                raise ValueError("Restart the launcher to recover the interrupted restore")
            if command == "recover":
                recover(root, args.platform)
            elif command == "backup":
                backup(root, local_path(args.path), args.platform)
                print("Verified backup saved.")
            elif command == "restore":
                print(f"Restored. Previous data: {restore(root, local_path(args.path), args.platform)}")
            elif command == "scan":
                print(json.dumps([classify(root, candidate, args.platform) for candidate in legacy_paths(args.platform)
                                  if candidate.exists()]))
            elif command == "inspect":
                print(json.dumps(classify(root, local_path(args.path), args.platform)))
            elif command == "quarantine":
                print(quarantine(root, local_path(args.path), args.platform))
            elif command == "quarantined":
                print(json.dumps(quarantined(root)))
            elif command == "undo-quarantine":
                undo_quarantine(root, args.path)
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error, subprocess.SubprocessError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
