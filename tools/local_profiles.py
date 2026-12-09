"""Profile selection shared by the Windows and macOS launchers."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import urllib.error


def users(runtime):
    database = runtime / "server-data" / "gwent.db"
    if not database.is_file():
        return []
    with closing(sqlite3.connect(database.absolute().as_uri() + "?mode=ro", uri=True)) as db:
        return [{"id": uid, "username": name}
                for uid, name in db.execute("SELECT id, username FROM users ORDER BY username COLLATE NOCASE, id")]


def cached(runtime):
    try:
        value = json.loads((runtime / "profile.json").read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (FileNotFoundError, UnicodeError, json.JSONDecodeError):
        return {}


def catalog(runtime):
    existing = users(runtime)
    current = cached(runtime).get("id")
    if not any(row["id"] == current for row in existing):
        current = existing[0]["id"] if len(existing) == 1 else None
    return {"profiles": existing, "active_id": current}


def atomic_json(path, value):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as pending:
        temporary = Path(pending.name)
        try:
            json.dump(value, pending, ensure_ascii=False)
            pending.write("\n")
            pending.flush()
            os.fsync(pending.fileno())
        except BaseException:
            pending.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def activate(runtime, existing, selected):
    atomic_json(runtime / "profiles.json", existing)
    atomic_json(runtime / "profile.json", selected)
    return selected


def select(runtime, uid):
    existing = users(runtime)
    for row in existing:
        if row["id"] == uid:
            return activate(runtime, existing, row)
    raise ValueError("Selected local profile no longer exists.")


def session_profile(runtime, request, default_username, create=None):
    """Reuse an authoritative database ID, with registration only for a new name."""
    state = catalog(runtime)
    existing = state["profiles"]
    selected = next((row for row in existing if row["id"] == state["active_id"]), None)
    if not existing and any((runtime / name).exists() for name in ("profile.json", "profiles.json")):
        raise ValueError("The recorded local profiles are missing from the database. Restore the saved database.")
    if create is not None:
        create = create.strip()
        if not create or len(create) > 40 or any(ord(char) < 32 or ord(char) == 127 for char in create):
            raise ValueError("Enter a local profile name of 1–40 characters.")
        if any(row["username"].casefold() == create.casefold() for row in existing):
            raise ValueError("A local profile with this name already exists. Select it from the list.")
        selected = None
    elif selected is None and existing:
        raise ValueError("Several profiles exist. Select one before starting the game.")

    if selected:
        # A failed login must never turn into a registration or modify the selection.
        confirmed = request("/login", selected)
    else:
        confirmed = request("/register", {"username": create or default_username(), "full_collection": True})
        existing = users(runtime)
    row = next((entry for entry in existing if entry["id"] == confirmed["id"]
                and entry["username"] == confirmed["username"]), None)
    if row is None or (selected and selected != row):
        raise ValueError("The server returned a different local profile identity.")
    return activate(runtime, existing, row)


def match_dir(base, uid):
    if type(uid) is not int or uid <= 0:
        raise ValueError("Invalid local profile ID for match history.")
    target = base / "profiles" / str(uid)
    if target.resolve() != base.resolve() / "profiles" / str(uid):
        raise ValueError("Profile history path leaves the local history folder.")
    target.mkdir(parents=True, exist_ok=True)
    return target


def record_profile(directory, previous, uid, report=print):
    """Stamp new files after the session stops. The scoped directory also
    identifies records left by an interrupted shutdown."""
    for path in set(directory.glob("*.json")) - previous:
        try:
            if path.is_symlink():
                raise ValueError("unexpected link")
            record = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(record, dict) or record.get("profile_id", uid) != uid:
                raise ValueError("unexpected match record")
            record["profile_id"] = uid
            atomic_json(path, record)
        except (OSError, ValueError) as error:
            report(f"Could not stamp the profile ID on {path.name}: {error}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    parser.add_argument("--select", type=int)
    args = parser.parse_args()
    try:
        if args.select is not None:
            select(args.runtime, args.select)
        print(json.dumps(catalog(args.runtime), ensure_ascii=True))
    except (OSError, sqlite3.Error, ValueError, urllib.error.HTTPError) as error:
        parser.exit(1, f"Local profiles: {error}\n")


if __name__ == "__main__":
    main()
