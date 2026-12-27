"""W4 collection, billing, interrupted openings and deterministic distribution tests."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import date
import json
from pathlib import Path
import random
import sqlite3
import subprocess
import sys
import tempfile
from threading import Barrier
import unittest
from unittest.mock import patch
from uuid import uuid4

import economy as e
import progression as w4
from backups import snapshot, restore
from kegs import CARDS, POOLS, roll, awarded
from profile_contract import parse
from test_progression import fresh, inspect, issue


def session(lab, p):
    return lab, p["installation_id"], p["local_id"], p["id"]


class Economy(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.lab, self.p, self.other = fresh(self.root / "isolated")
        issue(self.lab, self.p)
        self.start = self.data()
        initial = {c["card_definition"]["card_template_id"] for c in self.start["cards"]}
        self.templates = {r: next(t for t in pool if t not in initial and CARDS[t].tier != 1)
                          for r, pool in POOLS.items()}

    def tearDown(self):
        self.assertEqual(inspect(self.lab, self.other), (None, []))

    def data(self):
        return parse(inspect(self.lab, self.p)[0]["payload"])

    def seed(self, edit=None, amounts=(1000, 10000, 5000), level=3):
        data = self.data()
        data.update(level=level, experience=50 * (level - 1) * (level + 6))
        for entry, amount in zip(data["currencies"], amounts):
            entry["amount"] = amount
        if edit:
            edit(data)
        with self.lab.transaction() as db:
            rev = w4._verified_head(db, self.p["id"], 42)
            w4._record(db, self.p["id"], 42, rev, "fixture/" + str(uuid4()), data, {})

    def send(self, action, request=None, base=None, **args):
        if base is None:
            base = inspect(self.lab, self.p)[0]["revision"]
        return e.execute(*session(self.lab, self.p), action=action, request=request or str(uuid4()),
                         base=base, **args)

    def reject(self, action, **args):
        before = inspect(self.lab, self.p)
        with self.assertRaises(ValueError):
            self.send(action, **args)
        self.assertEqual(inspect(self.lab, self.p), before)

    def balances(self):
        return tuple(x["amount"] for x in self.data()["currencies"])

    def test_radovid_starter_only_infantry(self):
        import delivery
        data = w4._initial(42, "gwentdb-53798-soldier-swarm")
        data["level"] = 3
        for row in data["currencies"]:
            row["amount"] = 10000
        deck, = data["decks"]
        delivery.edit(data, 1, deck["name"], [r["id"] for r in deck["user_cards"]])
        owned, copies = e._inventory(data)
        ids = copies[20023400]
        self.assertEqual(len(ids), 3)
        self.assertTrue(all(owned[n] == 20023400 for n in ids))
        self.assertNotIn(200234, CARDS)
        self.assertTrue(all(200234 not in group for group in POOLS.values()))
        before = deepcopy(data)
        for action, args in [("craft", dict(template=200234, premium=False)),
                             ("upgrade", dict(instance=ids[0])), ("mill", dict(instance=ids[1])),
                             ("mill_selected", dict(ids=ids)), ("mill_spares", {})]:
            with self.subTest(action=action), self.assertRaises(ValueError):
                e._collection(data, action, args)
            self.assertEqual(data, before)

    def test_prices_all_rarities_and_versions(self):
        self.seed()
        for rarity, costs in [(1,(30,10,200,100,20)), (2,(80,20,400,200,50)),
                              (4,(200,50,800,300,80)), (8,(800,200,1600,400,120))]:
            craft, mill, premium, upgrade, refund = costs
            t = self.templates[rarity]
            _, s, p = self.balances()
            i = self.send("craft", template=t, premium=False)["instance"]
            self.assertEqual(self.balances(), (1000, s-craft, p))
            self.send("upgrade", instance=i)
            self.reject("upgrade", instance=i)
            self.assertEqual(self.balances(), (1000, s-craft, p-upgrade))
            self.send("mill", instance=i)
            self.assertEqual(self.balances(), (1000, s-craft+mill, p-upgrade+refund))
            _, s, p = self.balances()
            i = self.send("craft", template=t, premium=True)["instance"]
            self.assertEqual(self.balances(), (1000, s-premium, p))
            self.send("mill", instance=i)
            self.assertEqual(self.balances(), (1000, s-premium+mill, p+refund))
            i = self.send("craft", template=t, premium=False)["instance"]
            self.send("mill", instance=i)
            self.assertEqual(self.balances(), (1000, s-premium+2*mill-craft, p+refund))
            self.reject("mill", instance=i)

    def test_price_boundary_retry_and_stale_purchase(self):
        self.seed(amounts=(99,0,0))
        self.reject("buy")
        self.seed(amounts=(100,0,0))
        key = str(uuid4())
        answer = self.send("buy", request=key)
        self.assertEqual(self.send("buy", request=key, base=3), answer)
        self.assertEqual(self.balances()[0], 0)
        self.assertEqual(self.data()["inventory"]["1"], 4)
        self.reject("open", request=key)
        self.reject("buy", base=3)
        self.reject("buy")

    def test_insufficient_resources_invalid_input_and_ownership(self):
        self.reject("craft", template=self.templates[1], premium=False)
        self.reject("upgrade", instance=100002)
        self.seed()
        self.reject("mill", instance=True)
        self.reject("mill", instance=909090)
        self.reject("craft", template=-1, premium=False)
        self.reject("craft", template=self.templates[1], premium=1)
        self.reject("buy", price=0)
        self.reject("mill_spares", ids=[100001])
        for fn in (e.execute, e.pending):
            with self.assertRaises(ValueError):
                args = dict(request=str(uuid4()), base=2, action="buy") if fn == e.execute else {}
                fn(self.lab, self.other["installation_id"], 42, self.p["id"], **args)

    def test_level_lock_and_manual_last_copy(self):
        self.reject("mill", instance=100002)
        self.seed(level=2)
        self.reject("mill", instance=100002)
        self.reject("mill_spares")
        self.seed()
        self.reject("mill", instance=100001)
        card = self.start["cards"][-1]
        cid = card["id"]
        self.assertEqual(sum(c["card_definition"] == card["card_definition"]
                             for c in self.start["cards"]), 1)
        self.send("mill", instance=cid)
        self.assertEqual(len(self.data()["decks"][0]["user_cards"]), 25)
        issue(self.lab, self.p)
        self.assertNotIn(cid, [c["id"] for c in self.data()["cards"]])

    def test_upgrade_all_decks_and_copy_limits(self):
        def two_decks(data):
            d = deepcopy(data["decks"][0])
            d["id"], d["is_current"] = 2, False
            d["user_cards"][1]["card_definition"] = data["cards"][1]["card_definition"].copy()
            data["decks"].append(d)
        self.seed(two_decks)
        self.send("upgrade", instance=100002)
        data = self.data()
        self.assertEqual(len(data["cards"]), len(self.start["cards"]))
        definition = data["cards"][1]["card_definition"]
        self.assertTrue(definition["premium"])
        self.assertEqual(data["decks"][1]["user_cards"][1]["card_definition"], definition)
        self.assertTrue(all(d["user_cards"][1]["id"] == 100002 for d in data["decks"]))
        t = self.templates[8]
        i = self.send("craft", template=t, premium=False)["instance"]
        self.send("craft", template=t, premium=True)
        self.reject("craft", template=t, premium=True)
        self.reject("upgrade", instance=i)
        self.send("mill", instance=100002)
        self.assertTrue(all(100002 not in [r["id"] for r in d["user_cards"]] for d in self.data()["decks"]))

    def test_mass_and_manual_returns_agree(self):
        def extras(data):
            for r, t in self.templates.items():
                for premium in (0,1):
                    for _ in range(CARDS[t].limit + 1):
                        e._add(data, 100*t+premium)
        self.seed(extras)
        manual = self.lab
        other_lab, p, _ = fresh(self.root / "manual")
        issue(other_lab, p)
        original = self.p
        self.lab, self.p = other_lab, p
        self.seed(extras)
        self.lab, self.p = manual, original
        key = str(uuid4())
        answer = self.send("mill_spares", request=key)
        self.assertEqual(answer, self.send("mill_spares", request=key))
        self.assertEqual((len(answer["removed"]), answer["scraps"], answer["powder"]), (8,560,270))
        self.reject("mill_spares")
        after = self.data()
        self.lab, self.p = other_lab, p
        try:
            for cid in answer["removed"]:
                self.send("mill", instance=cid)
            self.assertEqual(self.data(), after)
        finally:
            self.lab, self.p = manual, original

    def test_spares_redirect_shared_references_and_keep_versions_separate(self):
        def split(data):
            original = data["decks"][0]
            other = deepcopy(original)
            other.update(id=2, is_current=False)
            # Gold allows only one copy. Force two decks to reference different copies.
            gold = data["cards"][1]["card_definition"]["id"]
            self.assertEqual(CARDS[gold // 100].tier, 8)
            other["user_cards"][1]["id"] = e._add(data, gold)
            data["decks"].append(other)
            e._add(data, gold + 1)
        self.seed(split)
        answer = self.send("mill_spares")
        self.assertEqual(len(answer["removed"]), 1)
        a,b = self.data()["decks"]
        self.assertEqual(a["user_cards"], b["user_cards"])
        self.assertEqual(len(self.data()["cards"]), len(self.start["cards"])+1)

    def test_bronze_three_standard_and_one_premium_are_not_spares(self):
        template = self.templates[1]
        def populate(data):
            for premium in (0, 0, 0, 1):
                e._add(data, template * 100 + premium)
        self.seed(populate)
        before = self.data()["cards"]
        self.reject("mill_spares")
        self.reject("craft", template=template, premium=False)
        self.seed(lambda data: e._add(data, template * 100))
        self.assertEqual(self.send("mill_spares")["scraps"], 10)
        self.assertEqual(self.data()["cards"], before)

    def test_level_one_craft_and_upgrade_on_exact_budget(self):
        self.seed(amounts=(0,30,100), level=1)
        cid = self.send("craft", template=self.templates[1], premium=False)["instance"]
        self.send("upgrade", instance=cid)
        self.assertEqual(self.balances(), (0,0,0))
        self.reject("mill", instance=cid)

    def test_duplicate_retry_for_all_collection_commands(self):
        self.seed()
        key = str(uuid4())
        template = self.templates[1]
        crafted = self.send("craft", request=key, template=template, premium=False)
        cid = crafted["instance"]
        self.reject("craft", request=key, template=template, premium=True)
        for action in ("upgrade", "mill"):
            request = str(uuid4())
            result = self.send(action, request=request, instance=cid)
            before = inspect(self.lab, self.p)
            self.assertEqual(self.send(action, request=request, instance=cid), result)
            self.assertEqual(self.send("craft", request=key, template=template, premium=False), crafted)
            self.assertEqual(inspect(self.lab, self.p), before)
        self.assertEqual(self.balances(), (1000,9980,4920))

    def test_open_reserves_space_for_all_choices(self):
        # Force the contract guard only on the last preview. Nothing can be charged.
        real = e.encode
        attempts = []
        def limited(data, player):
            attempts.append(len(data["cards"]))
            if len(attempts) == 3:
                raise ValueError("No room")
            return real(data, player)
        with patch("economy.encode", limited):
            self.reject("open")
        self.assertEqual(attempts, [len(self.start["cards"]) + 5] * 3)
        self.assertIsNone(e.pending(*session(self.lab, self.p)))

    def test_restore_split_open_and_finish_just_once(self):
        request = str(uuid4())
        offer = self.send("open", request=request)
        self.assertEqual(len(offer["offers"]), 7)
        self.assertEqual(self.data()["inventory"]["1"], 2)
        self.assertEqual(self.data()["cards"], self.start["cards"])
        saved = snapshot(self.lab.database, self.root / "copies", date.today(), manual=True)
        target = self.root / "restored.sqlite3"
        restore(saved, target)
        self.lab = w4.Lab(target, self.lab.witness)
        self.assertEqual(e.pending(*session(self.lab, self.p)), offer)
        with patch("economy.roll", side_effect=AssertionError("reroll")):
            self.assertEqual(self.send("open", request=request, base=1), offer)
        self.reject("open")
        self.reject("choose", opening=str(uuid4()), index=0)
        for index in (-1, 3, True, 1.0):
            self.reject("choose", opening=request, index=index)
        choice = str(uuid4())
        done = self.send("choose", request=choice, opening=request, index=2)
        self.assertEqual(done["cards"], offer["offers"][:4] + [offer["offers"][6]])
        self.assertEqual(done, self.send("choose", request=choice, opening=request, index=2, base=2))
        self.reject("choose", request=choice, opening=request, index=1)
        self.reject("choose", opening=request, index=2)
        self.assertIsNone(e.pending(*session(self.lab, self.p)))
        self.assertEqual(self.data()["inventory"]["1"], 2)
        self.assertEqual([x["card_definition"]["id"] for x in self.data()["cards"][len(self.start["cards"]):]],done["cards"])

    def test_all_indices_and_empty_inventory(self):
        for index in range(3):
            opening = self.send("open")
            self.send("choose", opening=opening["opening"], index=index)
        self.assertEqual(len(self.data()["cards"]), len(self.start["cards"])+15)
        self.reject("open")

    def test_no_auto_mill_and_no_reroll_when_choice_fails(self):
        offer = roll(random.Random(53))
        self.seed(lambda data: [e._add(data, offer[0]) for _ in range(3)])
        before = len(self.data()["cards"])
        with patch("economy.roll", return_value=offer):
            key = self.send("open")["opening"]
        original = e._record
        def fail(*args):
            original(*args)
            raise sqlite3.OperationalError("simulated failure before commit")
        with patch("economy._record", fail), self.assertRaises(sqlite3.OperationalError):
            self.send("choose", opening=key, index=1)
        self.assertEqual(e.pending(*session(self.lab, self.p))["offers"], offer)
        self.assertEqual(len(self.data()["cards"]), before)
        self.send("choose", opening=key, index=1)
        self.assertEqual(len(self.data()["cards"]), before+5)
        self.assertEqual(self.balances(), (1000,10000,5000))

    def test_concurrent_purchase_open_and_choice(self):
        self.seed(amounts=(100,0,0))
        for action in ("buy", "open", "choose"):
            ready = Barrier(2,timeout=10)
            rev = inspect(self.lab, self.p)[0]["revision"]
            def attempt(index):
                args = dict(index=index, opening=key) if action == "choose" else {}
                ready.wait()
                try:
                    return self.send(action, base=rev, **args)
                except e.Conflict:
                    return None
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(attempt, (0,1)))
            winner, = [r for r in results if r]
            if action == "open":
                key = winner["opening"]
        self.assertEqual(self.balances()[0], 0)
        self.assertEqual(self.data()["inventory"]["1"], 3)
        self.assertEqual(len(self.data()["cards"]), len(self.start["cards"])+5)

    def test_real_process_exit_open_and_choose(self):
        for action in ("open","choose"):
            request = str(uuid4())
            args = dict(opening=opening,index=1) if action == "choose" else {}
            base = inspect(self.lab, self.p)[0]["revision"]
            code = """
import os,sys,json
from economy import execute
from progression import Lab
db, guard, who, args = sys.argv[1:]
p = json.loads(who)
execute(Lab(db,guard),p["installation_id"],42,p["id"],**json.loads(args))
os._exit(79)
"""
            result = subprocess.run([sys.executable,"-B","-c",code,str(self.lab.database),
                                     str(self.lab.witness),json.dumps(self.p),
                                     json.dumps(dict(action=action,base=base,request=request,**args))],
                                    cwd=Path(__file__).parent,timeout=20)
            self.assertEqual(result.returncode,79)
            before = inspect(self.lab,self.p)
            self.send(action,base=base,request=request,**args)
            self.assertEqual(inspect(self.lab,self.p),before)
            opening = request
        self.assertEqual(self.data()["inventory"]["1"],2)
        self.assertEqual(len(self.data()["cards"]),len(self.start["cards"])+5)


if __name__ == "__main__":
    unittest.main()
