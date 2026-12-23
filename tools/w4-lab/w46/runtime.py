"""Install W4 routes into the selected local backend before it starts listening."""
import re
import time
import os
import json
from contextlib import closing
from http.client import HTTPConnection
from urllib.parse import parse_qs
from pathlib import Path
from http.client import HTTPException

from game_bridge import Bridge
from linked import vault, Rejected
from multi_client import Session, active, local, registered, now
from profile_contract import require, parse, number
from storage_maintenance import path_at
from reports import collect
import offline
import delivery
import w471_view
import w473_daily

KEG = '49085943257433578'
TICKS_PER_SECOND = 10_000_000


def loopback():
    port = os.environ.get('REBORN_LAN_HTTP', '')
    token = os.environ.get('REBORN_LAN_LOCAL_TOKEN', '')
    if not (port.isdecimal() and 1 <= int(port) <= 65535 and re.fullmatch('[a-f0-9]{64}', token)):
        raise OSError('No launcher bridge')

    def send(_config, route, body):
        require(route == 'profile')
        # No proxy, redirects, discovery or fallback to a remote socket here.
        with closing(HTTPConnection('127.0.0.1', int(port), timeout=35)) as conn:
            conn.request('POST', '/' + token + '/w4', json.dumps(body).encode(),
                         {'Content-Type': 'application/json'})
            with conn.getresponse() as result:
                if result.status == 403:
                    raise Rejected()
                if result.status == 422:
                    raise ValueError('Invalid W4 request')
                if result.status != 200:
                    raise OSError('Launcher bridge unavailable')
                raw = result.read(24_000_001)
                require(len(raw) <= 24_000_000)
                reply = json.loads(raw)
                require(type(reply) is dict)
                return reply
    return send


def opened_id(pack):
    # Synthetic item only. It must not alias one of the unopened inventory slots.
    return 1_000_000_000 + pack['revision']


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


def utc_ticks():
    # .NET DateTime.UtcNow.Ticks used by the shop's OnDeliverySuccess callback.
    return 621355968000000000 + time.time_ns() // 100


