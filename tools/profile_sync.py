"""Experimental launcher adapter. Caller holds the session lock, game/backend closed."""
from datetime import datetime, timezone
from http.client import HTTPException
import json
from uuid import UUID, uuid4

from profile_contract import FIELDS, encode, number, parse, project, require, text
from storage_maintenance import path_at, sqlite_snapshot
from unified_profiles import PENDING, TABLES, connect, database, migration_id, users


def local(db, uid):
    row = db.execute("SELECT username,data FROM users WHERE id=?", (uid,)).fetchone()
    marker = None
    if db.execute("SELECT 1 FROM sqlite_schema WHERE name='reborn_sync_v1'").fetchone():
        marker = db.execute("SELECT pin,profile,revision,digest FROM reborn_sync_v1 WHERE uid=?",
                            (uid,)).fetchone()
    return row, marker


def backup(root, path, uid, expected):
    target = path_at(root, f"Backups/ProfileSync/{uuid4()}/gwent.db")
    sqlite_snapshot(path, target)
    with connect(target, read_only=True) as db:
        require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)])
        require(local(db, uid) == expected)


def sync(root, config, intent="sync", transport=None):
    """No UI hooks. 'adopt' seeds an empty server. 'restore' requires an unused ID."""
    require(intent in ("sync", "adopt", "restore"))
    if transport is None:
        from linked import request as transport
    uid = number(int(config["player"]), 1)
    require(str(uid) == config["player"])
    path = database(root, "offline")
    if path_at(root, PENDING).exists() or (users(database(root, "lan")) and not migration_id(path)):
        return "migration-required"
    exists = path.exists()
    row, marker = None, None
    if exists:
        with connect(path, read_only=True) as db:
            db.execute("BEGIN")
            row, marker = local(db, uid)
    if marker and marker[0] != config["pin"]:
        return "wrong-server"
    if intent == "restore" and (row or marker):
        return "occupied"
    if intent != "restore" and not row:
        return "restore-required"
    if intent == "sync" and not marker:
        return "consent-required"
    data = parse(row[1]) if row else {}
    outgoing = project(data, uid) if row else None
    digest = encode(outgoing, uid)[1] if row else None
    try:
        remote = transport(config, "profile", {"op": "read"})
    except (OSError, HTTPException):
        return "offline"
    profile, head = remote["profile"], remote["head"]
    require(remote["status"] == "read" and remote["player"] == str(uid))
    require(str(UUID(profile)) == profile and type(head) is list and len(head) == 2)
    revision = number(head[0])
    text(remote["nickname"], 40)
    if revision:
        require(encode(remote["data"], uid)[1] == head[1])
    else:
        require(head == [0, ""] and remote["data"] is None)
    if marker and (marker[1] != profile or revision < marker[2] or
                   (revision == marker[2] and head[1] != marker[3])):
        return "diverged"
    if row and row[0] != remote["nickname"]:
        return "identity-conflict"
    replace = False
    if intent == "restore":
        if not revision:
            return "empty"
        replace, outcome = True, "restored"
    elif digest == head[1]:
        if marker and marker[2:] == tuple(head):
            return "current"
        outcome = "acknowledged"
    elif not marker:
        if revision or intent != "adopt":
            return "conflict"
        outcome = "published"
    elif marker[3] == digest:
        replace, outcome = True, "downloaded"
    elif marker[2:] == tuple(head):
        outcome = "published"
    else:
        return "conflict"
    if exists and (replace or not marker):
        backup(root, path, uid, (row, marker))
    if outcome == "published":
        try:
            answer = transport(config, "profile", dict(op="publish", base=head, profile=profile,
                                                        data=outgoing, digest=digest))
        except (OSError, HTTPException):
            return "unconfirmed"
        if answer["status"] == "conflict":
            return "conflict"
        require(answer["status"] in ("published", "unchanged") and answer["profile"] == profile
                and answer["player"] == str(uid) and answer["head"] == [revision+1, digest])
        head = answer["head"]
    if exists != path.exists():
        return "local-changed"
    with connect(path) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if not exists:
            for table, columns in TABLES.items():
                db.execute(f"CREATE TABLE {table} ({columns})")
        if local(db, uid) != (row, marker):
            return "local-changed"
        if replace:
            for field in FIELDS:
                data.pop(field, None)
            data.update(remote["data"])
            if row:
                db.execute("UPDATE users SET data=? WHERE id=?", (json.dumps(data), uid))
            else:
                if db.execute("SELECT 1 FROM users WHERE username=?", (remote["nickname"],)).fetchone():
                    return "occupied"
                data.update(card_packs={}, accomplishments=[])
                db.execute("INSERT INTO users(id,username,data,created_date) VALUES(?,?,?,?)",
                           (uid, remote["nickname"], json.dumps(data), datetime.now(timezone.utc).isoformat()))
        db.execute("""CREATE TABLE IF NOT EXISTS reborn_sync_v1 (
            uid INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            pin TEXT NOT NULL, profile TEXT UNIQUE NOT NULL, revision INTEGER NOT NULL, digest TEXT NOT NULL)""")
        db.execute("""INSERT INTO reborn_sync_v1 VALUES(?,?,?,?,?) ON CONFLICT(uid)
            DO UPDATE SET revision=excluded.revision, digest=excluded.digest""",
                   (uid, config["pin"], profile, *head))
    return outcome
