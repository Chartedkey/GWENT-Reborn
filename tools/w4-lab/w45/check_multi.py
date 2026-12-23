"""Exercise the launcher action and two approved devices on an isolated loopback host."""
import asyncio
import json
import subprocess
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
from uuid import uuid4

from host import stage
from capacity_link import listener, TOOLS, check
from check_integration import reject, lose_reply


def trial(root, first, second, *, unplayed=False):
    import progression
    from linked import request
    from profile_contract import parse, project
    from unified_profiles import database, connect
    import w44_profiles as menu
    import multi_client as multi
    from multi_client import Session, now

    for config in (first, second):
        config['installation'] = request(config, 'check', {})['installation']

    def create(path, choice, name):
        path.mkdir(exist_ok=True)
        menu.command(path, 'create', progression.VERSION, progression.CANDIDATES[choice], name)
        return multi.active(path)

    def resume(config, uid, mode):
        with patch.object(multi, 'vault', return_value=json.dumps(config).encode()):
            before = (home / 'Profiles/profile.json').read_bytes()
            target = menu.command(home, 'resume')
            check(target['id'] == uid and target['mode'] == mode and set(target) == {'id','mode','name'},
                  'Unexpected reconnect target for ' + mode)
            check((home / 'Profiles/profile.json').read_bytes() == before, 'Changed selection during resume')

    def sync(path, config, uid):
        with patch.object(multi, 'vault', return_value=json.dumps(config).encode()):
            return menu.command(path, 'sync', str(uid))

    # Run the same selector as both packages with its installed path spelling.
    selector = {}
    source = tools / 'local_profiles.py'
    exec(compile(source.read_text(encoding='utf8').replace('runtime / "server-data"',
                 'runtime / "ServerData"'), str(source), 'exec'), selector)

    def select(uid, name):
        row = selector['select'](home / 'Profiles', uid)
        check(row['username'] == name, 'Selector returned another profile')

    def read(path, uid):
        with connect(database(path, 'offline'), read_only=True) as db:
            row = db.execute('SELECT data FROM users WHERE id=?', (uid,)).fetchone()
            return project(parse(row[0]), uid)

    home, remote = root / 'home', root / 'remote'
    old = create(home, 3, 'Прежний')
    with connect(database(home, 'offline')) as db, db:
        data = read(home, old)
        for currency in data['currencies']:
            currency['amount'] = 99999
        db.execute('UPDATE users SET data=? WHERE id=?', (json.dumps(data), old))
    resume(first, old, 'local')
    resume(dict(first, player=str(old)), old, 'ready')
    reject(lambda: sync(home, first, old))
    x = create(home, 0, 'Первый')
    resume(first, x, 'starter')
    check(not multi.registered(home, x), 'Implicit W4 enrollment')
    start = read(home, x)
    summary = sync(home, first, x)
    resume(first, x, 'ready')
    resume(dict(first, pin='0'*64), x, 'local')
    resume(first, x, 'ready')
    print('Profile pause, cancellation, legacy, explicit W4 start and foreign server isolation OK', flush=True)
    check(summary['level'] == 1 and not summary['xp'] and start['inventory'] == {'1': 3}, 'Start')
    a = Session(home, first, x)
    a.sync()
    check(len(a.device.view(now())['goals']) == 3, 'Schedule missing')
    lose_reply(a, lambda: a.execute('open'))
    y = create(home, 1, 'Второй')
    reject(lambda: a.sync())
    reject(lambda: sync(home, first, x))
    b = Session(home, first, y)
    b.sync()
    check(b.call('pending')['opening'] is None and b.root != a.root, 'Shared opening')
    check(b.owner[2] != a.owner[2] and summary['profile'] == a.owner[2], 'Identity collision')
    check(read(home, y) == progression._initial(y, progression.CANDIDATES[1]), 'Wrong deck')
    print('Two profiles, separate decks and interrupted opening OK', flush=True)
    b.device.play(str(uuid4()), finished=now(), score=[2, 1], winner='p1')
    expected = b.device.view(now())['preview_xp']
    check(b.compare() == 'current' and b.device.view(now())['pending'] == 1, 'Preview issued a grant')
    select(x, 'Первый')
    a = Session(home, first, x)
    a.sync()
    pack = a.call('pending')['opening']
    check(len(pack['offers']) == 7 and read(home, x)['inventory']['1'] == 2, 'Double debit')
    a.execute('choose', opening=pack['opening'], index=0)
    saved = read(home, x)
    check(len(saved['cards']) == len(start['cards']) + 5 and not saved['experience'], 'Cross grant')
    check(not read(home, y)['experience'], 'Premature settlement')
    reject(lambda: request(first, 'profile', dict(op='w4.4', account=str(y),
            profile=b.owner[2], action='sync', args=dict(events=[]))))
    select(y, 'Второй')
    b = Session(home, first, y)
    lose_reply(b, b.refresh)
    check(sync(home, first, y)['xp'] == expected > 0 and read(home, x) == saved, 'Casual replay')
    print('Profile-scoped Casual queue and recovery OK', flush=True)
    z = create(remote, 2, 'Друг')
    c = Session(remote, second, z)
    c.sync()
    reject(lambda: request(second, 'profile', dict(op='w4.4', account=str(x),
            profile=a.owner[2], action='bind', args=dict(nickname='Первый'))))
    import linked
    import profile_sync
    state = home / 'Settings/LAN'
    state.mkdir(parents=True)
    (state / 'Device.v1').write_bytes(b'test placeholder')
    with patch.object(linked, 'vault', return_value=json.dumps(first).encode()):
        check(profile_sync.command(home, y) == {'code': 'current'}, 'Automatic W4 sync')
        play = asyncio.run(linked.enroll(state, dict(invitation='', player=str(y)), None))
        check(play['player'] == str(y) and play['w4'] == b.owner[2], 'LAN profile selection')
        check(linked.ResultOutbox(state, play, None).folder.name == b.owner[2], 'Shared Friend outbox')
    request(play, 'presence', dict(activity='playing'))
    select(x, 'Первый')
    reject(lambda: sync(home, first, x))
    select(y, 'Второй')
    request(play, 'presence', dict(activity='menu'))
    pair = request(c.config, 'presence', {})['pair']
    report = dict(pair=pair, match_id=str(uuid4()), p1=str(y), p2=str(z), a=2, b=1,
                  winner='p1', reason='completed', seconds=180, f1=2, f2=4)
    # Send the first report through the actual profile outbox on a clean device.
    box = linked.ResultOutbox(state, play, None)
    assert not box.folder.parent.exists()
    outcome = dict(winner=report['winner'], reason=report['reason'], rounds=[report['a'],report['b']])
    def trace(*event):
        assert event[2] != 'result_unavailable', event[2]
    box.trace = trace
    asyncio.run(box.queue(pair, dict(match_id=report['match_id'], outcome=outcome), report))
    queued, = box.folder.glob('*.json')
    assert json.loads(queued.read_bytes()) == dict(report, actor=str(y))
    with patch.object(linked, 'request', side_effect=OSError):
        try:
            box.flush()
        except OSError:
            pass
    assert queued.exists()
    linked.ResultOutbox(state, play, trace).flush()
    assert not queued.exists()
    check(b.sync()['xp'] == expected, 'Premature Friend')
    request(c.config, 'result', report)
    after = b.sync()
    check(after['xp'] > expected and c.sync()['xp'] > 0 and read(home, x) == saved, 'Friend')
    select(x, 'Первый')
    check(sync(home, first, x)['xp'] == 0, 'Friend leaked to inactive profile')
    check(request(a.config, 'presence', {})['pair'] != pair, 'Stale pair')
    print('Active Friend pair, peer isolation and stable server IDs OK', flush=True)
    entry = next(r for r in menu.command(home, 'list')['profiles'] if r['id'] == y)
    menu.command(home, 'remove', str(y), entry['token'])
    archive, = menu.command(home, 'list')['archives']
    menu.command(home, 'restore', str(y), archive['token'])
    select(y, 'Второй')
    check(sync(home, first, y) == after and read(home, old) == data, 'Archive or old profile')
    print('Archive, rebind and unchanged legacy profile OK', flush=True)
    from check_game_bridge import test
    b = Session(home, first, y)
    b.sync()
    test(backend, b, lambda client: read(home, client.player))
    check(read(home, x) == saved and read(home, old) == data, 'Game handler modified another profile')
    if unplayed:
        select(x, 'Первый')
        return home, first, x, sync(home, first, x)
    return home, first, y, b.sync()


def restart(command, root, home, first, uid, previous):
    from multi_client import Session
    with subprocess.Popen(command, cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True, encoding='utf8') as process:
        try:
            process.stdin.write('{"op":"status","value":""}\n')
            process.stdin.flush()
            status = json.loads(process.stdout.readline())
            check(status['ok'] and len(status['result']['devices']) == 2, 'Enrollment after restart')
            check(Session(home, first, uid).sync() == previous, 'Progression lost on restart')
            print('DeviceLink + W4 worker restart OK', flush=True)
        finally:
            process.stdin.close()
            process.wait(timeout=45)
        check(process.returncode == 0, 'Restarted host failed')


if __name__ == '__main__':
    tools = Path(sys.argv[1]).resolve(strict=True) / 'tools'
    backend = Path(sys.argv[2]).resolve(strict=True)
    server = Path(sys.argv[3]).resolve(strict=True) if len(sys.argv) > 3 else TOOLS / 'reborn-server'
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        command = stage(root, tools, server)
        sys.path.insert(0, str(tools / 'w45'))
        with listener(command, root, paired=True) as pair:
            result = trial(root, *pair)
        restart(command, root, *result)
