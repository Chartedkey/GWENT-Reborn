"""Read-only W4 data for the game. Never run a draw or grant from a preview."""
from collections import Counter
from math import ceil

import rewards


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
    return entries
