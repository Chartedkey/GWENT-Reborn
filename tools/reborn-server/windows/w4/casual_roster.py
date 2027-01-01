"""W5.5.6. Local administration of the shared Casual roster, separate from W4 accounts."""
import hashlib
import json
from pathlib import Path
import re


def require(ok):
    if not ok:
        raise ValueError("Invalid Casual roster")


def catalog():
    folder = Path(__file__).parent
    roles = json.loads((folder / "bot_roles.json").read_bytes())
    decks = json.loads((folder / "candidates.json").read_bytes())["decks"]
    defaults = {}
    for key, name, faction, tier in roles["bots"]:
        require(key not in defaults)
        keys = sorted(roles[key] if faction == "*" else
                      [k for k, d in decks.items() if d["faction"] == faction])
        require(keys and set(keys) <= decks.keys() and len(set(keys)) == len(keys))
        defaults[key] = dict(id=key, name=name, faction=faction, tier=tier, style=0,
                             enabled=True, decks=keys)
    require(len(defaults) == 26 and len(decks) == 78)
    titles = [dict(key=k, name=d["name"], faction=d["faction"]) for k, d in sorted(decks.items())]
    return defaults, titles


DEFAULTS, TITLES = catalog()
NAME = re.compile(r"[A-Za-zА-Яа-яЁё0-9][A-Za-zА-Яа-яЁё0-9 _-]{0,15}")


def prepare(db):
    # No row until first edit. Installed profiles, player history and rewards stay untouched.
    db.execute("""CREATE TABLE IF NOT EXISTS casual_roster_v1 (
        singleton INTEGER PRIMARY KEY CHECK (singleton=1), revision INTEGER NOT NULL,
        current TEXT NOT NULL, previous TEXT)""")


def validate(rows):
    require(type(rows) is list and len(rows) == len(DEFAULTS))
    names = set()
    for row, original in zip(rows, DEFAULTS.values()):
        require(type(row) is dict and row.keys() == original.keys())
        require(row["id"] == original["id"] and row["faction"] == original["faction"])
        require(row["tier"] in ("Easy", "Normal", "Hard", "Impossible"))
        require(type(row["style"]) is int and 0 <= row["style"] <= 7)
        require(type(row["enabled"]) is bool)
        name = row["name"]
        require(type(name) is str and NAME.fullmatch(name) and name == name.strip())
        require(name.casefold() not in names)
        names.add(name.casefold())
        keys = row["decks"]
        require(type(keys) is list and 0 < len(keys) <= len(original["decks"]))
        require(all(type(k) is str and k in original["decks"] for k in keys))
        require(keys == sorted(set(keys)))
    require(any(r["enabled"] for r in rows))
    return rows


def encode(rows):
    return json.dumps(rows, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def token(revision, rows):
    return hashlib.sha256(encode([revision, rows]).encode()).hexdigest()


def command(db, action, args):
    require(type(args) is dict)
    writing = action == "bots-save"
    require(writing or (action == "bots-list" and not args))
    db.execute("BEGIN IMMEDIATE" if writing else "BEGIN")
    try:
        record = db.execute("SELECT revision,current,previous FROM casual_roster_v1 WHERE singleton=1").fetchone()
        revision, rows, previous = (record[0], json.loads(record[1]), record[2]) if record else (
            0, list(DEFAULTS.values()), None)
        validate(rows)
        if writing:
            if args.get("token") != token(revision, rows):
                db.rollback()
                return {"conflict": True}
            before = encode(rows)
            if set(args) == {"token", "undo"} and args["undo"] is True:
                require(previous is not None)
                rows = validate(json.loads(previous))
            else:
                require(set(args) == {"token", "bot"})
                bot = args["bot"]
                require(type(bot) is dict and type(bot.get("id")) is str and bot["id"] in DEFAULTS)
                rows[list(DEFAULTS).index(bot["id"])] = bot
                validate(rows)
            after = encode(rows)
            if before != after:
                revision += 1
                previous = before
                db.execute("INSERT OR REPLACE INTO casual_roster_v1 VALUES (1,?,?,?)",
                           (revision, after, previous))
        result = dict(schema=1, revision=revision, token=token(revision, rows),
                      bots=rows, defaults=list(DEFAULTS.values()), decks=TITLES, canUndo=previous is not None)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
