"""Optional acceptance run with the pinned launcher adapter and a local test transport."""
from pathlib import Path
import sys
import tempfile

import progression as w4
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
            if inspect(lab, other) != (None, []):
                raise AssertionError("Wrong profile changed")
            print("PASS", key)


if __name__ == "__main__":
    check(Path(sys.argv[1]))
