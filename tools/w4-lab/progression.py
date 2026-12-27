"""Isolated W4 server storage experiment. No listener or service registration."""
from contextlib import closing, contextmanager
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
from uuid import uuid4

TOOLS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(TOOLS / "reborn-server"), str(TOOLS)]
from dependency_archive import ordinary
from profile_contract import encode, parse
from profile_data import prepare_profiles
from profile_recovery import now
from store import connection, get_profile, initialize, uuid_text

# A trusted, pinned W4.11 catalog. The caller only supplies a key and a version.
_fixture = Path(__file__).with_name("candidates.json").read_bytes().replace(b"\r\n", b"\n")
VERSION = sha256(_fixture).hexdigest()
if VERSION != "73d83e28d5abd957fb659cea0f09e015bd3358db5cd53dee373a763bf2e6cc56":
    raise ValueError("Unexpected W3.4 fixture")
_catalog = parse(_fixture)
LEGACY_VERSION = "bab0bfb53769a5178fca56af4776c0e08937fb373ea6dd76d64ca0e754a24442"
LEGACY = tuple(_catalog["legacy"])
CANDIDATES = LEGACY + tuple(key for key in _catalog["decks"] if key not in LEGACY)


def accepts_catalog(version, choice):
    return ((version == VERSION and choice in CANDIDATES)
            or (version == LEGACY_VERSION and choice in LEGACY))
RULES = "w4-lab-4"


class Reconcile(RuntimeError):
    """Missing or inconsistent recovery evidence. Never grant on uncertainty."""


def _initial(player, choice):
    deck = _catalog["decks"][choice]
    # The local battle reader expects the leader in slot zero.
    templates = [deck["leader"]]
    for template, count in deck["cards"]:
        templates.extend([template] * count)
    cards, refs = [], []
    for cid, template in enumerate(templates, 100001):
        definition = dict(id=100 * template, card_template_id=template,
                          premium=False, rarity=_catalog["rarity"][str(template)], is_deleted=False)
        cards.append(dict(id=cid, card_definition=definition, state="New"))
        refs.append(dict(id=cid, card_definition=None, state="New"))
    selected = dict(id=1, name=deck["name"], faction=deck["faction"], is_current=True,
                    user_id=player, user_cards=refs)
    return dict(cards=cards, next_card_id=100001 + len(cards), decks=[selected],
                inventory={"1": 3}, level=1, experience=0, filled_cells=0,
                currencies=[dict(currency=dict(id=i, name=n), amount=0, expiration=[])
                            for i, n in enumerate(("Gold", "Scraps", "Powder"), 1)])


def create_lab(directory):
    """Only initialize a fresh directory. Existing data cannot be adopted."""
    root = ordinary(Path(directory).absolute())
    root.mkdir(mode=0o700)
    main, witness = root / "w4.sqlite3", root / "w4-checkpoints.sqlite3"
    initialize(main)
    identity = str(uuid4())
    with connection(main) as db:
        # Atomic multi-file commits need rollback journals, not WAL.
        db.execute("PRAGMA journal_mode=DELETE")
        prepare_profiles(db)
        db.executescript("""
            CREATE TABLE w4_lab(id TEXT PRIMARY KEY NOT NULL);
            CREATE TABLE w4_schedule(
                profile_id TEXT NOT NULL REFERENCES profile(id),
                day TEXT NOT NULL, packet TEXT NOT NULL,
                PRIMARY KEY(profile_id,day)
            );
            CREATE TABLE w4_inbox(
                profile_id TEXT NOT NULL REFERENCES profile(id),
                id TEXT NOT NULL, command TEXT NOT NULL, response TEXT NOT NULL,
                PRIMARY KEY(profile_id,id)
            );
            CREATE TABLE w4_game(
                id TEXT PRIMARY KEY NOT NULL, mode TEXT NOT NULL,
                p1 TEXT NOT NULL REFERENCES profile(id), p2 TEXT REFERENCES profile(id),
                finished TEXT NOT NULL, day TEXT NOT NULL
            );
            CREATE TABLE w4_report(
                game TEXT NOT NULL REFERENCES w4_game(id),
                reporter TEXT NOT NULL REFERENCES profile(id),
                result TEXT NOT NULL, details TEXT NOT NULL,
                PRIMARY KEY(game,reporter,result,details)
            );
            CREATE INDEX w4_game_day ON w4_game(day);
            CREATE TABLE w4_grant(
                profile_id TEXT NOT NULL REFERENCES profile(id),
                period TEXT NOT NULL, threshold INTEGER NOT NULL,
                game TEXT NOT NULL REFERENCES w4_game(id),
                PRIMARY KEY(profile_id, period, threshold)
            );
            CREATE TABLE w4_ledger(
                profile_id TEXT NOT NULL REFERENCES profile(id),
                operation TEXT NOT NULL,
                revision INTEGER NOT NULL CHECK(revision > 0),
                rules TEXT NOT NULL, stamp TEXT NOT NULL,
                digest TEXT NOT NULL, result TEXT NOT NULL,
                PRIMARY KEY(profile_id,operation), UNIQUE(profile_id,revision)
            );
            CREATE TRIGGER w4_no_replace BEFORE INSERT ON w4_ledger
                WHEN EXISTS (SELECT 1 FROM w4_ledger WHERE profile_id=NEW.profile_id
                             AND (operation=NEW.operation OR revision=NEW.revision))
                BEGIN SELECT RAISE(ABORT,'duplicate operation or revision'); END;
            CREATE TRIGGER w4_no_delete BEFORE DELETE ON w4_ledger
                BEGIN SELECT RAISE(ABORT,'immutable ledger'); END;
            CREATE TRIGGER w4_no_update BEFORE UPDATE ON w4_ledger
                BEGIN SELECT RAISE(ABORT,'immutable ledger'); END;
        """)
        with db:
            db.execute("INSERT INTO w4_lab VALUES (?)", (identity,))
    with closing(sqlite3.connect(witness)) as check, check:
        check.execute("CREATE TABLE origin(id TEXT PRIMARY KEY NOT NULL)")
        check.execute("INSERT INTO origin VALUES (?)", (identity,))
        check.execute("""CREATE TABLE heads(profile_id TEXT PRIMARY KEY NOT NULL,
                       revision INTEGER NOT NULL, digest TEXT NOT NULL)""")
    return Lab(main, witness)


