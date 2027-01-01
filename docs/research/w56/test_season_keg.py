"""W5.6. Reward scenarios on disposable W4 data. Run from tools/w4-lab."""
from pathlib import Path
import tempfile
import unittest
from uuid import NAMESPACE_URL, uuid4, uuid5

import economy
from profile_contract import parse
from store import Conflict
from test_economy import session
from test_progression import fresh, inspect, issue


def award_key(season, level, slot=0):
    # Synthetic trusted fixture. Profile is already part of the ledger key.
    return str(uuid5(NAMESPACE_URL, f"urn:reborn:lab:season:{season}:{level}:{slot}"))


class SeasonReward(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lab, self.a, self.b = fresh(Path(tmp.name).resolve() / "season")
        for player in (self.a, self.b):
            issue(self.lab, player)
        self.args = session(self.lab, self.a)

    def state(self, player):
        return parse(inspect(self.lab, player)[0]["payload"])

    def grant(self, player, season, level, slot=0):
        return economy.grant_premium(*session(self.lab, player),
                                     award_id=award_key(season, level, slot))

    def test_once_per_season_level_slot_and_profile(self):
        before = self.state(self.b)
        receipt = self.grant(self.a, "demo-a", 5)
        snapshot = inspect(self.lab, self.a)
        self.assertEqual(receipt, self.grant(self.a, "demo-a", 5))
        self.assertEqual(inspect(self.lab, self.a), snapshot)
        self.assertEqual(self.state(self.b), before)
        self.grant(self.b, "demo-a", 5)
        self.grant(self.a, "demo-b", 5)
        self.grant(self.a, "demo-b", 6)
        self.grant(self.a, "demo-b", 6, 1)
        for player, count in ((self.a, 4), (self.b, 1)):
            self.assertEqual(self.state(player)["inventory"], {"1": 3, economy.PREMIUM: count})

    def test_defer_while_ordinary_choice_pending_and_retry(self):
        opening = str(uuid4())
        normal = economy.execute(*self.args, request=opening, base=1, action="open")
        snapshot = inspect(self.lab, self.a)
        with self.assertRaises(Conflict):
            self.grant(self.a, "demo-a", 5)
        self.assertEqual(inspect(self.lab, self.a), snapshot)
        self.assertEqual(economy.pending(*self.args), normal)
        economy.execute(*self.args, request=str(uuid4()), base=2, action="choose",
                        opening=opening, index=2)
        receipt = self.grant(self.a, "demo-a", 5)
        self.assertEqual(self.state(self.a)["inventory"], {"1": 2, economy.PREMIUM: 1})
        premium = economy.execute(*self.args, request=str(uuid4()), base=4, action="open_premium")
        self.assertEqual(self.grant(self.a, "demo-a", 5), receipt)
        self.assertEqual(economy.pending(*self.args), premium)
        economy.execute(*self.args, request=str(uuid4()), base=5, action="choose",
                        opening=premium["opening"], index=0)
        self.assertEqual(self.state(self.a)["inventory"], {"1": 2, economy.PREMIUM: 0})
        self.assertEqual(self.grant(self.a, "demo-a", 5), receipt)
        self.assertIsNone(economy.pending(*self.args))


if __name__ == "__main__":
    unittest.main()
