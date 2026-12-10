"""Check the staged copy of a legacy DB and its selected profile."""
from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile


def verify(stage):
    profiles = stage / "Profiles"
    with tempfile.TemporaryDirectory(prefix="reborn-sqlite-") as directory:
        target = Path(directory) / "gwent.db"
        for source in (profiles / "ServerData").glob("gwent.db*"):
            if source.name in ("gwent.db", "gwent.db-wal", "gwent.db-shm", "gwent.db-journal"):
                shutil.copyfile(source, target.with_name(source.name))
        with closing(sqlite3.connect(target)) as db:
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("SQLite integrity check failed")
            ids = {uid for uid, in db.execute("SELECT id FROM users")}
            if not ids or any(type(uid) is not int or uid <= 0 for uid in ids):
                raise ValueError("No valid permanent profile IDs")
        selected = profiles / "profile.json"
        if selected.is_file():
            active = json.loads(selected.read_text(encoding="utf-8-sig"))
            if not isinstance(active, dict) or type(active.get("id")) is not int or active["id"] not in ids:
                raise ValueError("Selected profile ID is absent from SQLite")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
