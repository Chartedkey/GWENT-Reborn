import json
import unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from audit538 import check_point, signature_plays, validate
from catalog538 import inventory
from report538 import pairs, tally, verify
from series538 import lane


def fixture(kind="row"):
    return dict(
        visits=8,
        alternative=2,
        side="P2",
        state=dict(r=1),
        nested=False,
        id1=3,
        id2=4 if kind == "target" else 3,
        card=1,
        otherCard=1,
        before="Melee",
        after="Ranged" if kind == "row" else "Melee",
        pos1=0,
        pos2=1,
        oldKey="a",
        newKey="b",
        seat="P1",
        seed=20,
        index=0,
    )


def decision(variant):
    d = dict(
        seat="P1",
        seed=20,
        index=0,
        request="PlayCard",
        round=1,
        state=dict(r=1),
        choice="b" if variant else "a",
        slot=None,
        tie=None,
        simulations=40,
    )
    return (
        dict(seed=9701, opener="P2", deck1=1, deck2=2, p1="impossible", p2="hard"),
        [],
        [d],
        fixture(),
        dict(ContinuePlay=variant, Salt=0, Test="row"),
    )


def sample():
    rs = []
    for s in range(3):
        for i, c in enumerate(lane(0, s)):
            for arm in ("stock", "other"):
                rs.append(
                    dict(
                        case=str(i),
                        sample=str(s),
                        arm=arm,
                        impossible="P2" if c["P1"]["Tier"] == "hard" else "P1",
                        kind=c["Test"],
                        opener=c["First"],
                        seed=str(c["Seed"]),
                        scores="8:8 0:0",
                        outcome="0",
                        changed="0",
                        fallbacks="0",
                        unfinished="0",
                        decisions="2",
                        my_decisions="1",
                        my_simulations="40",
                        simulations="60",
                        my_ms="2",
                        cpu_ms="4",
                        deck1=c["P1"]["Deck"],
                        deck2=c["P2"]["Deck"],
                        **dict.fromkeys(
                            [
                                "first",
                                "round",
                                "card",
                                "other_card",
                                "side",
                                "loc1",
                                "loc2",
                                "index1",
                                "index2",
                                "visits",
                                "alternative",
                                "mean",
                                "estimate",
                                "lead",
                                "hand_gap",
                                "grouped",
                                "this_round",
                            ],
                            "",
                        ),
                    )
                )
    return rs


class Tests(unittest.TestCase):
    def test_schedule(self):
        for s in range(3):
            a, b = list(lane(0, s)), list(lane(1, s))
            self.assertEqual(len(a), 18)
            self.assertEqual(Counter(x["ContinuePlay"] for x in a), {False: 9, True: 9})
            self.assertEqual(sum(x[x["First"]]["Tier"] == "impossible" for x in a), 9)
            for x, y in zip(a, b, strict=True):
                self.assertEqual(x | {"ContinuePlay": not x["ContinuePlay"]}, y)

    def test_row(self):
        check_point(fixture(), "row")
        with self.assertRaises(AssertionError):
            check_point(fixture() | {"id2": 7}, "row")

    def test_slot(self):
        check_point(fixture("slot"), "slot")
        with self.assertRaises(AssertionError):
            check_point(fixture(), "slot")
        with self.assertRaises(AssertionError):
            check_point(fixture("slot") | {"pos2": 0}, "slot")

    def test_target(self):
        check_point(fixture("target"), "target")
        with self.assertRaises(AssertionError):
            check_point(fixture("target") | {"after": "Hand"}, "target")
        with self.assertRaises(AssertionError):
            check_point(fixture("slot"), "target")

    def test_unsearched(self):
        with self.assertRaises(AssertionError):
            check_point(fixture() | {"alternative": 0}, "row")

    def test_pair(self):
        a, b = decision(False), decision(True)
        self.assertEqual(validate(a, b, "row", 0), 0)
        b[2][0]["seed"] = 42
        with self.assertRaises(AssertionError):
            validate(a, b, "row", 0)

    def test_nested(self):
        a, b = decision(False), decision(True)
        for t in (a, b):
            t[3]["nested"] = True
            d = t[2][0]
            d["slot"], d["choice"] = d["choice"], "parent"
        self.assertEqual(validate(a, b, "row", 0), 0)
        b[2][0]["choice"] = "other"
        with self.assertRaises(AssertionError):
            validate(a, b, "row", 0)

    def test_salt(self):
        with self.assertRaises(AssertionError):
            validate(decision(False), decision(True), "row", 1)

    def test_played(self):
        d = dict(request="PlayCard", seat="P1", choice="card 123:4")
        ds = [
            d,
            d,
            d | {"request": "Choice", "choice": "ch 321:0"},
            d | {"seat": "P2", "choice": "play 321:0 P1 Siege 0"},
        ]
        self.assertEqual(signature_plays(ds, "P1", {123, 321}), 1)

    def test_table(self):
        r = sample()
        self.assertEqual(tally(pairs(r)), (0, 54, 0))
        for bad in (r[:-2], r + r[:1], [r[0] | {"visits": "8"}] + r[1:]):
            with self.assertRaises(AssertionError):
                pairs(bad)

    def test_budgets_and_scores(self):
        r = sample()[0]
        for k in ("my_simulations", "simulations", "fallbacks", "unfinished", "outcome"):
            with self.assertRaises(AssertionError):
                verify(r | {k: str(int(r[k]) + 1)})

    def test_labels(self):
        with TemporaryDirectory() as d:
            path = Path(d)
            p = path / "example.json"
            p.write_text(json.dumps(dict(cards=[dict(count=25)], kind="meta", faction="Skellige")))
            line = "| [Deck](x/example.json) · **Необычная** | Leader | 25 | Snapshot · Tier 1 |"
            (row,) = inventory(line, path)
            self.assertEqual(row["strategist"] + row["experimenter"], 2)
            with self.assertRaises(ValueError):
                inventory(line.replace("25", "26"), path)
