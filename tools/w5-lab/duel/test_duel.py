"""Small design and parser checks. No game files or network required."""

from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import tempfile
import json
import analyze
import series


class TestPlan(TestCase):
    def test_schedule(self):
        with patch.object(Path, "glob", lambda self, pattern: [self / pattern.rstrip("*")]):
            games = list(series.schedule())
        self.assertEqual(len(games), 48)
        self.assertEqual(sum(m["P1"]["Deck"] == m["P2"]["Deck"] for m in games), 24)
        for k in range(0, len(games), 4):
            group = games[k : k + 4]
            self.assertEqual(len({(g["Seed"], g["P1"]["Deck"], g["P2"]["Deck"]) for g in group}), 1)
            self.assertEqual(len({(g["First"], g["P1"]["Tier"]) for g in group}), 4)
            for g in group:
                self.assertEqual(sorted([g["P1"]["Limit"], g["P2"]["Limit"]]), [20, 40])
                self.assertEqual(set([g["P1"]["Tier"], g["P2"]["Tier"]]), {"hard", "impossible"})

    def test_block_guard(self):
        games = [
            dict(mode="clock", seed=1, deck1="a", deck2="b", p1=i, opener=o)
            for i in ("hard", "impossible")
            for o in ("P1", "P2")
        ]
        self.assertEqual(len(analyze.blocks(games)), 1)
        for invalid in [games[:3], games[:3] + [games[0]], games[:3] + [dict(games[3], seed=2)]]:
            with self.assertRaises(AssertionError):
                analyze.blocks(invalid)

    def test_actual_opener_and_tie(self):
        with tempfile.TemporaryDirectory() as tmp:
            stem = str(Path(tmp) / "trial")
            m = {
                "P1": {"Tier": "impossible", "Deck": "gwentdb-53726-x", "Mode": "baseline"},
                "P2": {"Tier": "hard", "Deck": "gwentdb-53726-x", "Mode": "baseline"},
                "Seed": 1,
                "First": "P2",
            }
            Path(stem + ".json").write_text(json.dumps(m))

            def simulate(opener):
                lines = []

                def emit(kind, **values):
                    lines.append(kind + " " + json.dumps(values))

                for seat in ("P1", "P2"):
                    emit(
                        "SETTINGS",
                        seat=seat,
                        tier=m[seat]["Tier"],
                        mode="baseline",
                        Iterations=100000 if seat == "P1" else 50000,
                        Extend=1.5,
                        timeBudgetMs=6666 if seat == "P1" else 3333,
                    )
                for seat in [opener, "P1" if opener == "P2" else "P2"]:
                    emit(
                        "DECISION",
                        seat=seat,
                        index=0,
                        request="PlayCard",
                        source="workers 1/1/1 21 ms",
                        simulations=200,
                        milliseconds=21,
                        fallback=False,
                        budgetKeep=False,
                    )
                emit(
                    "MATCH",
                    opener="P2",
                    winner="draw",
                    finishReason="Normal",
                    moves=2,
                    seconds=1,
                    scores=[[7, 7], [20, 20]],
                )
                Path(stem + ".log").write_text("\n".join(lines))
                return list(analyze.records(stem))

            (result,) = simulate("P2")
            self.assertEqual((result["side"], result["tier"]), ("draw", "draw"))
            with self.assertRaises(AssertionError):
                simulate("P1")
