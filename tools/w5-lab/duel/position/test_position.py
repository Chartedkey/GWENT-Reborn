import unittest
from collections import Counter

import audit537
from report537 import delta, pairs, share, verify
from series537 import lane

from slots537 import ambiguous


def sample():
    out = []
    for i, c in enumerate(lane(0)):
        imp = "P2" if c["P1"]["Tier"] == "hard" else "P1"
        for arm in ("stock", "reserve"):
            out.append(
                dict(
                    position=str(i),
                    seed=str(c["Seed"]),
                    opener=c["First"],
                    impossible=imp,
                    deck1=c["P1"]["Deck"],
                    deck2=c["P2"]["Deck"],
                    variant=arm,
                    scores="8:8 0:0",
                    outcome="0",
                    r1="0",
                    r3_hand="",
                    first="",
                    hand_gap="",
                    lead="",
                    request="",
                    r2_hand="0",
                    decisions="2",
                    my_decisions="1",
                    my_simulations="40",
                    simulations="60",
                    my_ms="2",
                    cpu_ms="4",
                    calls="0",
                    shifted="0",
                    fallbacks="0",
                    unfinished="0",
                )
            )
    return out


def trace(slot, who="P1"):
    return (
        dict(seed=1, p1="impossible", p2="hard", opener="P1", deck1=1, deck2=2, rounds="2:0 2:1"),
        [],
        [
            dict(
                choice="card x",
                slot=slot,
                round=1,
                request="PlayCard",
                seat=who,
                state={},
                index=2,
                seed=10,
            )
        ],
    )


class Tests(unittest.TestCase):
    def test_schedule(self):
        for a, b in zip(lane(0), lane(1), strict=True):
            self.assertEqual(a | dict(Experimental=not a["Experimental"]), b)
        self.assertEqual(Counter(c["Experimental"] for c in lane(0)), {True: 24, False: 24})
        p = pairs(sample())
        self.assertEqual(len(p), 48)
        self.assertEqual(share(p, 0), 50)

    def test_sign(self):
        self.assertEqual(delta((dict(outcome="-1"), dict(outcome="1"))), 2)

    def test_missing(self):
        with self.assertRaises(AssertionError):
            pairs(sample()[:-2])

    def test_duplicate(self):
        with self.assertRaises(AssertionError):
            pairs(sample() + sample()[:1])

    def test_outcome(self):
        with self.assertRaises(AssertionError):
            verify(sample()[0] | {"outcome": "1"})

    def test_limits(self):
        for k in ("my_simulations", "simulations", "fallbacks", "unfinished"):
            x = sample()[0]
            with self.assertRaises(AssertionError):
                verify(x | {k: str(int(x[k]) + 1)})

    def test_mismatch(self):
        rows = sample()
        rows[0]["deck2"] = "other"
        with self.assertRaises(AssertionError):
            pairs(rows)

    def test_slot(self):
        a, b = trace("Melee"), trace("Siege")
        self.assertTrue(ambiguous(a, b))
        self.assertEqual(audit537.first(a, b), 0)
        self.assertIsNone(audit537.first(a, a))

    def test_wrong_side(self):
        with self.assertRaises(AssertionError):
            audit537.first(trace("Melee", "P2"), trace("Siege", "P2"))

    def test_state(self):
        a, b = trace("Melee"), trace("Siege")
        b[2][0]["state"] = {"r": 1}
        with self.assertRaises(AssertionError):
            audit537.first(a, b)

    def test_followup(self):
        from follow537 import follow

        a, b = list(follow(0)), list(follow(1))
        self.assertEqual(len(a), 16)
        self.assertEqual({c["Seed"] for c in a}, set(range(9601, 9609)))
        for x, y in zip(a, b, strict=True):
            self.assertEqual(x[x["First"]]["Tier"], "hard")
            self.assertEqual(x | {"Experimental": not x["Experimental"]}, y)
