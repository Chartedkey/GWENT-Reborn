"""Only export public board counts and aggregated search metrics from completed pairs."""

import json
import sys
from pathlib import Path

from series537 import here, lane

sys.path.insert(0, str(here.parent / "review"))
from results import fingerprint, outcome, traces, write_csv


def data(name):
    with open(name + ".log") as f:
        costs = [json.loads(line[5:]) for line in f if line.startswith("COST ")]
    for (g, rr, ds, pt), cost in zip(traces(name), costs, strict=True):
        assert pt is None and not g["fallbacks"] and not g["unfinished"]
        assert not any(d["fallback"] or d["budgetKeep"] for d in ds)
        assert all(
            0 <= d["simulations"] <= (40 if g[d["seat"].lower()] == "impossible" else 20)
            for d in ds
        )
        assert 0 <= cost["shifted"] <= cost["calls"] <= g["simulations"]
        assert abs(cost["adjustment"]) <= cost["shifted"] * 0.0400001
        assert cost["Experimental"] or cost["calls"] == 0
        yield g, rr, ds, cost


def seat(g):
    return "P1" if g["p1"] == "impossible" else "P2"


def first(a, b):
    assert all(a[0][k] == b[0][k] for k in ("seed", "opener", "deck1", "deck2", "p1", "p2"))
    for j, (x, y) in enumerate(zip(a[2], b[2])):
        assert all(x[k] == y[k] for k in ("request", "state", "seat", "index", "seed", "round"))
        if x["choice"] != y["choice"] or x.get("slot") != y.get("slot"):
            assert x["seat"] == seat(a[0]) and x["round"] == 1
            return j
    assert len(a[2]) == len(b[2]) and a[1] == b[1] and a[0]["rounds"] == b[0]["rounds"]
    return None


def serialize(i, t, j):
    g, rs, ds, c = t
    me = seat(g)
    other = "P1" if me == "P2" else "P2"
    own = [a for a in ds if a["seat"] == me]

    def gap(r, when, what):
        return r[f"{when}_{me.lower()}_{what}"] - r[f"{when}_{other.lower()}_{what}"]

    r = rs[0]
    d = ds[j] if j is not None else None
    return dict(
        position=i,
        seed=g["seed"],
        deck1=g["deck1"],
        deck2=g["deck2"],
        opener=g["opener"],
        impossible=me,
        variant="reserve" if c["Experimental"] else "stock",
        scores=g["rounds"],
        outcome=outcome(g["winner"], me),
        first=j if d else "",
        request=d["request"] if d else "",
        pass_at_change=int(d["choice"] == "pass") if d else "",
        lead=d["state"][me.lower()]["score"] - d["state"][other.lower()]["score"] if d else "",
        hand_gap=d["state"][me.lower()]["hand"] - d["state"][other.lower()]["hand"] if d else "",
        r1=outcome(r["winner"], me),
        first_pass=int(r["pass1"] == me and not r["auto1"]),
        r1_my_end=r["end_" + me.lower() + "_hand"],
        r1_other_end=r["end_" + other.lower() + "_hand"],
        r2_hand=gap(rs[1], "open", "hand"),
        r2_resources=gap(rs[1], "open", "hand") + gap(rs[1], "open", "leader"),
        r2_opens=int(rs[1]["first_action"] == me),
        r3_hand=gap(rs[2], "open", "hand") if len(rs) > 2 else "",
        r3_last=int(rs[2]["last_nonpass"] == me) if len(rs) > 2 and rs[2]["last_nonpass"] else "",
        cpu_ms=round(c["cpuMs"], 3),
        decisions=g["decisions"],
        simulations=g["simulations"],
        my_decisions=len(own),
        my_simulations=sum(d["simulations"] for d in own),
        my_ms=round(sum(d["milliseconds"] for d in own), 3),
        unfinished=g["unfinished"],
        fallbacks=g["fallbacks"],
        hidden_fallbacks=sum(d["hiddenFallbacks"] for d in ds),
        calls=c["calls"],
        shifted=c["shifted"],
        sum_shift=round(c["adjustment"], 6),
    )


def replays():
    from slots537 import cases

    ids = cases()
    if not ids:
        return {}
    for l in (0, 1):
        assert json.loads(Path(f"slots{l}.json").read_text()) == [
            c for i, c in enumerate(lane(l)) if i in ids
        ]
    return {i: (x, y) for i, x, y in zip(ids, data("slots0"), data("slots1"), strict=True)}


def replay_match(orig, repeat):
    assert orig[0]["rounds"] == repeat[0]["rounds"] and orig[1] == repeat[1]
    assert all(
        orig[3][k] == repeat[3][k] for k in ("Experimental", "calls", "shifted", "adjustment")
    )
    assert all("slot" in d for d in repeat[2])
    assert list(map(fingerprint, orig[2])) == list(map(fingerprint, repeat[2]))


def audit():
    replay = replays()
    for l in (0, 1):
        assert list(lane(l)) == json.loads(Path(f"reserve{l}.json").read_text())
    rows = []
    control = iter(data("neutral"))
    assert json.loads(Path("neutral.json").read_text()) == [
        dict(c, Experimental=True) for i, c in enumerate(lane(0)) if i in (0, 1, 24, 25)
    ]
    for i, (x, y, config) in enumerate(
        zip(data("reserve0"), data("reserve1"), lane(0), strict=True)
    ):
        a, b = (y, x) if config["Experimental"] else (x, y)
        assert not a[3]["Experimental"] and b[3]["Experimental"]
        detail = "root"
        if i in replay:
            left, right = replay[i]
            replay_match(x, left)
            replay_match(y, right)
            aa, bb = (right, left) if config["Experimental"] else (left, right)
            j = first(aa, bb)
            detail = (
                "identical"
                if j is None
                else ("slot" if aa[2][j]["choice"] == bb[2][j]["choice"] else "root-replay")
            )
        else:
            j = first(a, b)
        assert j is None or b[3]["shifted"]
        if i in (0, 1, 24, 25):
            test = next(control)
            assert test[3]["calls"] and first(a, test) is None
            assert list(map(fingerprint, a[2])) == list(map(fingerprint, test[2]))
        rows.extend(dict(serialize(i, t, j), resolution=detail) for t in (a, b))
    assert next(control, None) is None and len(rows) == 96
    write_csv("W5_3_7_MATCHES.csv", rows)
    print("verified", len(rows), "games + four neutral controls")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    audit()
