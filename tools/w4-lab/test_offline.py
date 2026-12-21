"""Acceptance scenarios for isolated, durable client/server replay."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import delivery
import matches
from offline import Device
import quests
from profile_contract import parse
from store import Conflict
from test_economy import session
from test_progression import fresh, inspect, issue

ZONE = timezone(timedelta(hours=3))
LAST = datetime(2026, 12, 21, 3, 50, tzinfo=ZONE)
RESET = LAST.replace(hour=4, minute=0)
TEN = RESET.replace(hour=10)
OPTIONS = dict(zone=ZONE, reset=time(4), reserve=7)


def uid():
    return str(uuid4())


def numbers(data):
    return [c["id"] for c in data["decks"][0]["user_cards"]]


class Offline(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.lab, self.a, self.b = fresh(self.root / "server")
        issue(self.lab, self.a)
        self.args = session(self.lab, self.a)
        self.path = self.root / "device.sqlite3"
        self.device = Device(self.path)
        self.sync()

    def sync(self, at=LAST, device=None, reserve=7):
        return (device or self.device).sync(*self.args, at=at, zone=ZONE, reserve=reserve)

    def win(self, at=TEN, game=None):
        return self.device.play(game or uid(), finished=at, winner="p1", score=(2, 0))

    def test_calendar_refill_and_one_set_per_day(self):
        for reserve in (7, 30):
            self.sync(reserve=reserve)
            with self.lab.transaction() as db:
                rows = db.execute("SELECT packet FROM w4_schedule ORDER BY day").fetchall()
                self.assertEqual(len(rows), reserve + 1)
                ids = set()
                for row in rows:
                    packet = parse(row[0])
                    for group in ("active", "spare"):
                        self.assertEqual([q["difficulty"] for q in packet[group]],
                                         ["easy", "normal", "hard"])
                        ids.update(q["id"] for q in packet[group])
                self.assertEqual(len(ids), 6 * (reserve + 1))
        self.assertFalse(self.device.view(LAST + timedelta(days=30))["needs_connection"])
        with self.assertRaises(ValueError):
            self.sync(LAST + timedelta(days=30), reserve=31)

    def test_power_off_at_0350_restart_at_ten(self):
        self.win(LAST)
        old = self.device.view(LAST)
        self.device = Device(self.path)
        morning = self.device.view(TEN)
        self.assertEqual(morning["day"], "2026-12-21")
        self.assertEqual(len(morning["goals"]), 3)
        self.assertTrue(all(g["progress"] == 0 for g in morning["goals"]))
        self.assertFalse({g["id"] for g in old["goals"]} & {g["id"] for g in morning["goals"]})
        self.assertEqual(morning["preview_crowns"], 0)
        self.assertEqual(self.sync(TEN)[0]["receipt"]["day"], "2026-12-20")
        self.assertEqual(morning["goals"], self.device.view(TEN)["goals"])

    def test_last_day_expires_and_casual_still_works(self):
        expired = RESET + timedelta(days=7)
        self.assertFalse(self.device.view(expired - timedelta(seconds=1))["needs_connection"])
        self.assertTrue(self.device.view(expired)["needs_connection"])
        self.win(expired)
        self.device = Device(self.path)
        self.assertEqual(self.device.view(expired)["pending"], 1)
        self.assertEqual(self.sync(expired)[0]["receipt"]["end"], 2)
        view = self.device.view(expired)
        self.assertFalse(view["needs_connection"])
        self.assertEqual(view["data"]["experience"], 125)
        self.assertEqual([q["progress"] for q in view["goals"]], [0, 0, 0])
        self.assertEqual(self.sync(expired), [])

    def test_finish_instant_in_server_zone_and_distinct_daily_totals(self):
        self.win(LAST)
        self.win(RESET.astimezone(timezone.utc))
        results = self.sync(TEN)
        self.assertEqual([r["receipt"]["day"] for r in results], ["2026-12-20", "2026-12-21"])
        self.assertEqual([r["receipt"]["end"] for r in results], [2, 2])

    def test_preview_not_spendable_once_only_and_lost_ack(self):
        before = self.device.view(TEN)["data"]
        game = uid()
        self.win(game=game)
        self.assertFalse(self.win(game=game))
        for _ in range(6):
            self.win()
        view = self.device.view(TEN)
        self.assertEqual(view["data"], before)
        self.assertEqual(view["preview_xp"], 875)
        self.assertEqual(view["preview_crowns"], 14)
        self.assertTrue(all(g["progress"] == g["target"] for g in view["goals"]))
        with self.assertRaises(Conflict):
            self.device.replace(view["goals"][0]["id"], at=TEN)
        exchange = delivery.exchange

        def lost(*args, **kwargs):
            self.original = exchange(*args, **kwargs)["responses"]
            raise ConnectionError

        with patch.object(delivery, "exchange", lost), self.assertRaises(ConnectionError):
            self.sync(TEN)
        self.device = Device(self.path)
        self.assertEqual(self.device.view(TEN)["pending"], 7)
        confirmed = inspect(self.lab, self.a)
        result = self.sync(TEN)
        self.assertEqual(result, self.original)
        self.assertEqual(inspect(self.lab, self.a), confirmed)
        amounts = [g["goods"]["Gold"] for r in result for g in r["receipt"]["grants"] if "quest" in g]
        self.assertEqual(sorted(amounts), [40, 40, 60])
        self.assertEqual(self.device.view(TEN)["data"]["experience"], 875)
        self.assertFalse(self.win(game=game))
        self.assertEqual(self.sync(TEN), [])

    def test_one_replacement_replayed_twice_keeps_other_progress(self):
        self.win()
        old = self.device.view(TEN)["goals"]
        self.device.replace(old[2]["id"], at=TEN)
        goals = Device(self.path).view(TEN)["goals"]
        self.assertEqual(goals[:2], old[:2])
        self.assertEqual(goals[2]["difficulty"], old[2]["difficulty"])
        self.assertEqual(goals[2]["progress"], 0)
        self.assertNotEqual(goals[2]["id"], old[2]["id"])
        with self.device._transaction() as (_, state):
            state["queue"].append(state["queue"][-1])
        replies = self.sync(TEN)
        self.assertEqual(replies[1], replies[2])
        self.assertEqual(self.device.view(TEN)["goals"], goals)
        with self.assertRaises(Conflict):
            self.device.replace(goals[1]["id"], at=TEN)
        self.assertTrue(self.device.view(TEN + timedelta(days=1))["can_replace"])

    def test_concurrent_replacements_both_reports_survive(self):
        devices = [self.device, Device(self.root / "two.sqlite3")]
        self.sync(device=devices[1])
        for i, device in enumerate(devices):
            device.replace(device.view(TEN)["goals"][i]["id"], at=TEN)
        with ThreadPoolExecutor(2) as pool:
            replies = list(pool.map(lambda d: self.sync(TEN, d)[0]["status"], devices))
        self.assertEqual(sorted(replies), ["accepted", "conflict"])
        self.assertEqual(devices[0].view(TEN)["goals"], devices[1].view(TEN)["goals"])
        self.assertEqual(len(devices[replies.index("conflict")].view(TEN)["conflicts"]), 1)
        with self.lab.transaction() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM w4_inbox").fetchone()[0], 2)

    def test_late_match_does_not_progress_unseen_replacement(self):
        two = Device(self.root / "two.sqlite3")
        self.sync(device=two)
        self.win()
        old = two.view(TEN)["goals"]
        two.replace(old[1]["id"], at=TEN)
        self.sync(TEN, two)
        self.sync(TEN)
        self.assertEqual([g["progress"] for g in self.device.view(TEN)["goals"]], [1, 0, 1])

    def test_offline_deck_edits_and_conflict_preservation(self):
        two = Device(self.root / "two.sqlite3")
        self.sync(device=two)
        before = self.device.view(TEN)["data"]
        refs = numbers(before)
        for bad in (refs[:-1] + [99999999], refs[:-1] + [refs[1]], refs[1:]):
            with self.assertRaises(ValueError):
                self.device.edit(1, "bad", bad, at=TEN)
        changed = refs[:1] + refs[1:][::-1]
        self.device.edit(1, "first", changed, at=TEN)
        two.edit(1, "other", refs, at=TEN)
        self.device = Device(self.path)
        self.assertEqual(numbers(self.device.view(TEN)["data"]), changed)
        self.assertEqual(self.sync(TEN)[0]["status"], "accepted")
        self.assertEqual(self.sync(TEN, two)[0]["status"], "conflict")
        view = two.view(TEN)
        self.assertEqual(numbers(view["data"]), changed)
        self.assertEqual(view["data"]["cards"], before["cards"])
        conflict = view["conflicts"][0]
        self.assertEqual(conflict["command"]["name"], "other")
        self.assertEqual(conflict["response"]["server"]["name"], "first")

    def test_practice_and_disconnected_results_do_not_count(self):
        game = uid()
        matches.register(self.lab, game, mode="practice", p1=self.a["id"], finished=TEN, zone=ZONE)
        self.assertEqual(matches.submit(*self.args, game=game, score=(2, 0), winner="p1")["status"],
                         "excluded")
        for reason in ("aborted", "disconnect"):
            self.device.play(uid(), finished=TEN, score=(1, 0), winner=None, reason=reason)
        self.device.play(uid(), finished=TEN, score=(0, 0), winner="p2", reason="conceded")
        self.assertEqual(self.device.view(TEN)["preview_xp"], 0)
        self.sync(TEN)
        view = self.device.view(TEN)
        self.assertEqual(view["data"]["experience"], 0)
        self.assertEqual([g["progress"] for g in view["goals"]], [0, 0, 0])

    def test_friend_and_casual_share_goals_and_three_completions_in_one_result(self):
        issue(self.lab, self.b)
        other = session(self.lab, self.b)
        second = Device(self.root / "friend.sqlite3")
        second.sync(*other, at=LAST, zone=ZONE)
        # Controlled near-completion fixture to exercise simultaneous grants.
        with self.lab.transaction() as db:
            packet = quests.load(db, self.a["id"], "2026-12-21")
            for g in packet["active"]:
                g["progress"] = g["target"] - 1
            quests.save(db, self.a["id"], packet)
        game = uid()
        matches.register(self.lab, game, mode="friend", p1=self.a["id"], p2=self.b["id"],
                         finished=TEN, zone=ZONE)
        report = dict(game=game, score=(2, 1), winner="p1")
        self.assertEqual(matches.submit(*other, **report)["status"], "pending")
        result = matches.submit(*self.args, **report)
        self.assertEqual(len([g for g in result["receipt"]["grants"] if "quest" in g]), 3)
        self.assertEqual(matches.submit(*self.args, **report), result)
        second.sync(*other, at=TEN, zone=ZONE)
        for g in second.view(TEN)["goals"]:
            self.assertEqual(g["progress"], int(g["kind"] == "play"))
        self.sync(TEN)
        self.win()
        next_game = self.sync(TEN)[0]["receipt"]
        self.assertEqual(next_game["end"], 4)
        self.assertFalse(any("quest" in g for g in next_game["grants"]))

    def test_reject_spending_wrong_session_and_clock(self):
        before = inspect(self.lab, self.a)
        for action in ("buy", "craft", "mill", "open", "open_premium", "grant_premium"):
            with self.assertRaises(ValueError):
                delivery.exchange(*self.args, [dict(id=uid(), action=action)], at=TEN, **OPTIONS)
        with self.assertRaises(Conflict):
            self.device.sync(*session(self.lab, self.b), at=TEN, zone=ZONE)
        with self.assertRaises(ValueError):
            self.win(TEN.replace(tzinfo=None))
        self.win()
        with self.assertRaises(Conflict):
            self.sync(LAST)
        with self.device._transaction() as (_, state):
            with self.assertRaises(Conflict):
                delivery.exchange(*self.args, state["queue"], at=LAST, **OPTIONS)
        self.assertEqual(before, inspect(self.lab, self.a))
        self.assertEqual(self.device.view(TEN)["pending"], 1)

    def test_rollback_entire_batch_before_retry_and_reject_modified_id(self):
        self.win()
        self.win()
        before = inspect(self.lab, self.a)
        with patch.object(quests, "schedule", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.sync(TEN)
        self.assertEqual(before, inspect(self.lab, self.a))
        with self.lab.transaction() as db:
            for table in ("w4_game", "w4_grant", "w4_inbox"):
                self.assertEqual(db.execute("SELECT COUNT(*) FROM " + table).fetchone()[0], 0)
            packet = quests.load(db, self.a["id"], "2026-12-21")
            self.assertTrue(all(g["progress"] == 0 for g in packet["active"]))
        with self.device._transaction() as (_, state):
            cmd = dict(state["queue"][0], score=[2, 1])
        self.assertEqual(len(self.sync(TEN)), 2)
        with self.assertRaises(Conflict):
            delivery.exchange(*self.args, [cmd], at=TEN, **OPTIONS)
        self.assertEqual(matches.daily(*self.args, at=TEN, zone=ZONE)["crowns"], 4)
