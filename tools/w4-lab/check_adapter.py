"""Optional acceptance run with the pinned launcher adapter and a local test transport."""
from datetime import datetime, timezone
from pathlib import Path
import sys
import tempfile
from uuid import uuid4

import progression as w4
from economy import PREMIUM, execute, grant_premium, pending
from offline import Device
from kegs import POOLS
from matches import register, submit
from profile_contract import parse, project
from profile_data import exchange
from store import connection
from test_progression import fresh, inspect, issue


def check(tools):
    sys.path.insert(0, str(tools.resolve(strict=True)))
    from profile_sync import sync
    from unified_profiles import connect, database

    for key in w4.CANDIDATES:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            lab, person, other = fresh(root / "server")
            issue(lab, person, key)
            client = root / "client"
            client.mkdir()
            config = {"player": "42", "pin": "0" * 64}

            def read(session, action, body):
                if action != "profile" or body != {"op": "read"}:
                    raise AssertionError("Unexpected write from the launcher")
                with connection(lab.database) as db:
                    return exchange(db, person["installation_id"], session["player"],
                                    dict(body, player=session["player"]))

            preview = sync(client, config, "preview", read)
            if preview["code"] != "restore":
                raise AssertionError(preview)
            if sync(client, config, "restore", read, preview["stamp"]) != "restored":
                raise AssertionError(key)
            if sync(client, config, "sync", read) != "current":
                raise AssertionError(key)
            with connect(database(client, "offline"), read_only=True) as db:
                row, = db.execute("SELECT id,data FROM users").fetchall()
                if row[0] != 42 or project(parse(row[1]), 42) != parse(inspect(lab, person)[0]["payload"]):
                    raise AssertionError("Mismatch in local SQLite")
            session = (lab, person["installation_id"], 42, person["id"])
            opened = execute(*session, request=str(uuid4()), base=1, action="open")
            if sync(client, config, "sync", read) != "downloaded" or pending(*session) != opened:
                raise AssertionError("Opening was lost during sync")
            execute(*session, request=str(uuid4()), base=2, action="choose",
                    opening=opened["opening"], index=1)
            if sync(client, config, "sync", read) != "downloaded" or pending(*session) is not None:
                raise AssertionError("Choice not reflected")
            if sync(client, config, "sync", read) != "current":
                raise AssertionError("Unstable profile")
            with connect(database(client, "offline"), read_only=True) as db:
                saved = parse(db.execute("SELECT data FROM users WHERE id=42").fetchone()[0])
                if (project(saved, 42) != parse(inspect(lab, person)[0]["payload"])
                        or len(saved["cards"]) != len(parse(row[1])["cards"]) + 5
                        or saved["inventory"] != {"1": 2}):
                    raise AssertionError("Wrong collection after keg choice")
            # Test resources only. Use a missing common card for an exact cost cycle.
            state = project(saved, 42)
            state.update(level=3, experience=900)
            for currency, balance in zip(state["currencies"], (100, 30, 100)):
                currency["amount"] = balance
            with lab.transaction() as db:
                w4._record(db, person["id"], 42, 3, "fixture/balance", state, {})
            owned = {c["card_definition"]["card_template_id"] for c in state["cards"]}
            tid = next(t for t in POOLS[1] if t not in owned)
            for base, action in enumerate(("buy", "craft", "upgrade", "mill"), start=4):
                args = {}
                if action == "craft":
                    args = dict(template=tid, premium=False)
                elif action in ("upgrade", "mill"):
                    args = dict(instance=instance)
                result = execute(*session, request=str(uuid4()), base=base, action=action, **args)
                if action == "craft":
                    instance = result["instance"]
                if sync(client, config, "sync", read) != "downloaded":
                    raise AssertionError(action)
                with connect(database(client, "offline"), read_only=True) as db:
                    local = parse(db.execute("SELECT data FROM users WHERE id=42").fetchone()[0])
                if project(local, 42) != parse(inspect(lab, person)[0]["payload"]):
                    raise AssertionError("Wrong snapshot after " + action)
            if ([c["amount"] for c in local["currencies"]] != [0, 10, 20]
                    or local["inventory"] != {"1": 3} or local["cards"] != saved["cards"]
                    or local["decks"] != saved["decks"]):
                raise AssertionError("Incorrect balances or deck after crafting cycle")
            if inspect(lab, other) != (None, []):
                raise AssertionError("Wrong profile changed")
            # Check thresholds, a separate closed lab item and a deferred choice.
            for _ in range(3):
                game = str(uuid4())
                register(lab, game, mode="casual", p1=person["id"],
                         finished=datetime(2026, 12, 21, 12, tzinfo=timezone.utc),
                         zone=timezone.utc)
                report = submit(*session, game=game, score=(2, 0), winner="p1")
            if report["receipt"]["end"] != 6:
                raise AssertionError("Wrong day")
            if sync(client, config, "sync", read) != "downloaded":
                raise AssertionError("Missing reward snapshot")
            award = grant_premium(*session, award_id=str(uuid4()))
            if sync(client, config, "sync", read) != "downloaded":
                raise AssertionError("Missing unopened item")
            with connect(database(client, "offline"), read_only=True) as db:
                closed = parse(db.execute("SELECT data FROM users WHERE id=42").fetchone()[0])
            if (closed["inventory"].get(PREMIUM) != 1
                    or project(closed, 42) != parse(inspect(lab, person)[0]["payload"])):
                raise AssertionError("Wrong inventory before opening")
            packet = execute(*session, request=str(uuid4()), base=award["revision"], action="open_premium")
            execute(*session, request=str(uuid4()), base=packet["revision"], action="choose",
                    opening=packet["opening"], index=1)
            if sync(client, config, "sync", read) != "downloaded":
                raise AssertionError("Missing collection snapshot")
            with connect(database(client, "offline"), read_only=True) as db:
                local = parse(db.execute("SELECT data FROM users WHERE id=42").fetchone()[0])
            if (project(local, 42) != parse(inspect(lab, person)[0]["payload"])
                    or local["experience"] != 1275 or local["filled_cells"] != 3
                    or local["currencies"][0]["amount"] < 100
                    or not all(c["card_definition"]["premium"] for c in local["cards"][-5:])):
                raise AssertionError("Wrong rewards in the downloaded profile")
            device = Device(root / "cache.sqlite3")
            at = datetime(2026, 12, 22, 10, tzinfo=timezone.utc)
            device.sync(*session, at=at, zone=timezone.utc)
            for _ in range(6):
                device.play(str(uuid4()), finished=at, score=(2, 0), winner="p1")
            replies = device.sync(*session, at=at, zone=timezone.utc)
            if sum("quest" in g for r in replies for g in r["receipt"]["grants"]) != 3:
                raise AssertionError("Wrong number of daily grants")
            if sync(client, config, "sync", read) != "downloaded":
                raise AssertionError("Missing offline progress")
            with connect(database(client, "offline"), read_only=True) as db:
                after = parse(db.execute("SELECT data FROM users WHERE id=42").fetchone()[0])
            if (project(after, 42) != parse(inspect(lab, person)[0]["payload"])
                    or after["experience"] != 2025
                    or after["currencies"][0]["amount"] < local["currencies"][0]["amount"] + 240):
                raise AssertionError("Wrong offline rewards")
            print("PASS", key)


if __name__ == "__main__":
    check(Path(sys.argv[1]))
