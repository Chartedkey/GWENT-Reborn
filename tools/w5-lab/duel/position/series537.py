"""One complete paired factorial schedule per block. B is a separate seed set."""

import os
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent))
from behavior import orders
from run import config, run
from series import decks

# Each wave has 2 mixed and 2 mirror blocks.
matchups = ((0, 3), (2, 5), (1, 1), (4, 4), (1, 4), (3, 2), (0, 0), (5, 5))


def schedule():
    for k, (a, b) in enumerate(matchups):
        for x, y in [(a, b)] if a == b else [(a, b), (b, a)]:
            for hard, first in orders:
                yield config(9501 + k, first, hard, decks[x], decks[y], limit=20)


def lane(i):
    if i not in (0, 1):
        raise ValueError(i)
    for j, c in enumerate(schedule()):
        yield dict(c, Experimental=bool((j + j // 4 + i) % 2))


if __name__ == "__main__":
    for key in list(os.environ):
        if key.startswith("GWENT_"):
            del os.environ[key]
    i = int(sys.argv[1])
    name = f"reserve{i}"
    if Path(name + ".log").exists() or Path(name + ".json").exists():
        raise FileExistsError(name)
    run(name, list(lane(i)), "Position")
