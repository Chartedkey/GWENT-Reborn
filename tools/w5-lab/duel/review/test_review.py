import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from paired import ahead, selected
from results import check_point, evidence, outcome
from timed import verify_warm


def move(i, choice):
    return dict(
        seat="P1",
        request="PlayCard",
        index=i,
        seed=i + 3,
        round=1,
        state={"r": 1},
        simulations=20,
        tie=None,
        choice=choice,
    )


def first(g):
    return dict(game=g, r="1", auto1="0", pass1="P2", pass1_p1_score="4", pass1_p2_score="5")


class ReviewTest(unittest.TestCase):
    def test_select_lead(self):
        r = first("a")
        self.assertTrue(ahead(r))
        for change in (dict(auto1="1"), dict(r="2"), dict(pass1="P1"), dict(pass1_p1_score="5")):
            self.assertFalse(ahead(r | change))

    def test_avoid_pseudoreplication(self):
        cases = [
            dict(Seed=s, First=p, P1={"Tier": t})
            for s in range(24)
            for p, t in [("P1", "hard"), ("P2", "hard"), ("P2", "impossible"), ("P1", "impossible")]
        ]
        rows = [
            first(f"{d['Seed']}-{d['First']}-{d['P1']['Tier']}") for d in cases if d["Seed"] != 9
        ]
        picked = list(selected(rows, cases))
        self.assertEqual(len(picked), 23)
        self.assertEqual([x["First"] for x in picked[:4]], ["P1", "P2", "P2", "P1"])
        self.assertEqual(len(set(x["Seed"] for x in picked)), 23)

    def test_replay(self):
        before = [move(0, "a"), move(1, "pass")]
        after = [move(0, "a"), move(1, "b")]
        pt = before[1] | {"alt": "b"}
        self.assertEqual(check_point(before, after, pt), 1)
        for i, k, v in [
            (0, "seed", 17),
            (0, "choice", "x"),
            (1, "state", {}),
            (1, "choice", "pass"),
            (1, "simulations", 1),
        ]:
            changed = after.copy()
            changed[i] = changed[i] | {k: v}
            with self.assertRaises(AssertionError):
                check_point(before, changed, pt)

    def test_perspective(self):
        self.assertEqual([outcome(w, "P2") for w in ["P1", "P2", "draw"]], [-1, 1, 0])

    def test_warm(self):
        lines = [
            "DECISION "
            + json.dumps(dict(seat=s, request=r, source="workers 1/1/1 30 ms", fallback=False))
            for r in ("Mulligan", "PlayCard")
            for s in ("P1", "P2")
        ]
        for n in range(5):
            with patch.object(Path, "read_text", return_value="\n".join(["READY {}"] + lines[:n])):
                if n == 4:
                    self.assertEqual(verify_warm("test"), (4, 0))
                else:
                    with self.assertRaises(AssertionError):
                        verify_warm("test")

    def test_queue(self):
        with tempfile.TemporaryDirectory() as d:
            name = d + "/run"

            def check(delivered):
                stats = dict(queued=5, expired=1, delivered=delivered, abandoned=1)
                Path(name + ".log").write_text(
                    "PHASE play search\nQUEUE " + json.dumps(stats) + "\nMATCH {}\nMATCH {}\n"
                )
                return list(evidence(name))

            games = check(3)
            self.assertEqual(games[0][1]["play search"], 1)
            self.assertIsNone(games[1][3])
            self.assertFalse(games[1][1])
            with self.assertRaises(AssertionError):
                check(2)
