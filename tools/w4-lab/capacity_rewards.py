"""Full-collection regression for the experimental W4 match ledger."""
from datetime import datetime, timezone
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
from uuid import uuid4

from capacity import candidate, check, sample


def run(root):
    import economy
    import matches
    from profile_contract import parse
    from progression import _record
    from test_economy import session
    from test_progression import fresh, inspect, issue

    lab, player, _ = fresh(root / "test")
    issue(lab, player)
    args = session(lab, player)
    data = sample(99_995)
    data.update(level=3, experience=900)
    with lab.transaction() as db:
        _record(db, player["id"], 42, 1, "fixture/boundary", data, {})
    del data

    def command(action, base, **params):
        return economy.execute(*args, request=str(uuid4()), base=base, action=action, **params)

    opening = command("open", 2)
    command("choose", 3, opening=opening["opening"], index=1)
    before = inspect(lab, player)
    full = parse(before[0]["payload"])
    check(len(full["cards"]) == 100_000 and full["inventory"]["1"] == 2, "Wrong capacity")
    game = str(uuid4())
    matches.register(lab, game, mode="casual", p1=player["id"],
                     finished=datetime(2026, 12, 21, 12, tzinfo=timezone.utc), zone=timezone.utc)
    report = dict(game=game, score=(2, 0), winner="p1")
    # Force the existing random-card branch of the 2-crown reward.
    with patch("rewards.crown_award", return_value={"random_card": 1}):
        try:
            matches.submit(*args, **report)
        except ValueError:
            pass
        else:
            raise AssertionError("Over-capacity match must fail atomically")
        check(inspect(lab, player) == before, "Pending result changed the ledger")
        with lab.transaction() as db:
            check(not db.execute("SELECT 1 FROM w4_grant WHERE game=?", (game,)).fetchone(),
                  "Lost reward marker")
        del before
        command("mill_spares", 4)
        after_mill = parse(inspect(lab, player)[0]["payload"])
        result = matches.submit(*args, **report)
        check(result["status"] == "settled" and matches.submit(*args, **report) == result,
              "Report replay")
    final = parse(inspect(lab, player)[0]["payload"])
    check(final["experience"] == 1025 and result["receipt"]["end"] == 2 and
          len(final["cards"]) == len(after_mill["cards"]) + 1 and
          final["inventory"] == full["inventory"] and final["decks"] == full["decks"],
          "Inconsistent reward or deck")
    print("PASS 99995 + 5, atomic rejection, explicit mass mill, retry, single credit")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        candidate(root, Path(sys.argv[1]).resolve(strict=True))
        run(root)
