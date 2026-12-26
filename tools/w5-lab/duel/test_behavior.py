import unittest
import tempfile
from unittest.mock import patch
from pathlib import Path
from fractions import Fraction
from itertools import product

from behavior import plan, orders
from trace_report import exact, check_round, worker_stats, streams
from patterns import compare, relative


class BehaviorTests(unittest.TestCase):
    def test_round_robin(self):
        with patch.object(Path, "glob", lambda self, pattern: [self / pattern.rstrip("*")]):
            games = list(plan())
        self.assertEqual(len(games), 96)
        self.assertEqual(sum(m["P1"]["Deck"] == m["P2"]["Deck"] for m in games), 48)
        self.assertEqual(len(set(orders)), 4)
        for k in range(0, 96, 4):
            chunk = games[k : k + 4]
            self.assertEqual(len({(g["Seed"], g["P1"]["Deck"], g["P2"]["Deck"]) for g in chunk}), 1)
            self.assertEqual(len({(g["First"], g["P1"]["Tier"]) for g in chunk}), 4)

    def test_flip_with_zero_and_repeated_values(self):
        self.assertEqual(exact([0] * 24), 1)
        self.assertEqual(exact([0, 4, 0, -2, 3, 0, 4, -3, 4, -2, 2, 0]), Fraction(1312, 4096))
        v = [3, 0, -1, 2, 2, -1]
        hits = sum(
            abs(sum(a * b for a, b in zip(v, s))) >= abs(sum(v))
            for s in product([-1, 1], repeat=len(v))
        )
        self.assertEqual(exact(v), Fraction(hits, 2 ** len(v)))

    def test_automatic_end_and_first_action(self):
        s = dict(r=3, p1=dict(hand=0, leader=0, score=64), p2=dict(hand=0, leader=0, score=63))
        events = [
            ("DECISION", dict(request="PlayCard", choice="card", state=s, seat="P1")),
            ("PASS", dict(seat="P2", automatic=True, state=s)),
            ("PASS", dict(seat="P1", automatic=True, state=s)),
            ("END", dict(state=s, scores=[64, 63])),
        ]
        result = check_round(3, events, [64, 63])
        self.assertEqual(
            (result["winner"], result["first_action_pass"], result["auto1"]), ("P1", 0, 1)
        )
        with self.assertRaises(AssertionError):
            check_round(3, events[0:2] + events[3:], [64, 63])
        with self.assertRaises(AssertionError):
            check_round(3, events, [65, 63])
        events[1][1]["automatic"] = False
        with self.assertRaises(AssertionError):
            check_round(3, events, [64, 63])

    def test_distinguish_hand_and_available_leader(self):
        r = dict(end_p1_hand="4", end_p2_hand="3", end_p1_leader="0", end_p2_leader="1")
        self.assertEqual(compare(r, "end", "P2", False), -1)
        self.assertEqual(compare(r, "end", "P2", True), 0)
        self.assertEqual(relative("P1", "draw"), "draw")
        self.assertEqual(relative("draw", "P2"), "tied")

    def test_worker_accounting(self):
        ds = [
            {"source": s}
            for s in [
                "workers 4/4/4 3000 ms",
                "workers 3/3/4 50 ms",
                "pass-to-win",
                "local: timeout",
            ]
        ]
        self.assertEqual(
            worker_stats(ds, 4),
            dict(workers=4, worker_replies=2, full_replies=1, partial_replies=1),
        )
        with self.assertRaises(AssertionError):
            worker_stats(ds, 1)

    def test_driver_warnings_are_per_game(self):
        with tempfile.TemporaryDirectory() as tmp:
            stem = str(Path(tmp) / "sample")
            Path(stem + ".log").write_text(
                "Card: Seltkirk Id: 2 but there was no request for it\n"
                "MATCH {}\n"
                "already in Execution Stack\n"
                "MATCH {}\n"
            )
            a, b = list(streams(stem))
            self.assertEqual(a[1]["warnings"], {"no_request": 1, "seltkirk": 1})
            self.assertEqual(b[1]["warnings"], {"in_stack": 1})
