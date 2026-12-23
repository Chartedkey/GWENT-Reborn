"""Run real launcher bootstrap, profile HTTP requests, restart and cold restore."""
import json
from datetime import datetime, timezone
from pathlib import Path
import os
import sys
import tempfile
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'w45'))
import check_multi as suite
from host import stage
from capacity_link import listener, TOOLS, check
from check_integration import reject


from contextlib import contextmanager


@contextmanager
def launcher(home, config, uid):
    """Use the production listener and cross the session boundary for all W4 actions."""
    import asyncio
    import threading
    from queue import Queue
    from http.client import HTTPConnection
    from contextlib import closing
    import linked
    import launcher_service
    import multi_client
    play = multi_client.for_play(home, config, uid)
    link = linked.Link()
    import w471_view
    link.progress_plan = w471_view.plan(play['player'])
    link.w4 = w471_view.Results(play, lambda body: linked.w4_request(play, body))
    ready = Queue()
    async def run():
        async with launcher_service.local_bridge(None, None, None, None, str(uid), bridge=link) as (_, env):
            stop = asyncio.Event()
            ready.put((env, asyncio.get_running_loop(), stop))
            await stop.wait()
    thread = threading.Thread(target=asyncio.run, args=(run(),), daemon=True)
    thread.start()
    env, loop, stop = ready.get(timeout=15)
    try:
        def rejected(token, body, expected):
            with closing(HTTPConnection('127.0.0.1', env['port'], timeout=5)) as http:
                http.request('POST', '/' + token + '/w4', json.dumps(body))
                with http.getresponse() as result:
                    assert result.status == expected
        read = dict(op='w4.4', account=str(uid), profile=play['w4'], action='pending', args={})
        rejected('bad', read, 404)
        for override in (dict(account='0'), dict(profile=None), dict(action='start'),
                         dict(op='read'), dict(address='127.0.0.1'), dict(action='bind', args={})):
            rejected(env['token'], dict(read, **override), 403)
        for token, status in (('bad', 404), (env['token'], 200)):
            with closing(HTTPConnection('127.0.0.1', env['port'], timeout=5)) as http:
                http.request('POST', '/' + token + '/control', json.dumps({'op':'w471.plan'}))
                with http.getresponse() as result:
                    check(result.status == status, 'Plan access')
                    if status == 200:
                        check(json.load(result) == w471_view.plan(uid), 'Menu plan for another player')
        yield dict(REBORN_LAN_HTTP=str(env['port']), REBORN_LAN_LOCAL_TOKEN=env['token'])
    finally:
        loop.call_soon_threadsafe(stop.set)
        thread.join(timeout=10)
        assert not thread.is_alive()


def play(home, config, uid, previous):
    with launcher(home, config, uid) as env:
        return exercise(home, config, uid, previous, env)


