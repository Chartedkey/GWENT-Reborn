"""Exploratory fresh second-seat sample. Keep separate from the preplanned result."""

import json
import os
import sys
from pathlib import Path

from audit537 import data, first, serialize, write_csv
from series537 import config, decks, matchups, run


def follow(l):
    for k, (a, b) in enumerate(matchups):
        for hard in (1, 2):
            c = config(9601 + k, hard, hard, decks[a], decks[b], limit=20)
            yield dict(c, Experimental=bool((hard + k + l) % 2))


def check():
    for l in (0, 1):
        assert json.loads(Path(f"follow{l}.json").read_text()) == list(follow(l))
    rows = []
    for i, (x, y, c) in enumerate(zip(data("follow0"), data("follow1"), follow(0), strict=True)):
        a, b = (y, x) if c["Experimental"] else (x, y)
        assert not a[3]["Experimental"] and b[3]["Experimental"]
        j = first(a, b)
        assert all("slot" in d for g in (a, b) for d in g[2])
        detail = (
            "identical"
            if j is None
            else ("slot" if a[2][j]["choice"] == b[2][j]["choice"] else "root")
        )
        for t in (a, b):
            r = serialize(i, t, j)
            assert r["opener"] != r["impossible"]
            rows.append(dict(r, resolution=detail))
    assert len(rows) == 32
    write_csv("W5_3_7_SECOND.csv", rows)
    print("verified 16 additional pairs")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    if sys.argv[1] == "check":
        check()
    else:
        for key in list(os.environ):
            if key.startswith("GWENT_"):
                del os.environ[key]
        l = int(sys.argv[1])
        name = f"follow{l}"
        if l not in (0, 1) or Path(name + ".log").exists():
            raise ValueError(name)
        run(name, list(follow(l)), "Slots")
