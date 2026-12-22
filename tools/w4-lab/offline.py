"""Disposable launcher emulator. Only sync needs a lab session."""
from contextlib import closing, contextmanager
from copy import deepcopy
from datetime import date, datetime, time, timezone, timedelta
import json
import sqlite3
from uuid import uuid4
from zoneinfo import ZoneInfo

import delivery
import quests
import rewards
from profile_contract import encode, parse
from store import Conflict, uuid_text


def calendar(zone):
    if isinstance(zone, ZoneInfo):
        return zone.key
    if isinstance(zone, timezone):
        return int(zone.utcoffset(None).total_seconds())
    raise ValueError("Use a named zone or fixed offset")


def clock(state):
    key = state["zone"]
    zone = ZoneInfo(key) if isinstance(key, str) else timezone(timedelta(seconds=key))
    return zone, time.fromisoformat(state["reset"])


def period(state, day, packet):
    if packet:
        return tuple(datetime.fromisoformat(packet[k]).astimezone(timezone.utc) for k in ("start", "end"))
    zone, reset = clock(state)
    first = date.fromisoformat(day)
    return tuple(datetime.combine(first + timedelta(days=n), reset, zone).astimezone(timezone.utc)
                 for n in (0, 1))


def current(state, at):
    if not state:
        raise Conflict("Initial connection required")
    instant = quests.stamp(at)
    if instant < state["at"]:
        raise Conflict("Check the device clock")
    state["at"] = instant
    day = rewards.game_day(at, *clock(state))
    packet = next((p for p in state["days"] if p["day"] == day and quests.valid(p, instant)), None)
    return instant, day, packet


class Device:
    def __init__(self, path):
        self.path = path

    @contextmanager
    def _transaction(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS cache(id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS seen(game TEXT PRIMARY KEY, report TEXT NOT NULL)")
            row = db.execute("SELECT payload FROM cache WHERE id=1").fetchone()
            state = parse(row[0]) if row else {}
            yield db, state
            db.execute("INSERT OR REPLACE INTO cache VALUES (1,?)", (json.dumps(state),))

    def sync(self, lab, installation, player, profile, *, at, zone, reset=rewards.DEFAULT_RESET,
             reserve=7):
        owner = [installation, player, profile]
        def fetch(events):
            return delivery.exchange(lab, *owner, events, at=at, zone=zone, reset=reset,
                                     reserve=reserve)
        return self.refresh(owner, fetch, at=at, zone=zone, reset=reset)

    def refresh(self, owner, fetch, *, at, zone, reset):
        """Keep the queue intact until the complete server response has been accepted."""
        with self._transaction() as (_, state):
            if state and (owner != state["owner"] or quests.stamp(at) < state["at"]):
                raise Conflict("Wrong cache owner or time regression")
            key = calendar(zone)
            events = state.get("queue", [])
            result = fetch(events)
            responses = result.pop("responses")
            conflicts = state.get("conflicts", [])
            for cmd, reply in zip(events, responses, strict=True):
                if reply["status"] == "conflict":
                    conflicts.append(dict(command=cmd, response=reply))
            state.pop("collection48", None)
            state.update(result, owner=owner, at=quests.stamp(at), zone=key, reset=reset.isoformat(),
                         queue=[], conflicts=conflicts, xp=result["data"]["experience"])
            return responses

    def view(self, at):
        with self._transaction() as (_, state):
            _, day, packet = current(state, at)
            return dict(day=day, period=period(state, day, packet), needs_connection=packet is None, pending=len(state["queue"]),
                        goals=packet["active"] if packet else [], conflicts=state["conflicts"],
                        can_replace=bool(packet and not packet["replaced"] and
                                         any(q["progress"] < q["target"] for q in packet["active"])),
                        preview_xp=state["xp"], preview_crowns=state["crowns"].get(day, 0),
                        data=state["data"], collection48=state.get("collection48"))

    def play(self, game, *, finished, score, winner, reason="completed"):
        """Only local Casual. Save one final report and a non-spendable preview."""
        uuid_text(game)
        rewards.validate(score, winner, reason)
        report = json.dumps([quests.stamp(finished), score, winner, reason])
        with self._transaction() as (db, state):
            old = db.execute("SELECT report FROM seen WHERE game=?", (game,)).fetchone()
            if old:
                if old[0] != report:
                    raise Conflict("Mismatched local game ID")
                return False
            instant, day, packet = current(state, finished)
            plan = rewards.preview(state["xp"], state["crowns"].get(day, 0), mode="casual",
                                   seat="p1", score=score, winner=winner, reason=reason)
            state["xp"] = plan["after"]["experience"]
            state["crowns"][day] = plan["end"]
            if reason not in ("aborted", "disconnect") and any(score):
                quests.advance(packet, instant, winner == "p1")
            eligible = [q["id"] for q in packet["active"]] if packet else []
            state["queue"].append(dict(id=game, action="casual", at=instant, day=day,
                                       score=list(score), winner=winner, reason=reason, eligible=eligible))
            db.execute("INSERT INTO seen VALUES (?,?)", (game, report))
            return True

    def replace(self, quest, *, at):
        with self._transaction() as (_, state):
            instant, day, packet = current(state, at)
            if not quests.replace(packet, uuid_text(quest), instant):
                raise Conflict("Replacement unavailable")
            state["queue"].append(dict(id=str(uuid4()), action="replace", at=instant,
                                       day=day, quest=quest))

    def manage(self, update, *, at):
        with self._transaction() as (_, state):
            instant, day, _ = current(state, at)
            if "collection48" not in state:
                raise Conflict("Update Reborn Server first")
            delivery.manage(state["data"], state["collection48"], state["owner"][1], update)
            encode(state["data"], state["owner"][1])
            state["queue"].append(dict(id=str(uuid4()), action="manage", at=instant,
                                       day=day, update=update))

    def edit(self, key, name, instances, *, at):
        with self._transaction() as (_, state):
            instant, day, _ = current(state, at)
            data = state["data"]
            before = deepcopy(delivery.deck(data, key))
            delivery.edit(data, key, name, instances)
            encode(data, state["owner"][1])
            state["queue"].append(dict(id=str(uuid4()), action="deck", at=instant, day=day,
                                       key=key, name=name, instances=instances, before=before))
