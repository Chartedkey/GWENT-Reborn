"""One preselected first-round lead per seed, paired replay in separate processes."""

import csv
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from behavior import plan
from run import run


def ahead(r):
    return (
        r["r"] == "1"
        and r["auto1"] == "0"
        and int(r["pass1_" + r["pass1"].lower() + "_score"])
        > int(r["pass1_p2_score" if r["pass1"] == "P1" else "pass1_p1_score"])
    )


def selected(rows, cases):
    ids = {r["game"] for r in rows if ahead(r)}
    for k in range(24):
        for j in range(4):
            g = cases[k * 4 + (k + j) % 4]
            key = f"{g['Seed']}-{g['First']}-{g['P1']['Tier']}"
            if key in ids:
                yield g
                break


if __name__ == "__main__":
    path, name = sys.argv[1:]
    if name not in ("base", "branch") or Path(name + ".log").exists():
        raise ValueError(name)
    for var in list(os.environ):
        if var.startswith("GWENT_"):
            del os.environ[var]
    os.environ["LAB_CONTINUE"] = str(int(name == "branch"))
    with open(path) as f:
        cases = list(selected(csv.DictReader(f), list(plan())))
    print([x["Seed"] for x in cases], flush=True)
    run(name, cases, "Probe")
