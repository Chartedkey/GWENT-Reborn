"""Paired one-decision interventions. No post-selection by score."""

import os
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent))
from run import config, run
from series import decks

kinds = ("row", "slot", "target")
salts = (0, 7317049, 62843003)
matches = ((decks[0], decks[1]), (decks[4], decks[3]), ("51041", "northernrealms-foltest-40"))


def schedule():
    for k, (a, b) in enumerate(matches):
        for hard in (1, 2):
            # One opening and one responding Impossible per matchup.
            yield config(9701 + k * 2 + hard - 1, 1 + k % 2, hard, a, b, limit=20)


def lane(l, s):
    if l not in (0, 1) or s not in range(3):
        raise ValueError("lane or salt")
    for i, c in enumerate(schedule()):
        for j, test in enumerate(kinds):
            yield dict(c, Test=test, Salt=salts[s], ContinuePlay=bool((i + j + s + l) % 2))


if __name__ == "__main__":
    for key in list(os.environ):
        if key.startswith("GWENT_"):
            del os.environ[key]
    l, s = map(int, sys.argv[1:])
    name = f"tactic{s}{l}"
    if Path(name + ".log").exists() or Path(name + ".json").exists():
        raise FileExistsError(name)
    run(name, list(lane(l, s)), "Tactics")
