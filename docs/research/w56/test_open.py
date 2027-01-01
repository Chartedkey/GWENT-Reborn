"""W5.6.1 disposable bridge. No game installation, network service or user profile is modified."""
from contextlib import contextmanager
from datetime import datetime, timezone
import sys
from types import SimpleNamespace
from unittest.mock import patch
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from uuid import uuid4

import economy
# Bridge only needs UTC timestamps here. No launcher or LAN dependencies.
with patch.dict(sys.modules, {"w4_client": SimpleNamespace(now=lambda: datetime.now(timezone.utc))}):
    from game_bridge import Bridge
from kegs import CARDS, awarded
from profile_contract import parse, project, require
from progression import Lab
from test_economy import session
from test_progression import fresh, inspect, issue
from test_season_keg import award_key
from w471_view import keg


def collection(items):
    return dict(items=items, total_count=len(items), limit=100, page_token="", next_page_token="")


class Fixture:
    """One trusted reward and three ordinary kegs. No client-supplied type."""
    def __init__(self, lab, profile):
        self.lab = lab
        self.profile = profile
        self.player = profile["local_id"]
        self.args = session(lab, profile)
        self.receipt = economy.grant_premium(*self.args, award_id=award_key("probe", 1))
        self.reward = 2000000000 + self.receipt["revision"]

    def state(self):
        return inspect(self.lab, self.profile)[0]

    def data(self):
        return project(parse(self.state()["payload"]), self.player)

    def call(self, operation):
        require(operation == "pending")
        return {"opening": economy.pending(*self.args)}

    def execute(self, action, **args):
        return economy.execute(*self.args, request=str(uuid4()), base=self.state()["revision"],
                               action=action, **args)

    def inventory(self):
        def row(item, state="New"):
            return dict(id=item, state=state, item_definition=keg(), user_id=self.player)
        stock = self.data()["inventory"]
        items = [row(1001+i) for i in range(stock["1"])]
        pending = economy.pending(*self.args)
        if pending:
            items.append(row(1000000000 + pending["revision"], "Opened"))
        elif stock.get(economy.PREMIUM) == 1:
            items.insert(0, row(self.reward))
        return collection(items)


class ProbeBridge(Bridge):
    """Single fresh list per probe. The lab ID is never projected to the game."""
    def data(self):
        return self.client.data()

    def open_keg(self, item):
        if item == self.client.reward:
            return self.client.execute("open_premium")
        return super().open_keg(item)

    def send(self, method, tail, body=None):
        path = f"/users/{self.client.player}/{tail}"
        return self.route(self, method, path, body or {})

    collection_response = staticmethod(collection)


@contextmanager
def probe(choice):
    cmd = [os.environ["MONO"], os.environ["LABEXE"], os.environ["CLIENT"], str(choice)]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        def exchange(value=None):
            if value is not None:
                print(json.dumps(value), file=proc.stdin, flush=True)
            line = proc.stdout.readline()
            if not line:
                raise RuntimeError("Managed probe stopped before reply")
            return json.loads(line)
        try:
            yield exchange
            proc.stdin.close()
            if proc.wait(timeout=15) != 0:
                raise RuntimeError("Managed probe failed")
        finally:
            if proc.poll() is None:
                proc.kill()


class TestOpening(unittest.TestCase):
    def test_normal_after_premium(self):
        with tempfile.TemporaryDirectory() as tmp:
            lab, player, _ = fresh(Path(tmp).resolve() / "lab")
            issue(lab, player)
            client = Fixture(lab, player)
            bridge = ProbeBridge(client)
            for premium, expected in ((True, client.reward), (False, 1001)):
                with probe(0) as send:
                    action = send(client.inventory())
                    self.assertEqual(action, {"item": expected, "resume": False})
                    key = send(bridge.send("POST", f"items/{expected}/consumption"))
                    offers = send(bridge.send("GET", f"card_packs/{key}"))
                    pending = economy.pending(*client.args)
                    self.assertEqual(pending["action"], "open_premium" if premium else "open")
                    self.choose(bridge, key, 0, send, offers)
                    self.assertEqual(client.data()["inventory"], {"1": 3 if premium else 2, economy.PREMIUM: 0})

    def test_entire_pool(self):
        with probe("pool") as send:
            self.assertEqual(send([dict(id=100*t+1, is_hidden=False) for t in CARDS]), len(CARDS))

    def test_open_choose_reload(self):
        for index in range(3):
            with self.subTest(index=index), tempfile.TemporaryDirectory() as tmp:
                lab, player, other = fresh(Path(tmp).resolve() / "lab")
                issue(lab, player)
                issue(lab, other)
                unaffected = inspect(lab, other)
                client = Fixture(lab, player)
                bridge = ProbeBridge(client)
                original = client.data()
                inventory = client.inventory()
                self.assertEqual(len(inventory["items"]), 4)
                self.assertNotIn(economy.PREMIUM, json.dumps(inventory))
                with self.assertRaises(ValueError):
                    bridge.send("POST", "items/777/consumption")
                with probe(-1 if index == 1 else index) as send:
                    action = send(inventory)
                    self.assertEqual(action, {"item": client.reward, "resume": False})
                    path = f"items/{action['item']}/consumption"
                    consumed = bridge.send("POST", path)
                    self.assertEqual(bridge.send("POST", path), consumed)
                    key = send(consumed)
                    offers = send(bridge.send("GET", f"card_packs/{key}"))
                    self.assertEqual(offers, economy.pending(*client.args)["offers"])
                    self.assertTrue(all(i % 100 == 1 for i in offers))
                    self.assertEqual(original["cards"], client.data()["cards"])
                    if index != 1:
                        self.choose(bridge, key, index, send, offers)
                if index == 1:
                    # Fresh managed process, bridge and database handle. No second consumption.
                    client = Fixture(Lab(lab.database, lab.witness), player)
                    bridge = ProbeBridge(client)
                    with probe(index) as send:
                        action = send(client.inventory())
                        self.assertEqual(action, {"item": 1000000000 + key, "resume": True})
                        saved = bridge.send("GET", f"card_packs/{key}")
                        self.assertEqual(send(collection([saved])), offers)
                        self.choose(bridge, key, index, send, offers)
                restored = Fixture(Lab(lab.database, lab.witness), player)
                result = restored.data()
                self.assertEqual(result["inventory"], {"1": 3, economy.PREMIUM: 0})
                self.assertEqual(result["cards"][:-5], original["cards"])
                self.assertEqual([x["card_definition"]["id"] for x in result["cards"][-5:]],
                                 awarded(offers, index))
                self.assertEqual(result["currencies"], original["currencies"])
                self.assertIsNone(economy.pending(*restored.args))
                self.assertEqual(inspect(lab, other), unaffected)
                with self.assertRaises(ValueError):
                    bridge.send("POST", path)

    def choose(self, bridge, key, index, send, offers):
        choice = send()
        self.assertEqual(choice["chosen_card_index"], index)
        path = f"card_packs/{key}/choice"
        with self.assertRaises(ValueError):
            bridge.send("POST", path, {"chosen_card_index": 3})
        result = bridge.send("POST", path, choice)
        self.assertEqual(send(result), [c["id"] for c in result["items"]])
        self.assertEqual([c["card_definition"]["id"] for c in result["items"]], awarded(offers, index))
        with self.assertRaises(ValueError):
            bridge.send("POST", path, choice)
