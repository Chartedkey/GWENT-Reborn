"""Consume only local Casual records produced after this profile entered the pilot."""
from datetime import datetime, timezone
from pathlib import Path
import re
from uuid import UUID, uuid5

from dependency_archive import ordinary
from profile_contract import parse, require
from storage_maintenance import path_at
import offline
import quests
import rewards


def result(record, filename, uid):
    if record.get('kind') != 'casual' or not record.get('winner'):
        return None
    require(record['schema'] == 1 and record['file'] == filename and
            record.get('profile_id', uid) == uid and type(record['seed']) is int)
    started = datetime.fromisoformat(record['started'])
    require(started.utcoffset() is not None and
            filename == started.strftime('%Y%m%d-%H%M%S-') + str(record['seed']) + '.json')
    human, ai = record['human'], record['ai']
    require({human, ai} == {'P1', 'P2'})
    winners = record['round_winners']
    require(type(winners) is list and len(winners) <= 3 and
            all(v in ('P1', 'P2', 'AllPlayers') for v in winners))
    score = [winners.count(side) + winners.count('AllPlayers') for side in (human, ai)]
    winner = {human: 'p1', ai: 'p2', 'draw': 'draw'}[record['winner']]
    cause = record['end_reason'].lower()
    if any(v in cause for v in ('disconnect', 'abort', 'error', 'abandon')):
        return None
    reason = 'conceded' if cause in ('concede', 'conceded', 'forfeit', 'surrender', 'surrendered') else 'completed'
    rewards.validate(score, winner, reason)
    return started, score, winner, reason


def collect(root, uid, owner, device, at):
    """Use the first complete file's UTC mtime, before the launcher's profile stamp.
    A first run marks the boundary so old locally earned results cannot be imported.
    """
    folder = path_at(root, f'Profiles/History/ByProfile/{uid}')
    with device._transaction() as (db, state):
        require(state['owner'] == owner and uid == owner[1])
        db.execute('CREATE TABLE IF NOT EXISTS pilot(name TEXT PRIMARY KEY, boundary TEXT NOT NULL)')
        entry = db.execute("SELECT boundary FROM pilot WHERE name='start'").fetchone()
        if not entry:
            db.execute("INSERT INTO pilot VALUES ('start',?)", (quests.stamp(at),))
            return 0
        since = datetime.fromisoformat(entry[0])
        done = {r[0] for r in db.execute('SELECT name FROM pilot')}
    pending = []
    for path in folder.glob('*.json'):
        if path.name in done or not re.fullmatch(r'[0-9]{8}-[0-9]{6}--?[0-9]{1,10}\.json', path.name):
            continue
        try:
            stat = ordinary(path).stat()
            if stat.st_size > 32_000_000:
                continue
            finished = datetime.fromtimestamp(stat.st_mtime, timezone.utc)
            if not since <= finished <= at:
                continue
            details = result(parse(path.read_bytes()), path.name, uid)
            if details and since <= details[0] <= finished:
                pending.append((finished, path.name, *details[1:]))
        except (ValueError, KeyError, TypeError, OSError, AttributeError, RecursionError):
            # Incomplete writes can be retried on the next pass.
            continue
    for finished, name, score, winner, reason in sorted(pending):
        game = str(uuid5(UUID(owner[2]), 'casual-record/' + name))
        device.play(game, finished=finished, score=score, winner=winner, reason=reason,
                    recorded_at=at, report_name=name)
    return len(pending)


def after_session(folder, uid):
    root = Path(folder).parents[3]
    if not (root / 'Profiles/W4').is_dir():
        return
    from multi_client import local, registered, now
    if not registered(root, uid):
        return
    require(folder == path_at(root, f'Profiles/History/ByProfile/{uid}'))
    _, marker, _ = local(root, uid)
    device = offline.Device(ordinary(path_at(root, 'Profiles/W4/' + marker[1] + '/queue.sqlite3')))
    collect(root, uid, [marker[0], uid, marker[1]], device, now())
