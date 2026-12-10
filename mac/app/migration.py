"""Voluntary transfer from the original macOS launcher, with one active writer."""
import argparse
from contextlib import contextmanager, ExitStack, closing
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import portable
from app.updates import Transaction, prototype

JOURNAL = "Integrity/Migration.json"
OLD = "Library/Application Support/GWENT-Reborn/Mac-0A-2"
SETTINGS = ("language", "tier", "workerMode", "workers", "graphics", "speed", "pace",
            "display", "desktop", "windowSize", "windowWidth", "receiveTestBuilds")


def legacy_root():
    return Path.home().resolve() / OLD


def journal(storage):
    file = storage.path(JOURNAL)
    return json.loads(file.read_text()) if file.exists() else None


def slots(storage, source, record):
    key = record["id"]
    if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key):
        raise ValueError("Invalid migration ID.")
    return source.with_name(f"Mac-0A-2.import-{key}"), storage.path(f"Backups/Imports/{key}/snapshot")


def guard(source, backup, record):
    if (source.is_symlink() or backup.is_symlink() or not backup.is_dir() or not source.is_file()
            or source.stat().st_size != len(record["id"]) or source.read_text() != record["id"]):
        raise ValueError("Прежняя установка доступна для записи. Доступ к перенесённым профилям остановлен.")


def require_authority(storage, source=None):
    if record := journal(storage):
        if not record.get("complete"):
            raise ValueError("Завершите перенос прежних профилей из настроек.")
        source = source or legacy_root()
        backup, _ = slots(storage, source, record)
        guard(source, backup, record)


@contextmanager
def authority(storage, source=None):
    if not storage or not (record := journal(storage)):
        yield
        return
    source = source or legacy_root()
    require_authority(storage, source)
    backup, _ = slots(storage, source, record)
    with lock_legacy(backup):
        require_authority(storage, source)
        yield


