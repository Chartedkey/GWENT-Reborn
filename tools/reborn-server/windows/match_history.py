"""Read-only W4.7.4 projection. Never settle or recalculate an old match."""
import json

from store import get_profile

PAGE_SIZE = 20

# A Friend match exists independently of W4. Its W4 settlement, if any, is
# additional detail only. The Casual bridge always sends the human as p1.
# Join on both the game and the selected profile, never on a display name.
_GAMES = """
WITH games AS (
    SELECT 'friend' AS mode, m.match_id, m.origin_id, m.status,
           x.nickname AS p1, y.nickname AS p2, CASE WHEN m.p1=:uid THEN 1 ELSE 2 END AS side,
           d.received, d.seconds, d.f1, d.f2,
           CASE WHEN m.status='agreed' THEN
               (SELECT payload FROM receipt r WHERE r.match_id=m.match_id AND r.origin_id=m.origin_id LIMIT 1)
           END AS outcome, l.result AS grant_record
    FROM match m JOIN profile x ON x.id=m.p1 JOIN profile y ON y.id=m.p2
    LEFT JOIN friend_v1 d ON d.match_id=m.match_id
    LEFT JOIN w4_game g ON g.id=d.match_id AND g.mode='friend' AND g.p1=m.p1 AND g.p2=m.p2
    LEFT JOIN w4_ledger l ON l.profile_id=:uid AND l.operation='match/' || g.id
    WHERE m.p1=:uid OR m.p2=:uid
    UNION ALL
    SELECT 'casual', g.id, NULL, 'agreed', x.nickname, 'Бот', 1,
           g.finished, NULL, NULL, NULL, json_extract(l.result,'$.result'), l.result
    FROM w4_ledger l JOIN w4_game g ON g.id=substr(l.operation,7)
    JOIN profile x ON x.id=g.p1
    WHERE l.profile_id=:uid AND l.operation GLOB 'match/*'
          AND g.mode='casual' AND g.p1=:uid AND g.p2 IS NULL
)
"""
# The counters include all pages. Old rows without a trustworthy timestamp
# and disputed results stay visible but do not determine win rates.
_TOTALS = """
SELECT mode, status, received IS NULL AS archived, side,
       json_extract(outcome,'$.winner') AS winner, count(*) AS n,
       count(grant_record) AS credited,
       sum(json_extract(grant_record,'$.credited')) AS xp,
       sum(json_extract(grant_record,'$.end') - json_extract(grant_record,'$.start')) AS crowns
FROM games GROUP BY mode, status, archived, side, winner
"""
_ROWS = """
SELECT * FROM games WHERE :mode='all' OR mode=:mode
ORDER BY received DESC, match_id DESC, mode
LIMIT :limit OFFSET :offset
"""


def _totals(db, uid):
    counts = {mode: dict(total=0, wins=0, losses=0, draws=0, pending=0, conflicted=0,
                         aborted=0, archived=0, credited=0, xp=0, crowns=0)
              for mode in ('casual', 'friend')}
    for r in db.execute(_GAMES + _TOTALS, dict(uid=uid)):
        values = counts[r['mode']]
        values['total'] += r['n']
        if r['status'] != 'agreed':
            values[r['status']] += r['n']
        elif r['archived'] or not r['winner']:
            values['archived'] += r['n']
        else:
            field = 'draws' if r['winner']=='draw' else 'wins' if r['winner']=='p'+str(r['side']) else 'losses'
            values[field] += r['n']
            for name in ('credited', 'xp', 'crowns'):
                values[name] += r[name] or 0
    counts['all'] = {key: counts['casual'][key] + counts['friend'][key] for key in counts['friend']}
    return counts


def _entry(row):
    item = dict(row)
    outcome = item.pop('outcome')
    if outcome:
        result = json.loads(outcome)
        item.update(winner=result['winner'], reason=result['reason'],
                    rounds=result['score' if item['mode']=='casual' else 'rounds'])
    record = item.pop('grant_record')
    if record:
        receipt = json.loads(record)
        # Expose only credited amounts. Keep internal quest and card instance IDs private.
        goods = {}
        for grant in receipt['grants']:
            for key, amount in grant['goods'].items():
                if key == 'definition':
                    key, amount = ('premium' if amount % 100 else 'cards'), 1
                elif key not in ('Gold', 'Scraps', 'Powder', 'kegs'):
                    continue
                goods[key] = goods.get(key, 0) + amount
        item.update(xp=receipt['credited'], crowns=receipt['end']-receipt['start'], goods=goods)
    return item


def history(db, uid, mode='all', page=None):
    """Plain history ID keeps the CLI list response. Panel pages are one-based."""
    if mode not in ('all', 'casual', 'friend') or (page is not None and (type(page) is not int or page < 1)):
        raise ValueError('Invalid history filter')
    db.execute('BEGIN')
    get_profile(db, uid)
    if page is None:
        return [_entry(r) for r in db.execute(_GAMES + _ROWS, dict(uid=uid, mode=mode, limit=-1, offset=0))]
    totals = _totals(db, uid)
    pages = max(1, (totals[mode]['total'] + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, pages)
    args = dict(uid=uid, mode=mode, limit=PAGE_SIZE, offset=(page-1)*PAGE_SIZE)
    return dict(totals=totals, page=page, pages=pages,
                items=[_entry(r) for r in db.execute(_GAMES + _ROWS, args)])
