"""Additional W4.4 acceptance with the pinned game backend in a temporary directory.
Invoke with the path to the candidate tree. Set REBORN_TEST_AI to the extracted GwentAI 0.5.0 root.
"""
import contextlib
import hashlib
import io
import sys
import os
from pathlib import Path
from tempfile import TemporaryDirectory

tools = Path(sys.argv[1]).resolve(strict=True) / 'tools'
sys.path.insert(0, str(tools))
from test_local_profiles import LocalProfilesTests
import w44_profiles as p


def check(ok):
    if not ok:
        raise AssertionError('Profile round trip failed')


def trial(root):
    source = Path(os.environ['REBORN_TEST_AI']).resolve(strict=True) / 'server/deploy'
    raw = (source / 'server.py').read_bytes().replace(b'\r\n', b'\n')
    check(hashlib.sha256(raw).hexdigest() == '354931967f957d44d3e52484dd2931cf09600fcff8db80c8e5e303864a54a258')
    store = root / 'Profiles'
    test = LocalProfilesTests()
    test.data = store / 'ServerData'
    test.data.mkdir(parents=True)
    spec = test.data / 'Data_definitions'
    spec.mkdir()
    (spec / 'Templates.xml').write_text('<Template Type="CardTemplate" Id="900001" Availability="1">'
                                       '<Rarity>1</Rarity><Kind>1</Kind></Template>')
    local = {'__name__': 'local_profiles'}
    path = tools / 'local_profiles.py'
    module = path.read_text(encoding='utf8').replace('runtime / "server-data"', 'runtime / "ServerData"')
    exec(compile(module, str(path), 'exec'), local)
    with test.backend(source) as send:
        previous = local['session_profile'](store, send, lambda: 'Legacy')
        old = previous['id']
        token = p.command(root, 'list')['profiles'][0]['token']

        def login(route, body):
            check(route == '/login')
            return send(route, body)

        options = p.command(root, 'list')['decks']
        check(len(options) == 10)
        for n, deck in enumerate(options):
            p.command(root, 'create', p.VERSION, deck['key'], 'Player-' + str(n))
            user = local['session_profile'](store, login, None)
            endpoint = '/users/' + str(user['id'])
            decks = send(endpoint + '/decks')['items']
            cards = send(endpoint + '/cards')['items']
            check(len(decks) == 1 and decks[0]['name'] == deck['name'])
            check([v['id'] for v in cards] == [v['id'] for v in decks[0]['user_cards']])
            check([v['amount'] for v in send(endpoint + '/currencies')['items']] == [0, 0, 0])
            check(sum(1 for v in send(endpoint + '/items')['items'] if v['item_definition']['id'] == 1) == 3)
        p.command(root, 'remove', str(old), token)
        archived, = p.command(root, 'list')['archives']
        p.command(root, 'restore', str(old), archived['token'])
        local['select'](store, old)
        check(local['session_profile'](store, login, None) == previous)
        check(next(item['token'] for item in p.command(root, 'list')['profiles'] if item['id'] == old) == token)


if __name__ == '__main__':
    with TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
        trial(Path(tmp).resolve())
    print('PASS 10 starters and legacy restore via backend')

