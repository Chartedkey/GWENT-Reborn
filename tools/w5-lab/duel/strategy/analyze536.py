"""Validate both decision streams before exposing any outcomes."""

import json
import sys
from pathlib import Path

from series536 import here, lane, salts, triggered

sys.path.insert(0, str(here.parent / "review"))
from results import check_point, fingerprint, outcome, traces, write_csv


def data(name):
    costs = [
        json.loads(line[5:])
        for line in Path(name + ".log").read_text().splitlines()
        if line.startswith("COST ")
    ]
    for (g, rounds, ds, p), c in zip(traces(name), costs, strict=True):
        assert c["found"] == (p is not None)
        assert not g["fallbacks"] and not any(x["budgetKeep"] for x in ds)
        assert all(
            0 <= d["simulations"] <= (20 if g[d["seat"].lower()] == "hard" else 40) for d in ds
        )
        yield g, rounds, ds, p, c


def point(p):
    return {k: v for k, v in p.items() if k != "us"} if p else None


def validate(base, test):
    a, ar, ad, p, ac = base
    b, br, bd, q, bc = test
    assert not ac["ContinuePlay"] and bc["ContinuePlay"] and ac["Salt"] == bc["Salt"]
    assert all(a[k] == b[k] for k in ("seed", "opener", "deck1", "deck2", "p1", "p2"))
    assert point(p) == point(q)
    if p is None:
        assert list(map(fingerprint, ad)) == list(map(fingerprint, bd))
        assert ar == br and a["rounds"] == b["rounds"]
        return None
    assert a[p["seat"].lower()] == "impossible"
    assert ar[0]["pass1"] == p["seat"] and ar[0]["auto1"] == 0
    me = p["seat"].lower()
    opp = "p1" if me == "p2" else "p2"
    assert p["state"][me]["score"] > p["state"][opp]["score"] and not p["state"][opp]["passed"]
    assert p["altVisits"] > 0
    return check_point(ad, bd, p)


def serialize(i, sample, trial, idx):
    g, rs, ds, p, c = trial
    seat = "P1" if g["p1"] == "impossible" else "P2"
    me = seat.lower()
    opp = "p1" if me == "p2" else "p2"
    actions = [x for x in ds if x["seat"] == seat]
    r1 = rs[0]
    r2 = rs[1]
    result = {
        "position": i,
        "seed": g["seed"],
        "deck1": g["deck1"],
        "deck2": g["deck2"],
        "opener": g["opener"],
        "impossible": seat,
        "variant": "play" if c["ContinuePlay"] else "stock",
        "sample": sample,
        "trigger": int(p is not None),
        "prior": idx if p else "",
        "lead": p["state"][me]["score"] - p["state"][opp]["score"] if p else "",
        "hand_gap": p["state"][me]["hand"] - p["state"][opp]["hand"] if p else "",
        "pass_visits": p["passVisits"] if p else "",
        "play_visits": p["altVisits"] if p else "",
        "pass_mean": p["passMean"] if p else "",
        "play_mean": p["altMean"] if p else "",
        "economy": int(bool(p and p["tie"] and p["tie"].startswith("FirstWithMoreCards:"))),
        "scores": g["rounds"],
        "outcome": outcome(g["winner"], seat),
        "r1": outcome(r1["winner"], seat),
        "opponent_net_spent": p["state"][opp]["hand"] - r1["end_" + opp + "_hand"] if p else "",
        "own_net_spent": p["state"][me]["hand"] - r1["end_" + me + "_hand"] if p else "",
        "own_plays": sum(
            d["request"] == "PlayCard"
            and d["round"] == 1
            and d["seat"] == seat
            and d["choice"] != "pass"
            for d in ds[idx:]
        )
        if p
        else "",
        "second_round_opener": r2["first_action"],
        "r2_lead": r2["open_" + me + "_score"] - r2["open_" + opp + "_score"],
        "r2_pass": r2["first_action_pass"],
        "r3_hand": rs[2]["open_" + me + "_hand"] - rs[2]["open_" + opp + "_hand"]
        if len(rs) == 3
        else "",
        "cpu_ms": round(c["cpuMs"], 3),
        "wall_s": g["seconds"],
        "decisions": len(ds),
        "simulations": g["simulations"],
        "impossible_decisions": len(actions),
        "impossible_simulations": sum(d["simulations"] for d in actions),
        "impossible_ms": round(sum(d["milliseconds"] for d in actions), 3),
        "unfinished": g["unfinished"],
        "no_request": g["driver_no_request"],
        "in_stack": g["driver_in_stack"],
    }
    return result


def analyze(last=2):
    rows = []
    ids = list(range(64))
    initial = {}
    for s in range(last + 1):
        if s:
            ids = triggered()
        if not ids:
            break
        names = [f"trial{s}{l}" for l in [0, 1]]
        for l, name in enumerate(names):
            assert json.loads(Path(name + ".json").read_text()) == list(lane(l, s, ids))
        for i, x, y in zip(ids, data(names[0]), data(names[1]), strict=True):
            base, test = (y, x) if x[4]["ContinuePlay"] else (x, y)
            assert base[4]["Salt"] == salts[s]
            idx = validate(base, test)
            if idx is not None:
                prefix = ([fingerprint(d) for d in base[2][: idx + 1]], point(base[3]))
                if s == 0:
                    initial[i] = prefix
                else:
                    assert prefix == initial[i]
            else:
                assert not s
            for trial in [base, test]:
                rows.append(serialize(i, s, trial, idx))
    write_csv("comparisons.csv", rows)
    return rows


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    print("verified", len(analyze(int(sys.argv[1]) if len(sys.argv) > 1 else 2)))
