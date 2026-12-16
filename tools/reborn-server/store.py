"""Profile identity and receipt storage for the isolated M4 server."""
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

from dependency_archive import ordinary
from storage_maintenance import sync_directory

APPLICATION_ID = 0x52424D34  # RBM4
SCHEMA_VERSION = 1
DATABASE = "reborn-server.sqlite3"


class Conflict(ValueError):
    pass


def uuid_text(value):
    if not isinstance(value, str) or str(UUID(value)) != value:
        raise ValueError("Expected a canonical UUID")
    return value


@contextmanager
def connection(path, *, read_only=False, initialize=False):
    for suffix in ("", "-wal", "-shm", "-journal"):
        ordinary(Path(str(path) + suffix))
    mode = "ro" if read_only else "rwc" if initialize else "rw"
    with closing(sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True, timeout=5)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        if not read_only:
            db.execute("PRAGMA synchronous=FULL")
        if not initialize:
            check_schema(db)
        yield db


def check_schema(db):
    if db.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
        raise ValueError("Expected a Reborn Server database")
    if db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
        raise ValueError("Unsupported Reborn Server schema version")


def initialize(path):
    if path.exists():
        with connection(path, read_only=True):
            return
    for suffix in ("-wal", "-shm", "-journal"):
        if ordinary(Path(str(path) + suffix)).exists():
            raise ValueError("Database sidecars without their working database")
    with TemporaryDirectory(prefix=".init-", dir=path.parent) as stage:
        staged = Path(stage) / DATABASE
        create_schema(staged)
        os.link(staged, path)
        sync_directory(path.parent)


def create_schema(path):
    with connection(path, initialize=True) as db:
        db.executescript(f"""
            BEGIN IMMEDIATE;
            PRAGMA application_id={APPLICATION_ID};
            CREATE TABLE profile (
                id TEXT PRIMARY KEY NOT NULL,
                installation_id TEXT NOT NULL,
                local_id INTEGER NOT NULL CHECK(local_id > 0),
                nickname TEXT NOT NULL,
                UNIQUE (installation_id, local_id)
            );
            CREATE TABLE match (
                origin_id TEXT NOT NULL,
                match_id TEXT NOT NULL,
                p1 TEXT NOT NULL REFERENCES profile(id),
                p2 TEXT NOT NULL REFERENCES profile(id),
                status TEXT NOT NULL CHECK(status IN ('pending','agreed','conflicted','aborted')),
                PRIMARY KEY (origin_id, match_id),
                CHECK(p1 <> p2)
            );
            CREATE TABLE receipt (
                origin_id TEXT NOT NULL,
                match_id TEXT NOT NULL,
                reporter TEXT NOT NULL REFERENCES profile(id),
                payload TEXT NOT NULL,
                PRIMARY KEY (origin_id, match_id, reporter, payload),
                FOREIGN KEY (origin_id, match_id) REFERENCES match(origin_id, match_id)
            );
            CREATE INDEX match_p1 ON match(p1);
            CREATE INDEX match_p2 ON match(p2);
            PRAGMA user_version={SCHEMA_VERSION};
            COMMIT;
        """)
        db.execute("PRAGMA journal_mode=WAL")


def create_profile(db, installation_id, local_id, nickname):
    uuid_text(installation_id)
    if type(local_id) is not int or not 1 <= local_id <= 2**63 - 1:
        raise ValueError("Expected a positive signed 64-bit local ID")
    if not isinstance(nickname, str) or not nickname.strip() or len(nickname) > 40 or not nickname.isprintable():
        raise ValueError("Expected a printable nickname of 1–40 characters")
    nickname = nickname.strip()
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM profile WHERE installation_id=? AND local_id=?",
                         (installation_id, local_id)).fetchone()
        if row:
            if row["nickname"] != nickname:
                raise Conflict("Local identity already has a profile")
            return dict(row)
        uid = str(uuid4())
        db.execute("INSERT INTO profile VALUES (?, ?, ?, ?)", (uid, installation_id, local_id, nickname))
    return get_profile(db, uid)


def get_profile(db, uid):
    row = db.execute("SELECT * FROM profile WHERE id=?", (uuid_text(uid),)).fetchone()
    if not row:
        raise ValueError("Unknown profile")
    return dict(row)


def record_receipt(db, **fields):
    with db:
        db.execute("BEGIN IMMEDIATE")
        return insert_receipt(db, **fields)


def insert_receipt(db, *, origin_id, match_id, p1, p2, reporter, outcome):
    key = uuid_text(origin_id), uuid_text(match_id)
    participants = uuid_text(p1), uuid_text(p2)
    if p1 == p2 or reporter not in participants:
        raise ValueError("The reporter must be a match participant")
    if not isinstance(outcome, dict) or set(outcome) != {"winner", "rounds", "reason"}:
        raise ValueError("Expected winner, rounds and reason")
    winner, rounds, reason = outcome["winner"], outcome["rounds"], outcome["reason"]
    if reason in ("completed", "conceded"):
        valid = winner in ("p1", "p2", "draw")
    else:
        valid = reason in ("disconnect", "aborted") and winner is None
    if not valid or not isinstance(rounds, list) or len(rounds) != 2 or any(
        type(n) is not int or not 0 <= n <= 2 for n in rounds
    ):
        raise ValueError("Invalid match outcome")
    payload = json.dumps(outcome, sort_keys=True, separators=(",", ":"))
    if not db.in_transaction:
        raise ValueError("Receipt requires a transaction")
    row = db.execute("SELECT p1,p2 FROM match WHERE origin_id=? AND match_id=?", key).fetchone()
    if row is not None and tuple(row) != participants:
        raise Conflict("Match identity is already bound to different participants")
    if row is None:
        for uid in participants:
            get_profile(db, uid)
        db.execute("INSERT INTO match VALUES (?, ?, ?, ?, 'pending')", (*key, *participants))
    db.execute("INSERT INTO receipt VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING", (*key, reporter, payload))
    reports, variants = db.execute(
        "SELECT count(DISTINCT reporter), count(DISTINCT payload) FROM receipt WHERE origin_id=? AND match_id=?",
        key,
    ).fetchone()
    status = "pending"
    if variants > 1:
        status = "conflicted"
    elif reports == 2:
        status = "agreed" if winner is not None else "aborted"
    db.execute("UPDATE match SET status=? WHERE origin_id=? AND match_id=?", (status, *key))
    return {"origin_id": origin_id, "match_id": match_id, "status": status}


def profile_history(db, uid):
    get_profile(db, uid)
    return [dict(row) for row in db.execute(
        "SELECT origin_id, match_id, status FROM match WHERE p1=? OR p2=? ORDER BY origin_id, match_id",
        (uid, uid),
    )]
