"""Transactional replay of a synthetic device's pending work. No network listener."""
from collections import Counter
from hashlib import sha256
from datetime import datetime
import json
from uuid import uuid4

import matches
import quests
import rewards
from economy import _inventory, _opening
from kegs import DECK_CARDS as CARDS
from progression import _record, verified_owner
from profile_contract import encode, number, parse, shape, text, require
from store import Conflict, uuid_text


def deck(data, key):
    number(key, 1)
    return next((d for d in data["decks"] if d["id"] == key), None)


def edit(data, key, name, instances, *, draft=False):
    """Edit a deck within its faction. Only instance references may change."""
    text(name)
    current = deck(data, key)
    if (not name.strip() or current is None or type(instances) is not list
            or not (1 if draft else 26) <= len(instances) <= 41):
        raise ValueError("Invalid deck")
    owned, _ = _inventory(data)
    if any(number(ref, 1) not in owned for ref in instances) or len(set(instances)) != len(instances):
        raise ValueError("Unknown or repeated instance")
    templates = [owned[ref] // 100 for ref in instances]
    leader = CARDS[templates[0]]
    old = CARDS[owned[current["user_cards"][0]["id"]] // 100] if current["user_cards"] else leader
    tiers = Counter(CARDS[t].tier for t in templates)
    if (leader.tier != 1 or old.faction != leader.faction or tiers[1] != 1
            or tiers[4] > 6 or tiers[8] > 4
            or any(CARDS[t].faction not in (1, leader.faction) or n > CARDS[t].limit
                   for t, n in Counter(templates).items())):
        raise ValueError("Invalid composition")
    current["name"] = name
    current["user_cards"] = [dict(id=ref, card_definition=None, state="New") for ref in instances]



# These settings travel beside the v1 snapshot so pre-W4.8 clients can still
# download it. The same ledger transaction covers both settings and collection.
FACTIONS = {2: 'Monster', 4: 'Nilfgaard', 8: 'NorthernKingdom', 16: 'Scoiatael', 32: 'Skellige'}


def preferences(db, uid):
    row = db.execute("""SELECT result FROM w4_ledger WHERE profile_id=?
                        AND operation LIKE 'preferences/%' ORDER BY revision DESC LIMIT 1""",
                     (uid,)).fetchone()
    return parse(row[0]) if row else {}


def roster_stamp(data):
    return sha256(json.dumps(data["decks"], sort_keys=True).encode()).hexdigest()


def playable(data, selected):
    if not selected or not 26 <= len(selected["user_cards"]) <= 41:
        return False
    try:
        verify = dict(data, decks=[selected.copy()])
        edit(verify, selected["id"], selected["name"], [c["id"] for c in selected["user_cards"]])
        return True
    except (ValueError, KeyError, IndexError):
        return False


def manage(data, prefs, player, update):
    """Apply a non-spending edit on a queue copy or in the server transaction."""
    kind = update["kind"]
    if kind == "equip":
        from appearance import choose
        choose(prefs, update)
        return
    if kind == "seen":
        shape(update, ("kind", "ids"))
        ids = update["ids"]
        require(type(ids) is list and 0 < len(ids) <= 100000)
        requested = {number(i, 1) for i in ids}
        require(len(requested) == len(ids))
        for card in data["cards"]:
            if card["id"] in requested:
                card["state"] = "Seen"
                requested.remove(card["id"])
        require(not requested)
        return
    if kind in ("favourite_card_id", "favourite_faction"):
        shape(update, ("kind", "value"))
        value = update["value"]
        if kind == "favourite_card_id":
            require(number(value, 1) in _inventory(data)[0].values())
        else:
            require(value in (*FACTIONS.values(), "Neutral"))
        prefs[kind] = value
        return

    require(update["before"] == roster_stamp(data))
    decks = data["decks"]
    key = number(update["key"], 1)
    target = deck(data, key)
    if kind == "delete":
        shape(update, ("kind", "before", "key"))
        require(target is not None)
        prefs["last_deck"] = max(key, prefs.get("last_deck", 0))
        decks.remove(target)
        if target["is_current"]:
            replacement = next((d for d in decks if playable(data, d)), None)
            for d in decks:
                d["is_current"] = d is replacement
        return

    shape(update, ("kind", "before", "key", "name", "faction", "instances", "active"))
    require(kind in ("create", "edit") and type(update["active"]) is bool)
    ids = update["instances"]
    require(type(ids) is list and len(ids) <= 41)
    faction = update["faction"]
    if ids:
        template = _inventory(data)[0].get(number(ids[0], 1), 0) // 100
        require(template in CARDS and CARDS[template].tier == 1)
        require(FACTIONS.get(CARDS[template].faction) == faction)
    else:
        require(faction in (*FACTIONS.values(), "Neutral"))
    if kind == "create":
        require(len(decks) < 256 and key == next_deck(data, prefs))
        target = dict(id=key, faction=faction, is_current=False,
                      user_id=player, user_cards=[])
        decks.append(target)
        prefs["last_deck"] = key
    else:
        require(target is not None and (target["faction"] == faction or
                (not target["user_cards"] and target["faction"] == "Neutral")))
        target["faction"] = faction
    if ids:
        edit(data, key, update["name"], ids, draft=True)
    else:
        require(not target["user_cards"])
        text(update["name"])
        require(update["name"].strip())
        target["name"] = update["name"]
    if len(ids) < 26:
        require(not update["active"])
        target["is_current"] = False
    elif update["active"] or not any(d["is_current"] for d in decks):
        for d in decks:
            d["is_current"] = d is target


def next_deck(data, prefs):
    return max([prefs.get("last_deck", 0)] + [d["id"] for d in data["decks"]]) + 1


def snapshot(db, uid):
    return parse(db.execute("SELECT payload FROM profile_state_v1 WHERE profile_id=?",
                            (uid,)).fetchone()[0])


FIELDS = {"manage": ("update",), "casual": ("score", "winner", "reason", "eligible"),
          "replace": ("quest",), "deck": ("key", "before", "name", "instances")}


def apply(db, owner, cmd, at, zone, reset):
    installation, player, uid = owner
    action = cmd["action"]
    if action not in FIELDS:
        raise ValueError("Not available offline")
    shape(cmd, ("id", "action", "at", "day") + FIELDS[action])
    instant = datetime.fromisoformat(cmd["at"])
    if (quests.stamp(instant) != cmd["at"] or cmd["at"] > quests.stamp(at)
            or rewards.game_day(instant, zone, reset) != cmd["day"]):
        raise Conflict("Unconfirmed calendar or future result")
    if action == "casual":
        goals = cmd["eligible"]
        if type(goals) is not list or len(goals) > 3:
            raise ValueError("Invalid objective references")
        for goal in goals:
            uuid_text(goal)
        if db.execute("SELECT 1 FROM w4_game WHERE id=?", (cmd["id"],)).fetchone():
            raise Conflict("Game ID already registered")
        matches._register(db, cmd["id"], mode="casual", p1=uid, finished=instant,
                          zone=zone, p2=None, reset=reset)
        return matches._submit(db, *owner, game=cmd["id"], score=cmd["score"],
                               winner=cmd["winner"], reason=cmd["reason"], eligible=goals)
    head = verified_owner(db, *owner)
    data = snapshot(db, uid)
    prefs = None
    if action == "manage":
        prefs = preferences(db, uid)
        require(type(cmd["update"]) is dict and "kind" in cmd["update"])
        if cmd["update"]["kind"] not in (
                "seen", "equip", "favourite_card_id", "favourite_faction") and _opening(db, uid, head):
            return dict(status="conflict")
        try:
            manage(data, prefs, player, cmd["update"])
            encode(data, player)
        except (ValueError, KeyError, TypeError, IndexError):
            return dict(status="conflict")
    elif action == "replace":
        packet = quests.load(db, uid, cmd["day"])
        if not quests.replace(packet, uuid_text(cmd["quest"]), cmd["at"]):
            return dict(status="conflict", accepted=packet and packet["replaced"])
        quests.save(db, uid, packet)
    else:
        current = deck(data, cmd["key"])
        if not current or not current["user_cards"] or current != cmd["before"] or _opening(db, uid, head):
            return dict(status="conflict", server=current)
        try:
            edit(data, cmd["key"], cmd["name"], cmd["instances"])
            encode(data, player)
        except ValueError:
            return dict(status="conflict", server=current)
    response = dict(status="accepted", revision=head + 1)
    if prefs is not None and prefs != preferences(db, uid):
        _record(db, uid, player, head, "preferences/" + cmd["id"], data, prefs)
    else:
        _record(db, uid, player, head, "offline/" + cmd["id"], data, response)
    return response


def exchange(lab, installation, player, profile, events, *, at, zone, reset, reserve, with_head=False):
    owner = installation, player, profile
    with lab.transaction() as db:
        if not verified_owner(db, *owner):
            raise Conflict("Select a starter deck first")
        responses = []
        for cmd in events:
            key = profile, uuid_text(cmd["id"])
            raw = json.dumps(cmd, sort_keys=True, allow_nan=False)
            old = db.execute("SELECT command,response FROM w4_inbox WHERE profile_id=? AND id=?",
                             key).fetchone()
            if old:
                if raw != old[0]:
                    raise Conflict("Offline ID reused with different data")
                response = parse(old[1])
            else:
                response = apply(db, owner, cmd, at, zone, reset)
                db.execute("INSERT INTO w4_inbox VALUES (?,?,?,?)",
                           (*key, raw, json.dumps(response)))
            responses.append(response)
        # Refill only after replay. No retroactive quests for an expired cache.
        before = db.total_changes
        days = quests.schedule(db, profile, at, zone, reset, reserve)
        # A restore predating new assignments must trip the external checkpoint
        # even when those assignments have not yet produced a reward.
        if db.total_changes > before:
            head = verified_owner(db, *owner)
            _record(db, profile, player, head, "schedule/" + str(uuid4()), snapshot(db, profile),
                    dict(first=days[0]["day"], last=days[-1]["day"]))
        crowns = {p["day"]: matches._crowns(db, profile, p["day"]) for p in days}
        result = dict(data=snapshot(db, profile), collection48=preferences(db, profile), days=days, crowns=crowns, responses=responses)
        if with_head:
            result["revision"] = verified_owner(db, *owner)
        return result