def exercise(home, config, uid, previous, lan):
    import linked
    check(hasattr(linked, '_verified'), 'Missing home discovery in staged DeviceLink')
    import backend
    import multi_client
    from check_game_bridge import serve
    from reports import after_session
    import time
    server = suite.backend
    code, marker, _ = server.read_text(encoding='utf8').partition(
        'server = ThreadedHTTPServer((BIND_HOST, 8443), GwentHandler)')
    check(marker, 'Missing launch point')
    data = home / 'Profiles/ServerData'
    spec = data / 'Data_definitions'
    spec.mkdir()
    (spec / 'Templates.xml').write_text('<Template Type="CardTemplate" Id="900001" Availability="1">'
                                       '<Rarity>1</Rarity><Kind>1</Kind></Template>')
    sys.path.insert(0, str(server.parent))
    env = dict(GWENT_USE_SQLITE='1', GWENT_DATA_DIR=str(data), GWENT_BIND_HOST='127.0.0.1')
    mac = (suite.tools / 'w45/mac_identity.py').exists()
    def boot():
        target = dict(__file__=str(server), __name__='w46_pilot')
        params = dict(env, **lan)
        if mac:
            import mac_identity
            import w46_runtime
            with patch.object(linked, 'vault', return_value=json.dumps(config).encode()):
                raw = mac_identity.prepare(home, uid)
            check(json.loads(raw) == dict(pin=config['pin'], installation=config['installation'],
                                           player=str(uid)), 'Only the public profile identity may cross')
            params[mac_identity.KEY] = raw
            def denied(*a):
                raise AssertionError('The Mac backend must not open Keychain')
            with patch.dict(os.environ, params), patch.object(w46_runtime, 'vault', denied), patch.object(linked, 'vault', denied):
                exec(compile(code, str(server), 'exec'), target)
                backend.install(target)
                check(mac_identity.KEY not in os.environ, 'Unconsumed identity')
            return target
        with patch.dict(os.environ, params), patch.object(linked, 'vault', return_value=json.dumps(config).encode()):
            exec(compile(code, str(server), 'exec'), target)
            backend.install(target)
        return target
    scope = boot()
    account = '/users/' + str(uid)
    history = home / 'Profiles/History/ByProfile' / str(uid)
    history.mkdir(parents=True)
    time.sleep(0.03)
    def report(kind, seed, winner):
        stamp = datetime.now(timezone.utc)
        name = stamp.strftime('%Y%m%d-%H%M%S-') + str(seed) + '.json'
        row = dict(schema=1, file=name, started=stamp.isoformat(), kind=kind, seed=seed,
                   winner=winner, round_winners=['P2','P1','P2'], human='P2', ai='P1', end_reason='Normal')
        time.sleep(0.02)
        (history / name).write_text(json.dumps(row), encoding='ascii')
        return name
    def result(name):
        from http.client import HTTPConnection
        from contextlib import closing
        with closing(HTTPConnection('127.0.0.1', int(lan['REBORN_LAN_HTTP']), timeout=5)) as http:
            http.request('POST', '/' + lan['REBORN_LAN_LOCAL_TOKEN'] + '/control',
                         json.dumps(dict(op='w472.result', report=name)))
            with http.getresponse() as reply:
                check(reply.status == 200, 'Missing session route')
                return json.load(reply)
    with serve(scope['GwentHandler']) as send:
        send('/login', dict(id=uid, username=previous['name']))
        send('/users/43/cards', status=409)
        check(send(account + '/decks')['total_count'] == 1, 'Starter deck')
        starter = send(account + '/decks')['items'][0]
        created = send(account + '/decks', dict(starter, name='W48', is_current=True))
        check(created['id'] != starter['id'] and created['is_current'], 'New selection')
        datetime.strptime(created['date_modified'], '%Y-%m-%dT%H:%M:%S')
        check(created['date_created'] == created['date_modified'], 'Missing deck timestamps')
        send(account + '/factions/favourite', dict(faction=starter['faction']))
        check(scope['load_data'](uid)['favourite_faction'] == starter['faction'], 'Favourite')
        send(account + '/transactions', dict(total_price=0, products=[dict(product_id=1)]), 409)
        send(account + '/accomplishments', dict(type='match'))
        before = send(account + '/cards')['total_count']
        opened = send(account + '/items/1001/consumption', {})
        pack = account + '/card_packs/' + str(opened['user_card_pack_id'])
        original = send(pack)
        left = scope['load_data'](uid)['inventory'].get('1', 0)
    scope = boot()
    with serve(scope['GwentHandler']) as send, serve(scope['InternalHandler']) as internal:
        send('/login', dict(id=uid, username=previous['name']))
        check(internal('/internal/user_battle_deck/' + str(uid))['Name'] == 'W48',
              'Active battle deck not restored')
        print('W4.8 DeviceLink deck creation, selection, restart and favourite OK', flush=True)
        def kegs():
            return [x for x in send(account + '/items')['items'] if x['item_definition']['id'] == 1]
        item, = [x for x in kegs() if x['state'] == 'Opened']
        query = account + '/card_packs?user_item_id=' + str(item['id'])
        send(query + '&user_item_id=0', status=409)
        resumed, = send(query)['items']
        for field in ('id', 'non_choosable_card_definitions', 'choosable_card_definitions'):
            check(resumed[field] == original[field], 'Changed keg after restart')
        check(send(account + '/items/1001/consumption', {}) == opened, 'Repeat charge')
        send(pack + '/choice', dict(chosen_card_index=1))
        send(pack + '/choice', dict(chosen_card_index=1), 409)
        send(query, status=409)
        check(len(kegs()) == left and all(x['state'] == 'New' for x in kegs()), 'Keg count')
        check(send(account + '/cards')['total_count'] == before + 5, 'Keg route')
        import rewards
        def verify_profile(xp, crowns):
            expected = rewards.progress(xp)
            info = send(account)
            bar = info['progress_bar']
            check((info['experience'], bar['level'], bar['filled_cells'], bar['crown_pieces']) ==
                  (expected['into'], expected['level'], expected['filled_cells'], crowns), 'W4 profile')
            check(bar['date_expires'].endswith('T01:00:00Z') and
                  0 < bar['expires_in'] <= 86400, 'W4 day expires')
            return send(account + '/currencies')['items']
        verify_profile(previous['xp'], previous['crowns'])
        check(send('/item_definitions')['items'][0]['item_template']['category'] == 'CardPack', 'Keg missing')
        rows = send('/rewards?limit=100')['items']
        check(len(rows) == 108 and rows == send('/rewards')['items'], 'Non-deterministic preview')
        definitions = send('/quest_definitions')['items']
        daily = account + '/quests?state=active&type=daily_quest'
        all_quests = account + '/quests?state=active'
        check(len(definitions) == 7 and definitions[0]['type'] == 'arena', 'Arena definition lost')
        assigned = send(daily)['items']
        check(len(assigned) == 3 and assigned == send(all_quests)['items'], 'Daily assignments')
        check(not send(all_quests + '&type=arena')['items'], 'Daily leaked into Arena')
        send('/users/43/quests?state=active', status=409)
        def one(row):
            return account + '/quests/' + str(row['id'])
        def progress(row):
            return row['user_quest_objectives'][0]['current_value']
        check(send(one(assigned[0])) == assigned[0], 'Quest lookup')
        check(not any(map(progress, assigned)), 'Unexpected initial progress')
        # Swap the difficult quest, then re-read through both native routes.
        send(one(assigned[2]) + '/abandonment', {})
        send(one(assigned[2]) + '/abandonment', {}, 409)
        send(one(assigned[1]) + '/abandonment', {}, 409)
        swapped = send(daily)['items']
        check(len(swapped) == 3 and swapped[:2] == assigned[:2] and
              swapped[2]['id'] != assigned[2]['id'] and swapped[2]['id'] & (1 << 52), 'Daily swap')
        ore = {r['event_params']['quest_definition_id']:
               r['rewards']['options'][0]['rewards']['currencies'][0]['amount']
               for r in rows if r['event_type'] == 'quest_complete'}
        check([ore[r['quest_definition']['id']] for r in swapped] == [40,40,60], 'Daily ore')
        practice = report('practice', 1, 'P2')
        report('casual', 2, None)
        internal('/internal/game_finish', dict(user_id=uid, won=True, rounds_won=2))
        check(scope['load_data'](uid)['experience'] == previous['xp'], 'Untrusted XP')
        check(send(daily)['items'] == swapped, 'Practice changed dailies')
        game = report('casual', 3, 'P2')
        balance = verify_profile(previous['xp']+125, previous['crowns']+2)
        advanced = send(daily)['items']
        check([progress(row) for row in advanced] == [1,1,1], 'One Casual must progress every slot')
        check(send(all_quests)['items'] == advanced, 'Duplicate progress')
        print('W4.7.3 daily catalogue, isolation, replacement and matching progress OK', flush=True)
        shown = result(game)
        check(shown and shown['account'] == str(uid) and shown['report'] == game and
              shown['result']['score'] == [2,1] and shown['progress']['crown_pieces'] ==
              {'from': previous['crowns'], 'to': previous['crowns']+2}, 'Missing W4.7.2 receipt')
        check(not result(practice) and not result('../'+game) and shown == result(game), 'Wrong game')
        print('W4.7.2 isolated Casual receipt OK', flush=True)
        check(balance == verify_profile(previous['xp']+125, previous['crowns']+2), 'Duplicate rewards')
        check(balance == scope['load_data'](uid)['currencies'], 'Stale wallet')
        check(scope['load_data'](uid)['experience'] == previous['xp'] + 125, 'Wrong seat or repeated XP')
    scope = boot()
    with serve(scope['GwentHandler']) as send:
        check(send(daily)['items'] == advanced, 'Daily restart mismatch')
        check(verify_profile(previous['xp']+125, previous['crowns']+2) == balance, 'Restart')
    print('W4.7.1 profile, calendar, rewards and wallet after restart OK', flush=True)
    report('casual', 4, 'P2')
    after_session(history, uid)
    after_session(history, uid)
    final = multi_client.Session(home, config, uid).sync()
    check(final['xp'] == previous['xp'] + 250 and final['conflicts'] == 0, 'Exit replay')
    print('W4.6 bootstrap, login, keg, P2 Casual, Practice, interrupted game and exit replay OK', flush=True)
    import w46_runtime
    cached = dict(__file__=str(server), __name__='w46_cached')
    with patch.dict(os.environ, env):
        exec(compile(code, str(server), 'exec'), cached)
    reject(lambda: w46_runtime.install(dict(cached, BIND_HOST='0.0.0.0'), home, config))
    with patch.object(multi_client.Session, '_send', side_effect=AssertionError('Direct offline call')):
        pilot = w46_runtime.install(cached, home, config)
        check(isinstance(pilot.client, w46_runtime.Cached), 'Expected cached session')
        with serve(cached['GwentHandler']) as send:
            send('/login', dict(id=uid, username=previous['name']))
            report('casual', 5, 'P2')
            goals = send(daily)['items']
            check(len(goals) == 3 and progress(goals[2]) == 3 and goals[0]['state'] == 'complete',
                  'Offline daily progress')
            send(account + '/cards')
            send(account + '/items/1001/consumption', {}, 503)
            view = pilot.client.device.view(multi_client.now())
            check(view['pending'] == 1 and view['preview_xp'] == final['xp'] + 125 and
                  view['data']['experience'] == final['xp'], 'Offline preview or duplicate')
    after_session(history, uid)
    resumed = multi_client.Session(home, config, uid).sync()
    check(resumed['xp'] == final['xp'] + 125 and not resumed['pending'] and
          not resumed['conflicts'] and multi_client.Session(home, config, uid).sync() == resumed,
          'Reconnect must deliver exactly once')
    print('Offline entry, preview, blocked spend and one confirmed reward on reconnect OK', flush=True)
    return home, config, uid, resumed


