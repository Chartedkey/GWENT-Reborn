"""Stopped pilot host only. Copy the three stores and device identity as one recovery set."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile

HERE = Path(__file__).resolve().parent
LAB = HERE / 'tools/w4-lab' if (HERE / 'tools').is_dir() else HERE.parent
sys.path[:0] = [str(LAB), str(LAB.parent)]
import progression
from dependency_archive import ordinary
from storage_maintenance import path_at, sync_directory
from profile_contract import require, parse
from store import connection

MAIN = 'w4-proof/reborn-server.sqlite3'
DATA = 'w4-proof/accounts/w4.sqlite3'
HEAD = 'w4-proof/accounts/w4-checkpoints.sqlite3'
FILES = (MAIN, DATA, HEAD, 'w4-proof/W4-ONLY', 'devices-v1.json', 'devices-v1.pfx')


def digest(path):
    with ordinary(path).open('rb') as src:
        h = sha256()
        for block in iter(lambda: src.read(1048576), b''):
            h.update(block)
    return h.hexdigest()


def verify(root):
    require(path_at(root, 'w4-proof/W4-ONLY').read_bytes() == b'w4.4')
    devices = parse(path_at(root, 'devices-v1.json').read_bytes())['devices']
    require(path_at(root, 'devices-v1.pfx').stat().st_size > 0)
    for name in (MAIN, DATA, HEAD):
        path = path_at(root, name)
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
            db.execute('PRAGMA trusted_schema=OFF')
            require(db.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
                    and not db.execute('PRAGMA foreign_key_check').fetchall())
    with connection(root / MAIN, read_only=True) as db:
        accounts = {tuple(r) for r in db.execute('SELECT installation_id,local_id,id,nickname FROM profile')}
    for device in devices:
        require(any(row[:2] == (device['installation'], int(device['player'])) for row in accounts))
    lab = progression.Lab(root / DATA, root / HEAD)
    with lab.transaction() as db:
        require({tuple(r) for r in db.execute('SELECT installation_id,local_id,id,nickname FROM profile')} == accounts)
        verified = set()
        for installation, local, profile, _ in accounts:
            if progression.verified_owner(db, installation, local, profile):
                verified.add(profile)
        require(verified == {r[0] for r in db.execute('SELECT profile_id FROM guard.heads')})
    return len(verified)


def transfer(source, target, *, restore=False):
    source, target = ordinary(source.absolute()), ordinary(target.absolute())
    require(source.is_dir() and not target.exists() and target.parent.is_dir()
            and source.resolve() not in target.resolve().parents)
    if restore:
        manifest = parse(path_at(source, 'manifest.json').read_bytes())
        require(manifest['format'] == 'w46-cold-1' and set(manifest['files']) == set(FILES))
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        stage = Path(tmp) / 'state'
        stage.mkdir(mode=0o700)
        for name in FILES:
            src, dst = path_at(source, name), stage / name
            require(src.is_file())
            dst.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if not restore and name in (MAIN, DATA, HEAD):
                with closing(sqlite3.connect(src.as_uri() + '?mode=ro', uri=True)) as db, \
                        closing(sqlite3.connect(dst)) as out:
                    db.backup(out)
            else:
                shutil.copyfile(src, dst)
            if restore:
                require(digest(dst) == manifest['files'][name])
        count = verify(stage)
        if not restore:
            manifest = dict(format='w46-cold-1', profiles=count,
                            files={name: digest(stage / name) for name in FILES})
            (stage / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf8')
        else:
            require(count == manifest['profiles'])
        for path in stage.rglob('*'):
            if path.is_file():
                import os
                with path.open('r+b') as handle:
                    os.fsync(handle.fileno())
        require(not target.exists())
        stage.rename(target)
        sync_directory(target.parent)
        return count


def backup(source, target):
    # Use the worker's service lock. SQLite backups include committed WAL pages.
    sys.path.insert(0, str(LAB.parent / 'reborn-server/windows'))
    from core import exclusive
    with exclusive(path_at(source, 'w4-proof')):
        return transfer(source, target)
