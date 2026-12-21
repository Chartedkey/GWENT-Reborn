"""Format probe only. No new item type or change to normal server odds."""
from pathlib import Path
from random import Random
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import economy
from kegs import awarded, roll
from profile_contract import parse, project
from test_economy import session
from test_progression import fresh, inspect, issue


class PremiumProbe(unittest.TestCase):
    def test_all_seven_animated_definitions_round_trip(self):
        for index in range(3):
            with self.subTest(index=index), tempfile.TemporaryDirectory() as tmp:
                lab, player, _ = fresh(Path(tmp).resolve() / "lab")
                issue(lab, player)
                args = session(lab, player)
                offers = [fid // 100 * 100 + 1 for fid in roll(Random(101 + index))]
                opening = str(uuid4())
                with patch.object(economy, "roll", return_value=offers):
                    economy.execute(*args, request=opening, base=1, action="open")
                self.assertEqual(economy.pending(*args)["offers"], offers)
                command = dict(request=str(uuid4()), base=2, action="choose",
                               opening=opening, index=index)
                receipt = economy.execute(*args, **command)
                self.assertEqual(economy.execute(*args, **command), receipt)
                saved = project(parse(inspect(lab, player)[0]["payload"]), 42)
                cards = [c["card_definition"] for c in saved["cards"][-5:]]
                self.assertEqual([c["id"] for c in cards], awarded(offers, index))
                self.assertTrue(all(c["premium"] for c in cards))
                self.assertEqual(saved["inventory"], {"1": 2})
