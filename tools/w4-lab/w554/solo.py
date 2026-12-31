"""W5.5.3. Standalone progress and first import, in a separate database per player.

Run with staged W4 rules. Nothing here opens a port or reads device credentials.
The caller supplies authenticated installation / local player, never the transfer.
"""
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import json
import os
from tempfile import TemporaryDirectory
from pathlib import Path
from uuid import uuid4

import delivery, economy, matches, progression as w4, quests, rewards, store
from profile_data import prepare_profiles
from profile_contract import require, number, text, shape, parse
from solo_draws import sequence

ZONE = timezone(timedelta(hours=3))
FORMAT = 'offline-1/' + w4.VERSION
ALLOWED = frozenset(economy.FIELDS) - {'open_premium'}
MAX_ITEMS = 20000
MAX_BYTES = 16_000_000


def dump(d):
    return json.dumps(d, sort_keys=True, separators=(',', ':'), allow_nan=False)


def utc(s):
    t = datetime.fromisoformat(s)
    require(quests.stamp(t) == s)
    return t


class Unit:
    """Let every W4 command reuse the caller's single SQLite transaction."""
    def __init__(self, db):
        self.db = db

    @contextmanager
    def transaction(self):
        require(self.db.in_transaction)
        yield self.db


def state(db, owner):
    revision = w4.verified_owner(db, *owner)
    profile = owner[2]
    data = delivery.snapshot(db, profile)
    return dict(revision=revision, data=data,
                crowns={day: matches._crowns(db, profile, day) for day, in db.execute(
                    'SELECT DISTINCT day FROM w4_game WHERE p1=? OR p2=?',(profile,profile))},
                opening=economy._opening(db, profile, revision),
                calendar=[parse(r[0]) for r in db.execute(
                    "SELECT packet FROM w4_schedule WHERE profile_id=? ORDER BY day", (profile,))],
                preferences=delivery.preferences(db, profile))


def signature(db, owner):
    # Consistency check, not proof of client honesty.
    return sha256(dump(state(db, owner)).encode()).hexdigest()


def begin(db, owner, seed, *, anchor=False):
    shape(seed, ('format','origin','starter','name','player','at'))
    inst, player, profile = owner
    require(seed['format'] == FORMAT and seed['starter'] in w4.CANDIDATES)
    require(number(seed['player'], 1) == player)
    store.uuid_text(seed['origin'])
    text(seed['name'], 40)
    require(seed['name'].strip() == seed['name'] and len(seed['name'].strip()) > 0)
    if anchor:
        require(w4.verified_owner(db,*owner)==0)
        require(store.get_profile(db,profile)['nickname']==seed['name'])
    else:
        db.execute('INSERT INTO profile VALUES (?,?,?,?)',
                   (profile, store.uuid_text(inst), player, seed['name']))
    w4.Progress.choose(Unit(db), *owner, catalog=w4.VERSION, choice=seed['starter'])
    with sequence(seed['origin'] + '/start'):
        delivery.exchange(Unit(db), *owner, [], at=utc(seed['at']), zone=ZONE,
                          reset=rewards.DEFAULT_RESET, reserve=7)


def perform(db, owner, origin, event):
    shape(event, ('action','id','at','args'))
    ident = store.uuid_text(event['id'])
    action, args, at = event['action'], event['args'], utc(event['at'])
    require(isinstance(args, dict))
    unit = Unit(db)
    with sequence(origin + '/' + ident):
        if action in ALLOWED:
            shape(args, economy.FIELDS[action])
            return economy.execute(unit, *owner, action=action, request=ident,
                                   base=w4.verified_owner(db,*owner), **args)
        require(action in delivery.FIELDS or action == 'refresh')
        events = []
        if action == 'refresh':
            shape(args, ())
        else:
            shape(args, delivery.FIELDS[action])
            cmd = dict(id=ident, action=action, at=event['at'], day=rewards.game_day(at, ZONE), **args)
            events.append(cmd)
        result = delivery.exchange(unit, *owner, events, at=at, zone=ZONE,
                                   reset=rewards.DEFAULT_RESET, reserve=7)
        if events:
            reply, = result['responses']
            require(reply['status'] in ('settled','accepted','excluded'))
            return reply
        return {}


