"""Translate today's linked W4 schedule into the game's quest service DTOs."""
from datetime import timezone
from uuid import UUID

from quests import SLOTS

KIND = 'daily_quest'
# Six definitions shared by the /rewards and /quest_definitions catalogues.
SPECS = {(difficulty, kind): (47301 + slot*2 + index, target, ore)
         for slot, (difficulty, ore, matches, wins) in enumerate(SLOTS)
         for index, (kind, target) in enumerate((('play', matches), ('win', wins)))}


def objective(kind, target):
    return {'type': 'finish_game', 'value': target, 'required': True, 'global': False,
            'filters': {'player_results': ['win']} if kind == 'win' else {}}


def definitions():
    return [dict(group_id=0, id=key, name=f'Daily {kind} {target}', type=KIND,
                 date_from='2018-01-01T00:00:00Z', date_to=None,
                 objective_definitions=[objective(kind, target)])
            for (_, kind), (key, target, _) in SPECS.items()]


def assignments(uid, view):
    """IDs fit in 53 bits. Bit 52 identifies the replacement in the current set.
    Match and replacement commands always use the full private UUID.
    """
    start = view['period'][0].astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    result = {}
    for slot, goal in enumerate(view['goals']):
        kind, value = goal['kind'], goal['progress']
        key, target, ore = SPECS[goal['difficulty'], kind]
        if (target, ore) != (goal['target'], goal['ore']) or not 0 <= value <= target:
            raise ValueError('Unexpected daily goal')
        # Keep the W4 range disjoint from native Arena IDs.
        number = (1 << 51) | (UUID(goal['id']).int & ((1 << 51)-1))
        if slot == view.get('replaced_slot'):
            number |= 1 << 52
        if number in result:
            raise ValueError('Ambiguous quest ID')
        obj = dict(current_value=value, current_percentage=value * 100 // target,
                   quest_objective_definition=dict(objective(kind, target), id=key))
        result[number] = dict(id=number, user_id=int(uid), date_created=start, date_modified=start,
            state='complete' if value == target else 'active', quest_definition=dict(id=key, type=KIND),
            user_quest_objectives=[obj], global_quest_objectives=[])
    return result


def merged(existing, previous, rows):
    """The game merges downloads. Retire yesterday even at the end of the offline reserve."""
    items = [*existing, *rows.values()]
    start = next(iter(rows.values()))['date_created'] if rows else None
    for key, old in previous.items():
        if key not in rows and old['date_created'] != start:
            items.append(dict(old, state='expired'))
    return items
