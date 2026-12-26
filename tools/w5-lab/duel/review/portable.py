"""Cross-check publishable W5.3.5 tables without .NET or local game resources."""

import csv
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from trace_report import balance, exact


def read(path):
    with open(path) as f:
        return list(csv.DictReader(f))


def sign(n):
    return int(n > 0) - int(n < 0)


def relative(w, seat):
    return 0 if w == "draw" else 1 if w == seat else -1


def gaps(rounds, games):
    last = Counter()
    carry = Counter()
    for r in rounds:
        g = games[r["game"]]
        seat = r["first_action"]
        me = seat.lower()
        other = "p2" if me == "p1" else "p1"
        if str(r["r"]) == "2":
            lead = int(r["open_" + me + "_score"]) - int(r["open_" + other + "_score"])
            carry[sign(lead), int(r["first_action_pass"])] += 1
        if str(r["r"]) == "3" and r["last_nonpass"]:
            who = r["last_nonpass"]
            pair = int(r["open_p1_hand"]) - int(r["open_p2_hand"])
            last[sign(pair if who == "P1" else -pair), relative(g["winner"], who)] += 1
    print("R2 (sign of opening lead, immediate pass)", carry)
    print("R3 (sign of hand gap for final nonpass, outcome)", last)
    print(
        "R3 all", Counter({n: sum(v for (_, w), v in last.items() if w == n) for n in [-1, 0, 1]})
    )


def report(root):
    matches = read(root / "W5_3_5_MATCHES.csv")
    rounds = read(root / "W5_3_5_ROUNDS.csv")
    groups = {}
    assert len(matches) == 82
    assert {r["variant"] for r in rounds} == {r["variant"] for r in matches}
    for mode, n in (
        ("timed", 8),
        ("control", 16),
        ("repair", 16),
        ("queue", 16),
        ("finish", 16),
        ("targets", 4),
        ("link", 4),
        ("inspect", 2),
    ):
        rows = [r for r in matches if r["variant"] == mode]
        rs = [x for x in rounds if x["variant"] == mode]
        games = groups[mode] = {x["game"]: x for x in rows}
        assert len(rows) == len(games) == n
        assert {(r["game"], int(r["r"])) for r in rs} == {
            (g["game"], i + 1) for g in rows for i, _ in enumerate(g["rounds"].split())
        }
        assert len(rs) == sum(len(g["rounds"].split()) for g in rows)
        for r in rs:
            assert (
                r["end_p1_score"] + ":" + r["end_p2_score"]
                == games[r["game"]]["rounds"].split()[int(r["r"]) - 1]
            )
        print(mode, len(rows), len(rs))
        if mode not in ("inspect", "link"):
            balance(rows)
        print(
            {
                k: sum(int(r[k]) for r in rows)
                for k in (
                    "decisions",
                    "worker_replies",
                    "fallbacks",
                    "budget_keeps",
                    "pass_win",
                    "driver_no_request",
                    "driver_in_stack",
                    "driver_seltkirk",
                    "economy_changes",
                    "economy_to_pass",
                    "economy_to_pass_r2",
                    "unfinished",
                    "play_outside",
                    "stack_outside",
                    "queued",
                    "expired",
                    "delivered",
                    "abandoned",
                    "simulations",
                    "redundant",
                    "sent",
                )
                if rows[0].get(k)
            }
        )
        if mode in ("control", "timed"):
            gaps(rs, games)
        elif mode not in ("targets", "link", "inspect"):
            assert games.keys() == groups["control"].keys()
            print("changed games", sum(g["first_change"] != "" for g in rows))
            print(
                "changed outcomes",
                sum(g["winner"] != groups["control"][k]["winner"] for k, g in games.items()),
            )
    eco = read(root / "W5_3_5_ECONOMY.csv")
    assert len(eco) == sum(int(g["economy_changes"]) for g in groups["timed"].values())
    assert Counter(row["game"] for row in eco if row["after"] == "pass") == Counter(
        {k: int(g["economy_to_pass"]) for k, g in groups["timed"].items()}
    )
    print("economic switches", Counter((row["rule"], row["after"] == "pass") for row in eco))
    ps = read(root / "W5_3_5_PASSES.csv")
    assert len(set(r["game"].split("-")[0] for r in ps)) == len(ps)
    for mirror in (True, False):
        subset = [p for p in ps if (int(p["game"].split("-")[0]) <= 9112) == mirror]
        print(
            "mirrored decks",
            mirror,
            Counter((int(p["pass_result"]), int(p["play_result"])) for p in subset),
        )
    flips = [p for p in ps if p["pass_result"] == "-1" and p["play_result"] == "1"]
    print("loss to win, new R1", Counter(p["play_r1"] for p in flips))
    for k in ("r1", "result", "r3_gap", "r3_last"):
        pairs = [
            (int(p["pass_" + k]), int(p["play_" + k]))
            for p in ps
            if p["pass_" + k] and p["play_" + k]
        ]
        delta = [b - a for a, b in pairs]
        print(
            k,
            "before",
            Counter(x for x, _ in pairs),
            "after",
            Counter(y for _, y in pairs),
            "changes",
            Counter(map(sign, delta)),
            "p",
            float(exact(delta)),
        )
    print(
        "by tier",
        Counter((p["tier"], sign(int(p["play_result"]) - int(p["pass_result"]))) for p in ps),
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    report(Path(sys.argv[1]))
