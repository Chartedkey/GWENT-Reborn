"""Only in the separate diagnostics run, never for timing."""

import json
import os
import sys
from pathlib import Path

from series536 import here

sys.path.insert(0, str(here.parent / "review"))
from copies import fresh
from portable import read
from results import traces, write_csv
from run import run


def check(source):
    games = [
        json.loads(line[4:])
        for line in Path("observe.log").read_text().splitlines()
        if line.startswith("OBS ")
    ]
    old = {g["game"]: g for g in read(source) if g["variant"] == "control"}
    rows = []
    for (g, _, _, _), w in zip(traces("observe"), games, strict=True):
        assert all(
            str(g[k]) == old[g["game"]][k]
            for k in ("rounds", "decisions", "driver_no_request", "driver_in_stack", "winner")
        )
        assert w["warnings"] == g["driver_no_request"] + g["driver_in_stack"]
        assert w["plays"] == g["simulations"] and not g["unfinished"]
        assert (
            w["affected"] <= w["warnings"]
            and w["after"] <= w["affected"]
            and w["changed"] <= w["targets"] <= w["affected"]
        )
        rows.append(
            dict(
                game=g["game"],
                no_request=g["driver_no_request"],
                in_stack=g["driver_in_stack"],
                unfinished=g["unfinished"],
                **w,
            )
        )
    assert len(rows) == 4
    write_csv("watch.csv", rows)
    print({k: sum(r[k] for r in rows) for k in rows[0] if k not in ("game", "example")})


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    if len(sys.argv) == 2:
        check(sys.argv[1])
    else:
        for key in list(os.environ):
            if key.startswith("GWENT_"):
                del os.environ[key]
        if Path("observe.log").exists():
            raise FileExistsError("observe.log")
        run(
            "observe", [dict(c, ContinuePlay=False, Salt=0) for c in list(fresh())[::4]], "Observer"
        )
