"""One central snapshot per approved profile. Compare and swap, no balance arithmetic."""
from datetime import datetime, timezone
from profile_contract import encode, parse, require, shape
from store import uuid_text


def prepare_profiles(db):
    db.execute("""CREATE TABLE IF NOT EXISTS profile_state_v1 (
        profile_id TEXT PRIMARY KEY NOT NULL REFERENCES profile(id),
        revision INTEGER NOT NULL CHECK(revision>0), digest TEXT NOT NULL,
        payload TEXT NOT NULL, updated TEXT NOT NULL)""")


def exchange(db, installation, player, body):
    shape(body, ("op", "player"), ("profile", "base", "data", "digest"))
    require(body["player"] == player)
    write = body["op"] == "publish"
    if write:
        shape(body, ("op", "player", "profile", "base", "data", "digest"))
        raw, digest = encode(body["data"], player)
        require(body["digest"] == digest)
    else:
        require(body["op"] == "read" and len(body) == 2)
    with db:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        row = db.execute("""SELECT p.id, p.nickname, s.revision, s.digest, s.payload
            FROM profile p LEFT JOIN profile_state_v1 s ON p.id=s.profile_id
            WHERE p.installation_id=? AND p.local_id=?""", (uuid_text(installation), int(player))).fetchone()
        require(row is not None)
        uid, nick, revision, old, payload = row
        head = [revision or 0, old or ""]
        result = dict(profile=uid, nickname=nick, head=head, player=player)
        if payload is not None:
            current = parse(payload)
            require(encode(current, player) == (payload, old))
        if not write:
            return dict(result, status="read", data=current if payload else None)
        require(uid == body["profile"])
        if digest == old:
            return dict(result, status="unchanged")
        if head != body["base"]:
            return dict(result, status="conflict")
        head = [head[0]+1, digest]
        db.execute("""INSERT INTO profile_state_v1 VALUES (?,?,?,?,?)
            ON CONFLICT(profile_id) DO UPDATE SET revision=excluded.revision,
            digest=excluded.digest, payload=excluded.payload, updated=excluded.updated""",
                   (uid, *head, raw, datetime.now(timezone.utc).isoformat()))
        return dict(result, head=head, status="published")