class Pilot(Bridge):
    def __init__(self, client):
        super().__init__(client)
        # One local game session, protected by the same lock as the W4 routes.
        self.keg_slots = []
        self.next_slot = 1001
        self.purchases = []
        self.used_ticks = set()

    def slots(self, count):
        # The native handler numbers items from 1001 on each GET. Keep the
        # remaining IDs stable when another keg is removed from the same list.
        require(count >= 0)
        del self.keg_slots[count:]
        while len(self.keg_slots) < count:
            self.keg_slots.append(self.next_slot)
            self.next_slot += 1
        return self.keg_slots

    def open_keg(self, item):
        count = self.data()['inventory'].get('1', 0)
        require(count > 0)
        if item in self.slots(count - len(self.purchases)):
            pack = self.client.execute('open')
            self.keg_slots.remove(item)
            return pack

        # One temporary item per confirmed purchase, never per /delivery.
        # Check creation time against purchase time, not how long the player
        # waited to open it. W4 still checks ownership, stock and revision.
        require(item not in self.used_ticks and item <= utc_ticks() + 2 * TICKS_PER_SECOND)
        eligible = (t for t in self.purchases
                    if -2 * TICKS_PER_SECOND <= item - t <= 120 * TICKS_PER_SECOND)
        bought = min(eligible, key=lambda t: abs(item - t))
        pack = self.client.execute('open')
        self.purchases.remove(bought)
        self.used_ticks.add(item)
        return pack

    def poll(self):
        c = self.client
        require(active(c.game) == c.player)
        added = collect(c.game, c.player, c.owner, c.device, now())
        if added and not isinstance(c, Cached):
            try:
                c.sync()
            except (OSError, HTTPException):
                pass  # The journal is durable. A later sync will confirm these matches.

    def update_collection(self, update):
        self.client.device.manage(update, at=now())
        if not isinstance(self.client, Cached):
            require(not self.client.sync()['conflicts'])

    def change_deck(self, method, rest, body):
        view = self.client.device.view(now())
        data = view['data']
        before = delivery.roster_stamp(data)
        if method == 'POST':
            require(rest == 'decks' and view['collection48'] is not None)
            key = delivery.next_deck(data, view['collection48'])
            current = {}
        else:
            require(method in ('PUT', 'DELETE') and rest.startswith('decks/'))
            key = int(rest.split('/')[1])
            current = delivery.deck(data, key)
            require(current)
            if method == 'DELETE':
                self.update_collection(dict(kind='delete', key=key, before=before))
                return {}
        # The game's selection-only PUT omits user_cards, name and faction.
        cards = body.get('user_cards', current.get('user_cards', []))
        if cards is None and method == 'POST':
            cards = []
        require(type(cards) is list)
        ids = [number(ref['id'], 1) for ref in cards]
        faction = body.get('faction', current.get('faction'))
        if not faction and not ids:
            faction = 'Neutral'
        name = body.get('name', current.get('name'))
        active = body.get('is_current', False)
        if view['collection48'] is None:
            # Previously paired devices can still edit an existing deck before
            # their first contact with a W4.8 server. Never journal unknown events.
            require(current and current['faction'] == faction and
                    (not active or current['is_current']))
            self.client.device.edit(key, name, ids, at=now())
            if not isinstance(self.client, Cached):
                require(not self.client.sync()['conflicts'])
        else:
            # OnlineCollectionController.UpdateDeck always asks to activate
            # the deck on exit, even for an untouched copy of a saved draft.
            # Only the native PUT for that same draft may omit the roster.
            if (method == 'PUT' and active is True and not current['is_current']
                    and 0 < len(current['user_cards']) < 26 and 0 < len(ids) < 26):
                require(number(body['id'], 1) == key)
                if 'user_cards' not in body:
                    require(body.keys() <= {'id', 'is_current', 'date_created', 'date_modified'})
                    return current
                # Save changed drafts through normal validation and sync, but
                # leave the playable deck selected on the server.
                active = False
            self.update_collection(dict(kind='create' if method == 'POST' else 'edit',
                                        before=before, key=key, name=name, faction=faction,
                                        instances=ids, active=active))
        target = delivery.deck(self.data(), key)
        require(target)
        # OnlineCollectionController.AddDeck dereferences ModifiedDate.Value
        # before closing Saving Deck. Mirror the native UTC format on the wire
        # only. A local timestamp must never alter the synchronized snapshot.
        if method == 'POST':
            stamp = now().strftime('%Y-%m-%dT%H:%M:%S')
            return dict(target, date_created=stamp, date_modified=stamp)
        return target

    def route(self, handler, method, path, body):
        prefix = f'/users/{self.client.player}/'
        if path.startswith(prefix):
            rest = path[len(prefix):]
            if method != 'GET' and re.fullmatch(r'decks(?:/[0-9]+)?', rest):
                return self.change_deck(method, rest, body)
            if method == 'PUT' and rest == 'cards':
                entries = body['items']
                require(type(entries) is list and all(x['state'] == 'Seen' for x in entries))
                ids = {number(x['user_card_id'], 1) for x in entries}
                data = self.data()
                changed = [c['id'] for c in data['cards'] if c['id'] in ids and c['state'] != 'Seen']
                if changed:
                    self.update_collection(dict(kind='seen', ids=changed))
                return {}
            if method == 'POST' and rest in ('cards/favourite', 'factions/favourite'):
                if rest == 'cards/favourite':
                    self.update_collection(dict(kind='favourite_card_id', value=body['card_definition_id']))
                else:
                    self.update_collection(dict(kind='favourite_faction', value=body['faction']))
                return {}
            if method == 'POST' and rest == 'cards/mill':
                require(self.client.device.view(now())['collection48'] is not None)
                entries = body['items']
                require(type(entries) is list and 0 < len(entries) <= 100000)
                ids = sorted(number(row['id'], 1) for row in entries)
                self.client.execute('mill_selected', ids=ids)
                return dict(user_currency=self.data()['currencies'][1])
            if method == 'POST' and rest == 'transactions':
                # One ordinary keg, no client-defined price or arbitrary products.
                product, = body['products']
                require(str(product['product_id']) == KEG and number(product.get('count', 1)) == 1
                        and number(body['total_price']) == 100 and body.get('currency', 'VIRTUAL') == 'VIRTUAL')
                receipt = self.client.execute('buy')
                self.purchases.append(utc_ticks())
                txn = receipt['revision']
                when = now().isoformat()
                return dict(transaction=dict(id=txn, user_id=str(self.client.player),
                    user_tracking_number=str(txn), date_started=when, date_modified=when,
                    state='Finished', reason=None, total_price=100, currency='VIRTUAL', country=None,
                    products=[dict(id=1, platform_product=dict(product_id=product['product_id'],
                        platform='GOG', platform_specific_id=None, image_url=''), count=1)]),
                    platform_payload=dict(order_id=str(txn), checkout_url=None, signed_offers=[]))
        return super().route(handler, method, path, body)

    def daily(self, handler, method, tail, existing=()):
        # The account and the local origin have already been checked by dispatch.
        client = self.client
        at = now()
        view = client.device.view(at)
        rows = w473_daily.assignments(client.player, view)
        if not tail:
            require(method == 'GET')
            items = w473_daily.merged(existing, self.last_daily, rows)
            self.last_daily = rows
            return handler.send_json(handler.collection_response(items))
        match = re.fullmatch(r'/([1-9][0-9]{0,15})(/abandonment)?', tail)
        require(match and int(match[1]) in rows)
        key = int(match[1])
        if not match[2]:
            require(method == 'GET')
            return handler.send_json(rows[key])
        require(method == 'POST' and view['can_replace'] and rows[key]['state'] == 'active')
        goal = view['goals'][list(rows).index(key)]
        client.device.replace(goal['id'], at=at)
        if not isinstance(client, Cached):
            try:
                client.sync()
            except (OSError, HTTPException):
                pass  # The existing journal retains this operation until reconnect.
        return handler.send_json({})

    def install(self, scope):
        self.last_daily = {}
        self.friend_revision = 0
        native, internal = scope['GwentHandler'], scope['InternalHandler']
        routes, _ = self.handlers(native, internal)
        original = scope['load_data']
        uid = str(self.client.player)

        def load(player=None):
            data = original(player)
            if str(player) == uid:
                view = self.client.device.view(now())
                data.update(view['data'])
                prefs = view.get('collection48') or {}
                for key in ('favourite_card_id', 'favourite_faction'):
                    if key in prefs:
                        data[key] = prefs[key]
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
                    if (method == 'GET' and path in (f'/users/{uid}', f'/users/{uid}/public')
                            and isinstance(self.client, Session)):
                        # This check is local to the authenticated launcher. Fetch a
                        # new snapshot only once per confirmed Friend receipt.
                        revision = self.client.call('friend_revision')
                        if revision > self.friend_revision:
                            self.client.sync()
                            self.friend_revision = revision
                    if isinstance(handler, internal):
                        # Casual comes from completed records, Friend from both signed-in players.
                        if path == '/internal/game_finish':
                            handler._send_json(200, {})
                            return
                        if path.startswith('/internal/user_battle_deck/'):
                            require(path.split('/')[-1] == uid)
                            data = self.data()
                            active_deck = next((d for d in data['decks'] if d['is_current']), None)
                            if not delivery.playable(data, active_deck):
                                return handler._send_json(409, {'error': 'Select a complete deck before playing'})
                        require(not path.startswith('/internal/arena/'))
                        return getattr(internal, 'do_' + method)(handler)
                    if method == 'GET' and path == '/rewards':
                        return handler.send_json(handler.collection_response(w471_view.definitions()))
                    if method == 'GET' and path == '/item_definitions':
                        return handler.send_json(handler.collection_response([w471_view.keg()]))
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
                        if rest == 'quests':
                            query = parse_qs(handler.path.partition('?')[2], keep_blank_values=True,
                                             strict_parsing=True, max_num_fields=8)
                            if 'type' not in query and method == 'GET':
                                require(query.get('state', ['active']) == ['active'])
                                handler.include_daily = True
                            if query.get('type') == [w473_daily.KIND]:
                                require(query.get('state', ['active']) == ['active'])
                                return self.daily(handler, method, '')
                        if re.fullmatch(r'quests/[0-9]{16}(?:/abandonment)?', rest) and int(rest.split('/')[1]) >= 1 << 51:
                            return self.daily(handler, method, rest[len('quests'):])
                        if method == 'GET' and rest == 'items' and not isinstance(self.client, Cached):
                            handler.opening = self.client.call('pending')['opening']
                        if method == 'GET' and rest == 'card_packs':
                            query = parse_qs(handler.path.partition('?')[2], strict_parsing=True,
                                             keep_blank_values=True, max_num_fields=8)
                            pack = self.client.call('pending')['opening']
                            require(pack and query.get('user_item_id') == [str(opened_id(pack))])
                            item = self.route(handler, 'GET', path + '/' + str(pack['revision']), {})
                            return handler.send_json(handler.collection_response([item]))
                        if (method == 'GET' and (rest in ('cards', 'currencies', 'decks') or
                                                  rest.startswith('card_packs/')) or
                            method != 'GET' and re.fullmatch(
                                r'cards(?:/.*)?|items/\d+/consumption|card_packs/.*|accomplishments|'
                                r'factions/favourite|transactions|decks(?:/.*)?', rest)):
                            return getattr(routes, 'do_' + method)(handler)
                    return getattr(native, 'do_' + method)(handler)
            except (OSError, HTTPException, Rejected):
                handler.send_error(503, 'W4 unavailable')
            except (ValueError, KeyError, TypeError, AttributeError, IndexError, StopIteration):
                handler.send_error(409, 'W4 rejected')

        class Account(native):
            do_GET = do_POST = do_DELETE = do_PUT = dispatch

            def send_json(handler, obj, status=200):
                path = handler.path.partition('?')[0]
                if getattr(handler, 'include_daily', False) and status == 200:
                    handler.include_daily = False
                    return self.daily(handler, 'GET', '', obj['items'])
                if handler.command == 'GET' and status == 200 and path == '/quest_definitions':
                    obj = handler.collection_response([*obj['items'], *w473_daily.definitions()])
                if (handler.command == 'GET' and status == 200 and
                        path in (f'/users/{uid}', f'/users/{uid}/public') and
                        isinstance(obj, dict) and 'progress_bar' in obj):
                    at = now()
                    w471_view.profile(obj, self.client.device.view(at), at)
                return super().send_json(obj, status=status)

            def collection_response(handler, items):
                pack = getattr(handler, 'opening', None)
                if handler.path.partition('?')[0] == f'/users/{uid}/items':
                    # A full inventory fetch replaces the shop's temporary IDs.
                    kegs = [x for x in items if x['item_definition']['id'] == 1]
                    self.purchases.clear()
                    for row, slot in zip(kegs, self.slots(len(kegs))):
                        row['id'] = slot
                if pack and handler.path.partition('?')[0] == f'/users/{uid}/items':
                    # The last keg can be in progress even when no new kegs remain.
                    definition = w471_view.keg()
                    items = [*items, dict(id=opened_id(pack), item_definition=definition,
                                         state='Opened', user_id=int(uid))]
                return super().collection_response(items)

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
        client = Session(root, config, uid, transport=loopback())
        require(not client.sync()['conflicts'])
    except (OSError, HTTPException):
        client = Cached(root, uid, config)
    bridge = Pilot(client)
    bridge.install(scope)
    return bridge
