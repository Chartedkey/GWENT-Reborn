"""Local administrator operations. No filesystem paths or arbitrary payloads from the panel."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from uuid import uuid4
import zlib

from profile_contract import MAX_SIZE, encode, parse, require, text
from store import get_profile, uuid_text


LIMITS = {"previous": 8, "manual": 5, "safety": 5}


def now():
    return datetime.now(timezone.utc).isoformat()


def prepare_recovery(db):
    db.execute("""CREATE TABLE IF NOT EXISTS profile_label_v1 (
        profile_id TEXT PRIMARY KEY NOT NULL REFERENCES profile(id), label TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS profile_event_v1 (
        seq INTEGER PRIMARY KEY, profile_id TEXT NOT NULL REFERENCES profile(id),
        stamp TEXT NOT NULL, kind TEXT NOT NULL, revision INTEGER NOT NULL,
        summary TEXT NOT NULL, token TEXT UNIQUE, checksum TEXT, content BLOB)""")
    db.execute("""CREATE INDEX IF NOT EXISTS profile_events_by_owner
                  ON profile_event_v1(profile_id, seq DESC)""")


def summary(data):
    coins = sorted(data["currencies"], key=lambda c: c["currency"]["id"])
    total = sum(not c["card_definition"]["is_deleted"] for c in data["cards"])
    return (f'Ур. {data.get("level",1)} · Опыт {data.get("experience",0)} · '
            f'Карт {total} · Колод {len(data["decks"])}\n'
            f'Руда {coins[0]["amount"]} · Обрывки {coins[1]["amount"]} · '
            f'Пыль {coins[2]["amount"]} · Бочки {data["inventory"].get("1",0)}')


def event(db, uid, kind, revision, description):
    db.execute("""INSERT INTO profile_event_v1(profile_id,stamp,kind,revision,summary)
                  VALUES(?,?,?,?,?)""", (uid, now(), kind, revision, description))
    db.execute("""DELETE FROM profile_event_v1 WHERE seq IN (
        SELECT seq FROM profile_event_v1 WHERE profile_id=? AND token IS NULL
        ORDER BY seq DESC LIMIT -1 OFFSET 50)""", (uid,))


def seal(uid, token, revision, stamp, kind, description, raw):
    header = json.dumps([uid, token, revision, stamp, kind, description]).encode()
    return sha256(header + raw).hexdigest()


def checkpoint(db, uid, kind, revision, raw, data):
    token, stamp, description = str(uuid4()), now(), summary(data)
    plain = raw.encode("ascii")
    packed = zlib.compress(plain, 1)
    require(zlib.decompress(packed) == plain)
    db.execute("""INSERT INTO profile_event_v1
        (profile_id,stamp,kind,revision,summary,token,checksum,content)
        VALUES(?,?,?,?,?,?,?,?)""", (uid, stamp, kind, revision, description, token,
        seal(uid, token, revision, stamp, kind, description, plain), packed))
    db.execute("""DELETE FROM profile_event_v1 WHERE seq IN (
        SELECT seq FROM profile_event_v1 WHERE profile_id=? AND kind=?
        ORDER BY seq DESC LIMIT -1 OFFSET ?)""", (uid, kind, LIMITS[kind]))
    return token


def admin(db, action, id, revision=None, value=None, previous=None):
    uid = uuid_text(id)
    with db:
        db.execute("BEGIN" if action == "profile-events" else "BEGIN IMMEDIATE")
        player = get_profile(db, uid)["local_id"]
        row = db.execute("SELECT * FROM profile_state_v1 WHERE profile_id=?", (uid,)).fetchone()
        current = row["revision"] if row else 0
        label = db.execute("SELECT label FROM profile_label_v1 WHERE profile_id=?", (uid,)).fetchone()
        label = label[0] if label else ""
        if action == "profile-events":
            events = db.execute("""SELECT stamp,kind,revision,summary,token
                FROM profile_event_v1 WHERE profile_id=? ORDER BY seq DESC""", (uid,))
            return dict(revision=current, label=label, events=list(map(dict, events)),
                        summary=summary(parse(row["payload"])) if row else "")
        if action == "profile-label":
            require(previous == label and type(value) is str)
            value = value.strip()
            if value:
                text(value, 40)
            if value != label:
                db.execute("INSERT OR REPLACE INTO profile_label_v1 VALUES(?,?)", (uid, value))
                event(db, uid, "label", current, (label or "Имя игрока")+" → "+(value or "Имя игрока"))
            return dict(label=value)
        require(row and type(revision) is int and revision == current)
        data = parse(row["payload"])
        require(encode(data, player) == (row["payload"], row["digest"]))
        if action == "profile-copy":
            return dict(token=checkpoint(db, uid, "manual", current, row["payload"], data))
        require(action == "profile-restore")
        item = db.execute("""SELECT * FROM profile_event_v1
            WHERE profile_id=? AND token=?""", (uid, uuid_text(value))).fetchone()
        require(item and item["kind"] in LIMITS)
        try:
            stream = zlib.decompressobj()
            raw = stream.decompress(item["content"], MAX_SIZE+1)
            require(stream.eof and not stream.unused_data and len(raw) <= MAX_SIZE)
        except zlib.error as exc:
            raise ValueError("Invalid archive") from exc
        require(item["checksum"] == seal(uid, value, item["revision"], item["stamp"],
                                         item["kind"], item["summary"], raw))
        restored = parse(raw)
        payload, digest = encode(restored, player)
        require(payload.encode("ascii") == raw and summary(restored) == item["summary"])
        if digest == row["digest"]:
            return dict(revision=current, changed=False)
        # One WAL transaction. Even a failed audit write rolls back the safety copy and head.
        checkpoint(db, uid, "safety", current, row["payload"], data)
        db.execute("""UPDATE profile_state_v1 SET revision=?,digest=?,payload=?,updated=?
            WHERE profile_id=?""", (current+1, digest, payload, now(), uid))
        event(db, uid, "restore", current+1, f'Из версии {item["revision"]} · '+summary(restored))
        return dict(revision=current+1, changed=True)
