"""Acceptance tests for the disposable W4 storage lab. No existing database input."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from threading import Barrier
import unittest
from uuid import uuid4

import progression as w4
from backups import snapshot, restore
from profile_contract import encode, parse
from profile_data import exchange
from store import connection, create_profile

FIXTURE = json.loads(Path(__file__).with_name("candidates.json").read_bytes())
A, B = w4.CANDIDATES[:2]


def issue(lab, profile, choice=A, catalog=w4.VERSION):
    return lab.choose(profile["installation_id"], profile["local_id"], profile["id"],
                      choice=choice, catalog=catalog)


def inspect(lab, profile):
    uid = profile["id"]
    with connection(lab.database, read_only=True) as db:
        state = db.execute("SELECT * FROM profile_state_v1 WHERE profile_id=?", (uid,)).fetchone()
        ledger = db.execute("SELECT * FROM w4_ledger WHERE profile_id=? ORDER BY revision",
                            (uid,)).fetchall()
        return (dict(state) if state else None), list(map(dict, ledger))


def fresh(path):
    lab = w4.create_lab(path)
    with connection(lab.database) as db:
        users = [create_profile(db, str(uuid4()), 42, "Twin") for _ in range(2)]
    return lab, *users


class Progression(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.lab, self.one, self.two = fresh(self.root / "стенд")

    def reopen(self):
        return w4.Lab(self.lab.database, self.lab.witness)

    def verify(self, lab, profile, key):
        state, rows = inspect(lab, profile)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual((row["operation"], row["revision"], row["rules"]), ("starter", 1, w4.RULES))
        self.assertEqual((state["revision"], state["digest"]), (1, row["digest"]))
        data = parse(state["payload"])
        self.assertEqual(encode(data, 42), (state["payload"], state["digest"]))
        self.assertEqual((data["level"], data["experience"], data["filled_cells"]), (1, 0, 0))
        self.assertEqual([x["amount"] for x in data["currencies"]], [0, 0, 0])
        self.assertEqual(data["inventory"], {"1": 3})
        spec = FIXTURE["decks"][key]
        deck, = data["decks"]
        self.assertEqual((deck["name"], deck["faction"], deck["user_id"], deck["is_current"]),
                         (spec["name"], spec["faction"], 42, True))
        cards = {c["id"]: c["card_definition"] for c in data["cards"]}
        ids = [ref["id"] for ref in deck["user_cards"]]
        self.assertCountEqual(ids, list(cards))
        self.assertEqual(data["next_card_id"], max(ids) + 1)
        order = [cards[i]["card_template_id"] for i in ids]
        self.assertEqual(order[0], spec["leader"])
        self.assertNotIn(order[0], order[1:])
        self.assertEqual(Counter(order[1:]), dict(spec["cards"]))
        for c in cards.values():
            self.assertFalse(c["premium"] or c["is_deleted"])
            self.assertEqual(c["rarity"], FIXTURE["rarity"][str(c["card_template_id"])])
        self.assertEqual(parse(row["result"]), dict(profile=profile["id"], choice=key,
                         catalog=w4.VERSION, kegs=3, instances=len(ids), revision=1))
        # Confirm compatibility with the actual server read path, not just the lab view.
        with connection(lab.database) as db:
            read = exchange(db, profile["installation_id"], "42", {"op": "read", "player": "42"})
        self.assertEqual(read["data"], data)
        self.assertEqual(read["profile"], profile["id"])

    def test_all_catalog_choices(self):
        sizes = Counter()
        for index, key in enumerate(w4.CANDIDATES):
            with self.subTest(deck=key):
                lab, user, other = fresh(self.root / str(index))
                receipt = issue(lab, user, key)
                sizes[receipt["instances"] - 1] += 1
                self.verify(lab, user, key)
                self.assertEqual(inspect(lab, other), (None, []))
        self.assertEqual(sizes, {25: 61, 26: 15, 27: 1, 40: 1})
        self.assertEqual(len({d["faction"] for d in FIXTURE["decks"].values()}), 5)

    def test_reject_unknown_stale_or_unbound_then_retry(self):
        for p, choice, version in [(self.one, "unknown", w4.VERSION), (self.one, A, "old"),
                                   (dict(self.one, local_id=43), A, w4.VERSION),
                                   (dict(self.one, id=self.two["id"]), A, w4.VERSION)]:
            with self.assertRaises(ValueError):
                issue(self.lab, p, choice, version)
            for person in (self.one, self.two):
                self.assertEqual(inspect(self.lab, person), (None, []))
        issue(self.lab, self.one)
        self.verify(self.lab, self.one, A)

    def crash(self, timing):
        script = """
import json, os, sys
import progression as p
db, checkpoint, person, timing = sys.argv[1:]
who = json.loads(person)
original = p._record
def crash_before_commit(*args):
    original(*args)
    os._exit(81)
if timing == 'before':
    p._record = crash_before_commit
p.Lab(db, checkpoint).choose(who['installation_id'], 42, who['id'],
                             catalog=p.VERSION, choice=p.CANDIDATES[0])
