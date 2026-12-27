import unittest
from collections import Counter
from unittest.mock import patch

import analyze536
import series536
from report536 import cautious, delta, paired


def make(variant, seat="P1", outcome=1):
    return {
        "position": 0,
        "sample": 0,
        "opener": "P2",
        "deck1": "A",
        "deck2": "B",
        "seed": 9401,
        "impossible": seat,
        "variant": variant,
        "trigger": "1",
        "lead": 10,
        "hand_gap": 1,
        "prior": 32,
        "pass_visits": 21,
        "play_visits": 10,
        "outcome": outcome,
        "decisions": 100,
        "simulations": 3000,
        "impossible_simulations": 2000,
        "impossible_decisions": 50,
        "scores": "5:4 4:8 9:4" if outcome == 1 else "4:5 4:8",
    }


class StrategyTests(unittest.TestCase):
    def test_cautious(self):
        for trigger, gap, expect in [
            ("0", "", False),
            ("1", "-1", False),
            ("1", "0", True),
            ("1", "1", True),
        ]:
            p = tuple(dict(make(v), trigger=trigger, hand_gap=gap) for v in ("stock", "play"))
            self.assertEqual(cautious(p), expect)

    def test_positions(self):
        def fake(seed, first, hard, x, y, limit):
            return {"seed": seed, "first": first, "hard": hard, "x": x, "y": y, "limit": limit}

        with patch.object(series536, "config", fake):
            rows = list(series536.schedule())
            keys = {(r["seed"], r["first"], r["hard"], r["x"], r["y"]) for r in rows}
            self.assertEqual(len(keys), 64)
            self.assertEqual(sum(r["x"] == r["y"] for r in rows), 16)
            for s, o, t, x, y in keys:
                self.assertIn((s, o, t, y, x), keys)
                self.assertIn((s, 3 - o, t, x, y), keys)
                self.assertIn((s, o, 3 - t, x, y), keys)
            for j, salt in enumerate(series536.salts):
                a, b = [list(series536.lane(l, j, range(64))) for l in [0, 1]]
                self.assertEqual(Counter(g["ContinuePlay"] for g in a), {True: 32, False: 32})
                for x, y in zip(a, b, strict=True):
                    self.assertEqual(x["Salt"], salt)
                    self.assertEqual(x | {"ContinuePlay": not x["ContinuePlay"]}, y)

    def test_reverse_order(self):
        (pair,) = paired([make("play"), make("stock", outcome=-1)])
        self.assertEqual(delta(pair), 2)

    def test_missing_arm(self):
        with self.assertRaises(AssertionError):
            list(paired([make("stock")]))

    def test_duplicate(self):
        with self.assertRaises(AssertionError):
            list(paired([make("stock")] * 2))

    def test_budgets(self):
        for k in ("impossible_simulations", "simulations"):
            with self.assertRaises(AssertionError):
                list(paired([make("play") | {k: make("play")[k] + 1}, make("stock")]))

    def test_mismatch(self):
        for key, val in [
            ("deck2", "C"),
            ("impossible", "P2"),
            ("opener", "P1"),
            ("lead", 12),
            ("outcome", -1),
        ]:
            with self.assertRaises(AssertionError):
                list(paired([make("stock"), make("play") | {key: val}]))

    def test_no_intervention(self):
        with self.assertRaises(AssertionError):
            list(
                paired(
                    [make("stock") | {"trigger": "0"}, make("play", outcome=-1) | {"trigger": "0"}]
                )
            )

    def test_timing_not_part_of_match(self):
        self.assertEqual(
            analyze536.point({"alt": "a", "us": 0.1}), analyze536.point({"alt": "a", "us": 8})
        )

    def test_ineligible(self):
        a = {
            "seed": 1,
            "opener": "P1",
            "deck1": "a",
            "deck2": "b",
            "p1": "hard",
            "p2": "impossible",
        }
        with self.assertRaises(AssertionError):
            analyze536.validate(
                (a, [], [], {"seat": "P1"}, {"ContinuePlay": False, "Salt": 0}),
                (a, [], [], {"seat": "P1"}, {"ContinuePlay": True, "Salt": 0}),
            )
