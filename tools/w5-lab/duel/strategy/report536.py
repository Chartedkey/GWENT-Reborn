"""Audit published tables. Numeric outcomes +1/0/-1 are from Impossible's perspective."""

import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from trace_report import exact


def read(f):
    with open(f) as stream:
        return list(csv.DictReader(stream))


def paired(rows):
    groups = defaultdict(dict)
    for r in rows:
        key = (int(r["position"]), int(r["sample"]))
        arm = r["variant"]
        assert arm in ("play", "stock") and arm not in groups[key]
        groups[key][arm] = r
    for key, pair in sorted(groups.items()):
        assert pair.keys() == {"play", "stock"}
        x, y = pair["stock"], pair["play"]
        assert all(
            x[k] == y[k]
            for k in (
                "opener",
                "deck1",
                "deck2",
                "seed",
                "impossible",
                "trigger",
                "lead",
                "hand_gap",
                "prior",
                "pass_visits",
                "play_visits",
            )
        )
        if x["trigger"] == "0":
            assert key[1] == 0 and all(
                x[k] == y[k] for k in ("scores", "outcome", "decisions", "simulations")
            )
        for r in pair.values():
            assert int(r["outcome"]) in (-1, 0, 1)
            assert int(r["impossible_simulations"]) <= 40 * int(r["impossible_decisions"])
            assert int(r["simulations"]) - int(r["impossible_simulations"]) <= 20 * (
                int(r["decisions"]) - int(r["impossible_decisions"])
            )
            scores = [tuple(map(int, s.split(":"))) for s in r["scores"].split()]
            margin = sum((a > b) - (a < b) for a, b in scores)
            assert ((margin > 0) - (margin < 0)) * (1 if r["impossible"] == "P1" else -1) == int(
                r["outcome"]
            )
        yield x, y


def delta(pair, k="outcome"):
    return int(pair[1][k]) - int(pair[0][k])


def cautious(pair):
    return pair[0]["trigger"] == "1" and int(pair[0]["hand_gap"]) >= 0


def sign(d):
    return int(d > 0) - int(d < 0)


def describe(name, pairs):
    print(
        name,
        len(pairs),
        [dict(Counter(int(p[i]["outcome"]) for p in pairs)) for i in [0, 1]],
        "changes",
        Counter(sign(delta(p)) for p in pairs),
    )


def performance(pairs):
    def total(k, arm):
        return sum(float(p[arm][k]) for p in pairs)

    for k in (
        "cpu_ms",
        "decisions",
        "simulations",
        "impossible_decisions",
        "impossible_simulations",
        "impossible_ms",
        "unfinished",
    ):
        a, b = [total(k, arm) for arm in [0, 1]]
        print(k, round(a, 2), round(b, 2), round((b / a - 1) * 100, 2) if a else None)
    for k in ("cpu_ms", "impossible_ms"):
        print(
            k,
            "median change percent",
            round(median((float(y[k]) / float(x[k]) - 1) * 100 for x, y in pairs), 2),
        )
    print(
        "ms per decision",
        [total("impossible_ms", n) / total("impossible_decisions", n) for n in [0, 1]],
    )