def run(root, tools, server):
    cmd = stage(root, tools, server)
    sys.path.insert(0, str(tools / 'w45'))
    with listener(cmd, root, paired=True) as pair:
        result = suite.trial(root, *pair, unplayed=True)
        result = play(*result)
    # Import the server worker in a clean process to avoid mixing LAN core and server core.
    import subprocess
    subprocess.run([sys.executable, '-I', '-B', str(HERE / 'check_copy.py'), str(root)],
                   check=True, timeout=60)
    suite.restart(cmd, root, *result)
    print('W4.6 restored enrollment + progression via DeviceLink OK', flush=True)


if __name__ == '__main__':
    suite.tools = Path(sys.argv[1]).resolve(strict=True) / 'tools'
    suite.backend = Path(sys.argv[2]).resolve(strict=True)
    server = Path(sys.argv[3]).resolve(strict=True) if len(sys.argv)>3 else TOOLS / 'reborn-server'
    with tempfile.TemporaryDirectory() as tmp:
        try:
            run(Path(tmp).resolve(), suite.tools, server)
        finally:
            # The pinned game backend retains a SQLite connection per thread.
            # All HTTP threads have joined. Release the bootstrap thread before Windows cleanup.
            import gc
            pool = getattr(sys.modules.get('db'), '_local', None)
            if getattr(pool, 'conn', None) is not None:
                pool.conn.close()
                pool.conn = None
            gc.collect()
