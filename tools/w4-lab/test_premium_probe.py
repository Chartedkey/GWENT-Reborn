"""Separate unopened item in the lab only."""
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4

import economy
from kegs import awarded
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
                opening = str(uuid4())
                grant = str(uuid4())
                before = parse(inspect(lab, player)[0]["payload"])
                with self.assertRaises(ValueError):
                    economy.execute(*args, request=opening, base=1, action="open_premium")
                award = economy.grant_premium(*args, award_id=grant)
                closed = parse(inspect(lab, player)[0]["payload"])
                before["inventory"][economy.PREMIUM] = 1
                self.assertEqual(closed, before)
                self.assertIsNone(economy.pending(*args))
                packet = economy.execute(*args, request=opening, base=2, action="open_premium")
                self.assertEqual(packet, economy.execute(*args, request=opening, base=2,
                                                         action="open_premium"))
                offers = packet["offers"]
                self.assertEqual(len(offers), 7)
                self.assertTrue(all(fid % 100 == 1 for fid in offers))
                self.assertEqual(economy.pending(*args), packet)
                self.assertEqual(parse(inspect(lab, player)[0]["payload"])["cards"], before["cards"])
                command = dict(request=str(uuid4()), base=3, action="choose",
                               opening=opening, index=index)
                receipt = economy.execute(*args, **command)
                self.assertEqual(economy.execute(*args, **command), receipt)
                self.assertEqual(award, economy.grant_premium(*args, award_id=grant))
                self.assertIsNone(economy.pending(*args))
                saved = project(parse(inspect(lab, player)[0]["payload"]), 42)
                cards = [c["card_definition"] for c in saved["cards"][-5:]]
                self.assertEqual([c["id"] for c in cards], awarded(offers, index))
                self.assertTrue(all(c["premium"] for c in cards))
                self.assertEqual(saved["inventory"], {"1": 3, economy.PREMIUM: 0})