def audit(rows):
    pairs = list(paired(rows))
    by_position = defaultdict(list)
    for p in pairs:
        by_position[int(p[0]["position"])].append(p)
    assert set(by_position) == set(range(64))
    primary = [ps[0] for ps in by_position.values()]
    marked = [p for p in primary if int(p[0]["trigger"])]
    games = Counter(int(p[0]["seed"]) for p in primary)
    assert games == {k: 8 if k <= 9406 else 4 for k in range(9401, 9411)}
    combinations = {
        (p[0]["seed"], p[0]["deck1"], p[0]["deck2"], p[0]["opener"], p[0]["impossible"])
        for p in primary
    }
    assert len(combinations) == 64
    for s, a, b, _, _ in combinations:
        for i in ["P1", "P2"]:
            for j in ["P1", "P2"]:
                assert (s, b, a, i, j) in combinations
    for ps in by_position.values():
        assert [int(p[0]["sample"]) for p in ps] == ([0, 1, 2] if int(ps[0][0]["trigger"]) else [0])
        assert all(
            all(
                p[0][k] == ps[0][0][k]
                for k in (
                    "seed",
                    "opener",
                    "impossible",
                    "prior",
                    "lead",
                    "hand_gap",
                    "pass_visits",
                    "play_visits",
                )
            )
            for p in ps
        )
    describe("primary", primary)
    describe("on fork", marked)
    for mirror in (False, True):
        describe(
            "mirrored=" + str(mirror),
            [p for p in primary if (p[0]["deck1"] == p[0]["deck2"]) == mirror],
        )
    for starter in (False, True):
        describe(
            "starts=" + str(starter),
            [p for p in primary if (p[0]["impossible"] == p[0]["opener"]) == starter],
        )
    for sample in range(3):
        describe(
            "fork sample " + str(sample),
            [p for p in pairs if int(p[0]["sample"]) == sample and int(p[0]["trigger"])],
        )
    for label, ids in (("primary", [0]), ("continuations", [1, 2])):
        for rule in ("all", "cautious"):
            eligible = [
                p
                for p in pairs
                if int(p[0]["sample"]) in ids
                and p[0]["trigger"] == "1"
                and (rule == "all" or cautious(p))
            ]
            describe(label + " " + rule, eligible)
            print(
                "delta on full schedule (pp)",
                100 * sum(delta(p) for p in eligible) / (2 * len(primary) * len(ids)),
            )
            print(
                "eligible only, changes in simulations and CPU ms",
                sum(delta(p, "simulations") for p in eligible),
                round(sum(float(y["cpu_ms"]) - float(x["cpu_ms"]) for x, y in eligible), 2),
            )
    print("primary costs")
    performance(primary)
    print("identical games")
    performance([p for p in primary if not int(p[0]["trigger"])])
    print("costs across impacted pairs incl repeats")
    performance([p for p in pairs if int(p[0]["trigger"])])
    for k in ("opponent_net_spent", "own_net_spent", "r1", "r2_lead", "r3_hand"):
        subset = [p for p in marked if all(t[k] != "" for t in p)]
        print(k, Counter(delta(p, k) for p in subset), sum(delta(p, k) for p in subset))
    for i in [0, 1]:
        print(
            "r2",
            i,
            Counter(p[i]["second_round_opener"] == p[i]["impossible"] for p in marked),
            Counter(p[i]["r2_lead"] for p in marked),
        )
    for name, subset in [
        ("primary", marked),
        ("combined", [p for p in pairs if p[0]["trigger"] == "1"]),
    ]:
        print(name, "r1", Counter((x["r1"], y["r1"]) for x, y in subset))
        print(
            name,
            "r1 still lost",
            Counter(sign(delta(p)) for p in subset if p[0]["r1"] == p[1]["r1"] == "-1"),
        )
        print(
            name,
            "changes of opener",
            sum(x["second_round_opener"] != y["second_round_opener"] for x, y in subset),
        )
        print(
            name,
            "extra cost for Hard",
            Counter(sign(delta(p, "opponent_net_spent")) for p in subset),
        )
        print(name, "by gap", Counter((cautious(p), sign(delta(p))) for p in subset))
    print("extra plays", Counter(p[1]["own_plays"] for p in marked))
    print(
        "all played forks",
        Counter((p[0]["outcome"], p[1]["outcome"]) for p in pairs if int(p[0]["trigger"])),
    )
    print(
        "net by position",
        Counter(sum(delta(p) for p in ps) for ps in by_position.values() if len(ps) > 1),
    )
    print(
        "stable directions",
        Counter(
            tuple(sorted({sign(delta(p)) for p in ps}))
            for ps in by_position.values()
            if len(ps) > 1
        ),
    )
    for reps in (1, 3):
        blocks = defaultdict(int)
        for ps in by_position.values():
            blocks[ps[0][0]["seed"]] += sum(delta(p) for p in ps[:reps])
        print(
            "reps",
            reps,
            "delta pp",
            100 * sum(blocks.values()) / (2 * len(primary) * reps),
            "seed blocks",
            dict(blocks),
            "exploratory p",
            float(exact(list(blocks.values()))),
        )
    return {int(p[0]["position"]) for p in marked}


def main(root):
    positions = audit(read(root / "W5_3_6_PAIRS.csv"))
    probe = read(root / "W5_3_6_REFERENCE.csv")
    assert len(probe) == len(positions) and {int(p["position"]) for p in probe} == positions
    assert all(
        int(p["iterations"]) == 400
        and p["reference"] in ("pass", "same", "different")
        and int(p["unfinished"]) == 0
        for p in probe
    )
    print("reference", Counter(p["reference"] for p in probe))
    watched = read(root / "W5_3_6_WATCH.csv")
    assert len(watched) == 4
    for row in watched:
        assert int(row["warnings"]) == int(row["no_request"]) + int(row["in_stack"])
        assert int(row["changed"]) <= int(row["after"]) <= int(row["affected"]) <= int(row["plays"])
    print(
        "observer",
        {k: sum(int(r[k]) for r in watched) for k in watched[0] if k not in ("game", "example")},
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    main(Path(sys.argv[1]))
