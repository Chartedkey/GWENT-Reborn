"""Paired ablation of the upstream copy repair, fresh complete blocks."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from behavior import orders
from run import config, run
from series import decks


def fresh():
    for k, (a, b) in enumerate([(3, 3), (4, 4), (3, 4), (2, 0)]):
        for hard, first in orders:
            yield config(9301 + k, first, hard, decks[a], decks[b], limit=20)


if __name__ == "__main__":
    name = sys.argv[1]
    if (
        name not in ("control", "repair", "queue", "link", "targets", "finish", "inspect")
        or Path(name + ".log").exists()
    ):
        raise ValueError(name)
    for var in list(os.environ):
        if var.startswith("GWENT_"):
            del os.environ[var]
    os.environ["LAB_COPY"] = str(int(name == "repair"))
    os.environ["LAB_CONTINUE"] = "0"
    if name == "inspect":
        run(name, list(fresh())[::4][:2], "InspectLab")
    elif name == "finish":
        run(name, list(fresh()), "FinishLab")
    elif name == "targets":
        run(name, list(fresh())[:4], "TargetLab")
    elif name == "link":
        run(name, list(fresh())[::4], "LinkLab")
    else:
        run(name, list(fresh()), "SettleLab" if name == "queue" else "Scope")
