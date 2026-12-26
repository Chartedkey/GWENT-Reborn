"""Audit successful game traces. Emit aggregates, never paths, hands or raw logs."""

import csv
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from timed import verify_warm
from trace_report import balance, detail, exact, write_csv


def evidence(name):
    stats = None
    pt = None
    phases = Counter()
    copies = {}
    with open(name + ".log") as f:
        for line in f:
            k, _, v = line.partition(" ")
            if k == "POINT":
                assert pt is None
                pt = json.loads(v)
            elif k == "PHASE":
                phases[v.strip()] += 1
            elif k == "COPY":
                copy = json.loads(v)
                assert copy["seat"] not in copies
                copies[copy["seat"]] = copy["CloneExact"]
            elif k == "FINISH":
                assert stats is None
                stats = json.loads(v)
                assert stats["redundant"] >= 0 and stats["sent"] >= 0
            elif k == "QUEUE":
                assert stats is None
                stats = json.loads(v)
                assert stats["queued"] > 0 and stats["queued"] == sum(
                    stats[key] for key in ("delivered", "expired", "abandoned")
                )
            elif k == "MATCH":
                yield pt, phases, copies, stats
                stats = None
                pt = None
                phases = Counter()
                copies = {}


def traces(name):
    from trace_report import streams

    for (g, rounds), (ev, _), (pt, phases, copies, stats) in zip(
        detail(name), streams(name), evidence(name), strict=True
    ):
        ds = [d for k, d in ev if k == "DECISION"]
        plays = [d for d in ds if d["request"] == "PlayCard"]
        ties = [
            d
            for d in plays
            if d["tie"]
            and d["tie"].startswith(("First:", "FirstWithMoreCards:", "SecondAfterWin:"))
        ]
        g["economy_changes"] = len(ties)
        g["economy_to_pass"] = sum(d["choice"] == "pass" for d in ties)
        g["economy_to_pass_r2"] = sum(d["choice"] == "pass" and d["round"] == 2 for d in ties)
        g["simulations"] = sum(d["simulations"] for d in ds)
        if name in ("queue", "targets", "finish", "inspect"):
            assert stats
            g.update(stats)
        if name in ("control", "repair", "queue", "link", "targets", "finish", "inspect"):
            assert copies == dict.fromkeys(("P1", "P2"), name == "repair")
            for kind, key in [("play", "driver_no_request"), ("stack", "driver_in_stack")]:
                assert phases[kind + " search"] + phases[kind + " live"] == g[key]
                g[kind + "_search"] = phases[kind + " search"]
                g[kind + "_outside"] = phases[kind + " live"]
        for r in rounds:
            moves = [d["seat"] for d in plays if d["round"] == r["r"] and d["choice"] != "pass"]
            r["last_nonpass"] = moves[-1] if moves else ""
        yield g, rounds, ds, pt


def fingerprint(d):
    return tuple(
        d[k]
        for k in (
            "seat",
            "request",
            "index",
            "seed",
            "round",
            "state",
            "simulations",
            "tie",
            "choice",
        )
    )


def check_point(a, b, pt):
    assert pt and pt["alt"] and pt["alt"] != "pass"
    keys = ("seat", "index", "seed", "state")
    (idx,) = [i for i, d in enumerate(a) if all(d[k] == pt[k] for k in keys)]
    assert [fingerprint(d) for d in a[:idx]] == [fingerprint(d) for d in b[:idx]]
    x, y = a[idx], b[idx]
    assert (
        fingerprint(x)[:-1] == fingerprint(y)[:-1]
        and x["request"] == "PlayCard"
        and x["round"] == 1
    )
    assert x["choice"] == "pass" and y["choice"] == pt["alt"]
    return idx


def outcome(w, seat):
    return 0 if w == "draw" else 1 if w == seat else -1