os._exit(82)
"""
        result = subprocess.run([sys.executable, "-B", "-c", script, str(self.lab.database),
                                 str(self.lab.witness), json.dumps(self.one), timing],
                                cwd=Path(__file__).parent, timeout=20)
        self.assertEqual(result.returncode, 81 if timing == "before" else 82)

    def test_process_exit_before_commit(self):
        self.crash("before")
        lab = self.reopen()
        self.assertEqual(inspect(lab, self.one), (None, []))
        issue(lab, self.one, B)
        self.verify(lab, self.one, B)

    def test_lost_reply_and_changed_choice(self):
        self.crash("after")
        lab = self.reopen()
        before = inspect(lab, self.one)
        receipt = issue(lab, self.one)
        self.assertEqual(receipt, issue(self.reopen(), self.one, B, "old"))
        self.assertEqual(inspect(lab, self.one), before)
        self.verify(lab, self.one, A)

    def test_concurrent_distinct_choices(self):
        ready = Barrier(2, timeout=10)
        def request(key):
            ready.wait()
            return issue(self.reopen(), self.one, key)
        with ThreadPoolExecutor(max_workers=2) as pool:
            left, right = pool.map(request, (A, B))
        self.assertEqual(left, right)
        self.assertIn(left["choice"], (A, B))
        self.verify(self.lab, self.one, left["choice"])
        self.assertEqual(inspect(self.lab, self.two), (None, []))

    def test_equal_names_independent_rights_and_rebinding(self):
        receipt = issue(self.lab, self.one, A)
        issue(self.lab, self.two, B)
        moved = dict(self.one, installation_id=str(uuid4()))
        with connection(self.lab.database) as db, db:
            db.execute("UPDATE profile SET installation_id=? WHERE id=?",
                       (moved["installation_id"], moved["id"]))
        with self.assertRaises(ValueError):
            issue(self.lab, self.one)
        self.assertEqual(issue(self.lab, moved, B), receipt)
        self.verify(self.lab, moved, A)
        self.verify(self.lab, self.two, B)

    def test_replay_preserves_later_state(self):
        uid = self.one["id"]
        receipt = issue(self.lab, self.one)
        data = parse(inspect(self.lab, self.one)[0]["payload"])
        data["inventory"]["1"] = 2
        data["experience"] = 125
        data["filled_cells"] = 1
        with self.lab.transaction() as db:
            rev = w4._verified_head(db, uid, 42)
            w4._record(db, uid, 42, rev, "synthetic-edit", data, {"revision": 2})
        before = inspect(self.lab, self.one)
        self.assertEqual(before[0]["revision"], 2)
        self.assertEqual(issue(self.reopen(), self.one, B), receipt)
        self.assertEqual(inspect(self.lab, self.one), before)

    def backup(self):
        return snapshot(self.lab.database, self.root / "backups", date.today(), manual=True)

    def restored(self, bundle):
        target = self.root / (str(uuid4()) + ".sqlite3")
        restore(bundle, target)
        return w4.Lab(target, self.lab.witness)

    def test_restore_after_grant(self):
        receipt = issue(self.lab, self.one)
        restored = self.restored(self.backup())
        self.assertEqual(issue(restored, self.one, B), receipt)
        self.assertEqual(inspect(restored, self.one), inspect(self.lab, self.one))
        self.verify(restored, self.one, A)

    def test_rollback_of_profile_or_entire_database(self):
        empty = self.backup()
        issue(self.lab, self.one)
        restored = self.restored(empty)
        with self.assertRaises(w4.Reconcile):
            issue(restored, self.one, B)
        self.assertEqual(inspect(restored, self.one), (None, []))
        with connection(self.lab.database) as db, db:
            db.execute("DELETE FROM profile_state_v1 WHERE profile_id=?", (self.one["id"],))
        with self.assertRaises(w4.Reconcile):
            issue(self.reopen(), self.one, B)
        self.assertEqual(len(inspect(self.lab, self.one)[1]), 1)

    def test_profile_only_restore_with_new_revision_still_needs_review(self):
        from profile_recovery import admin
        uid = self.one["id"]
        issue(self.lab, self.one)
        with connection(self.lab.database) as db:
            copy = admin(db, "profile-copy", uid, revision=1)
        data = parse(inspect(self.lab, self.one)[0]["payload"])
        data["inventory"]["1"] = 2
        with self.lab.transaction() as db:
            w4._record(db, uid, 42, 1, "synthetic-edit", data, {"revision": 2})
        with connection(self.lab.database) as db:
            restored = admin(db, "profile-restore", uid, revision=2, value=copy["token"])
        self.assertEqual(restored["revision"], 3)
        before = inspect(self.lab, self.one)
        with self.assertRaises(w4.Reconcile):
            issue(self.reopen(), self.one, B)
        self.assertEqual(inspect(self.lab, self.one), before)

    def test_missing_or_unrelated_checkpoint(self):
        other, _, _ = fresh(self.root / "separate")
        for witness in (other.witness, self.root / "missing"):
            with self.assertRaises(w4.Reconcile):
                issue(w4.Lab(self.lab.database, witness), self.one)
        self.assertFalse((self.root / "missing").exists())
        self.assertEqual(inspect(self.lab, self.one), (None, []))

    def test_immutable_receipt_and_fresh_directory_only(self):
        issue(self.lab, self.one)
        with self.assertRaises(FileExistsError):
            w4.create_lab(self.lab.database.parent)
        for sql in ("DELETE FROM w4_ledger", "UPDATE w4_ledger SET revision=2",
                    "INSERT OR REPLACE INTO w4_ledger SELECT * FROM w4_ledger"):
            with self.assertRaises(sqlite3.IntegrityError), self.lab.transaction() as db:
                db.execute(sql)
        self.verify(self.lab, self.one, A)


if __name__ == "__main__":
    unittest.main()
