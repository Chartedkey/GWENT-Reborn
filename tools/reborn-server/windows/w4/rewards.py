"""Pure W4 calculations and grants on a private candidate snapshot."""
from bisect import bisect_right
from datetime import time, timedelta, timezone

from economy import _add, _change
from kegs import CARDS, POOLS, basic_rarity
from progression import Reconcile

XP = tuple(50 * (level - 1) * (level + 6) for level in range(1, 101))
SMALL = (2, 4, 8, 10, 12, 14, 16, 22, 26, 30, 34, 38)
# Historical estimates in the lab only, pending confirmation.
MAJOR = {6: ("Gold", 100), 18: ("Gold", 75), 42: ("Gold", 50), 66: ("Powder", 50)}
THRESHOLDS = tuple(sorted((*SMALL, *MAJOR)))
GOLD_FRAME = tuple(t for t, spec in CARDS.items() if spec.tier == 8)
DEFAULT_RESET = time(4)


def game_day(finished, zone, reset=DEFAULT_RESET):
    """Use a server-supplied instant and server wall time, never the delivery clock."""
    if finished.utcoffset() is None or zone is None or reset.tzinfo is not None:
        raise ValueError("Expected aware instant, server zone and local reset time")
    local = finished.astimezone(timezone.utc).astimezone(zone)
    return (local.date() - timedelta(days=int(local.time() < reset))).isoformat()


def progress(total):
    if type(total) is not int or not 0 <= total <= XP[-1]:
        raise ValueError("Invalid lifetime XP")
    level = bisect_right(XP, total)
    earned = total - XP[level - 1]
    width = XP[level] - XP[level - 1] if level < 100 else 0
    return dict(level=level, experience=total, into=earned, width=width,
                filled_cells=earned * 5 // width if width else 5)


def validate(score, winner, reason, *, friend_report=False):
    if (type(score) not in (tuple, list) or len(score) != 2 or
            any(type(n) is not int or not 0 <= n <= 2 for n in score)):
        raise ValueError("Invalid score")
    a, b = score
    if reason == "completed":
        expected = "draw" if a == b else "p1" if a > b else "p2"
        if winner != expected or (a == b == 0) or (a != b and max(score) != 2):
            raise ValueError("Inconsistent final result")
    elif reason == "conceded":
        # Legacy multiplayer clients can report the awarded final score. Only
        # accept this for history when the declared winner alone has two.
        if friend_report and ((winner == "p1" and a == 2 and b < 2) or
                              (winner == "p2" and b == 2 and a < 2)):
            return
        if winner not in ("p1", "p2") or max(score) >= 2:
            raise ValueError("Expected actual score before surrender")
    elif reason not in ("disconnect", "aborted") or winner is not None:
        raise ValueError("Invalid reason or winner")


def preview(total, crowns, *, mode, seat, score, winner, reason):
    """No draws, database access or mutation. Only settle confirmed results."""
    validate(score, winner, reason)
    if mode not in ("casual", "friend", "practice") or seat not in ("p1", "p2"):
        raise ValueError("Invalid mode or participant")
    if type(crowns) is not int or not 0 <= crowns <= 66:
        raise ValueError("Invalid crown total")
    before = progress(total)
    points = score[0 if seat == "p1" else 1]
    if mode == "practice" or reason in ("aborted", "disconnect") or not any(score):
        points = xp = 0
    elif reason == "conceded":
        # Lab assumption: no completion bonus on either side of a surrender.
        xp = points * 25 + (50 if winner == seat else 0)
    else:
        xp = 25 + points * 25 + (50 if winner == seat else 30 if winner == "draw" else 0)
    after = progress(min(XP[-1], total + xp))
    end = min(crowns + points, 66)
    return dict(before=before, after=after, raw_xp=xp, credited=after["experience"] - total,
                start=crowns, end=end, levels=list(range(before["level"] + 1, after["level"] + 1)),
                thresholds=[n for n in THRESHOLDS if crowns < n <= end])


def level_award(level):
    if type(level) is not int or not 2 <= level <= 100:
        raise ValueError("Expected level 2..100")
    if level in (3, 10):
        return {}  # UI milestones only
    if level == 100:
        return {"Powder": 400, "kegs": 10}
    if level % 10 == 0:
        return {"gold_card": 1}
    factor = 1 + level // 20
    if level == 2 or level % 10 == 5:
        return {"kegs": factor}
    if (level == 7 or (level > 10 and level % 10 in (3, 8))):
        return {"Powder": factor * 25}
    ore = level in (4, 8) if level < 10 else level % 10 in (1, 4, 7)
    return {"Gold" if ore else "Scraps": factor * 50}


def crown_award(threshold, rng):
    if threshold in MAJOR:
        name, amount = MAJOR[threshold]
        return {name: amount}
    if threshold not in SMALL:
        raise ValueError("Unknown threshold")
    roll = rng.randrange(100)
    if roll < 35:
        return {"Gold": 15}
    if roll < 70:
        return {"Scraps": 15}
    if roll < 90:
        return {"Powder": 15}
    return {"random_card": 1}


def _grant(data, rewards, rng):
    goods = {}
    for kind, amount in rewards.items():
        if kind in ("gold_card", "random_card"):
            pool = GOLD_FRAME if kind == "gold_card" else POOLS[basic_rarity(rng)]
            template = rng.choice(pool)
            fid = template * 100 + int(rng.randrange(1000) < 25)
            goods.update(definition=fid, instance=_add(data, fid))
        elif kind == "kegs":
            inventory = data["inventory"]
            inventory["1"] = inventory.get("1", 0) + amount
            goods[kind] = amount
        else:
            _change(data, kind, amount)
            goods[kind] = amount
    return goods


def apply(data, plan, rng):
    if any(data[k] != plan["before"][k] for k in ("experience", "level", "filled_cells")):
        raise Reconcile("XP projection disagrees with snapshot")
    for key in ("experience", "level", "filled_cells"):
        data[key] = plan["after"][key]
    grants = []
    for level in plan["levels"]:
        reward = level_award(level)
        if reward:
            grants.append(dict(level=level, goods=_grant(data, reward, rng)))
    for n in plan["thresholds"]:
        grants.append(dict(crowns=n, goods=_grant(data, crown_award(n, rng), rng)))
    return grants
