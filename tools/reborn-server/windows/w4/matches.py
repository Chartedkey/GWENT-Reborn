"""Server-owned match identities and atomic settlement in the disposable W4 lab."""
from copy import deepcopy
from datetime import timezone
import json
from random import SystemRandom

import rewards
import quests
from economy import _add, _opening
from kegs import awarded
from progression import _record, _verified_head, verified_owner, Reconcile
from profile_contract import encode, parse
from store import Conflict, get_profile, uuid_text


def register(lab, game, *, mode, p1, finished, zone, p2=None, reset=rewards.DEFAULT_RESET):
    """Trusted server only. Freeze the end instant and game day before any reports."""
    with lab.transaction() as db:
        return _register(db, game, mode=mode, p1=p1, finished=finished, zone=zone, p2=p2, reset=reset)


def _register(db, game, *, mode, p1, finished, zone, p2, reset):
    uuid_text(game)
    if mode not in ("casual", "friend", "practice") or (mode == "friend") != (p2 is not None):
        raise ValueError("Invalid mode or number of players")
    if p1 == p2:
        raise ValueError("Expected distinct profiles")
    day = rewards.game_day(finished, zone, reset)
    instant = finished.astimezone(timezone.utc).isoformat()
    binding = (game, mode, p1, p2, instant, day)
    existing = db.execute("SELECT * FROM w4_game WHERE id=?", (game,)).fetchone()
    if existing:
        # Even a new server time zone/reset setting cannot move an existing game.
        if tuple(existing)[:-1] != binding[:-1]:
            raise Conflict("Match identity reused")
        return existing["day"]
    for uid in (p1, p2):
        if uid is not None:
            player = get_profile(db, uid)["local_id"]
            if not _verified_head(db, uid, player):
                raise Conflict("Starter selection required")
    db.execute("INSERT INTO w4_game VALUES (?,?,?,?,?,?)", binding)
    return day


def _crowns(db, profile, day):
    # Each credited receipt contains the new total for its own day. This also
    # handles late confirmation for a previous day after today's first match.
    row = db.execute("""SELECT l.result FROM w4_game g JOIN w4_ledger l
                        ON l.operation='match/' || g.id
                        WHERE l.profile_id=? AND g.day=?
                        ORDER BY l.revision DESC LIMIT 1""", (profile, day)).fetchone()
    return parse(row[0])["end"] if row else 0


def daily(lab, installation, player, profile, *, at, zone, reset=rewards.DEFAULT_RESET):
    day = rewards.game_day(at, zone, reset)
    with lab.transaction() as db:
        verified_owner(db, installation, player, profile)
        return dict(day=day, crowns=_crowns(db, profile, day))


def _credit(db, match, seat, uid, head, result, eligible):
    player = get_profile(db, uid)["local_id"]
    row = db.execute("SELECT payload FROM profile_state_v1 WHERE profile_id=?", (uid,)).fetchone()
    data = parse(row[0])
    plan = rewards.preview(data["experience"], _crowns(db, uid, match["day"]),
                           mode=match["mode"], seat=seat, **result)
    for period, marks in (("lifetime", plan["levels"]), (match["day"], plan["thresholds"])):
        db.executemany("INSERT INTO w4_grant VALUES (?,?,?,?)",
                       [(uid, period, mark, match["id"]) for mark in marks])
    grants = rewards.apply(data, plan, SystemRandom())
    grants.extend(quests.credit(db, uid, match, result["winner"] == seat, data, eligible))
    # Rewards can arrive during an open keg. Preserve capacity for every possible pick.
    opening = _opening(db, uid, head)
    if opening:
        for index in range(3):
            candidate = deepcopy(data)
            for fid in awarded(opening["offers"], index):
                _add(candidate, fid)
            encode(candidate, player)
    receipt = dict(profile=uid, game=match["id"], mode=match["mode"], day=match["day"],
                   finished=match["finished"], revision=head + 1, seat=seat,
                   result=result, grants=grants, **plan)
    _record(db, uid, player, head, "match/" + match["id"], data, receipt)
    return receipt


def submit(lab, installation, player, profile, *, game, score, winner,
           reason="completed", faction=None, seconds=None):
    """One participant's report in fixed seat order. Casual uses the lab's bot result.

    Only the caller's receipt is returned. A disconnect is provisional, while
    cancellation is final. No API in this module is a network endpoint.
    """
    with lab.transaction() as db:
        return _submit(db, installation, player, profile, game=game, score=score,
                       winner=winner, reason=reason, faction=faction, seconds=seconds)


def _submit(db, installation, player, profile, *, game, score, winner,
            reason, faction=None, seconds=None, eligible=None):
    if (faction is not None and (type(faction) is not str or len(faction) > 64)
            or seconds is not None and (type(seconds) is not int or not 0 <= seconds < 2**31)):
        raise ValueError("Invalid secondary metadata")
    verified_owner(db, installation, player, profile)
    match = db.execute("SELECT * FROM w4_game WHERE id=?", (uuid_text(game),)).fetchone()
    if not match or profile not in (match["p1"], match["p2"]):
        raise Conflict("Unknown game or participant")
    rewards.validate(score, winner, reason, friend_report=match["mode"] == "friend")
    outcome = json.dumps(dict(score=list(score), winner=winner, reason=reason), sort_keys=True)
    metadata = json.dumps([faction, seconds])
    people = {s: match[s] for s in ("p1", "p2") if match[s] is not None}
    heads = {uid: _verified_head(db, uid, get_profile(db, uid)["local_id"])
             for uid in people.values()}
    if not all(heads.values()):
        raise Reconcile("Missing participant snapshot")
    db.execute("""INSERT INTO w4_report VALUES (?,?,?,?)
                  ON CONFLICT DO NOTHING""", (game, profile, outcome, metadata))
    rows = db.execute("SELECT * FROM w4_report WHERE game=?", (game,)).fetchall()
    final = [r for r in rows if parse(r["result"])["reason"] != "disconnect"]
    variants = {r["result"] for r in final}
    # Faction refers to a reporter's own faction. Different opponents normally
    # have different factions. Compare duration across both reports.
    warnings = []
    if len({parse(r["details"])[1] for r in final} - {None}) > 1:
        warnings.append("duration")
    for uid in people.values():
        if len({parse(r["details"])[0] for r in final if r["reporter"] == uid} - {None}) > 1:
            warnings.append("faction")
            break
    stored = {r["profile_id"]: parse(r["result"]) for r in db.execute(
        "SELECT profile_id,result FROM w4_ledger WHERE operation=?", ("match/" + game,))}
    if stored and set(stored) != set(people.values()):
        raise Reconcile("Partial settlement")
    receipt = stored.get(profile)
    if len(variants) > 1:
        status = "conflicted"
    elif stored:
        status = "settled"
    elif match["mode"] == "practice":
        status = "excluded"
    elif len({r["reporter"] for r in final}) < len(people):
        status = "pending"
    else:
        result = parse(final[0]["result"])
        # A terminal surrender score does not tell us how many rounds were
        # actually played. Preserve both raw reports and never grant for it.
        final_surrender = result["reason"] == "conceded" and 2 in result["score"]
        if final_surrender or result["reason"] == "aborted" or not any(result["score"]):
            status = "excluded"
        else:
            receipts = {uid: _credit(db, match, seat, uid, heads[uid], result, eligible)
                        for seat, uid in people.items()}
            receipt = receipts[profile]
            status = "settled"
    return dict(status=status, warnings=warnings, receipt=receipt)
