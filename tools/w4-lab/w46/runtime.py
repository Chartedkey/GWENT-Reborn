"""Install W4 routes into the selected local backend before it starts listening."""
import re
from pathlib import Path
from http.client import HTTPException

from game_bridge import Bridge
from linked import vault, Rejected
from multi_client import Session, active, local, registered, now
from profile_contract import require, parse, number
from storage_maintenance import path_at
from reports import collect
import offline

KEG = '49085943257433578'


class Cached:
    def __init__(self, root, uid, config):
        _, marker, digest = local(root, uid)
        require(marker and marker[0] == config['pin'] and marker[3] == digest)
        self.game, self.player = root, uid
        self.owner = [marker[0], uid, marker[1]]
        queue = path_at(root, 'Profiles/W4/' + marker[1] + '/queue.sqlite3')
        require(queue.is_file())
        self.device = offline.Device(queue)
        with self.device._transaction() as (_, state):
            require(state['owner'] == self.owner and state['revision'] == marker[2])

    def unavailable(self, *args, **kwargs):
        raise OSError('Reconnect to W4 before spending')

    call = execute = sync = unavailable


class Pilot(Bridge):
    def poll(self):
        c = self.client
        require(active(c.game) == c.player)
        added = collect(c.game, c.player, c.owner, c.device, now())
        if added and not isinstance(c, Cached):
            try:
                c.sync()
            except (OSError, HTTPException):
                pass  # The journal is durable. A later sync will confirm these matches.

    def route(self, handler, method, path, body):
        prefix = f'/users/{self.client.player}/'
        if path.startswith(prefix):
            rest = path[len(prefix):]
            if method == 'PUT' and re.fullmatch(r'decks/[0-9]+', rest):
                key = int(rest.split('/')[1])
                current = next(d for d in self.data()['decks'] if d['id'] == key)
                require(body.get('faction') == current['faction'])
                self.client.device.edit(key, body['name'], [c['id'] for c in body['user_cards']], at=now())
                if not isinstance(self.client, Cached):
                    require(not self.client.sync()['conflicts'])
                return next(d for d in self.data()['decks'] if d['id'] == key)
            if method == 'POST' and rest == 'transactions':
                # One ordinary keg, no client-defined price or arbitrary products.
                product, = body['products']
                require(str(product['product_id']) == KEG and number(product.get('count', 1)) == 1
                        and number(body['total_price']) == 100 and body.get('currency', 'VIRTUAL') == 'VIRTUAL')
                receipt = self.client.execute('buy')
                txn = receipt['revision']
                when = now().isoformat()
                return dict(transaction=dict(id=txn, user_id=str(self.client.player),
                    user_tracking_number=str(txn), date_started=when, date_modified=when,
                    state='Finished', reason=None, total_price=100, currency='VIRTUAL', country=None,
                    products=[dict(id=1, platform_product=dict(product_id=product['product_id'],
                        platform='GOG', platform_specific_id=None, image_url=''), count=1)]),
                    platform_payload=dict(order_id=str(txn), checkout_url=None, signed_offers=[]))
        return super().route(handler, method, path, body)

    def install(self, scope):
        native, internal = scope['GwentHandler'], scope['InternalHandler']
        routes, _ = self.handlers(native, internal)
        original = scope['load_data']
        uid = str(self.client.player)

        def load(player=None):
            data = original(player)
            if str(player) == uid:
                view = self.client.device.view(now())
                data.update(view['data'])
                data['crown_pieces_today'] = view['preview_crowns']
                data['inventory'].pop('900001', None)
            return data

        def dispatch(handler):
            path = handler.path.partition('?')[0]
            method = handler.command
            try:
                require(handler.client_address[0] == '127.0.0.1')
                with self.lock:
                    self.poll()
                    if isinstance(handler, internal):
                        # Casual comes from completed records, Friend from both signed-in players.
                        if path == '/internal/game_finish':
                            handler._send_json(200, {})
                            return
                        if path.startswith('/internal/user_battle_deck/'):
                            require(path.split('/')[-1] == uid)
                        require(not path.startswith('/internal/arena/'))
                        return getattr(internal, 'do_' + method)(handler)
                    if method == 'POST' and path == '/login':
                        length = int(handler.headers.get('Content-Length', 0))
                        require(0 < length <= 4096 and 'Transfer-Encoding' not in handler.headers)
                        import io
                        raw = handler.rfile.read(length)
                        require(str(parse(raw)['id']) == uid)
                        stream = handler.rfile
                        try:
                            handler.rfile = io.BytesIO(raw)
                            return native.do_POST(handler)
                        finally:
                            handler.rfile = stream
                    require(path not in ('/register', '/change_username') and
                            not path.startswith('/games/') and 'grant' not in path.lower() and
                            '/arena' not in path.lower())
                    match = re.fullmatch(r'/users?/(\d+)(?:/(.*))?', path)
                    if match:
                        require(match[1] == uid)
                        rest = match[2] or ''
                        if (method == 'GET' and (rest in ('cards', 'currencies', 'decks') or
                                                  rest.startswith('card_packs/')) or
                            method != 'GET' and re.fullmatch(
                                r'cards(?:/.*)?|items/\d+/consumption|card_packs/.*|accomplishments|'
                                r'transactions|decks(?:/.*)?', rest)):
                            if method == 'PUT' and rest == 'cards':
                                return handler.send_json({})
                            return getattr(routes, 'do_' + method)(handler)
                    return getattr(native, 'do_' + method)(handler)
            except (OSError, HTTPException, Rejected):
                handler.send_error(503, 'W4 unavailable')
            except (ValueError, KeyError, TypeError, AttributeError, IndexError, StopIteration):
                handler.send_error(409, 'W4 rejected')

        class Account(native):
            do_GET = do_POST = do_DELETE = do_PUT = dispatch

        class Internal(internal):
            do_GET = do_POST = dispatch

        # No local economy writes, including incidental saves by legacy GET endpoints.
        scope.update(load_data=load, save_data=lambda *a, **k: None,
                     GwentHandler=Account, InternalHandler=Internal)


def install(scope, root, config=None):
    root = Path(root).resolve(strict=True)
    require(Path(scope['DATA_DIR']).resolve() == root / 'Profiles/ServerData' and scope['USE_SQLITE'])
    if not (root / 'Profiles/W4').is_dir():
        return None
    uid = active(root)
    if not registered(root, uid):
        return None
    require(scope['BIND_HOST'] == '127.0.0.1')
    if config is None:
        config = parse(vault(path_at(root, 'Settings/LAN/Device.v1')))
    try:
        client = Session(root, config, uid)
        require(not client.sync()['conflicts'])
    except (OSError, HTTPException):
        client = Cached(root, uid, config)
    bridge = Pilot(client)
    bridge.install(scope)
    return bridge
