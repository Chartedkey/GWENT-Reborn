"""Server lab tests with disposable databases. No launcher or game required."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch, Mock
from uuid import uuid4

import matches as m
import rewards as r
import economy as e
import progression as w4
from test_economy import session
from test_progression import fresh, inspect, issue
from store import Conflict
from profile_contract import parse

ZONE = timezone(timedelta(hours=3))
END = datetime(2026, 12, 21, 1, tzinfo=timezone.utc)


class Rules(unittest.TestCase):
    def test_all_bands_and_awards(self):
        xp = 0
        totals = Counter()
        gold = []
        for n in range(2, 101):
            xp += 100 * n + 200
            self.assertEqual(r.progress(xp - 1)["level"], n - 1)
            self.assertEqual(r.progress(xp)["level"], n)
            self.assertEqual(r.progress(xp)["into"], 0)
            award = r.level_award(n)
            if "gold_card" in award:
                gold.append(n)
            totals.update(award)
        self.assertEqual(xp, 524700)
        self.assertEqual(gold, list(range(20, 100, 10)))
        self.assertEqual(totals, dict(kegs=41, Gold=4450, Scraps=4450, Powder=1875, gold_card=8))
        for n in (3, 10):
            self.assertFalse(r.level_award(n))
        for n in (1, 101, True):
            with self.assertRaises(ValueError):
                r.level_award(n)

    def test_preview_and_every_threshold(self):
        for mode in ("friend", "casual"):
            def win(c):
                return r.preview(375, c, mode=mode, seat="p1", score=[2, 0],
                                 winner="p1", reason="completed")
            check = win(4)
            self.assertEqual(check["levels"], [2])
            self.assertEqual(check["after"], dict(experience=500, level=2, into=100,
                                                  width=500, filled_cells=1))
            self.assertEqual(check["thresholds"], [6])
            counts = []
            for n in range(0, 66, 2):
                counts.extend(win(n)["thresholds"])
            self.assertEqual(counts, [2,4,6,8,10,12,14,16,18,22,26,30,34,38,42,66])
            for n in (5, 17, 41, 65, 66):
                result = win(n)
                self.assertEqual(result["end"], min(n + 2, 66))
                self.assertEqual(result["credited"], 125)
            self.assertFalse(win(66)["thresholds"])
        self.assertEqual(r.game_day(END, ZONE), "2026-12-21")
        self.assertEqual(r.game_day(END, ZONE, time(5)), "2026-12-20")
        with self.assertRaises(ValueError):
            r.game_day(END.replace(tzinfo=None), ZONE)

    def test_exact_draw_intervals(self):
        class Fixed:
            def __init__(self, value):
                self.value = value

            def randrange(self, upper):
                if not 0 <= self.value < upper:
                    raise AssertionError(upper)
                return self.value

        self.assertEqual(Counter(next(iter(r.crown_award(2, Fixed(i)))) for i in range(100)),
                         dict(Gold=35, Scraps=35, Powder=20, random_card=10))
        self.assertEqual(Counter(r.basic_rarity(Fixed(i)) for i in range(1000)),
                         {1:900, 2:80, 4:16, 8:4})
        self.assertEqual([r.crown_award(n, None) for n in (6, 18, 42, 66)],
                         [{"Gold":100}, {"Gold":75}, {"Gold":50}, {"Powder":50}])

    def test_invalid_outcomes(self):
        for score, winner, reason in [
                ([0, 0], "p1", "completed"), ([1, 2], "p1", "completed"),
                ([True, 1], "draw", "completed"), ([2, 1], "p2", "conceded"),
                ([0, 1], "draw", "conceded"), ([3, 1], "p1", "completed"),
                ([2, 2], "p1", "completed"), ([1, 0], "p1", "disconnect")]:
            with self.assertRaises(ValueError):
                r.validate(score, winner, reason)


class Matches(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lab, self.a, self.b = fresh(Path(tmp.name).resolve() / "data")
        for p in (self.a, self.b):
            issue(self.lab, p)

    def register(self, mode="casual", end=END, key=None, reset=time(4)):
        game = key or str(uuid4())
        m.register(self.lab, game, mode=mode, p1=self.a["id"], zone=ZONE, finished=end,
                   p2=self.b["id"] if mode == "friend" else None, reset=reset)
        return game

    def send(self, game, p=None, score=(2, 0), winner="p1", reason="completed", **kw):
        return m.submit(*session(self.lab, p or self.a), game=game,
                        score=score, winner=winner, reason=reason, **kw)

    def daily(self, at=END, p=None):
        return m.daily(*session(self.lab, p or self.a), at=at, zone=ZONE)["crowns"]

    def data(self, p=None):
        return parse(inspect(self.lab, p or self.a)[0]["payload"])

    def seed(self, xp):
        state = self.data()
        view = r.progress(xp)
        for k in ("experience", "filled_cells", "level"):
            state[k] = view[k]
        with self.lab.transaction() as db:
            rev = w4._verified_head(db, self.a["id"], 42)
            w4._record(db, self.a["id"], 42, rev, "seed/" + str(xp), state, {})

    def test_six_matches_and_first_keg(self):
        for _ in range(3):
            self.send(self.register())
            self.send(self.register(), score=(0, 2), winner="p2")
        data = self.data()
        self.assertEqual((data["experience"], data["level"], data["inventory"]["1"]), (450, 2, 4))
        self.assertEqual(self.daily(), 6)
        self.assertGreaterEqual(data["currencies"][0]["amount"], 100)
        self.assertEqual(self.data(self.b)["experience"], 0)

    def test_friend_pending_secondary_disagreement_replay_and_late_conflict(self):
        game = self.register("friend")
        self.assertEqual(self.send(game, score=(2, 1), seconds=50, faction="A")["status"], "pending")
        self.assertEqual(self.daily(), 0)
        self.assertEqual(self.send(game, score=(2, 1), faction="B")["warnings"], ["faction"])
        second = self.send(game, self.b, score=(2, 1), seconds=51)
        self.assertEqual(second["warnings"], ["duration", "faction"])
        self.assertEqual(second["receipt"]["credited"], 50)
        self.assertEqual(self.send(game, score=(2, 1))["receipt"]["credited"], 125)
        before = [inspect(self.lab, p) for p in (self.a, self.b)]
        self.lab = w4.Lab(self.lab.database, self.lab.witness)
        with patch("rewards.crown_award", side_effect=AssertionError):
            self.assertEqual(self.send(game, self.b, score=(2, 1), seconds=51), second)
            late = self.send(game)
            self.assertEqual(late["status"], "conflicted")
            self.assertEqual(late["receipt"]["credited"], 125)
        self.assertEqual(before, [inspect(self.lab, p) for p in (self.a, self.b)])

    def test_dispute_before_grant(self):
        game = self.register("friend")
        self.send(game)
        self.assertEqual(self.send(game, self.b, score=(0, 2), winner="p2")["status"], "conflicted")
        self.assertEqual(self.send(game, self.b)["status"], "conflicted")
        self.assertEqual([self.data(p)["experience"] for p in (self.a, self.b)], [0, 0])

    def test_disconnect_cancel_practice_draw_and_surrender(self):
        self.assertEqual(self.send(self.register("practice"))["status"], "excluded")
        self.assertEqual(self.send(self.register(), score=(0,0), reason="conceded")["status"], "excluded")
        self.assertEqual(self.send(self.register(), score=(0,1), winner=None, reason="aborted")["status"], "excluded")
        game = self.register()
        self.assertEqual(self.send(game, score=(0,1), winner=None, reason="disconnect")["status"], "pending")
        self.assertEqual(inspect(self.lab, self.a)[0]["revision"], 1)
        draw = self.send(game, score=(2,2), winner="draw")
        self.assertEqual(draw["receipt"]["credited"], 105)
        game = self.register("friend")
        for p in (self.a, self.b):
            self.send(game, p, score=(0,1), reason="conceded")
        self.assertEqual(self.data()["experience"], 155)
        self.assertEqual(self.data(self.b)["experience"], 25)
        self.assertEqual((self.daily(), self.daily(p=self.b)), (2,1))

    def test_day_frozen_late_friend_and_shared_limit(self):
        old = END - timedelta(seconds=1)
        game = self.register("friend", old)
        self.send(game)
        self.send(self.register())
        self.register("friend", old, game, time(3))
        self.send(game, self.b)
        self.assertEqual((self.daily(old), self.daily()), (2,2))
        self.send(self.register("friend"), self.b)
        current = self.register("friend")
        self.send(current)
        self.send(current, self.b)
        self.assertEqual(self.daily(), 4)
        self.assertEqual(self.daily(END + timedelta(days=2)), 0)

    def test_binding_and_wrong_session(self):
        game = self.register()
        with self.assertRaises(Conflict):
            self.register("practice", key=game)
        with self.assertRaises(Conflict):
            self.register(end=END + timedelta(seconds=1), key=game)
        with self.assertRaises(Conflict):
            self.send(game, self.b)
        with self.assertRaises(ValueError):
            self.send(game, {**self.a, "installation_id":self.b["installation_id"]})

    def test_racing_confirmation(self):
        game = self.register("friend")
        self.send(game)
        with ThreadPoolExecutor(4) as pool:
            receipts = list(pool.map(lambda _: self.send(game, self.b), range(6)))
        self.assertTrue(all(x == receipts[0] for x in receipts))
        self.assertEqual([inspect(self.lab, p)[0]["revision"] for p in (self.a, self.b)], [2,2])

    def test_two_party_rollback_and_retry(self):
        game = self.register("friend")
        self.send(game)
        before = [inspect(self.lab, p) for p in (self.a, self.b)]
        real = m._record
        def fail_second(db, uid, *args):
            if uid == self.b["id"]:
                raise sqlite3.OperationalError("simulated failure")
            real(db, uid, *args)
        with patch("matches._record", fail_second), self.assertRaises(sqlite3.OperationalError):
            self.send(game, self.b)
        self.assertEqual(before, [inspect(self.lab, p) for p in (self.a, self.b)])
        self.assertEqual(self.send(game, self.b)["status"], "settled")
        self.assertEqual(self.daily(), 2)

    def test_combined_threshold_and_level(self):
        for _ in range(2):
            self.send(self.register())
        self.seed(375)
        receipt = self.send(self.register())["receipt"]
        self.assertEqual(receipt["grants"], [dict(level=2,goods={"kegs":1}),
                                             dict(crowns=6,goods={"Gold":100})])
        self.assertEqual(receipt["after"]["into"], 100)

    def test_cap_rollback_and_no_repeat(self):
        self.seed(524699)
        before = inspect(self.lab, self.a)
        game = self.register()
        original = m._record
        def fail(*args):
            original(*args)
            raise sqlite3.OperationalError("before commit")
        with patch("matches._record", fail), self.assertRaises(sqlite3.OperationalError):
            self.send(game)
        self.assertEqual(before, inspect(self.lab, self.a))
        with patch("rewards.crown_award", return_value={"Scraps":15}):
            receipt = self.send(game)["receipt"]
            self.assertEqual(receipt["credited"], 1)
            self.assertEqual(self.send(game)["receipt"], receipt)
            self.assertEqual(self.send(self.register())["receipt"]["credited"], 0)
        data = self.data()
        self.assertEqual((data["level"], data["filled_cells"], data["inventory"]["1"]), (100,5,13))
        self.assertEqual(data["currencies"][2]["amount"], 400)
        self.assertEqual(self.daily(), 4)

    def test_gold_and_small_cards_during_pending_choice(self):
        self.seed(24699)
        args = session(self.lab, self.a)
        opening = e.execute(*args, request=str(uuid4()), base=2, action="open")
        game = self.register()
        rng = Mock()
        rng.choice.side_effect = lambda pool: pool[0]
        rng.randrange.side_effect = [24, 90, 996, 25]
        with patch("matches.SystemRandom", return_value=rng):
            receipt = self.send(game)["receipt"]
            self.assertEqual(self.send(game)["receipt"], receipt)
        cards = [c["card_definition"] for c in self.data()["cards"][-2:]]
        self.assertTrue(cards[0]["premium"])
        self.assertEqual(r.CARDS[cards[0]["card_template_id"]].tier, 8)
        self.assertFalse(cards[1]["premium"])
        self.assertEqual(cards[1]["rarity"], 8)
        self.assertEqual(e.pending(*args), opening)
        e.execute(*args, request=str(uuid4()), base=4, action="choose",
                  index=1, opening=opening["opening"])
        self.assertIsNone(e.pending(*args))

    def test_restore_keeps_receipt_and_blocks_older_database(self):
        from backups import snapshot, restore
        root = self.lab.database.parent.parent
        old = snapshot(self.lab.database, root / "old", END.date(), manual=True)
        game = self.register()
        answer = self.send(game)
        saved = snapshot(self.lab.database, root / "latest", END.date(), manual=True)
        restore(saved, root / "latest.db")
        self.lab = w4.Lab(root / "latest.db", self.lab.witness)
        self.assertEqual(self.send(game), answer)
        self.assertEqual(self.daily(), 2)
        restore(old, root / "old.db")
        self.lab = w4.Lab(root / "old.db", self.lab.witness)
        with self.assertRaises(w4.Reconcile):
            self.send(game)

    def test_full_day_end_to_end_and_next_day(self):
        with patch("rewards.crown_award", wraps=r.crown_award) as draw:
            for _ in range(34):
                self.send(self.register())
            self.assertEqual(self.daily(), 66)
            self.assertEqual(self.data()["experience"], 4250)
            self.assertEqual([x.args[0] for x in draw.call_args_list], list(r.THRESHOLDS))
            tomorrow = END + timedelta(days=1)
            self.send(self.register(end=tomorrow))
            self.assertEqual(self.daily(tomorrow), 2)
            self.assertEqual(draw.call_count, 17)
            self.assertEqual(self.daily(), 66)

    def test_opposing_results_concurrently(self):
        from threading import Barrier
        game = self.register("friend")
        gate = Barrier(2, timeout=5)
        def both(participant):
            gate.wait()
            return self.send(game, participant)["status"]
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(both, (self.a, self.b))), ["pending", "settled"])
        self.assertEqual((self.data()["experience"], self.data(self.b)["experience"]), (125, 25))
