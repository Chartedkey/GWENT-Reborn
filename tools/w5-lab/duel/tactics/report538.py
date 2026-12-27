"""Audit published match tables, without requiring the engine."""

import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path

from catalog538 import check as check_decks


def sign(x):
    return int(x > 0) - int(x < 0)


def verify(row):
    assert row["impossible"] in ("P1", "P2") and row["opener"] in ("P1", "P2")
    scores = [list(map(int, x.split(":"))) for x in row["scores"].split()]
    assert len(scores) in (2, 3)
    margin = [sign(a - b) * (1 if row["impossible"] == "P1" else -1) for a, b in scores]
    assert int(row["outcome"]) == sign(sum(margin))
    assert int(row["fallbacks"]) == int(row["unfinished"]) == 0
    assert 0 <= int(row["my_simulations"]) <= 40 * int(row["my_decisions"])
    assert (
        0
        <= int(row["simulations"]) - int(row["my_simulations"])
        <= 20 * (int(row["decisions"]) - int(row["my_decisions"]))
    )
    assert float(row["cpu_ms"]) > 0 and float(row["my_ms"]) > 0
    if int(row["changed"]):
        assert 1 <= int(row["round"]) <= len(margin) and margin[int(row["round"]) - 1] == int(
            row["this_round"]
        )
        assert min(int(row["visits"]), int(row["alternative"])) > 0
        assert {row["loc1"], row["loc2"]} <= {"Melee", "Ranged", "Siege"}
        if row["kind"] != "target":
            assert row["card"] == row["other_card"]
        if row["kind"] == "row":
            assert row["loc1"] != row["loc2"]
        elif row["kind"] == "slot":
            assert row["loc1"] == row["loc2"] and row["index1"] != row["index2"]
        else:
            assert row["kind"] == "target" and (row["loc1"], row["index1"]) != (
                row["loc2"],
                row["index2"],
            )
    else:
        assert row["changed"] == "0" and not row["first"] and row["this_round"] == ""


def pairs(rows):
    groups = defaultdict(dict)
    for r in rows:
        verify(r)
        entry = groups[int(r["case"]), int(r["sample"])]
        assert r["arm"] not in entry
        entry[r["arm"]] = r
    assert set(groups) == {(i, s) for i in range(18) for s in range(3)}
    shared = {}
    base = {}
    result = []
    for (i, s), entry in sorted(groups.items()):
        assert set(entry) == {"stock", "other"}
        a, b = entry["stock"], entry["other"]
        for r in (a, b):
            signature = {
                k: r[k]
                for k in (
                    "seed",
                    "opener",
                    "deck1",
                    "deck2",
                    "impossible",
                    "kind",
                    "first",
                    "changed",
                    "round",
                    "card",
                    "other_card",
                    "side",
                    "loc1",
                    "loc2",
                    "index1",
                    "index2",
                    "visits",
                    "alternative",
                    "mean",
                    "estimate",
                    "lead",
                    "hand_gap",
                    "grouped",
                )
            }
            assert shared.setdefault(i, signature) == signature
        assert int(a["seed"]) == 9701 + i // 3 and a["kind"] == ("row", "slot", "target")[i % 3]
        if s == 0:
            control = tuple(
                a[k]
                for k in (
                    "scores",
                    "opener",
                    "impossible",
                    "deck1",
                    "deck2",
                    "simulations",
                    "decisions",
                )
            )
            assert base.setdefault(a["seed"], control) == control
        if not int(a["changed"]):
            assert all(a[k] == b[k] for k in ("scores", "decisions", "simulations"))
        result.append((a, b))
    return result


def delta(pair, key="outcome"):
    return int(pair[1][key]) - int(pair[0][key])


def tally(ps, key="outcome"):
    return tuple(sum(sign(delta(p, key)) == x for p in ps) for x in (1, 0, -1))


def stats(ps):
    print("order: improves/same/worsens")
    for kind in ("row", "slot", "target", "all"):
        block = [p for p in ps if kind == "all" or p[0]["kind"] == kind]
        active = [p for p in block if int(p[0]["changed"])]
        print(
            kind,
            "paired",
            len(block),
            "changed",
            len(active),
            "match",
            tally(active),
            "round",
            tally(active, "this_round"),
            "same round result but different game",
            sum(not delta(p, "this_round") and delta(p) != 0 for p in active),
            "delta points",
            sum(delta(p) for p in active) / 2,
        )
        print(
            "outcomes win/draw/loss",
            [
                tuple(sum(int(p[i]["outcome"]) == v for p in active) for v in (1, 0, -1))
                for i in range(2)
            ],
        )
    for i in range(18):
        sub = [p for p in ps if int(p[0]["case"]) == i]
        x = sub[0][0]
        print(
            i,
            x["seed"],
            x["kind"],
            x["card"],
            x["other_card"],
            x["loc1"],
            x["loc2"],
            [delta(p) for p in sub],
        )
    directions = Counter()
    for i in range(18):
        changes = {sign(delta(p)) for p in ps if int(p[0]["case"]) == i and int(p[0]["changed"])}
        if not changes:
            directions["skipped"] += 1
        elif changes == {0}:
            directions["invariant"] += 1
        elif changes == {1} or changes == {-1}:
            directions["strictly one way"] += 1
        elif 1 in changes and -1 in changes:
            directions["mixed"] += 1
        else:
            directions["improvements and ties" if 1 in changes else "losses and ties"] += 1
    print("by fork", directions)
    special = [p for p in ps if p[0]["kambi_shupe"] != ""]
    for key in ("kambi_shupe", "foltest_baron"):
        for i in (0, 1):
            print(key, i, "both cards", sum(p[i][key] == "2" for p in special), "of", len(special))
    print("special outcomes", tally(special))
    for key in ("simulations", "decisions", "my_simulations", "cpu_ms", "my_ms"):
        print(key, [round(sum(float(p[i][key]) for p in ps), 3) for i in (0, 1)])
    for key in ("kambi_shupe", "foltest_baron"):
        print(key, Counter(r[key] for p in ps for r in p if r[key] != ""))
    print("primary", tally([p for p in ps if p[0]["sample"] == "0"]))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    root = Path(sys.argv[1])
    with open(root / "W5_3_8_TACTICS.csv") as f:
        stats(pairs(csv.DictReader(f)))
    with open(root / "W5_3_8_DECKS.csv") as f:
        check_decks(list(csv.DictReader(f)))
