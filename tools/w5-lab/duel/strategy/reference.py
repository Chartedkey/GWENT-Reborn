"""More search at the exact fork, in separate offline games. Never pool with A/B."""

import os
import sys
from pathlib import Path

from analyze536 import data, fingerprint, traces, write_csv
from run import run
from series536 import schedule, triggered


def stocks():
    for i, (a, b) in enumerate(zip(data("trial00"), data("trial01"), strict=True)):
        control = a if not a[4]["ContinuePlay"] else b
        if control[3]:
            yield i, control


def start():
    for key in list(os.environ):
        if key.startswith("GWENT_"):
            del os.environ[key]
    cases = list(schedule())
    requests = [
        dict(cases[i], ContinuePlay=False, Salt=0, ReferenceSeed=x[3]["seed"]) for i, x in stocks()
    ]
    assert len(requests) == len(triggered())
    if Path("reference.log").exists():
        raise FileExistsError("reference.log")
    run("reference", requests, "Reference")


def check():
    rows = []
    for (i, (g, _, ds, p, _)), (ref, _, actions, _) in zip(
        stocks(), traces("reference"), strict=True
    ):
        assert all(g[k] == ref[k] for k in ("game", "deck1", "deck2", "p1", "opener"))
        (idx,) = [j for j, d in enumerate(ds) if (d["seat"], d["index"]) == (p["seat"], p["index"])]
        assert list(map(fingerprint, ds[:idx])) == list(map(fingerprint, actions[:idx]))
        a, b = ds[idx], actions[idx]
        assert a["choice"] == "pass" and b["request"] == "PlayCard"
        assert all(a[k] == b[k] for k in ("seat", "request", "seed", "index", "round", "state"))
        assert a["simulations"] == 40 and b["simulations"] == 400
        assert sum(d["simulations"] > 40 for d in actions) == 1
        rows.append(
            {
                "position": i,
                "seed": g["seed"],
                "stock_visits": p["passVisits"],
                "other_visits": p["altVisits"],
                "reference": "pass"
                if b["choice"] == "pass"
                else "same"
                if b["choice"] == p["alt"]
                else "different",
                "iterations": b["simulations"],
                "unfinished": b["unfinished"],
            }
        )
    assert [r["position"] for r in rows] == triggered()
    write_csv("reference.csv", rows)
    from collections import Counter

    print(Counter(r["reference"] for r in rows))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    if sys.argv[1:] == ["--run"]:
        start()
    else:
        check()
