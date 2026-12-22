"""Restricted routes on two *dedicated* handler subclasses for a single test account.

No fall-through to the local reward writer. No game listener is started at import.
"""
import json
import re
from threading import RLock
from uuid import UUID, uuid5

import rewards
from profile_contract import require, number
from w4_client import now


class Bridge:
    def __init__(self, client):
        self.client = client
        self.lock = RLock()
        self.games = {}

    def bind(self, game_id, mode, *, finished, score=None, winner=None, reason='completed'):
        """Only the session owner can bind a mode. The game_finish POST lacks opponent rounds."""
        number(game_id, 1)
        require(mode in ('casual', 'friend', 'practice'))
        if mode == 'casual':
            rewards.validate(score, winner, reason)
            require(finished.utcoffset() is not None)
        with self.lock:
            details = (mode, finished, tuple(score or ()), winner, reason)
            require(self.games.setdefault(game_id, details) == details)

    def finish(self, body):
        require(str(body['user_id']) == str(self.client.player))
        game = number(body['game_id'], 1)
        mode, finished, score, winner, reason = self.games[game]
        if mode != 'casual':
            # Friend goes through the two authenticated reports. Practice earns nothing.
            return
        require(number(body['rounds_won']) == score[0] and body['won'] is (winner == 'p1'))
        key = str(uuid5(UUID(self.client.owner[2]), 'casual/' + str(game)))
        self.client.device.play(key, finished=finished, score=score, winner=winner, reason=reason)

    def data(self):
        return self.client.device.view(now())['data']

    def pack(self, pack_id):
        pack = self.client.call('pending')['opening']
        require(pack and pack['revision'] == pack_id)
        return pack

    def open_keg(self, item):
        require(1 <= item - 1000 <= self.data()['inventory'].get('1', 0))
        return self.client.execute('open')

    def route(self, handler, method, path, body):
        account, rest = re.fullmatch(r'/users?/(\d+)/(.+)', path).groups()
        require(account == str(self.client.player))
        if method == 'GET':
            if rest in ('cards', 'decks', 'currencies'):
                return handler.collection_response(self.data()[rest])
            match = re.fullmatch(r'card_packs/(\d+)', rest)
            require(match)
            key = int(match[1])
            offers = self.pack(key)['offers']
            cards = [dict(id=i, is_hidden=False) for i in offers]
            return dict(id=key, non_choosable_card_definitions=cards[:4],
                        choosable_card_definitions=cards[4:], date_created=now().strftime('%Y-%m-%dT%H:%M:%S'))
        require(method == 'POST')
        if rest == 'accomplishments':
            return {}
        consume = re.fullmatch(r'items/(\d+)/consumption', rest)
        if consume:
            pack = self.client.call('pending')['opening']
            if not pack:
                pack = self.open_keg(int(consume[1]))
            return dict(user_card_pack_id=pack['revision'])
        choice = re.fullmatch(r'card_packs/(\d+)/choice', rest)
        if choice:
            pack = self.pack(int(choice[1]))
            receipt = self.client.execute('choose', opening=pack['opening'],
                                          index=number(body['chosen_card_index']))
            cards = {c['id']: c for c in self.data()['cards']}
            return handler.collection_response([cards[i] for i in receipt['instances']])
        if rest == 'cards/craft':
            template, premium = divmod(number(body['card_definition_id'], 1), 100)
            require(premium in (0, 1) and body.get('is_premium', bool(premium)) is bool(premium))
            result = self.client.execute('craft', template=template, premium=bool(premium))
            card = next(c for c in self.data()['cards'] if c['id'] == result['instance'])
            return dict(user_card=card, user_currency={'id': 2, 'name': 'Scraps'})
        change = re.fullmatch(r'cards/(\d+)/(mill|upgrade)', rest)
        if change:
            instance = int(change[1])
            self.client.execute(change[2], instance=instance)
            if change[2] == 'mill':
                return dict(user_currency=self.data()['currencies'][1])
            return next(c for c in self.data()['cards'] if c['id'] == instance)
        raise ValueError('Unsupported W4 route')

    def handlers(self, native, internal):
        bridge = self

        def dispatch(handler):
            try:
                require(handler.client_address[0] == '127.0.0.1')
                size = int(handler.headers.get('Content-Length', 0))
                bulk = re.fullmatch(r'/users/[0-9]+/cards(?:/mill)?', handler.path.split('?', 1)[0])
                require(0 <= size <= (24_000_000 if bulk else 16384) and 'Transfer-Encoding' not in handler.headers)
                body = json.loads(handler.rfile.read(size)) if size else {}
                require(type(body) is dict)
                path = handler.path.split('?', 1)[0]
                with bridge.lock:
                    if isinstance(handler, Session):
                        require(handler.command == 'POST' and path == '/internal/game_finish')
                        bridge.finish(body)
                        handler.send_response(200)
                        handler.send_header('Content-Length', '2')
                        handler.end_headers()
                        handler.wfile.write(b'OK')
                    else:
                        reply = bridge.route(handler, handler.command, path, body)
                        handler.send_json(reply)
            except (TypeError, ValueError, KeyError, AttributeError, IndexError, StopIteration):
                handler.send_error(409, 'W4 request rejected')
            except OSError:
                handler.send_error(503, 'W4 connection unavailable')

        class Account(native):
            do_GET = do_POST = do_DELETE = do_PUT = dispatch

        class Session(internal):
            do_GET = do_POST = do_DELETE = do_PUT = dispatch

        return Account, Session
