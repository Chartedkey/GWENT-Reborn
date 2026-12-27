"""Paired, aligned lanes. No tuning on the current sample."""

import json
import os
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent))
from behavior import orders
from run import config, run
from series import decks

matchups = [(0, 1), (2, 3), (4, 5), (0, 4), (2, 5), (1, 3), (0, 0), (1, 1), (3, 3), (4, 4)]
salts = [0, 17834613, 90757853]


def schedule():
    for k, (a, b) in enumerate(matchups):
        for x, y in [(a, b), (b, a)] if a != b else [(a, b)]:
            for hard, first in orders:
                yield config(9401 + k, first, hard, decks[x], decks[y], limit=20)


def lane(l, s, indices):
    cases = list(schedule())
    for i in indices:
        yield dict(cases[i], ContinuePlay=bool((i + s + l) % 2), Salt=salts[s])


def triggered():
    # Select by the presence of a legal alternative, without using outcomes.
    flags = []
    for l in [0, 1]:
        costs = [
            json.loads(line[5:])
            for line in Path(f"trial0{l}.log").read_text().splitlines()
            if line.startswith("COST ")
        ]
        flags.append([c["found"] for c in costs])
    assert flags[0] == flags[1] and len(flags[0]) == 64
    return [i for i, f in enumerate(flags[0]) if f]


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    for k in list(os.environ):
        if k.startswith("GWENT_"):
            del os.environ[k]
    l, s = map(int, sys.argv[1:])
    if l not in (0, 1) or s not in range(len(salts)):
        raise ValueError("lane or followup")
    name = f"trial{s}{l}"
    if Path(name + ".log").exists():
        raise FileExistsError(name)
    ids = range(64) if s == 0 else triggered()
    print(name, len(ids), flush=True)
    if ids:
        run(name, list(lane(l, s, ids)), "Strategy")