def pairs(previous):
    with open(previous) as f:
        old = {r["game"]: r for r in csv.DictReader(f)}
    data = []
    assert len(json.loads(Path("base.json").read_text())) == 23
    assert Path("base.json").read_bytes() == Path("branch.json").read_bytes()
    for (a, ra, da, p), (b, rb, db, q) in zip(traces("base"), traces("branch"), strict=True):
        assert a["game"] == b["game"] and p == q
        assert all(
            str(a[k]) == old[a["game"]][k]
            for k in ("deck1", "deck2", "rounds", "decisions", "winner")
        )
        if p is None or not p["alt"]:
            assert list(map(fingerprint, da)) == list(map(fingerprint, db))
            print("omitted", a["game"])
            continue
        idx = check_point(da, db, p)
        seat = p["seat"]
        me = seat.lower()
        opp = "p2" if me == "p1" else "p1"
        s = p["state"]
        assert ra[0]["pass1"] == seat and not ra[0]["auto1"] and not s[opp]["passed"]
        lead = s[me]["score"] - s[opp]["score"]
        assert lead > 0
        row = dict(
            game=a["game"],
            seat=seat,
            tier=a[me],
            opened=int(a["opener"] == seat),
            lead=lead,
            hand_gap=s[me]["hand"] - s[opp]["hand"],
            prior_decisions=idx,
            pass_visits=p["passVisits"],
            other_visits=p["altVisits"],
            economy=int(bool(p["tie"] and p["tie"].startswith("FirstWithMoreCards:"))),
        )
        for mode, g, rs in (("pass", a, ra), ("play", b, rb)):
            row[mode + "_scores"] = g["rounds"]
            row[mode + "_r1"] = outcome(rs[0]["winner"], seat)
            row[mode + "_result"] = outcome(g["winner"], seat)
            row[mode + "_r3_gap"] = (
                rs[2]["open_" + me + "_hand"] - rs[2]["open_" + opp + "_hand"]
                if len(rs) == 3
                else ""
            )
            row[mode + "_r3_last"] = (
                outcome(rs[2]["last_nonpass"], seat)
                if len(rs) == 3 and rs[2]["last_nonpass"]
                else ""
            )
        data.append(row)
    assert len(data) == len({r["game"].split("-")[0] for r in data})
    write_csv("passes.csv", data)
    for k in ["r1", "result"]:
        v = [x["play_" + k] - x["pass_" + k] for x in data]
        print(k, Counter((x["pass_" + k], x["play_" + k]) for x in data), float(exact(v)))
    for k in ["lead", "hand_gap", "tier", "opened", "economy"]:
        print(
            k,
            Counter(
                (x[k] if k != "lead" else x[k] <= 5, x["play_result"] - x["pass_result"])
                for x in data
            ),
        )


def totals(games):
    print(
        "counts",
        {
            k: sum(int(g[k] or 0) for g in games)
            for k in (
                "decisions",
                "fallbacks",
                "worker_replies",
                "partial_replies",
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
            )
            if k in games[0]
        },
    )
    balance(games)


def copies():
    a = list(traces("control"))
    assert len(a) == 16
    for name in ["control", "repair", "queue", "finish"]:
        seq = a if name == "control" else list(traces(name))
        changes = []
        for (x, _, u, _), (y, _, v, _) in zip(a, seq, strict=True):
            assert all(x[key] == y[key] for key in ["game", "deck1", "deck2", "p1", "opener"])
            diff = next(
                (
                    i
                    for i, (left, right) in enumerate(zip(u, v))
                    if left["choice"] != right["choice"]
                ),
                None,
            )
            if diff is None:
                assert len(u) == len(v)
            y["first_change"] = diff if diff is not None else ""
            changes.append((diff, x["winner"] != y["winner"]))
        print(name, "first change (zero based), winner changed", changes)
        games = [g for g, _, _, _ in seq]
        totals(games)
        write_csv(name + ".csv", games)
        write_csv(name + "_rounds.csv", [row for _, rs, _, _ in seq for row in rs])


def clock():
    print([verify_warm("warm" + str(i)) for i in range(4)])
    data = [t for seed in [9201, 9202] for i in range(4) for t in traces(f"w{seed}{i}")]
    games = [g for g, _, _, _ in data]
    assert len(games) == 8 and all(g["workers"] == 1 for g in games)
    totals(games)
    write_csv("timed.csv", games)
    write_csv("timed_rounds.csv", [row for _, rs, _, _ in data for row in rs])
    for g, rs, ds, _ in data:
        print(
            g["game"],
            g["rounds"],
            g["tier"],
            g["side"],
            [(d["round"], d["tie"]) for d in ds if d["tie"] and d["choice"] == "pass"],
        )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    {"pairs": pairs, "clock": clock, "copies": copies}[sys.argv[1]](*sys.argv[2:])
