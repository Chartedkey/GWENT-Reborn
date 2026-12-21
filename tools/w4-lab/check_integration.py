"""No game installation, tokens or user data required. Temporary loopback pair only."""
from pathlib import Path
import sys
import tempfile
from uuid import uuid4
from capacity_link import stage, listener, TOOLS, check


def reject(fn):
    try:
        fn()
    except (ValueError, FileExistsError):
        return
    raise AssertionError('Unexpected acceptance')


def lose_reply(client, fn):
    transport = client.transport
    def drop(*args):
        transport(*args)
        raise ConnectionResetError('Simulated lost reply')
    client.transport = drop
    try:
        fn()
    except ConnectionResetError:
        return
    finally:
        client.transport = transport
    raise AssertionError('Reply was not lost')


def trial(root, first, second, source):
    import progression
    from w4_client import Client, now
    from linked import request
    from unified_profiles import database, connect
    from profile_contract import parse, project

    def read(client):
        with connect(database(client.root, 'offline'), read_only=True) as db:
            row = db.execute('SELECT data FROM users WHERE id=?', (client.player,)).fetchone()
            return project(parse(row[0]), client.player)

    a, b = Client(root / 'alpha', first), Client(root / 'beta', second)
    one, two = progression.CANDIDATES[:2]
    first_grant, other = a.start(one), b.start(two)
    initial = read(a)
    check(first_grant['profile'] != other['profile'] and initial['inventory'] == {'1': 3}, 'Start')
    check(len(a.device.view(now())['goals']) == 3, 'Schedule missing')
    check(a.call('start', choice=two, catalog=progression.VERSION) == first_grant, 'Starter replay')
    reject(lambda: Client(a.root, second))
    reject(lambda: Client(a.root, second, resume=True))
    reject(lambda: a.call('grant_premium'))
    reject(lambda: a.call('sync', events=[], profile=other['profile']))
    reject(lambda: request(first, 'profile', dict(op='publish', data=read(b))))
    reject(lambda: a.execute('buy'))
    lose_reply(a, lambda: a.execute('open'))
    a = Client(a.root, first, resume=True)
    pack = a.recover()
    check(a.call('pending')['opening'] == pack and len(pack['offers']) == 7, 'Opening changed')
    check(read(a)['inventory']['1'] == 2, 'Double debit')
    lose_reply(a, lambda: a.execute('choose', opening=pack['opening'], index=1))
    a.execute('choose', opening=pack['opening'], index=1)
    check(len(read(a)['cards']) == len(initial['cards']) + 5, 'Double award')
    check(a.call('pending')['opening'] is None, 'Opening not completed')
    print('W4 starter, isolated stores, keg and retry OK', flush=True)

    game = str(uuid4())
    a.device.play(game, finished=now(), score=[2, 1], winner='p1')
    preview = a.device.view(now())
    check(not read(a)['experience'] and preview['preview_xp'] > 0, 'Unconfirmed grant')
    lose_reply(a, a.refresh)
    a = Client(a.root, first, resume=True)
    check(a.device.view(now())['pending'] == 1, 'Dropped queue')
    a.refresh()
    check(read(a)['experience'] == preview['preview_xp'] and not read(b)['experience'], 'Replay')
    print('W4 disconnected Casual and restart OK', flush=True)
    request(first, 'presence', {})
    pair = request(second, 'presence', {})['pair']
    report = dict(pair=pair, match_id=str(uuid4()), p1='42', p2='43', a=2, b=1,
                  winner='p1', reason='completed', seconds=180, f1=2, f2=4)
    request(first, 'result', report)
    a.refresh()
    check(read(a)['experience'] == preview['preview_xp'], 'Premature settlement')
    request(second, 'result', report)
    a.refresh()
    b.refresh()
    snapshots = read(a), read(b)
    check(snapshots[0]['experience'] > preview['preview_xp'] and snapshots[1]['experience'] > 0,
          'Friend did not settle')
    request(first, 'result', report)
    request(second, 'result', report)
    a.refresh()
    b.refresh()
    check((read(a), read(b)) == snapshots, 'Friend replay')
    disputed = dict(report, match_id=str(uuid4()))
    request(first, 'result', disputed)
    request(second, 'result', dict(disputed, a=1, b=2, winner='p2'))
    a.refresh()
    b.refresh()
    check((read(a), read(b)) == snapshots, 'Disputed game paid')
    print('W4 Friend Match confirmation, both profiles, dispute and repeat OK', flush=True)
    view = b.device.view(now())
    goal = next(g for g in view['goals'] if g['progress'] < g['target'])
    b.device.replace(goal['id'], at=now())
    deck = read(b)['decks'][0]
    b.device.edit(deck['id'], 'W4', [ref['id'] for ref in deck['user_cards']], at=now())
    b.refresh()
    check(read(b)['decks'][0]['name'] == 'W4' and not b.device.view(now())['can_replace'],
          'Offline deck or daily change lost')
    check(read(a) == snapshots[0], 'Other profile changed')
    print('W4 offline deck and daily replacement OK', flush=True)
    from check_game_bridge import test
    test(source, a, read)


if __name__ == '__main__':
    if len(sys.argv) not in (3, 4):
        raise SystemExit('Expected adapter/tools [tools/reborn-server] schema/server.py')
    adapter = Path(sys.argv[1]).resolve()
    server = Path(sys.argv[2]).resolve() if len(sys.argv) > 3 else TOOLS / 'reborn-server'
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        command = stage(root, adapter, server, integration=True)
        with listener(command, root, paired=True) as pair:
            trial(root, *pair, Path(sys.argv[-1]).resolve())
