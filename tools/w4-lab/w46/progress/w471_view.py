"""Read-only W4 data for the game. Never run a draw or grant from a preview."""
from collections import Counter
from math import ceil

import rewards
import w473_daily


def profile(response, view, at):
    """Finish the native GET after its calendar-day reset, without persisting it."""
    state = rewards.progress(view['preview_xp'])
    start, end = view['period']
    bar = response['progress_bar']
    bar.update(level=state['level'], crown_pieces=view['preview_crowns'])
    if 'experience' in response:
        response['experience'] = state['into']
        bar.update(filled_cells=state['filled_cells'],
                   date_created=start.strftime('%Y-%m-%dT%H:%M:%SZ'),
                   date_expires=end.strftime('%Y-%m-%dT%H:%M:%SZ'),
                   expires_in=max(1, ceil((end-at).total_seconds())))


def plan(account):
    """Local UI only. Include combined rewards that native single-icon rows truncate."""
    return dict(account=str(account), levels=[
        dict(width=(rewards.XP[n]-rewards.XP[n-1] if n < len(rewards.XP) else 0),
             award=rewards.level_award(n) if n > 1 else {})
        for n in range(1, len(rewards.XP)+1)],
        quest_ore={str(key): ore for key, _, ore in w473_daily.SPECS.values()},
        daily=[dict(target=k, award={kind: count}) for k, (kind, count) in rewards.MAJOR.items()])


def keg():
    return dict(id=1, item_template=dict(id=1, name='Card Keg', category='CardPack', consumable=True),
                parameters=dict(chooseable_count=1, non_chooseable_count=4,
                                chooseable_restrictions=dict(rarity=2, premium=False)))


def option(goods, chance=1.0):
    currencies = [dict(id=i, amount=goods[k]) for i, k in
                  enumerate(('Gold', 'Scraps', 'Powder'), 1) if k in goods]
    cards = [dict(card_rarity='Unknown', amount=goods[k]) for k in ('gold_card', 'random_card') if k in goods]
    return dict(chance=chance, rewards=dict(currencies=currencies, cards=cards,
                item_definitions=[dict(id=1) for _ in range(goods.get('kegs', 0))]))


class _Roll:
    def __init__(self, value):
        self.value = value

    def randrange(self, limit):
        assert limit == 100
        return self.value


def definitions():
    # Project the existing 100 equally likely outcomes, without using the game RNG.
    outcomes = Counter(tuple(rewards.crown_award(rewards.SMALL[0], _Roll(i)).items())
                       for i in range(100))
    entries = []
    def add(event, params, options):
        entries.append(dict(id=1+len(entries), event_type=event, event_params=params,
                            rewards=dict(options=options)))
    add('progression_small_reward', {}, [option(dict(goods), n/100) for goods, n in outcomes.items()])
    for stage, (kind, amount) in enumerate(rewards.MAJOR.values(), 1):
        add('progression_tier_finished', dict(daily_progression_stage=stage), [option({kind: amount})])
    for n in range(2, len(rewards.XP)+1):
        goods = rewards.level_award(n)
        if goods:  # Native UI supplies its own unlock milestones.
            add('level_up', dict(level=n), [option(goods)])
    for key, _, ore in w473_daily.SPECS.values():
        add('quest_complete', dict(quest_definition_id=key), [option(dict(Gold=ore))])
    return entries


def outcome(receipt):
    """Project a settled server receipt. Never send these objects to inventory listeners."""
    from economy import _definition
    before, after = receipt['before'], receipt['after']
    def change(field):
        return {'from': before[field], 'to': after[field]}
    progress = dict(level_change=change('level'), cells_change=change('filled_cells'),
                    experience_change=change('into'),
                    crown_pieces={'from': receipt['start'], 'to': receipt['end']},
                    tier_complete=any(n in rewards.MAJOR for n in receipt['thresholds']),
                    small_reward_reached=any(n in rewards.SMALL for n in receipt['thresholds']))
    packs = {tag: dict(currencies_added=[], items_added=[], cards_added=[]) for tag in
             ('profile_progress_reward', 'tier_progress_reward', 'game_finish_reward')}
    quests = []
    for grant in receipt['grants']:
        goods = grant['goods']
        if 'level' in grant:
            pack = packs['profile_progress_reward']
        elif 'crowns' in grant:
            pack = packs['tier_progress_reward']
        elif 'quest' in grant:
            quests.append(goods['Gold'])
            continue
        else:
            raise ValueError('Unknown award')
        for index, currency in enumerate(('Gold', 'Scraps', 'Powder'), 1):
            if currency in goods:
                pack['currencies_added'].append(dict(id=index, amount_added=goods[currency]))
        if 'definition' in goods:
            pack['cards_added'].append(dict(id=goods['instance'], card_definition=_definition(goods['definition'])))
        pack['items_added'].extend(dict(item_definition=dict(id=1)) for _ in range(goods.get('kegs', 0)))
    # Daily quests have their own source. The original crown tab shows only one currency.
    if quests:
        packs['game_finish_reward']['currencies_added'].append(dict(id=1, amount_added=sum(quests)))
    return dict(progress=progress, packs=packs, quests=quests, result=receipt['result'])