class Lab:
    def __init__(self, database, witness):
        self.database = Path(database).absolute()
        self.witness = Path(witness).absolute()

    @contextmanager
    def transaction(self):
        # The independent file stays outside server backup bundles. Never create it on reopen.
        if not ordinary(self.witness).is_file():
            raise Reconcile("Missing independent checkpoint")
        with connection(self.database) as db:
            db.execute("ATTACH DATABASE ? AS guard", (self.witness.as_uri() + "?mode=rw",))
            for schema in ("main", "guard"):
                if db.execute(f"PRAGMA {schema}.journal_mode").fetchone()[0] != "delete":
                    raise Reconcile("Use isolated rollback-journal databases")
                db.execute(f"PRAGMA {schema}.synchronous=FULL")
            with db:
                db.execute("BEGIN IMMEDIATE")
                if not db.execute("SELECT 1 FROM w4_lab JOIN guard.origin USING(id)").fetchone():
                    raise Reconcile("Wrong checkpoint for this lab")
                yield db

    def choose(self, installation, player, profile, *, catalog, choice):
        """installation/player come from an authenticated session in a future adapter."""
        with self.transaction() as db:
            current = verified_owner(db, installation, player, profile)
            receipt = db.execute("""SELECT result FROM w4_ledger
                                    WHERE profile_id=? AND operation='starter'""", (profile,)).fetchone()
            if receipt:
                # The receipt describes the original grant, never a replacement snapshot.
                return parse(receipt[0])
            if current:
                raise Reconcile("Existing state without a starter receipt")
            if catalog != VERSION or choice not in CANDIDATES:
                raise ValueError("Refresh the starter catalog")
            data = _initial(player, choice)
            result = dict(profile=profile, choice=choice, catalog=VERSION, kegs=3,
                          instances=len(data["cards"]), revision=1)
            _record(db, profile, player, 0, "starter", data, result)
            return result


def verified_owner(db, installation, player, profile):
    owner = get_profile(db, profile)
    if (owner["installation_id"] != uuid_text(installation) or type(player) is not int
            or owner["local_id"] != player):
        raise ValueError("Unbound profile")
    return _verified_head(db, profile, player)


def _verified_head(db, uid, player):
    state = db.execute("SELECT * FROM profile_state_v1 WHERE profile_id=?", (uid,)).fetchone()
    head = db.execute("SELECT revision,digest FROM guard.heads WHERE profile_id=?", (uid,)).fetchone()
    last = db.execute("""SELECT revision,digest FROM w4_ledger WHERE profile_id=?
                         ORDER BY revision DESC LIMIT 1""", (uid,)).fetchone()
    if state is None and head is None and last is None:
        return 0
    if not state or not head or not last or tuple(head) != tuple(last):
        raise Reconcile("Database rollback or missing journal")
    raw, digest = encode(parse(state["payload"]), player)
    if (raw != state["payload"] or digest != state["digest"]
            or (state["revision"], digest) != tuple(head)):
        raise Reconcile("Snapshot and checkpoint disagree")
    return state["revision"]


def _record(db, uid, player, previous, operation, data, result):
    """Internal only. Call after validation inside the same immediate transaction."""
    raw, digest = encode(data, player)
    revision, stamp = previous + 1, now()
    if previous:
        row = db.execute("""UPDATE profile_state_v1 SET revision=?,digest=?,payload=?,updated=?
                            WHERE profile_id=? AND revision=?""",
                         (revision, digest, raw, stamp, uid, previous))
        if row.rowcount != 1:
            raise Reconcile("Concurrent update")
    else:
        db.execute("INSERT INTO profile_state_v1 VALUES (?,?,?,?,?)",
                   (uid, revision, digest, raw, stamp))
    db.execute("INSERT INTO w4_ledger VALUES (?,?,?,?,?,?,?)",
               (uid, operation, revision, RULES, stamp, digest, json.dumps(result, sort_keys=True)))
    db.execute("""INSERT INTO guard.heads VALUES (?,?,?) ON CONFLICT(profile_id)
                  DO UPDATE SET revision=excluded.revision,digest=excluded.digest""",
               (uid, revision, digest))
