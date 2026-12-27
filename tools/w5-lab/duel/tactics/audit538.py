"""Validate complete private game traces. Emit visible board aggregates only."""

import json
import sys
from pathlib import Path

from series538 import here, lane, salts

sys.path.insert(0, str(here.parent / "review"))
from results import fingerprint, outcome, traces, write_csv


def data(name):
    with open(name + ".log") as f:
        costs = [json.loads(line[5:]) for line in f if line.startswith("COST ")]
    for (g, rr, ds, p), cost in zip(traces(name), costs, strict=True):
        assert cost["found"] == (p is not None)
        assert not g["fallbacks"] and not g["unfinished"] and not g["workers"]
        assert not any(d["fallback"] or d["budgetKeep"] for d in ds)
        assert all(
            0 <= d["simulations"] <= (40 if g[d["seat"].lower()] == "impossible" else 20)
            for d in ds
        )
        yield g, rr, ds, p, cost


def seat(g):
    return "P1" if g["p1"] == "impossible" else "P2"


def action(d):
    return fingerprint(d) + (d["slot"],)


def check_point(p, kind):
    assert p["visits"] > 0 and p["alternative"] > 0 and p["oldKey"] != p["newKey"]
    assert {p["before"], p["after"]} <= {"Melee", "Ranged", "Siege"}
    assert p["side"] in ("P1", "P2") and p["state"]["r"] in (1, 2, 3)
    if kind == "target":
        assert p["id1"] != p["id2"] and not p["nested"]
        assert (p["before"], p["pos1"]) != (p["after"], p["pos2"])
    else:
        assert p["id1"] == p["id2"] and p["card"] == p["otherCard"]
        if kind == "row":
            assert p["before"] != p["after"]
        else:
            assert kind == "slot" and p["before"] == p["after"] and p["pos1"] != p["pos2"]


def validate(a, b, kind, s):
    g, r, ds, p, c = a
    h, t, es, q, w = b
    assert all(g[k] == h[k] for k in ("seed", "opener", "deck1", "deck2", "p1", "p2"))
    assert not c["ContinuePlay"] and w["ContinuePlay"]
    assert c["Salt"] == w["Salt"] == salts[s] and c["Test"] == w["Test"] == kind
    assert p == q
    if not p:
        assert list(map(action, ds)) == list(map(action, es)) and r == t
        return None
    check_point(p, kind)
    assert p["seat"] == seat(g)
    (j,) = [
        i for i, d in enumerate(ds) if all(d[k] == p[k] for k in ("seat", "index", "seed", "state"))
    ]
    assert list(map(action, ds[:j])) == list(map(action, es[:j]))
    x, y = ds[j], es[j]
    assert x["request"] == ("TargetCards" if kind == "target" else "PlayCard")
    assert fingerprint(x)[:-1] == fingerprint(y)[:-1]
    if p["nested"]:
        assert x["choice"] == y["choice"]
        assert (x["slot"], y["slot"]) == (p["oldKey"], p["newKey"])
    else:
        assert (x["choice"], y["choice"]) == (p["oldKey"], p["newKey"])
        assert x["slot"] is None and y["slot"] is None
    return j


def signature_plays(ds, who, ids):
    played = set()
    for d in ds:
        if (
            d["seat"] == who
            and d["request"] == "PlayCard"
            and d["choice"].startswith(("card ", "play "))
        ):
            first = d["choice"].split(" ")[1].split(":")[0]
            if first.isdigit() and int(first) in ids:
                played.add(int(first))
    return len(played)


def row(i, s, j, t):
    g, r, ds, p, c = t
    me = seat(g)
    opp = "P1" if me == "P2" else "P2"
    own = [a for a in ds if a["seat"] == me]
    rr = p["state"]["r"] if p else 0

    def gap(k):
        return p["state"][me.lower()][k] - p["state"][opp.lower()][k] if p else ""

    def field(k):
        return p[k] if p else ""

    return dict(
        case=i,
        sample=s,
        kind=c["Test"],
        arm="other" if c["ContinuePlay"] else "stock",
        seed=g["seed"],
        deck1=g["deck1"],
        deck2=g["deck2"],
        opener=g["opener"],
        impossible=me,
        changed=int(p is not None),
        first=j if p else "",
        round=rr or "",
        side=field("side"),
        grouped=int(p["nested"]) if p else "",
        card=field("card"),
        other_card=field("otherCard"),
        loc1=field("before"),
        loc2=field("after"),
        index1=field("pos1"),
        index2=field("pos2"),
        visits=field("visits"),
        alternative=field("alternative"),
        mean=field("mean"),
        estimate=field("estimate"),
        lead=gap("score"),
        hand_gap=gap("hand"),
        scores=g["rounds"],
        outcome=outcome(g["winner"], me),
        this_round=outcome(r[rr - 1]["winner"], me) if p else "",
        r3_hand=r[2]["open_" + me.lower() + "_hand"] - r[2]["open_" + opp.lower() + "_hand"]
        if len(r) == 3
        else "",
        r3_last=int(r[2]["last_nonpass"] == me) if len(r) == 3 and r[2]["last_nonpass"] else "",
        kambi_shupe=signature_plays(ds, "P1", {152104, 201627}) if g["deck1"] == "51041" else "",
        foltest_baron=signature_plays(ds, "P2", {200168, 122101})
        if g["deck2"] == "northernrealms-foltest-40"
        else "",
        simulations=g["simulations"],
        decisions=len(ds),
        my_simulations=sum(d["simulations"] for d in own),
        my_decisions=len(own),
        unfinished=g["unfinished"],
        fallbacks=g["fallbacks"],
        cpu_ms=round(c["cpuMs"], 3),
        my_ms=round(sum(d["milliseconds"] for d in own), 3),
    )


def audit():
    rows = []
    prefixes = {}
    control = {}
    for s in range(3):
        names = [f"tactic{s}{l}" for l in (0, 1)]
        for l, name in enumerate(names):
            assert list(lane(l, s)) == json.loads(Path(name + ".json").read_text())
        for i, (x, y, c) in enumerate(zip(data(names[0]), data(names[1]), lane(0, s), strict=True)):
            a, b = (y, x) if c["ContinuePlay"] else (x, y)
            j = validate(a, b, c["Test"], s)
            g, rs, ds, p, _cost = a
            prefix = (p, list(map(action, ds[:j])))
            if not s:
                prefixes[i] = prefix
                signature = (rs, list(map(action, ds)))
                assert control.setdefault(g["seed"], signature) == signature
            else:
                assert prefixes[i] == prefix
            rows.extend(row(i, s, j, z) for z in (a, b))
    assert len(rows) == 108 and len(control) == 6
    write_csv("W5_3_8_TACTICS.csv", rows)
    print("verified 54 comparisons, including replicated controls")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    audit()