@contextmanager
def lock_legacy(directory):
    if not directory.is_dir() or directory != directory.resolve(strict=True):
        raise ValueError("Недопустимый путь к прежней установке.")
    with ExitStack() as stack:
        for name in ("launcher.lock", "prototype.lock"):
            fd = os.open(directory / name, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
            lock = stack.enter_context(os.fdopen(fd, "r+"))
            if not stat.S_ISREG(os.fstat(lock.fileno()).st_mode):
                raise ValueError("Invalid legacy lock.")
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise ValueError("Закройте старый лаунчер и игровой сеанс перед переносом.") from error
        yield


def source_files(source):
    runtime = source / "gwent-ai/.runtime"
    server = runtime / "server-data"
    history = source / "gwent-ai/data/human-games"
    for name in ("gwent.db", "gwent.db-wal", "gwent.db-shm", "gwent.db-journal"):
        path = server / name
        if path.exists() or path.is_symlink():
            yield path, f"Profiles/ServerData/{name}"
    for name in ("profile.json", "profiles.json"):
        path = runtime / name
        if path.exists() or path.is_symlink():
            yield path, f"Profiles/{name}"
    for path in history.glob("*"):
        if path.name != "profiles":
            yield path, f"Profiles/History/Legacy/{path.name}"
    for base, output in ((history / "profiles", "Profiles/History/ByProfile"),
                         (runtime / "playtest", "Settings/AI/macOS")):
        if base.is_symlink():
            raise ValueError("A legacy data folder is redirected.")
        for path in sorted(base.rglob("*")):
            if not path.is_dir() or path.is_symlink():
                yield path, f"{output}/{path.relative_to(base).as_posix()}"


def copy_snapshot(storage, source, staging, defaults):
    if any((source / name).exists() for name in ("update.pending.json", ".reborn-ai-session", ".definitions.original")):
        raise ValueError("Сначала завершите восстановление в прежнем лаунчере.")
    paths = list(source_files(source))
    if not any(target == "Profiles/ServerData/gwent.db" for _, target in paths):
        raise ValueError("В прежнем окружении нет активной SQLite-базы.")
    for path, target in paths:
        if path.is_symlink() or not path.is_file() or path.resolve(strict=True) != path:
            raise ValueError(f"Недопустимый файл источника: {path.name}")
        if storage.path(target).exists():
            raise ValueError("В этой установке уже есть локальные данные. Перенос требует свободного места для профилей.")
        dest = staging / target
        dest.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        digest = prototype.digest(path)
        # Read-only source, immutable staging copy, then independent hash check.
        storage.persist(path, dest, digest, path.stat().st_size)
    settings = storage.path("Settings/Launcher.json")
    current = json.loads(settings.read_text()) if settings.exists() else {}
    selected = {key: defaults[key] for key in SETTINGS if key in defaults and
                type(defaults[key]) in (str, int, bool)}
    target = staging / "Settings/Launcher.json"
    target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    storage.write_json(target, current | selected | {"legacyDecision": "imported"})
    with tempfile_database(storage, staging) as db:
        with closing(sqlite3.connect(db)) as opened:
            if opened.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("Снимок SQLite повреждён.")
            ids = {row[0] for row in opened.execute("SELECT id FROM users")}
        if not ids or any(type(uid) is not int or uid <= 0 for uid in ids):
            raise ValueError("В снимке нет допустимых ID профилей.")
        selector = staging / "Profiles/profile.json"
        if selector.exists() and json.loads(selector.read_text()).get("id") not in ids:
            raise ValueError("Выбранный старый профиль отсутствует в базе.")
    return {path.relative_to(staging).as_posix(): prototype.digest(path)
            for path in sorted(staging.rglob("*")) if path.is_file()}


@contextmanager
def tempfile_database(storage, snapshot):
    import tempfile
    with tempfile.TemporaryDirectory(dir=storage.path("Cache/Staging")) as directory:
        root = Path(directory)
        for file in (snapshot / "Profiles/ServerData").iterdir():
            if file.name != "gwent.db-shm":  # SQLite derives its shared-memory index from WAL.
                shutil.copyfile(file, root / file.name)
        yield root / "gwent.db"


def migrate(storage, source, defaults):
    record = journal(storage)
    if record and record.get("complete"):
        require_authority(storage, source)
        return
    if not record:
        identity = uuid.uuid4().hex
        record = {"id": identity, "complete": False}
        backup, stage = slots(storage, source, record)
        with lock_legacy(source):
            stage.mkdir(mode=0o700, parents=True)
            record["files"] = copy_snapshot(storage, source, stage, defaults)
            with backup.open("x") as marker:
                marker.write(identity)
                marker.flush()
                os.fsync(marker.fileno())
            storage.write_json(storage.path(JOURNAL), record)
            Transaction.exchange(source, backup)
    backup, stage = slots(storage, source, record)
    if source.is_dir():
        # A prior run may have stopped before the atomic exchange. Reverify the
        # whole source under both legacy locks before activating the snapshot.
        with lock_legacy(source):
            if (backup.is_symlink() or not backup.is_file() or backup.read_text() != record["id"] or
                    {target: prototype.digest(path) for path, target in source_files(source)} !=
                    {target: digest for target, digest in record["files"].items()
                     if target != "Settings/Launcher.json"}):
                raise ValueError("Исходные данные изменились после снимка.")
            Transaction.exchange(source, backup)
    guard(source, backup, record)
    for name, digest in record["files"].items():
        if not (name.startswith(("Profiles/", "Settings/AI/macOS/")) or name == "Settings/Launcher.json"):
            raise ValueError("Invalid imported file path.")
        captured = storage.path(f"Backups/Imports/{record['id']}/snapshot/{name}")
        target = storage.path(name)
        storage.verify(captured, digest, None)
        if name == "Settings/Launcher.json":
            storage.write_json(target, None, original=captured.read_bytes())
        else:
            storage.persist(captured, target, digest, captured.stat().st_size)
    storage.write_json(storage.path(JOURNAL), record | {"complete": True})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("defaults")
    args = parser.parse_args()
    storage = portable.Storage(args.root)
    try:
        with storage.exclusive():
            migrate(storage, legacy_root(), json.loads(args.defaults))
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f"Ошибка. {error}\n")


if __name__ == "__main__":
    main()
