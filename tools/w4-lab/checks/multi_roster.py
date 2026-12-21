"""Optional ten-profile stress case. Use the same prepared launcher as w45/check_multi.py."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'w45'))
from host import stage
from capacity_link import listener, check, TOOLS
from check_integration import reject


def trial(home, tools, config):
    import progression
    import multi_client as client
    import w44_profiles as menu
    from linked import request

    config['installation'] = request(config, 'check', {})['installation']
    home.mkdir()
    selector = {}
    source = tools / 'local_profiles.py'
    module = source.read_text(encoding='utf8').replace('runtime / "server-data"', 'runtime / "ServerData"')
    exec(compile(module, str(source), 'exec'), selector)
    profiles = {}
    for i, key in enumerate(progression.CANDIDATES):
        menu.command(home, 'create', progression.VERSION, key, f'Новичок {i + 1}')
        uid = client.active(home)
        if i == 0:
            lost = []

            def drop(*args):
                lost.append(request(*args))
                raise ConnectionResetError()

            try:
                client.Session(home, config, uid, transport=drop)
            except ConnectionResetError:
                pass
            else:
                raise AssertionError('Expected interrupted first bind')
        session = client.Session(home, config, uid)
        view = session.sync()
        if i == 0:
            check(lost[0]['profile'] == view['profile'], 'Lost bind duplicated account')
        state = session.device.view(client.now())
        check(state['data'] == progression._initial(uid, key), 'Starter mismatch')
        if i % 2 == 0:
            session.device.replace(state['goals'][0]['id'], at=client.now())
        if i % 3 == 0:
            session.device.play(str(uuid4()), finished=client.now(), score=[2, 1], winner='p1')
        profiles[uid] = view['profile'], key, i
    check(len(set(v[0] for v in profiles.values())) == 10, 'Duplicate ID')
    print('10 distinct profiles + interrupted bind OK', flush=True)
    for uid, (target, key, i) in reversed(profiles.items()):
        selector['select'](home / 'Profiles', uid)
        reject(lambda: client.Session(home, dict(config, pin='0' * 64), uid))
        session = client.Session(home, config, uid)
        result = session.sync()
        state = session.device.view(client.now())
        check(result['profile'] == target and result['xp'] == (125 if i % 3 == 0 else 0), 'XP')
        check(state['can_replace'] == bool(i % 2), 'Daily reroll')
        check(state['data']['decks'] == progression._initial(uid, key)['decks'], 'Deck changed')
        check(not state['pending'] and not state['conflicts'], 'Incomplete delivery')
    print('10 reverse rebinds, separate XP/decks/daily reroll, wrong pin denied OK', flush=True)


if __name__ == '__main__':
    tools = Path(sys.argv[1]).resolve(strict=True) / 'tools'
    server = Path(sys.argv[2]).resolve(strict=True) if len(sys.argv) > 2 else TOOLS / 'reborn-server'
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        command = stage(root, tools, server)
        sys.path.insert(0, str(tools / 'w45'))
        with listener(command, root) as config:
            trial(root / 'home', tools, config)
