"""One server calendar per profile. All changes run in the caller's transaction."""
from datetime import date, datetime, timedelta, timezone
from solo_draws import drawing
from solo_draws import quest_id

import rewards
from economy import _change
from profile_contract import parse
from progression import Reconcile
import json

# Lab targets, not a reconstruction of CDPR weights. A slot never duplicates
# another slot's condition even after a replacement.
SLOTS = (("easy", 40, 2, 1), ("normal", 40, 4, 2), ("hard", 60, 6, 3))


def stamp(instant):
    if instant.utcoffset() is None:
        raise ValueError("An aware timestamp is required")
    return instant.astimezone(timezone.utc).isoformat(timespec="microseconds")


def create(day, issued, start, end):
    active, spare = [], []
    rng = drawing()
    for difficulty, ore, matches, wins in SLOTS:
        pair = [dict(id=str(quest_id()), difficulty=difficulty, ore=ore, kind=kind,
                     target=target, progress=0) for kind, target in (("play", matches), ("win", wins))]
        rng.shuffle(pair)
        active.append(pair[0])
        spare.append(pair[1])
    return dict(day=day, start=start, end=end, issued=max(issued, start), active=active,
                spare=spare, replaced=None)


def schedule(db, uid, at, zone, reset, reserve):
    if type(reserve) is not int or not 1 <= reserve <= 30:
        raise ValueError("Expected 1..30 future days")
    today = date.fromisoformat(rewards.game_day(at, zone, reset))
    issued = stamp(at)
    days = []
    for index in range(reserve + 1):
        day = today + timedelta(days=index)
        start = stamp(datetime.combine(day, reset, zone))
        end = stamp(datetime.combine(day + timedelta(days=1), reset, zone))
        key = day.isoformat()
        packet = load(db, uid, key)
        if packet is None:
            packet = create(key, issued, start, end)
            db.execute("INSERT INTO w4_schedule VALUES (?,?,?)", (uid, key, json.dumps(packet)))
        if (packet["start"], packet["end"]) != (start, end):
            raise Reconcile("Resolve calendar change before replacing issued days")
        days.append(packet)
    return days


def load(db, uid, day):
    row = db.execute("SELECT packet FROM w4_schedule WHERE profile_id=? AND day=?",
                     (uid, day)).fetchone()
    return parse(row[0]) if row else None


def save(db, uid, packet):
    db.execute("UPDATE w4_schedule SET packet=? WHERE profile_id=? AND day=?",
               (json.dumps(packet), uid, packet["day"]))


def valid(packet, instant):
    return packet is not None and packet["issued"] <= instant < packet["end"]


def replace(packet, quest, instant):
    if not valid(packet, instant) or packet["replaced"] is not None:
        return False
    for i, current in enumerate(packet["active"]):
        if current["id"] == quest and current["progress"] < current["target"]:
            packet["replaced"] = dict(at=instant, old=current, slot=i)
            packet["active"][i] = packet["spare"][i]
            packet["spare"][i] = None
            return True
    return False


def advance(packet, instant, won, eligible=None):
    """The same routine projects offline changes and computes authoritative progress.
    Only current objectives visible at match finish may advance. Replaced ones expire.
    """
    if not valid(packet, instant):
        return []
    completed = []
    for slot, goal in enumerate(packet["active"]):
        if eligible is not None and goal["id"] not in eligible:
            continue
        swap = packet["replaced"]
        if swap and swap["slot"] == slot and instant < swap["at"]:
            continue
        if goal["progress"] == goal["target"] or (goal["kind"] == "win" and not won):
            continue
        goal["progress"] += 1
        if goal["progress"] == goal["target"]:
            completed.append((slot, goal))
    return completed


def credit(db, uid, match, won, data, eligible):
    packet = load(db, uid, match["day"])
    instant = stamp(datetime.fromisoformat(match["finished"]))
    if not valid(packet, instant):
        return []
    grants = []
    for slot, goal in advance(packet, instant, won, eligible):
        db.execute("INSERT INTO w4_grant VALUES (?,?,?,?)",
                   (uid, "quest/" + packet["day"], slot, match["id"]))
        _change(data, "Gold", goal["ore"])
        grants.append(dict(quest=goal["id"], goods={"Gold": goal["ore"]}))
    save(db, uid, packet)
    return grants
