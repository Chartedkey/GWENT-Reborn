"""Audit recorded outcomes, accounting for shared starting positions."""

import csv
import json
from pathlib import Path
from collections import defaultdict, Counter
from itertools import product
from fractions import Fraction


def records(name, *, allow_local=False):
    config = json.loads(Path(name + ".json").read_text())
    batch = isinstance(config, list)
    if not batch:
        config = [config]
    prior = config[0]["P1"]["Mode"] == "candidate"
    settings = {}
    decisions = []
    k = 0
    with open(name + ".log") as f:
        for line in f:
            kind, _, payload = line.partition(" ")
            if kind not in {"START", "SETTINGS", "MATCH", "DECISION"}:
                continue
            row = json.loads(payload)
            cfg = config[k]
            if kind == "START":
                assert row == {"k": k, "Seed": cfg["Seed"], "First": cfg["First"]}
            elif kind == "SETTINGS":
                assert row["seat"] not in settings
                settings[row["seat"]] = row
            elif kind == "DECISION":
                decisions.append(row)
            else:
                assert row["opener"] == cfg["First"] and row["finishReason"] == "Normal"
                assert row["winner"] in ("P1", "P2", "draw") and len(row["scores"]) in (2, 3)
                assert {cfg[p]["Tier"] for p in ("P1", "P2")} == {"hard", "impossible"}

                def deck(seat):
                    x = Path(cfg[seat]["Deck"]).stem
                    return x.split("-")[1] if x.startswith("gwentdb-") else x.removeprefix("snapshot3-")

                rec = dict(
                    mode="short" if batch else ("prior" if prior else "clock"),
                    seed=cfg["Seed"],
                    deck1=deck("P1"),
                    deck2=deck("P2"),
                    p1=cfg["P1"]["Tier"],
                    p2=cfg["P2"]["Tier"],
                    opener=row["opener"],
                    winner=row["winner"],
                    side=(
                        "draw"
                        if row["winner"] == "draw"
                        else ("first" if row["opener"] == row["winner"] else "second")
                    ),
                    tier="draw" if row["winner"] == "draw" else cfg[row["winner"]]["Tier"],
                    rounds=" ".join(f"{a}:{b}" for a, b in row["scores"]),
                    moves=row["moves"],
                    decisions=len(decisions),
                    fallbacks=sum(d["fallback"] for d in decisions),
                    seconds=round(row["seconds"], 2),
                )
                for seat in ["P1", "P2"]:
                    p = cfg[seat]
                    s = settings[seat]
                    assert s["tier"] == p["Tier"] and s["mode"] == ("candidate" if prior else "baseline")
                    hard = p["Tier"] == "hard"
                    assert s["timeBudgetMs"] == (
                        0 if batch else ((500 if hard else 1250) if prior else (3333 if hard else 6666))
                    )
                    assert s["Iterations"] == (
                        (20 if hard else 40) if batch else (50000 if hard else 100000)
                    )
                    assert s["Extend"] == (1 if batch else (1.2 if prior and not hard else 1.5))
                    ds = [d for d in decisions if d["seat"] == seat]
                    assert ds and [d["index"] for d in ds] == list(range(len(ds)))
                    plays = [d for d in ds if d["request"] == "PlayCard"]
                    rec[seat + "_plays"] = len(plays)
                    rec[seat + "_play_sims"] = sum(d["simulations"] for d in plays)
                    rec[seat + "_play_ms"] = round(sum(d["milliseconds"] for d in plays))
                actual = next(d["seat"] for d in decisions if d["request"] == "PlayCard")
                assert actual == row["opener"]
                assert allow_local or not rec["fallbacks"]
                if not batch:
                    rec["budget_keeps"] = sum(d["budgetKeep"] for d in decisions)
                    rec["worker_replies"] = sum(
                        d["source"].startswith("workers 1/1/1 ") for d in decisions
                    )
                else:
                    rec["budget_keeps"] = ""
                    rec["worker_replies"] = ""
                yield rec
                k += 1
                decisions = []
                settings = {}
    assert not settings and not decisions and k == len(config), (name, k, len(config))


def blocks(rows):
    by = defaultdict(list)
    for r in rows:
        by[(r["mode"], r["seed"], r["deck1"], r["deck2"])].append(r)
    for key, games in by.items():
        assert len(games) == 4 and {(r["opener"], r["p1"]) for r in games} == set(
            product(["P1", "P2"], ["hard", "impossible"])
        ), key
    return list(by.values())


def summary(rows):
    groups = blocks(rows)
    print(
        rows[0]["mode"], len(rows), len(groups), "blocks, decisions:", sum(r["decisions"] for r in rows)
    )
    for k, target in [("tier", "impossible"), ("side", "second"), ("winner", "P2")]:
        diff = [sum(0 if r[k] == "draw" else 1 if r[k] == target else -1 for r in g) for g in groups]
        # Two-sided sign-flip sensitivity check, counting one independent unit per seed.
        tail = sum(
            abs(sum(v * s for v, s in zip(diff, sign))) >= abs(sum(diff))
            for sign in product([-1, 1], repeat=len(diff))
        )
        print(k, dict(Counter(r[k] for r in rows)), diff, "p", float(Fraction(tail, 2 ** len(diff))))
    print(
        "Impossible opens / replies",
        Counter(
            ("opens" if r[r["opener"].lower()] == "impossible" else "replies", r["tier"]) for r in rows
        ),
    )
    print(
        "block shifts",
        Counter(
            tuple(sorted(r["tier"] for r in group if r["p1"] == tier))
            for group in groups
            for tier in ["hard", "impossible"]
        ),
    )
    print(
        "first round",
        Counter(
            "tie" if x == y else "first" if (x > y) == (r["opener"] == "P1") else "second"
            for r in rows
            for x, y in [map(int, r["rounds"].split()[0].split(":"))]
        ),
    )


if __name__ == "__main__":
    import sys

    if not __debug__ or len(sys.argv)<2:
        raise SystemExit("Pass match names without extensions and enable assertions")
    games = [g for n in sys.argv[1:] for g in records(n)]
    for mode in ("clock", "prior", "short"):
        data = [r for r in games if r["mode"] == mode]
        if data:
            summary(data)
    with open("matches.csv", "w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=games[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(games)