class Results:
    """Bounded per-launcher cache keyed by the same UUID as reports.collect."""
    def __init__(self, config, send):
        from threading import Lock
        self.account, self.profile = str(config['player']), config['w4']
        self.send = send
        self.lock = Lock()
        self.matches = {}
        self.transport = Lock()
        self.pending = {}
        self.revision = 0

    def track(self, record):
        """Only the LAN relay can authorize an outcome lookup. Never trust a UI ID."""
        import asyncio
        game = record['match_id']
        if game in self.pending:
            return
        task = asyncio.create_task(self._confirm(record))
        self.pending[game] = task
        task.add_done_callback(lambda _: self.pending.pop(game, None))

    async def _confirm(self, record):
        import asyncio
        # The outbox survives the presentation timeout. Late grants arrive by normal sync.
        for delay in (0.1, 0.2, 0.3, 0.4, 0.5, 0.5, 0.6, 0.8, 1, 2, 4):
            await asyncio.sleep(delay)
            try:
                if await asyncio.to_thread(self.friend, record):
                    return
            except (TypeError, KeyError, ValueError, AttributeError, IndexError, OSError):
                return

    def friend(self, record):
        game = record['match_id']
        if self.account not in (record['p1'], record['p2']):
            return False
        seat = 'p1' if record['p1'] == self.account else 'p2'
        if not self.transport.acquire(blocking=False):
            return False
        try:
            code, reply = self.send(dict(op='w4.4', account=self.account, profile=self.profile,
                                         action='friend', args=dict(game=game)))
        finally:
            self.transport.release()
        if code != 200 or reply.get('account') != self.account or reply.get('profile') != self.profile:
            return False
        row = reply['result']['receipt']
        expected = dict(winner=record['winner'], reason=record['reason'], score=[record['a'],record['b']])
        if (not row or row.get('game') != game or row.get('profile') != self.profile
                or row.get('mode') != 'friend' or row.get('seat') != seat or row.get('result') != expected):
            return False
        data = outcome(row)
        with self.lock:
            self.revision = max(self.revision, row['revision'])
            self.matches['friend/' + game] = data
            while len(self.matches) > 8:
                self.matches.pop(next(iter(self.matches)))
        return True

    def __call__(self, body):
        if body == dict(op='w4.4', account=self.account, profile=self.profile,
                        action='friend_revision', args={}):
            with self.lock:
                return 200, dict(account=self.account, profile=self.profile, result=self.revision)
        with self.transport:
            code, reply = self.send(body)
        if code == 200 and body.get('action') == 'sync':
            # Presentation must never break the queue's acknowledgement.
            try:
                self.remember(body, reply)
            except (TypeError, KeyError, ValueError, AttributeError, IndexError):
                pass
        return code, reply

    def remember(self, body, reply):
        if reply['profile'] != self.profile or reply['account'] != self.account:
            return
        for event, response in zip(body['args']['events'], reply['result']['responses'], strict=True):
            if event['action'] != 'casual' or response.get('status') != 'settled':
                continue
            row = response['receipt']
            if (row['profile'] != self.profile or row['mode'] != 'casual' or row['game'] != event['id']
                    or any(row['result'][k] != event[k] for k in ('winner', 'score', 'reason'))):
                continue
            display = outcome(row)
            with self.lock:
                self.matches[row['game']] = display
                while len(self.matches) > 8:
                    self.matches.pop(next(iter(self.matches)))

    def read(self, request):
        from uuid import UUID, uuid5
        import re
        name = request.get('report')
        if (isinstance(name, str) and name.startswith('friend/') and
                request == dict(op='w472.result', report=name)):
            with self.lock:
                data = self.matches.get(name)
                return dict(data, account=self.account, report=name) if data else {}
        if (set(request) != {'op', 'report'} or request['op'] != 'w472.result' or
                not isinstance(name, str) or not re.fullmatch(r'[0-9]{8}-[0-9]{6}--?[0-9]{1,10}\.json', name)):
            return {}
        game = str(uuid5(UUID(self.profile), 'casual-record/' + name))
        with self.lock:
            data = self.matches.get(game)
            return dict(data, account=self.account, report=name) if data else {}
