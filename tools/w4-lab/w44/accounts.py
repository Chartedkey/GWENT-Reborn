"""Portable launcher profile operations. Caller holds the launcher's exclusive session lock."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import secrets
import sqlite3
from uuid import UUID, uuid4

from storage_maintenance import atomic_json, path_at, sync_directory
from unified_profiles import TABLES, PENDING, connect, database, migration_id, users
from profile_contract import parse, encode
from w44_seed import _catalog, _initial, VERSION


def require(ok, reason='Profile state changed. Reload the list.'):
    if not ok:
        raise ValueError(reason)


def digest(payload):
    return sha256(json.dumps(payload, sort_keys=True, ensure_ascii=True,
                             separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def exists(db, name):
    return db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?", (name,)).fetchone()


def read_account(db, uid):
    row = db.execute('SELECT id,username,avatar_image_id,created_date,data FROM users WHERE id=?',
                     (uid,)).fetchone()
    require(row is not None)
    friends = db.execute('SELECT user_id,friend_id,status FROM friends WHERE user_id=? OR friend_id=? '
                         'ORDER BY user_id,friend_id', (uid, uid)).fetchall()
    marker = None
    if exists(db, 'reborn_sync_v1'):
        marker = db.execute('SELECT uid,pin,profile,revision,digest FROM reborn_sync_v1 WHERE uid=?',
                            (uid,)).fetchone()
    return dict(version=1, user=list(row), friends=[list(f) for f in friends],
                sync=list(marker) if marker else None)


def selection(root, rows):
    path = path_at(root, 'Profiles/profile.json')
    uid = parse(path.read_bytes()).get('id') if path.exists() else None
    return uid if uid in rows else next(iter(rows)) if len(rows) == 1 else None


def archive_path(root, key):
    require(str(UUID(key)) == key)
    return path_at(root, f'Backups/ProfileArchive/{key}/account.json')


def save_copy(root, key, payload):
    path = archive_path(root, key)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=False)
    atomic_json(path, payload)
    sync_directory(path.parent.parent)
    require(parse(path.read_bytes()) == payload, 'Archive verification failed.')


def archived(db):
    if not exists(db, 'reborn_deleted_local'):
        return []
    return db.execute('SELECT token,uid,name,checksum FROM reborn_deleted_local ORDER BY rowid DESC').fetchall()


def overview(root, db, rows, active):
    profiles = []
    for uid, name in rows.items():
        payload = read_account(db, uid)
        profiles.append(dict(id=uid, name=name, token=digest(payload), linked=bool(payload['sync'])))
    return dict(active=active, profiles=profiles,
                archives=[dict(id=uid, name=name, token=key) for key, uid, name, _ in archived(db)],
                decks=[dict(key=k, name=v['name']) for k, v in _catalog['decks'].items()],
                catalog=VERSION)


def create(db, rows, catalog, choice, name):
    name = name.strip()
    require(name.isprintable() and 1 <= len(name) <= 40, 'Enter a name of 1–40 printable characters.')
    require(not any(n.casefold() == name.casefold() for n in rows.values()), 'Name already used.')
    require(catalog == VERSION and choice in _catalog['decks'], 'Refresh starter decks.')
    # Same numeric range as the local backend. Keep the ID exactly representable in JSON clients.
    uid = 10**15 + secrets.randbelow(10**15)
    require(uid not in rows and all(uid != a[1] for a in archived(db)), 'ID collision. Retry.')
    data = _initial(uid, choice)
    encode(data, uid)
    data.update(card_packs={}, accomplishments=[])
    db.execute('INSERT INTO users(id,username,avatar_image_id,created_date,data) VALUES(?,?,?,?,?)',
               (uid, name, '', datetime.now(timezone.utc).isoformat(), json.dumps(data)))
    return uid


def remove(root, db, uid, token, active):
    require(uid != active, 'Select another profile first.')
    payload = read_account(db, uid)
    require(digest(payload) == token)
    data = parse(payload['user'][4])
    require(type(data) is dict and not data.get('card_packs'), 'Finish the pending keg first.')
    key = str(uuid4())
    save_copy(root, key, payload)
    db.execute('CREATE TABLE IF NOT EXISTS reborn_deleted_local('
               'token TEXT PRIMARY KEY, uid INTEGER UNIQUE NOT NULL, name TEXT NOT NULL, checksum TEXT NOT NULL)')
    db.execute('INSERT INTO reborn_deleted_local VALUES(?,?,?,?)', (key, uid, payload['user'][1], token))
    if payload['sync']:
        db.execute('DELETE FROM reborn_sync_v1 WHERE uid=?', (uid,))
    db.execute('DELETE FROM friends WHERE user_id=? OR friend_id=?', (uid, uid))
    require(db.execute('DELETE FROM users WHERE id=?', (uid,)).rowcount == 1)


def restore(root, db, rows, uid, key):
    record = next((r for r in archived(db) if r[:2] == (key, uid)), None)
    require(record and uid not in rows and not any(record[2].casefold() == n.casefold() for n in rows.values()),
            'Archive unavailable or profile ID/name already in use.')
    payload = parse(archive_path(root, key).read_bytes())
    require(digest(payload) == record[3] and payload['version'] == 1 and
            payload['user'][:2] == [uid, record[2]], 'Archive verification failed.')
    db.execute('INSERT INTO users(id,username,avatar_image_id,created_date,data) VALUES(?,?,?,?,?)',
               payload['user'])
    db.executemany('INSERT INTO friends(user_id,friend_id,status) VALUES(?,?,?)', payload['friends'])
    if payload['sync']:
        db.execute('INSERT INTO reborn_sync_v1(uid,pin,profile,revision,digest) VALUES(?,?,?,?,?)',
                   payload['sync'])
    require(read_account(db, uid) == payload, 'Restored profile verification failed.')
    db.execute('DELETE FROM reborn_deleted_local WHERE token=?', (key,))
    if not archived(db):
        db.execute('DROP TABLE reborn_deleted_local')


def command(root, operation, *args):
    require(operation in ('list', 'create', 'remove', 'restore'), 'Unknown profile action.')
    path = database(root, 'offline')
    require(not path_at(root, PENDING).exists() and
            (migration_id(path) or not users(database(root, 'lan'))), 'Finish Offline/LAN migration first.')
    chosen = path_at(root, 'Profiles/profile.json')
    cache = path_at(root, 'Profiles/profiles.json')
    if not path.exists():
        require(not chosen.exists() and not cache.exists(), 'Restore the missing database first.')
        if operation == 'list':
            return dict(active=None, profiles=[], archives=[],
                        decks=[dict(key=k, name=v['name']) for k,v in _catalog['decks'].items()],
                        catalog=VERSION)
        require(operation == 'create')
    with connect(path) as db, db:
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('BEGIN IMMEDIATE')
        for table, fields in TABLES.items():
            db.execute(f'CREATE TABLE IF NOT EXISTS {table} ({fields})')
        rows = dict(db.execute('SELECT id, username FROM users ORDER BY username COLLATE NOCASE,id'))
        active = selection(root, rows)
        if operation == 'list':
            return overview(root, db, rows, active)
        if operation == 'create':
            require(len(args) == 3)
            active = create(db, rows, *args)
        else:
            require(len(args) == 2)
            uid = int(args[0])
            require(0 < uid < 2**63)
            if operation == 'remove':
                remove(root, db, uid, args[1], active)
            else:
                restore(root, db, rows, uid, args[1])
        fresh = dict(db.execute('SELECT id, username FROM users ORDER BY username COLLATE NOCASE,id'))
        for uid, name in rows.items():
            if operation != 'remove' or uid != int(args[0]):
                require(fresh.get(uid) == name)
        require(not db.execute('PRAGMA foreign_key_check').fetchone())
    # SQLite is authoritative. Never retransmit a committed mutation on a cache-write error.
    try:
        atomic_json(cache, [dict(id=k, username=n) for k,n in fresh.items()])
        if active in fresh:
            atomic_json(chosen, dict(id=active, username=fresh[active]))
    except OSError:
        return dict(saved=True, refresh=True, name=None)
    return dict(saved=True, refresh=False, name=fresh.get(active))
