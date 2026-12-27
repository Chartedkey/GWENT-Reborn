"""Validate and summarize a published W5.3.7 table with no engine installation."""

import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from trace_report import exact


def sign(x):
    return int(x > 0) - int(x < 0)


def verify(row):
    assert row["impossible"] in ("P1", "P2") and row["opener"] in ("P1", "P2")
    scores = [list(map(int, x.split(":"))) for x in row["scores"].split()]
    assert len(scores) in (2, 3)
    margin = [sign(a - b) * (1 if row["impossible"] == "P1" else -1) for a, b in scores]
    assert int(row["outcome"]) == sign(sum(margin)) and margin[0] == int(row["r1"])
    assert (len(scores) == 3) == (row["r3_hand"] != "")
    assert int(row["fallbacks"]) == int(row["unfinished"]) == 0
    assert 0 <= int(row["my_simulations"]) <= 40 * int(row["my_decisions"])
    assert (
        0
        <= int(row["simulations"]) - int(row["my_simulations"])
        <= 20 * (int(row["decisions"]) - int(row["my_decisions"]))
    )
    assert float(row["cpu_ms"]) > 0 and float(row["my_ms"]) > 0
    assert 0 <= int(row["shifted"]) <= int(row["calls"]) <= int(row["my_simulations"])
    if row["variant"] == "stock":
        assert int(row["calls"]) == 0


def pairs(rows):
    groups = defaultdict(dict)
    for r in rows:
        verify(r)
        entry = groups[int(r["position"])]
        assert r["variant"] not in entry
        entry[r["variant"]] = r
    assert set(groups) == set(range(48))
    result = []
    for i, d in sorted(groups.items()):
        assert set(d) == {"stock", "reserve"}
        a, b = d["stock"], d["reserve"]
        assert all(
            a[k] == b[k]
            for k in (
                "seed",
                "opener",
                "deck1",
                "deck2",
                "impossible",
                "first",
                "request",
                "lead",
                "hand_gap",
            )
        )
        if a["first"] == "":
            assert all(a[k] == b[k] for k in ("scores", "decisions", "simulations", "r2_hand"))
        else:
            assert int(b["shifted"]) > 0
        result.append((a, b))
    cases = {
        (int(a["seed"]), a["deck1"], a["deck2"], a["impossible"], a["opener"]) for a, b in result
    }
    assert len(cases) == 48
    assert Counter(k for k, *_ in cases) == {
        k: (8 if (k - 9501) % 4 < 2 else 4) for k in range(9501, 9509)
    }
    assert all(
        (k, b, a, i, j) in cases
        for k, a, b, *_ in cases
        for i in ("P1", "P2")
        for j in ("P1", "P2")
    )
    return result


def delta(pair, key="outcome"):
    return int(pair[1][key]) - int(pair[0][key])


def share(ps, i):
    return mean((int(p[i]["outcome"]) + 1) * 50 for p in ps)


def describe(name, ps):
    print(
        name,
        len(ps),
        [tuple(sum(int(p[i]["outcome"]) == x for p in ps) for x in (1, 0, -1)) for i in (0, 1)],
        [round(share(ps, i), 3) for i in (0, 1)],
        "pp",
        round(share(ps, 1) - share(ps, 0), 3),
        Counter(sign(delta(p)) for p in ps),
    )


def report(rows):
    ps = pairs(rows)
    describe("all", ps)
    for key, predicate in [
        ("A", lambda a: int(a["seed"]) <= 9504),
        ("mirror", lambda a: a["deck1"] == a["deck2"]),
        ("opens", lambda a: a["opener"] == a["impossible"]),
    ]:
        for v in (True, False):
            describe(key + "=" + str(v), [p for p in ps if predicate(p[0]) == v])
    blocks = defaultdict(int)
    for p in ps:
        blocks[p[0]["seed"]] += delta(p)
    loo = [mean(delta(p) * 50 for p in ps if p[0]["seed"] != k) for k in blocks]
    print(
        "blocks",
        dict(blocks),
        "exploratory p",
        float(exact(list(blocks.values()))),
        "leave one group out",
        min(loo),
        max(loo),
    )
    print(
        "changes",
        Counter((p[0]["request"], p[0]["pass_at_change"], p[1]["pass_at_change"]) for p in ps),
    )
    for k in ("r1", "first_pass", "r2_hand", "r2_resources", "r2_opens", "r3_hand", "r3_last"):
        sub = [p for p in ps if all(r[k] != "" for r in p)]
        print(
            k,
            len(sub),
            [dict(Counter(int(p[i][k]) for p in sub)) for i in (0, 1)],
            Counter(sign(delta(p, k)) for p in sub),
        )
    for k in (
        "cpu_ms",
        "decisions",
        "simulations",
        "my_decisions",
        "my_simulations",
        "my_ms",
        "calls",
        "shifted",
        "hidden_fallbacks",
    ):
        a, b = [sum(float(p[i][k]) for p in ps) for i in (0, 1)]
        print(k, round(a, 3), round(b, 3), round(100 * (b / a - 1), 3) if a else "")
    print("median CPU ms", [median(float(p[i]["cpu_ms"]) for p in ps) for i in (0, 1)])
    print(
        "pooled ms/decision",
        [
            sum(float(p[i]["my_ms"]) for p in ps) / sum(int(p[i]["my_decisions"]) for p in ps)
            for i in (0, 1)
        ],
    )
    print("r3 count", [sum(p[i]["r3_hand"] != "" for p in ps) for i in (0, 1)])
    print("position outcomes", [(p[0]["position"], delta(p)) for p in ps if delta(p)])


def second(rows):
    assert len(rows) == 32
    ps = []
    for i, (a, b) in enumerate(zip(rows[::2], rows[1::2], strict=True)):
        for r in (a, b):
            verify(r)
            assert int(r["position"]) == i and int(r["seed"]) == 9601 + i // 2
            assert r["opener"] == ("P1" if i % 2 == 0 else "P2") and r["opener"] != r["impossible"]
        assert (a["variant"], b["variant"]) == ("stock", "reserve")
        assert all(
            a[k] == b[k]
            for k in ("deck1", "deck2", "first", "request", "lead", "hand_gap", "resolution")
        )
        if i % 2:
            assert all(a[k] == ps[-1][0][k] for k in ("deck1", "deck2"))
        ps.append((a, b))
    describe("follow-up only", ps)
    print("by seed", [sum(delta(p) for p in ps[j : j + 2]) for j in range(0, len(ps), 2)])
    for k in ("cpu_ms", "simulations", "my_ms", "my_decisions"):
        print(k, [round(sum(float(p[i][k]) for p in ps), 3) for i in [0, 1]])


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    with open(sys.argv[1]) as f:
        report(list(csv.DictReader(f)))
    if len(sys.argv) > 2:
        with open(sys.argv[2]) as f:
            second(list(csv.DictReader(f)))
