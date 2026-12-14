"""Transactional adoption of one profile store, behind the launcher session lock."""

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from storage_maintenance import atomic_json, path_at, sha, sqlite_snapshot, sync_directory, walk

SOURCES = {"offline": "Profiles", "lan": "Profiles/LAN"}
TABLES = {
    "users": "id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE, "
             "avatar_image_id TEXT NOT NULL DEFAULT '', created_date TEXT NOT NULL, data TEXT NOT NULL DEFAULT '{}'",
    "friends": "user_id INTEGER NOT NULL, friend_id INTEGER NOT NULL, status INTEGER NOT NULL DEFAULT 1, "
               "PRIMARY KEY (user_id, friend_id)",
}
COLUMNS = {"users": "id,username,avatar_image_id,created_date,data", "friends": "user_id,friend_id,status"}
META = "reborn_unified_profile"
PENDING = "Backups/Transactions/UnifiedProfiles.json"
PREFIX = "reborn_profile_freeze_"


def database(root, source):
    return path_at(root, f"{SOURCES[source]}/ServerData/gwent.db")


def connect(path, *, read_only=False):
    for suffix in ("-wal", "-shm", "-journal"):
        path_at(path.parent, path.name + suffix)
    if not read_only:
        path.parent.mkdir(parents=True, exist_ok=True)
    mode = "?mode=ro" if read_only else "?mode=rwc"
    conn = sqlite3.connect(path.as_uri() + mode, uri=True, timeout=3)
    conn.execute("PRAGMA trusted_schema=OFF")
    return closing(conn)


def users(path):
    if not path.exists():
        return []
    with connect(path, read_only=True) as db:
        return db.execute("SELECT id, username FROM users ORDER BY id").fetchall()


def migration_id(path):
    if not path.exists():
        return None
    with connect(path, read_only=True) as db:
        if db.execute("SELECT 1 FROM sqlite_schema WHERE name=?", (META,)).fetchone():
            return db.execute(f"SELECT transaction_id FROM {META}").fetchone()[0]
    return None


def inventory(root):
    current = bool(migration_id(database(root, "offline")))
    return {"migrated": current, "profiles": [
        {"source": mode, "id": uid, "username": name}
        for mode in SOURCES for uid, name in users(database(root, mode))
    ]}


def barrier(db, enable):
    for table, columns in TABLES.items():
        db.execute(f"CREATE TABLE IF NOT EXISTS {table} ({columns})")
        for verb in ("insert", "update", "delete"):
            name = PREFIX + table + "_" + verb
            if enable:
                db.execute(f"CREATE TRIGGER IF NOT EXISTS {name} BEFORE {verb} ON {table} "
                           "BEGIN SELECT RAISE(ABORT, 'Reborn unified profile storage is required'); END")
            else:
                db.execute(f"DROP TRIGGER IF EXISTS {name}")


def freeze(path, enable):
    if not enable and not path.exists():
        return
    with connect(path) as db, db:
        db.execute("BEGIN IMMEDIATE")
        barrier(db, enable)


def require_lan(root):
    legacy = database(root, "lan")
    if not migration_id(database(root, "offline")) and users(legacy):
        raise ValueError("Unify the Offline and LAN profiles before connecting.")
    freeze(legacy, True)


def copy_tree(source, target):
    target.mkdir(parents=True, exist_ok=True)
    for file in walk(source):
        if not source.is_dir():
            raise ValueError("Unexpected profile history path")
        copy_file(file, path_at(target, file.relative_to(source).as_posix()))


