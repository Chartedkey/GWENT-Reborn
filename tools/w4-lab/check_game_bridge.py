"""Verify game-facing contracts with pinned handlers and the same two-profile test host."""
import ast
from contextlib import contextmanager
from hashlib import sha256
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from threading import Thread

from capacity import check
from game_bridge import Bridge
from w4_client import now


def pinned(source):
    raw = source.read_bytes().replace(b'\r\n', b'\n')
    check(sha256(raw).hexdigest() == '354931967f957d44d3e52484dd2931cf09600fcff8db80c8e5e303864a54a258',
          'Different backend')
    tree = ast.parse(raw)
    tree.body = [node for node in tree.body if isinstance(node, ast.ClassDef)
                 and node.name in ('GwentHandler', 'InternalHandler')]
    # No startup, real paths, grants, client assets, backend listeners or external services.
    scope = dict(BaseHTTPRequestHandler=BaseHTTPRequestHandler, json=json)
    exec(compile(tree, str(source), 'exec'), scope)
    return scope['GwentHandler'], scope['InternalHandler']


@contextmanager
def serve(handler):
    with HTTPServer(('127.0.0.1', 0), handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        def send(path, body=None, status=200):
            conn = HTTPConnection(*server.server_address, timeout=60)
            try:
                conn.request('GET' if body is None else 'POST', path,
                             None if body is None else json.dumps(body))
                response = conn.getresponse()
                raw = response.read()
                check(response.status == status, f'{path}: {response.status}')
                if status == 200 and raw != b'OK':
                    return json.loads(raw)
            finally:
                conn.close()
        try:
            yield send
        finally:
            server.shutdown()
            thread.join()


def test(source, client, read):
    bridge = Bridge(client)
    native, internal = bridge.handlers(*pinned(source))
    with serve(native) as send, serve(internal) as relay:
        initial = read(client)
        uid = '/users/' + str(client.player)
        send('/users/43/cards', status=409)
        check(send(uid + '/decks')['items'] == initial['decks'], 'Deck projection')
        path = uid + '/items/1001/consumption'
        opening = send(path, {})
        check(opening == send(path, {}), 'Duplicate consumption')
        path = uid + '/card_packs/' + str(opening['user_card_pack_id'])
        pack = send(path)
        check(len(pack['non_choosable_card_definitions']) == 4 and
              len(pack['choosable_card_definitions']) == 3, 'Bad pack shape')
        send(path + '/choice', {'chosen_card_index': 3}, status=409)
        pick = {'chosen_card_index': 2}
        grant = send(path + '/choice', pick)
        send(path + '/choice', pick, status=409)
        check(grant['total_count'] == 5 and grant['items'][-1]['card_definition']['id'] ==
              pack['choosable_card_definitions'][2]['id'], 'Wrong award')
        check(send(uid + '/cards')['total_count'] == len(initial['cards']) + 5, 'Card total')
        path = '/internal/game_finish'
        msg = dict(user_id=client.player, rounds_won=2, won=True, game_id=10)
        relay(path, msg, status=409)
        for i, mode in enumerate(('practice', 'friend'), 11):
            bridge.bind(i, mode, finished=now())
            relay(path, dict(msg, game_id=i))
        send(uid + '/accomplishments', dict(type='match', rounds_won=2))
        check(client.device.view(now())['pending'] == 0, 'Extra payment route')
        bridge.bind(10, 'casual', finished=now(), score=[2, 1], winner='p1')
        relay(path, dict(msg, rounds_won=1), status=409)
        relay(path, msg)
        relay(path, msg)
        check(client.device.view(now())['pending'] == 1, 'Local replay')
        client.refresh()
        check(read(client)['experience'] == initial['experience'] + 125, 'Wrong XP')
        print('W4 pinned game HTTP handlers, pack selection, mode and XP OK', flush=True)
