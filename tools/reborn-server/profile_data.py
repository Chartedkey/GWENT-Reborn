"""One central snapshot per approved profile. Compare and swap, no balance arithmetic."""
from datetime import datetime, timezone
from profile_contract import encode, parse, require, shape
from store import uuid_text
from pathlib import Path
from profile_recovery import checkpoint, event, prepare_recovery, summary


_index = Path(__file__).with_name("card-names.json")
TITLES = parse(_index.read_bytes()) if _index.is_file() else {}


def card_name(template):
    name = TITLES.get(str(template))
    return f"{name} ({template})" if name else str(template)


def prepare_profiles(db):
    prepare_recovery(db)
    db.execute("""CREATE TABLE IF NOT EXISTS profile_contact_v1 (
        profile_id TEXT PRIMARY KEY NOT NULL REFERENCES profile(id), requested TEXT NOT NULL)""")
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
        db.execute("BEGIN IMMEDIATE")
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
        # A validated request is not an acknowledgement from the launcher.
        db.execute("INSERT OR REPLACE INTO profile_contact_v1 VALUES(?,?)",
                   (uid, datetime.now(timezone.utc).isoformat()))
        if not write:
            return dict(result, status="read", data=current if payload else None)
        require(uid == body["profile"])
        if digest == old:
            return dict(result, status="unchanged")
        if head != body["base"]:
            return dict(result, status="conflict")
        if payload is not None:
            checkpoint(db, uid, "previous", revision, payload, current)
        head = [head[0]+1, digest]
        event(db, uid, "publish", head[0], summary(body["data"]))
        db.execute("""INSERT INTO profile_state_v1 VALUES (?,?,?,?,?)
            ON CONFLICT(profile_id) DO UPDATE SET revision=excluded.revision,
            digest=excluded.digest, payload=excluded.payload, updated=excluded.updated""",
                   (uid, *head, raw, datetime.now(timezone.utc).isoformat()))
        return dict(result, head=head, status="published")


def profile_view(db, uid):
    """Administrative read model. No raw snapshot or credential leaves the core."""
    row = db.execute("""SELECT p.local_id,s.revision,s.digest,s.payload,s.updated,c.requested
        FROM profile p LEFT JOIN profile_state_v1 s ON p.id=s.profile_id
        LEFT JOIN profile_contact_v1 c ON c.profile_id=p.id WHERE p.id=?""",
                     (uuid_text(uid),)).fetchone()
    require(row is not None)
    player, revision, digest, payload, updated, requested = row
    if not revision:
        return {"revision": 0}
    data = parse(payload)
    require(encode(data, player) == (payload, digest))
    counts, cards = {}, {}
    for card in data["cards"]:
        definition = card["card_definition"]
        if definition["is_deleted"]:
            continue
        template = definition["card_template_id"]
        counts.setdefault(template, [0, 0])[int(definition["premium"])] += 1
        cards[card["id"]] = card_name(template) + (" ★" if definition["premium"] else "")
    decks = []
    for deck in data["decks"]:
        refs = [cards[c["id"]] for c in deck["user_cards"]]
        decks.append(("◆ " if deck["is_current"] else "") + deck["name"] + "  ·  " + deck["faction"]
                     + "\n" + "  ·  ".join(refs))
    return dict(revision=revision, updated=updated, requested=requested, level=data.get("level",1),
                experience=data.get("experience",0), copies=len(cards),
                collection=[f"{card_name(key)}     × {a}     ★ {b}" for key,(a,b) in sorted(counts.items())],
                decks=decks, kegs=data["inventory"].get("1",0),
                **{item["currency"]["name"]: item["amount"] for item in data["currencies"]})
