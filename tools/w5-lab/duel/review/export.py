"""Run after all lanes finish, from inside the private scratch directory."""

import json
import re
import sys
from collections import Counter
from pathlib import Path

from portable import read, report
from results import clock, copies, pairs, traces, write_csv


def correlate(rows):
    checks = [
        json.loads(line[6:])
        for line in Path("link.log").read_text().splitlines()
        if line.startswith("CHECK ")
    ]
    records = [
        json.loads(line[5:])
        for line in Path("link.log").read_text().splitlines()
        if line.startswith("LINK ")
    ]
    assert len(checks) == 4 and all(r["parsed"] for r in records)
    for k in ("plays", "invalid"):
        print(k, sum(x[k] for x in checks))
    print("Link", Counter((r["kind"], r["move"], r["same"], r["valid"]) for r in records))
    assert sum(x["kind"] == "play" for x in records) == sum(g["driver_no_request"] for g in rows)
    assert sum(x["kind"] == "stack" for x in records) == sum(g["driver_in_stack"] for g in rows)


def economics():
    for seed in [9201, 9202]:
        for lane in range(4):
            for g, _, ds, _ in traces(f"w{seed}{lane}"):
                for d in ds:
                    tie = d["tie"] or ""
                    if not tie.startswith(("First:", "FirstWithMoreCards:", "SecondAfterWin:")):
                        continue
                    kind, rest = tie.split(": ", 1)
                    before, after = rest.split(" -> ")
                    a, v1, m1 = before.rsplit(" ", 2)
                    b, v2, m2 = after.rsplit(" ", 2)
                    assert d["request"] == "PlayCard" and b == d["choice"]
                    seat = d["seat"].lower()
                    me = d["state"][seat]
                    op = d["state"]["p2" if seat == "p1" else "p1"]
                    yield dict(
                        game=g["game"],
                        seat=d["seat"],
                        tier=g[seat],
                        decision=d["index"],
                        round=d["round"],
                        rule=kind,
                        score_gap=me["score"] - op["score"],
                        hand_gap=me["hand"] - op["hand"],
                        before=a.split(":")[0],
                        visits_before=v1,
                        mean_before=m1,
                        after=b.split(":")[0],
                        visits_after=v2,
                        mean_after=m2,
                    )


def assemble(root):
    write_csv(root / "W5_3_5_ECONOMY.csv", list(economics()))
    games = []
    rounds = []
    reference = {}
    for mode in ("timed", "control", "repair", "queue", "finish", "link", "targets", "inspect"):
        if mode in ("link", "targets", "inspect"):
            items = list(traces(mode))
            assert len(items) == (2 if mode == "inspect" else 4)
            results = [x[0] for x in items]
            states = [r for x in items for r in x[1]]
            if mode == "link":
                correlate(results)
            if mode == "inspect":
                events = [
                    json.loads(line[5:])
                    for line in Path("inspect.log").read_text().splitlines()
                    if line.startswith("LINK ")
                ]
                assert len(events) == sum(
                    g["driver_in_stack"] + g["driver_no_request"] for g in results
                )
                print(
                    "inspect last target",
                    Counter((ev["kind"], ev["move"], ev["detail"]) for ev in events),
                )
            for x, _, ds, _ in items:
                g, actions = reference[x["game"]]
                choices = [d["choice"] for d in ds]
                diff = next(
                    (i for i, (lft, rgt) in enumerate(zip(actions, choices)) if lft != rgt), None
                )
                if diff is None:
                    assert len(actions) == len(choices)
                x["first_change"] = diff if diff is not None else ""
                if mode in ("link", "inspect"):
                    assert diff is None and all(
                        g[k] == x[k] for k in ("rounds", "driver_no_request", "driver_in_stack")
                    )
            print(
                mode,
                [
                    (
                        x["game"],
                        x["first_change"],
                        x["rounds"],
                        x["driver_no_request"],
                        x["driver_in_stack"],
                        x["unfinished"],
                    )
                    for x in results
                ],
            )
        else:
            results = read(mode + ".csv")
            states = read(mode + "_rounds.csv")
            if mode == "control":
                reference = {
                    g["game"]: (g, [d["choice"] for d in ds]) for g, _, ds, _ in traces("control")
                }
        games.extend(dict(variant=mode, **g) for g in results)
        rounds.extend(dict(variant=mode, **r) for r in states)
    cols = list(dict.fromkeys(k for row in games for k in row))
    write_csv(root / "W5_3_5_MATCHES.csv", [{k: g.get(k, "") for k in cols} for g in games])
    write_csv(root / "W5_3_5_ROUNDS.csv", rounds)
    write_csv(root / "W5_3_5_PASSES.csv", read("passes.csv"))
    for name in [
        "control.log",
        "finish.log",
        "queue.log",
        "targets.log",
        "repair.log",
        "base.log",
        "branch.log",
    ] + [f"pwarm{i}" for i in range(4)]:
        names = Counter()
        for line in Path(name).read_text().splitlines():
            if "but there was no request for it" in line or "already in Execution Stack" in line:
                m = re.search(r"Card: (.+?) Id:", line)
                names[m[1] if m else "other"] += 1
        print(name, names)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    root = Path(sys.argv[1])
    pairs(root / "W5_3_4_MATCHES.csv")
    copies()
    clock()
    assemble(root)
    report(root)