class Local:
    """One local writer until handoff. No daemon or pre-existing server account."""
    def __init__(self, path):
        self.path = Path(path).absolute()

    @contextmanager
    def write(self):
        with store.connection(self.path) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT seed,installation,seal FROM solo WHERE id=1").fetchone()
            require(row is not None)
            seed = parse(row[0])
            owner = row[1], seed['player'], seed['origin']
            w4.verified_owner(db, *owner)
            yield db, owner, seed, row[2]

    def create(self, player, name, starter, at):
        seed = dict(format=FORMAT, origin=str(uuid4()), player=player,
                    name=name, starter=starter, at=quests.stamp(at))
        inst = str(uuid4())
        if self.path.exists():
            raise FileExistsError(self.path)
        with TemporaryDirectory(prefix='.new-', dir=self.path.parent) as temp:
            path = Path(temp) / store.DATABASE
            store.initialize(path)
            self._initialize(path,seed,player,inst)
            os.link(path,self.path)
            store.sync_directory(self.path.parent)

    def _initialize(self,path,seed,player,inst):
        with store.connection(path) as db, db:
            prepare_profiles(db)
            w4.prepare(db)
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE solo(id INTEGER PRIMARY KEY,seed TEXT,installation TEXT,seal TEXT,target TEXT,remote TEXT,attempt TEXT)")
            db.execute("CREATE TABLE moves(n INTEGER PRIMARY KEY,uid TEXT UNIQUE,cmd TEXT,receipt TEXT)")
            begin(db,(inst,player,seed['origin']),seed)
            db.execute("INSERT INTO solo VALUES (1,?,?,NULL,NULL,NULL,NULL)", (dump(seed),inst))

    def submit(self, event):
        raw = dump(event)
        with self.write() as (db,owner,seed,seal):
            row = db.execute('SELECT cmd,receipt FROM moves WHERE uid=?',(event['id'],)).fetchone()
            if row:
                require(row[0] == raw)
                return parse(row[1])
            require(seal is None)
            last = db.execute('SELECT cmd FROM moves ORDER BY n DESC LIMIT 1').fetchone()
            require(event['at'] >= (parse(last[0])['at'] if last else seed['at']))
            require(len(raw.encode()) <= MAX_BYTES)
            receipt = perform(db,owner,seed['origin'],event)
            db.execute('INSERT INTO moves(uid,cmd,receipt) VALUES(?,?,?)',
                       (event['id'],raw,dump(receipt)))
            # Keep even the last accepted action transferable.
            size = db.execute('SELECT count(*),sum(length(cmd)+1) FROM moves').fetchone()
            require(size[0]<=MAX_ITEMS and size[1]+4096<=MAX_BYTES)
            return receipt

    def read(self):
        with self.write() as (db,owner,seed,seal):
            return state(db,owner)

    def transfer(self, installation):
        with self.write() as (db,owner,seed,seal):
            events = [parse(r[0]) for r in db.execute('SELECT cmd FROM moves ORDER BY n')]
            attempt = db.execute("SELECT attempt FROM solo").fetchone()[0] or str(uuid4())
            raw = dump(dict(attempt=attempt,seed=seed, events=events, expected=signature(db,owner))).encode()
            require(len(events)<=MAX_ITEMS and len(raw)<=MAX_BYTES)
            digest = sha256(raw).hexdigest()
            require(seal is None or seal == digest)
            target = store.uuid_text(installation)
            if seal:
                require(db.execute("SELECT target FROM solo").fetchone()[0] == target)
            db.execute('UPDATE solo SET seal=?,target=?,attempt=? WHERE id=1',(digest,target,attempt))
            return raw


    def finalize(self, installation, raw, remote):
        """Apply an authenticated server reply only to its own outstanding attempt."""
        digest = sha256(raw).hexdigest()
        with self.write() as (db,owner,seed,seal):
            target, previous = db.execute("SELECT target,remote FROM solo").fetchone()
            require(seal == digest and installation == target)
            require(previous is None or previous == remote)
            if remote is not None:
                db.execute("UPDATE solo SET remote=?", (store.uuid_text(remote),))
            else:
                # A durable cancellation guarantees that a late request cannot commit.
                db.execute("UPDATE solo SET target=NULL,seal=NULL,attempt=NULL")


def accept(path, installation, player, raw, *, now, cancel=False, anchor=None):
    """Only for an approved new identity. No merging, balance upload or partial import."""
    require(type(raw) is bytes and len(raw)<=MAX_BYTES)
    payload = parse(raw)
    shape(payload,('seed','events','expected','attempt'))
    store.uuid_text(payload['attempt'])
    seed, events = payload['seed'], payload['events']
    require(type(events) is list and len(events)<=MAX_ITEMS)
    require(type(player) is int and player == seed['player'])
    digest = sha256(raw).hexdigest()
    origin = store.uuid_text(seed['origin'])
    with store.connection(path) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS solo_import(
          origin TEXT PRIMARY KEY, digest TEXT NOT NULL, profile TEXT UNIQUE REFERENCES profile(id))""")
        row = db.execute('SELECT digest,profile FROM solo_import WHERE origin=?',(origin,)).fetchone()
        if row:
            require(row[0] == digest)
            w4.verified_owner(db,installation,player,row[1])
            return row[1]
        db.execute("""CREATE TABLE IF NOT EXISTS solo_cancel(
          origin TEXT, digest TEXT, installation TEXT, PRIMARY KEY(origin,digest,installation))""")
        attempt = (origin,digest,store.uuid_text(installation))
        if cancel:
            db.execute("INSERT OR IGNORE INTO solo_cancel VALUES(?,?,?)",attempt)
            return None
        require(not db.execute("""SELECT 1 FROM solo_cancel
          WHERE origin=? AND digest=? AND installation=?""",attempt).fetchone())
        prior = db.execute('SELECT id FROM profile WHERE installation_id=? AND local_id=?',
                           (installation,player)).fetchone()
        require(prior is None or prior[0] == anchor)
        require(anchor is None or prior is not None)
        owner = installation,player,anchor or str(uuid4())
        previous = utc(seed['at'])
        require(previous<=now)
        begin(db,owner,seed,anchor=bool(anchor))
        seen = set()
        for event in events:
            current = utc(event['at'])
            require(previous <= current <= now and event['id'] not in seen)
            seen.add(event['id'])
            previous = current
            perform(db,owner,origin,event)
        require(signature(db,owner) == payload['expected'])
        db.execute("INSERT INTO solo_import VALUES(?,?,?)",(origin,digest,owner[2]))
        return owner[2]