def copy_file(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as reader, destination.open("wb") as writer:
        shutil.copyfileobj(reader, writer)
        writer.flush()
        os.fsync(writer.fileno())


def snapshot(root, mode, target):
    source = database(root, mode)
    target.mkdir(parents=True)
    if source.exists():
        sqlite_snapshot(source, target / "gwent.db")
        with (target / "gwent.db").open("r+b") as saved:
            os.fsync(saved.fileno())
        with connect(target / "gwent.db", read_only=True) as db:
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError(f"{mode}: invalid SQLite backup")
            names = {name for name, in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
            if names != set(TABLES):
                raise ValueError(f"{mode}: unexpected profile database schema")
    for name in ("profile.json", "profiles.json"):
        file = path_at(root, f"{SOURCES[mode]}/{name}")
        if file.is_file():
            copy_file(file, target / name)
    copy_tree(path_at(root, f"{SOURCES[mode]}/History"), target / "History")
    for file in sorted(source.parent.glob("arena_*.json")) if source.parent.exists() else ():
        copy_file(path_at(source.parent, file.name), target / file.name)


def player(path, uid):
    with connect(path, read_only=True) as db:
        row = db.execute("SELECT data FROM users WHERE id=?", (uid,)).fetchone()
    if row is None:
        raise ValueError("Selected profile does not exist")
    return json.loads(row[0])


def import_decks(primary, secondary, main_id):
    destination = {}
    for card in primary["cards"]:
        key = card["card_definition"]["id"]
        destination.setdefault(key, []).append(card)
    sources = {card["id"]: card["card_definition"]["id"] for card in secondary["cards"]}
    deck_ids = {deck["id"] for deck in primary["decks"]}
    imported, skipped = [], []
    for deck in secondary["decks"]:
        remaining = {definition: list(cards) for definition, cards in destination.items()}
        remapped = []
        for reference in deck["user_cards"]:
            available = remaining.get(sources.get(reference["id"]), [])
            if not available:
                break
            owned = available.pop(0)
            remapped.append({"id": owned["id"], "card_definition": None, "state": owned["state"]})
        if len(remapped) != len(deck["user_cards"]):
            skipped.append(deck["name"])
            continue
        # The legacy server assigns ordinary deck IDs from the number of decks.
        # Keep imported IDs away from that sequence without renumbering real decks.
        deck_id = 1_000_000_000
        while deck_id in deck_ids:
            deck_id += 1
        deck_ids.add(deck_id)
        primary["decks"].append(dict(deck, id=deck_id, user_id=main_id,
                                     user_cards=remapped, is_current=False))
        imported.append(deck["name"])
    return {"imported": imported, "skipped": skipped}


def prepare_history(backup, primary, uid, secondary, old_id):
    next_history = backup / "next-history"
    copy_tree(backup / primary / "History", next_history)
    if secondary:
        source = backup / secondary / "History" / "ByProfile" / str(old_id)
        dest = next_history / "ByProfile" / str(uid)
        for file in walk(source):
            if file.parent != source or file.suffix != ".json":
                continue
            entry = json.loads(file.read_text(encoding="utf-8-sig"))
            if not isinstance(entry, dict) or entry.get("profile_id", old_id) != old_id:
                raise ValueError("Secondary match report does not match the selected profile")
            name = f"import-{secondary}-{old_id}-{sha(file)}.json"
            target = path_at(dest, name)
            if not target.exists():
                entry.update(profile_id=uid, imported_profile_id=old_id, imported_from=secondary)
                atomic_json(target, entry)


def recover(root):
    journal = path_at(root, PENDING)
    if not journal.exists():
        return
    transaction = json.loads(journal.read_bytes())["transaction_id"]
    if str(uuid.UUID(transaction)) != transaction:
        raise ValueError("Invalid pending profile migration")
    backup = path_at(root, f"Backups/UnifiedProfiles/{transaction}")
    plan = json.loads(path_at(backup, "plan.json").read_bytes())
    if plan["transaction_id"] != transaction:
        raise ValueError("Mismatched profile migration plan")
    offline, lan = (database(root, mode) for mode in SOURCES)
    committed = migration_id(offline) == transaction
    if committed:
        history = path_at(root, "Profiles/History")
        next_history = path_at(backup, "next-history")
        previous = path_at(backup, "previous-history")
        if next_history.exists():
            if history.exists() and not previous.exists():
                history.replace(previous)
                sync_directory(history.parent)
                sync_directory(backup)
            next_history.replace(history)
            sync_directory(history.parent)
            sync_directory(backup)
        if plan["primary"] == "lan":
            # Arena state uses per-player sidecars rather than the profile SQLite.
            for file in offline.parent.glob("arena_*.json"):
                path_at(offline.parent, file.name).unlink()
            for file in sorted(path_at(backup, "lan").glob("arena_*.json")):
                pending = path_at(offline.parent, file.name + ".unified-part")
                copy_file(path_at(backup, "lan/" + file.name), pending)
                pending.replace(path_at(offline.parent, file.name))
        profiles = [{"id": uid, "username": name} for uid, name in users(offline)]
        chosen = next(row for row in profiles if row["id"] == plan["active_id"])
        atomic_json(path_at(root, "Profiles/profiles.json"), profiles)
        atomic_json(path_at(root, "Profiles/profile.json"), chosen)
        freeze(offline, False)
    else:
        freeze(offline, False)
        if plan["lan_had_users"]:
            freeze(lan, False)
    journal.unlink()
    sync_directory(journal.parent)


def migrate(root, primary, uid, secondary=None, old_id=None, decks=False, history=False, interrupt=lambda stage: None):
    recover(root)
    if migration_id(database(root, "offline")):
        raise ValueError("Local profiles have already been unified")
    if primary not in SOURCES or (secondary and (secondary not in SOURCES or secondary == primary)):
        raise ValueError("Select distinct profile sources")
    if (secondary is None) != (old_id is None) or ((decks or history) and secondary is None):
        raise ValueError("Select a secondary profile explicitly")
    if uid not in dict(users(database(root, primary))) or (
        secondary and old_id not in dict(users(database(root, secondary)))
    ):
        raise ValueError("Selected profile no longer exists")
    transaction = str(uuid.uuid4())
    backup = path_at(root, f"Backups/UnifiedProfiles/{transaction}")
    for mode in SOURCES:
        snapshot(root, mode, path_at(backup, mode))
    snapshots = {mode: path_at(backup, f"{mode}/gwent.db") for mode in SOURCES}
    state = player(snapshots[primary], uid)
    imported = {"imported": [], "skipped": []}
    if decks:
        imported = import_decks(state, player(snapshots[secondary], old_id), uid)
    prepare_history(backup, primary, uid, secondary if history else None, old_id)
    plan = {
        "transaction_id": transaction, "primary": primary, "active_id": uid,
        "lan_had_users": bool(users(snapshots["lan"])), "deck_import": imported,
        "identity_map": [
            {"source": mode, "previous_id": key,
             "active_store_id": key if mode == primary else uid if (mode, key) == (secondary, old_id) else None}
            for mode in SOURCES for key, _ in users(snapshots[mode])
        ],
        "snapshot_sha256": {file.relative_to(backup).as_posix(): sha(file)
                            for mode in SOURCES for file in walk(path_at(backup, mode))},
    }
    for folder, _, _ in os.walk(backup, topdown=False):
        sync_directory(Path(folder))
    sync_directory(backup.parent)
    atomic_json(path_at(backup, "plan.json"), plan)
    journal = path_at(root, PENDING)
    atomic_json(journal, {"transaction_id": transaction})
    offline, lan = (database(root, mode) for mode in SOURCES)
    freeze(lan, True)
    freeze(offline, True)
    interrupt("frozen")
    # DML triggers in the canonical database are removed and recreated within
    # the same SQLite transaction as the copy and its commit marker.
    with connect(offline) as db, db:
        db.execute("ATTACH DATABASE ? AS chosen", (snapshots[primary].as_uri() + "?mode=ro",))
        db.execute("BEGIN IMMEDIATE")
        barrier(db, False)
        for table, fields in COLUMNS.items():
            db.execute(f"DELETE FROM main.{table}")
            db.execute(f"INSERT INTO main.{table} ({fields}) SELECT {fields} FROM chosen.{table}")
        if decks:
            db.execute("UPDATE users SET data=? WHERE id=?", (json.dumps(state, ensure_ascii=False), uid))
        db.execute(f"CREATE TABLE {META} (transaction_id TEXT NOT NULL)")
        db.execute(f"INSERT INTO {META} VALUES (?)", (transaction,))
        barrier(db, True)
    interrupt("committed")
    recover(root)
    return plan


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("inventory")
    commands.add_parser("recover")
    commands.add_parser("lan")
    move = commands.add_parser("migrate")
    move.add_argument("primary", choices=SOURCES)
    move.add_argument("uid", type=int)
    move.add_argument("--secondary", choices=SOURCES)
    move.add_argument("--old-id", type=int)
    move.add_argument("--decks", action="store_true")
    move.add_argument("--history", action="store_true")
    args = parser.parse_args(argv)
    try:
        # Launcher holds the same session lock as the old and new game binaries.
        root = path_at(args.root.absolute(), "Profiles").parent
        recover(root)
        if args.action == "migrate":
            result = migrate(root, args.primary, args.uid, args.secondary, args.old_id, args.decks, args.history)
        elif args.action == "inventory":
            result = inventory(root)
        else:
            if args.action == "lan":
                require_lan(root)
            result = {}
        print(json.dumps(result, ensure_ascii=True))
    except (OSError, sqlite3.Error, ValueError, KeyError) as error:
        parser.exit(1, f"Unified profiles: {error}\n")


if __name__ == "__main__":
    main()
