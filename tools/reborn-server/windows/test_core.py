import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
from core import Config, Core, exclusive, local_root, prepare
from backups import manifest_for
from store import connection, create_profile, initialize, record_receipt


class WindowsCore(unittest.TestCase):
    def test_roster_upgrade_and_copy(self):
        self.versions()
        with connection(self.db) as db:
            db.execute("DROP TABLE casual_roster_v1")
        before = self.send("profile-list")
        prepare(self.config)
        roster = self.send("bots-list")
        self.assertEqual(len(roster["decks"]), 78)
        self.assertEqual(len(roster["bots"]), 26)
        self.assertEqual(sum(len(b["decks"]) for b in roster["bots"]), 411)
        self.assertEqual([sum(b["tier"] == level for b in roster["bots"])
                          for level in ("Easy", "Normal", "Hard", "Impossible")], [4, 8, 9, 5])
        strong, odd = roster["bots"][5:7]
        self.assertEqual((strong["id"], odd["id"]), ("strategist", "experimenter"))
        self.assertEqual(len(set(strong["decks"]) & set(odd["decks"])), 1)
        change = dict(strong, name="Сова-1", style=7, tier="Hard", decks=strong["decks"][:3])
        saved = self.send("bots-save", token=roster["token"], bot=change)
        self.assertEqual(saved["bots"][5], change)
        self.assertEqual(saved["defaults"], roster["bots"])
        self.assertEqual(self.send("bots-save", token=saved["token"], bot=change), saved)
        self.assertEqual(self.send("bots-save", token=roster["token"], bot=strong), {"conflict": True})
        prepare(self.config)
        self.assertEqual(Core(self.config).command(dict(version=1, action="bots-list")), saved)
        snapshot = self.send("backup")["name"]
        undone = self.send("bots-save", token=saved["token"], undo=True)
        self.assertEqual(undone["bots"], roster["bots"])
        self.assertEqual(undone["revision"], 2)
        target = Path(self.send("restore", name=snapshot)["database"])
        import casual_roster
        with connection(target, read_only=True) as db:
            self.assertEqual(casual_roster.command(db, "bots-list", {}), saved)
        self.assertEqual(before, self.send("profile-list"))

    def test_roster_validation(self):
        prepare(self.config)
        initial = self.send("bots-list")
        bot, other = initial["bots"][:2]
        for patch in (dict(name=""), dict(name="<red>"), dict(name="А"*17),
                      dict(name=other["name"].upper()), dict(id="unknown"), dict(faction="*"),
                      dict(style=True), dict(style=8), dict(enabled=0), dict(tier="????"),
                      dict(decks=[]), dict(decks=[other["decks"][0]]), dict(decks=bot["decks"]*2),
                      dict(decks=["../../"]), dict(extra=1)):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                self.send("bots-save", token=initial["token"], bot=dict(bot, **patch))
        self.assertEqual(self.send("bots-list"), initial)
        current = initial
        for row in initial["bots"][:-1]:
            current = self.send("bots-save", token=current["token"], bot=dict(row, enabled=False))
        with self.assertRaises(ValueError):
            self.send("bots-save", token=current["token"], bot=dict(initial["bots"][-1], enabled=False))
        self.assertEqual(self.send("bots-list"), current)
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.state = self.root / "Server Данные"
        self.state.mkdir()
        self.config = Config(local_root(self.state))
        self.db = self.config.database
        self.core = Core(self.config)

    def send(self, action, **args):
        return self.core.command(dict(version=1, action=action, args=args))

    def legacy(self):
        initialize(self.db)
        with connection(self.db) as db:
            self.a, self.b = [create_profile(db, str(uuid4()), 42, "Synthetic") for _ in range(2)]
            self.receipt = dict(origin_id=str(uuid4()), match_id=str(uuid4()), reporter=self.a["id"],
                                p1=self.a["id"], p2=self.b["id"],
                                outcome=dict(winner="draw", rounds=[1, 1], reason="completed"))
            record_receipt(db, **self.receipt)

    def versions(self):
        from profile_contract import encode
        prepare(self.config)
        self.a, self.b = [self.send("profile-create", installation_id=str(uuid4()),
                                    local_id=71, nickname="Same") for _ in range(2)]

        def publish(user, xp, head=None):
            data = dict(cards=[], decks=[], next_card_id=1, inventory={}, experience=xp,
                        currencies=[dict(currency=dict(id=i, name=v), amount=xp, expiration=[])
                                    for i,v in enumerate(("Gold", "Scraps", "Powder"), 1)])
            return self.send("profile-sync", installation=user["installation_id"], player="71",
                             body=dict(op="publish", player="71", profile=user["id"],
                                       base=head or [0,""], data=data, digest=encode(data,71)[1]))
        self.publish = publish
        self.uid = self.a["id"]
        self.head = publish(self.a, 10)["head"]
        self.token = self.send("profile-copy", id=self.uid, revision=1)["token"]
        publish(self.a, 20, self.head)
        publish(self.b, 30)
        self.restore_args = dict(id=self.uid, revision=2, value=self.token)

    def test_scoped_recovery(self):
        self.versions()
        self.send("profile-label", id=self.uid, previous="", value="Панель")
        self.assertEqual(self.send("profile-show", id=self.uid), self.a)
        with self.assertRaises(ValueError):
            self.send("profile-label", id=self.uid, previous="", value="wrong")
        with self.assertRaises(ValueError):
            self.send("profile-restore", id=self.b["id"], revision=1, value=self.token)
        with self.assertRaises(ValueError):
            self.send("profile-restore", id=self.uid, revision=1, value=self.token)
        self.assertEqual(self.send("profile-restore", **self.restore_args), dict(changed=True, revision=3))
        with self.assertRaises(ValueError):
            self.send("profile-restore", **self.restore_args)
        self.assertFalse(self.send("profile-restore", id=self.uid, revision=3, value=self.token)["changed"])
        self.assertEqual(self.publish(self.a, 99, self.head)["status"], "conflict")
        prepare(self.config)
        self.assertEqual(self.send("profile-view", id=self.uid)["Gold"], 10)
        before = self.send("profile-events", id=self.uid)
        self.assertEqual(before["label"], "Панель")
        self.assertNotIn("payload", str(before))
        safety, = [e for e in before["events"] if e["kind"] == "safety"]
        self.send("profile-restore", id=self.uid, revision=3, value=safety["token"])
        self.assertEqual(self.send("profile-view", id=self.uid)["Gold"], 20)
        self.assertEqual(self.send("profile-view", id=self.b["id"])["Gold"], 30)

    def test_damaged_and_interrupted_recovery(self):
        self.versions()
        with connection(self.db) as db, db:
            db.execute("""CREATE TRIGGER interrupt BEFORE UPDATE ON profile_state_v1
                        BEGIN SELECT RAISE(ABORT,'stop'); END""")
        before = self.send("profile-events", id=self.uid)
        with self.assertRaises(sqlite3.IntegrityError):
            self.send("profile-restore", **self.restore_args)
        self.assertEqual(self.send("profile-events", id=self.uid), before)
        with connection(self.db) as db, db:
            db.execute("DROP TRIGGER interrupt")
            db.execute("UPDATE profile_event_v1 SET content=x'00' WHERE token=?", (self.token,))
        with self.assertRaises(ValueError):
            self.send("profile-restore", **self.restore_args)
        self.assertEqual(self.send("profile-view", id=self.uid)["Gold"], 20)

    def test_manual_versions_bounded(self):
        self.versions()
        for i in range(6):
            self.send("profile-copy", id=self.uid, revision=2)
        events = self.send("profile-events", id=self.uid)["events"]
        self.assertEqual(len([e for e in events if e["kind"]=="manual"]),5)
        self.assertEqual(len([e for e in events if e["kind"]=="previous"]),1)
        with self.assertRaises(ValueError):
            self.send("profile-restore", **self.restore_args)

    def test_friend_history(self):
        prepare(self.config)
        first, second = [dict(installation=str(uuid4()), player=str(i)) for i in (11, 22)]
        a,b = [self.send("profile-create", installation_id=d["installation"],
                         local_id=int(d["player"]), nickname="Same") for d in (first, second)]
        args = dict(match_id=str(uuid4()), first=first, second=second, winner="p1", reason="completed",
                    a=2, b=1, seconds=73, f1=4, f2=32)
        def report(side, **changes):
            return self.send("friend-result", side=side, **(args|changes))["status"]
        for invalid in [dict(winner="p2"),dict(reason="disconnect"),dict(a=True),dict(seconds=-1),
                        dict(f1=7),dict(first=second),dict(first=dict(first, player="22"))]:
            with self.assertRaises(ValueError):
                report(1, **invalid)
        self.assertEqual(report(2), "pending")
        self.assertEqual(report(2), "pending")
        self.assertNotIn("winner", self.send("history",id=a["id"])[0])
        prepare(self.config)
        self.assertEqual(report(1), "agreed")
        self.assertEqual(report(2), "agreed")
        for side,player in enumerate((a,b),1):
            row, = self.send("history",id=player["id"])
            self.assertEqual((row["side"],row["rounds"],row["seconds"],row["f2"]), (side,[2,1],73,32))
        name = self.send("backup")["name"]
        restored = Path(self.send("restore", name=name)["database"])
        with connection(restored, read_only=True) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM friend_v1").fetchone()[0], 1)
        self.assertEqual(report(2, f1=8), "conflicted")
        self.assertEqual(report(2), "conflicted")
        self.assertNotIn("winner", self.send("history",id=a["id"])[0])
        args.update(match_id=str(uuid4()), a=0, b=0, reason="conceded", winner="p2")
        self.assertEqual(report(1),"pending")
        self.assertEqual(report(2),"agreed")
        self.assertEqual(report(1,winner="p1"),"conflicted")
        self.assertEqual(len(self.send("history",id=a["id"])),2)

    def test_dashboard_read_only(self):
        prepare(self.config)
        self.assertEqual(self.send("profile-list"), [])
        self.assertIsNone(self.send("overview")["backup_utc"])
        players = [self.send("profile-create", installation_id=str(uuid4()),
                             local_id=2**63-1, nickname="Игрок") for _ in range(2)]
        self.core.daily()
        self.assertEqual(self.send("profile-list"), sorted(players, key=lambda p: p["id"]))
        data = self.send("overview")
        self.assertEqual(data["profiles"], 2)
        self.assertEqual(data["database_bytes"], self.db.stat().st_size)
        self.assertTrue(data["backup_utc"])
        self.assertEqual(self.send("history", id=players[1]["id"]), [])
        self.assertEqual(data["pid"], os.getpid())

    def test_exclusive_and_reopen(self):
        with exclusive(self.state):
            with self.assertRaises(ValueError), exclusive(self.state):
                pass
        with exclusive(self.state):
            prepare(self.config)

    def test_upgrade_and_repeated_start(self):
        self.legacy()
        for _ in range(2):
            prepare(self.config)
            self.assertEqual(self.send("profile-show", id=self.a["id"]), self.a)
            self.assertEqual(len(self.send("history", id=self.a["id"])), 1)
        before, = (self.state / "pre-migration").iterdir()
        manifest_for(before)
        with self.assertRaises(sqlite3.IntegrityError):
            self.send("receipt", **(self.receipt | {"origin_id": str(uuid4())}))

    def test_conflicting_upgrade_is_atomic(self):
        self.legacy()
        with connection(self.db) as db:
            record_receipt(db, **(self.receipt | {"origin_id": str(uuid4())}))
        with self.assertRaises(sqlite3.IntegrityError):
            prepare(self.config)
        with connection(self.db) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM receipt").fetchone()[0], 2)
            self.assertFalse(db.execute("SELECT name FROM sqlite_master WHERE name='server_revision'").fetchone())

    def test_reject_unknown_versions(self):
        prepare(self.config)
        with connection(self.db) as db, db:
            db.execute("UPDATE server_revision SET revision=80")
        with self.assertRaises(ValueError):
            prepare(self.config)
        with connection(self.db) as db:
            db.execute("PRAGMA user_version=99")
        with self.assertRaises(ValueError):
            prepare(self.config)

    def test_live_wal_restore_and_corruption(self):
        prepare(self.config)
        with connection(self.db) as db:
            profile = create_profile(db, str(uuid4()), 123, "Committed")
            db.execute("INSERT INTO profile VALUES ('partial','temp',2,'Uncommitted')")
            self.assertGreater(Path(str(self.db) + "-wal").stat().st_size, 0)
            name = self.send("backup")["name"]
            db.rollback()
        target = Path(self.send("restore", name=name)["database"])
        with connection(target, read_only=True) as db:
            self.assertEqual([row[0] for row in db.execute("SELECT id FROM profile")], [profile["id"]])
        bad = self.send("backup")["name"]
        (self.state / "snapshots" / bad / self.db.name).write_bytes(b"corrupt")
        with self.assertRaises(ValueError):
            self.send("restore", name=bad)
        with self.assertRaises(ValueError):
            self.send("restore", name="../" + name)

    def test_backup_inventory(self):
        prepare(self.config)
        self.assertEqual(self.send("backup-list")["items"], [])
        self.core.daily()
        name = self.send("backup")["name"]
        self.send("restore", name=name)
        saved = self.send("backup-list")
        self.assertEqual((saved["daily"], saved["manual"]), (7, 5))
        self.assertEqual(len(saved["items"]), 2)
        self.assertTrue(all(item["valid"] for item in saved["items"]))
        manual, = (item for item in saved["items"] if item["manual"])
        self.assertTrue(manual["restored"])
        self.assertEqual(manual["name"], name)
        self.assertEqual(len(manual["sha256"]), 64)
        self.assertGreater(manual["size"], 0)
        with self.assertRaises(FileExistsError):
            self.send("restore", name=name)
        bad = self.send("backup")["name"]
        path = self.state / "snapshots" / bad / self.db.name
        path.write_bytes(b"damaged")
        listing = self.send("backup-list")
        self.assertEqual([item["name"] for item in listing["items"] if not item["valid"]], [bad])
        with self.assertRaises(ValueError):
            self.send("restore", name=bad)
        self.assertEqual(path.read_bytes(), b"damaged")
        self.assertFalse((self.state / "Restored" / bad).exists())

    def test_retention_and_foreign_files(self):
        prepare(self.config)
        self.core.daily()
        parent = self.state / "snapshots"
        marker = parent / "reborn-not-owned"
        marker.write_bytes(b"safe")
        self.core.daily()
        for _ in range(7):
            self.send("backup")
        self.assertEqual(len(list(parent.glob("*-manual-*"))), 5)
        self.assertEqual(len(list(parent.iterdir())), 7)
        self.assertEqual(marker.read_bytes(), b"safe")

    def policy(self, path="", **kwargs):
        config = dict(time="00:00", daily=2, manual=1, path=str(path))
        return self.send("backup-config", **{**config, **kwargs})

    def test_schedule_and_pins(self):
        from datetime import datetime
        prepare(self.config)
        for arg in (dict(time="24:00"), dict(daily=0), dict(manual=True), dict(path=str(self.state))):
            with self.assertRaises(ValueError):
                self.policy(**arg)
        self.policy(time="17:30")
        self.core.daily(datetime(2026, 12, 1, 17, 29))
        self.assertEqual(self.send("backup-list")["items"], [])
        for day in (1, 1, 2, 3):
            self.core.daily(datetime(2026, 12, day, 17, 30))
        self.assertEqual(len(self.send("backup-list")["items"]), 2)
        old = self.send("backup")
        self.send("backup-pin", **old, pinned=True)
        self.core = Core(self.config)
        self.assertEqual(self.send("backup-status")["time"], "17:30")
        for _ in range(3):
            self.send("backup")
        rows = self.send("backup-list")["items"]
        self.assertEqual([r["name"] for r in rows if r["pinned"]], [old["name"]])
        self.assertEqual(sum(r["manual"] for r in rows), 2)
        self.send("backup-pin", **old, pinned=False)
        self.send("backup")
        self.assertEqual(len(self.send("backup-list")["items"]), 3)

    def test_disconnected_volume_restart_and_conflict(self):
        prepare(self.config)
        remote = self.root / "Резерв"
        self.policy(remote)
        first = self.send("backup")
        self.core.vault.tick()
        self.assertEqual(self.send("backup-status")["state"], "offline")
        second = self.send("backup")
        self.core = Core(self.config)
        remote.mkdir()
        self.core.vault.tick()
        self.assertEqual(self.send("backup-status")["state"], "ready")
        for item in (first, second):
            self.assertEqual(manifest_for(remote / item["name"])["sha256"], item["sha256"])
        remote.rename(self.root / "unplugged")
        third = self.send("backup")
        self.core.vault.tick()
        self.assertEqual(self.send("backup-status")["state"], "offline")
        self.assertEqual(self.send("overview")["profiles"], 0)
        (self.root / "unplugged").rename(remote)
        conflict = remote / third["name"]
        conflict.mkdir()
        (conflict / self.db.name).write_bytes(b"other")
        self.core.vault.tick()
        self.assertEqual(self.send("backup-status")["state"], "conflict")
        self.assertEqual((conflict / self.db.name).read_bytes(), b"other")
        conflict.rename(remote / "keep")
        self.core.vault.tick()
        self.assertEqual(manifest_for(conflict)["sha256"], third["sha256"])
        self.policy()
        self.assertEqual(self.send("backup-status")["state"], "off")

    def test_interrupted_external_write_retries_without_publishing_partial(self):
        import vault
        from unittest.mock import patch
        prepare(self.config)
        remote = self.root / "Test destination"
        remote.mkdir()
        self.policy(remote)
        manual = self.send("backup")
        target = remote / manual["name"]
        source = self.core.cycle.local / manual["name"]
        interrupted = []

        def partial_copy(item, dest):
            with item.open("rb") as src, dest.open("xb") as dst:
                dst.write(src.read(1024))
                dst.flush()
                interrupted.append(dest.stat().st_size)
                raise OSError("Synthetic volume disconnect during write")

        with patch.object(vault, "copy_file", partial_copy):
            self.core.vault.tick()
        self.assertEqual(interrupted, [1024])
        self.assertEqual(self.send("backup-status")["state"], "offline")
        self.assertFalse(target.exists())
        self.assertFalse(any(remote.iterdir()))
        self.assertFalse(self.send("backup-list")["items"][0]["sent"])
        self.assertEqual(manifest_for(source)["sha256"], manual["sha256"])
        self.core = Core(self.config)
        self.core.vault.tick()
        self.assertEqual(self.send("backup-status")["state"], "ready")
        self.assertEqual(manifest_for(target), manifest_for(source))
        self.assertTrue(self.send("backup-list")["items"][0]["sent"])

    def test_full_recovery_interruption_and_reversal(self):
        import recovery
        from unittest.mock import patch
        prepare(self.config)
        self.send("profile-create", installation_id=str(uuid4()), local_id=71, nickname="First")
        selected = self.send("backup")
        self.send("profile-create", installation_id=str(uuid4()), local_id=72, nickname="Second")
        before = self.send("profile-list")
        with self.assertRaises(ValueError):
            recovery.replace(self.core, selected["name"], "0"*64)
        devices = self.state / "devices-v1.json"
        devices.write_bytes(b'{"enabled":true}')
        with self.assertRaises(ValueError):
            recovery.replace(self.core, selected["name"], selected["sha256"])
        second = next(p for p in before if p["nickname"] == "Second")
        bound = dict(installation=second["installation_id"], player="72")
        devices.write_text(json.dumps(dict(enabled=False, devices=[bound])))
        with self.assertRaises(ValueError):
            recovery.replace(self.core, selected["name"], selected["sha256"])
        self.assertEqual(self.send("profile-list"), before)
        devices.unlink()
        actual = recovery.install
        def crash(*args):
            actual(*args)
            raise SystemExit
        with patch.object(recovery, "install", crash), self.assertRaises(SystemExit):
            recovery.replace(self.core, selected["name"], selected["sha256"])
        self.core = Core(self.config)
        recovery.recover(self.core)
        self.assertEqual(self.send("profile-list"), before)
        safety = recovery.replace(self.core, selected["name"], selected["sha256"])
        self.assertEqual(self.send("overview")["profiles"], 1)
        self.assertIn(safety["name"], self.core.vault.policy["pins"])
        recovery.replace(self.core, safety["name"], safety["sha256"])
        self.assertEqual(self.send("profile-list"), before)

    @unittest.skipUnless(os.name == "nt", "Windows volumes")
    def test_unc_rejected_before_access(self):
        with self.assertRaises(ValueError):
            local_root(Path(r"\\invalid.example\share\data"))


if __name__ == "__main__":
    unittest.main()
