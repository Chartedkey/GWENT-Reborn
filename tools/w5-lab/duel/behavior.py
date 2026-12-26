"""W5.3.4: hard vs impossible. Run from a fresh private lab as documented."""

import concurrent.futures
import contextlib
import os
from pathlib import Path
import re
import sys
from run import config, run
from series import decks
from suite import worker, build

orders = [(1, 1), (1, 2), (2, 2), (2, 1)]
timed = [(9201, decks[2], decks[2]), (9202, decks[3], decks[4])]


def lane(indices, index, count=1):
    seed, a, b = timed[index]
    for i in indices:
        if Path(f"t{seed}{i}.log").exists():
            raise FileExistsError(f"t{seed}{i}")
    with contextlib.ExitStack() as stack:
        ports = []
        for j in range(count):
            key = f"{seed}-{indices[0]}-{j}"
            stack.enter_context(worker(key))
            ports.append(re.search("listening ([0-9]+)", Path("p" + key).read_text())[1])
        for i in indices:
            hard, first = orders[i]
            name = f"t{seed}{i}"
            run(name, config(seed, first, hard, a, b, [",".join(ports)] * 2))


def plan():
    for k in range(24):
        a = decks[k % 6]
        b = decks[(k + (0, 0, 1, 3)[k // 6]) % 6]
        for hard, first in orders:
            yield config(9101 + k, first, hard, a, b, limit=20)


if __name__ == "__main__":
    for key in list(os.environ):
        if key.startswith("GWENT_"):
            del os.environ[key]
    if sys.argv[1:] == ["build"]:
        build(True)
    elif sys.argv[1:] in (["short"], ["first60"], ["last36"]):
        name = sys.argv[1]
        cases = list(plan())
        if name == "short":
            name = "pilot"
        elif name == "first60":
            cases = cases[:60]
        else:
            cases = cases[60:]
        if Path(name + ".log").exists():
            raise FileExistsError(name)
        run(name, cases, "Batch")
    else:
        index, count = map(int, sys.argv[1:])
        if (index, count) not in ((0, 1), (1, 4)):
            raise ValueError("use 0 1 or 1 4")
        lanes = [[0], [1], [2], [3]] if index == 0 else [[0, 2], [1, 3]]
        with concurrent.futures.ThreadPoolExecutor(len(lanes)) as pool:
            jobs = [pool.submit(lane, group, index, count) for group in lanes]
            for j in jobs:
                j.result()
