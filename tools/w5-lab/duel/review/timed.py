"""Warm both seats, then compare the same decks at equal worker counts."""

import concurrent.futures
import json
import os
import re
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from behavior import orders, timed
from run import config, run
from suite import worker


def verify_warm(f):
    lines = Path(f + ".log").read_text().splitlines()
    assert sum(line.startswith("READY ") for line in lines) == 1
    ds = [json.loads(line[9:]) for line in lines if line.startswith("DECISION ")]
    for kind in ("Mulligan", "PlayCard"):
        assert {
            d["seat"]
            for d in ds
            if d["request"] == kind and d["source"].startswith("workers 1/1/1 ")
        } == {"P1", "P2"}
    return len(ds), sum(d["fallback"] for d in ds)


def lane(i, gate):
    hard, first = orders[i]
    try:
        with worker(f"warm{i}"):
            port = re.search(r"listening (\d+)", Path(f"pwarm{i}").read_text())[1]
            ports = [port, port]
            w = f"warm{i}"
            run(w, config(99991, 1, 1, "53714", "53714", ports), "Ready")
            print(w, verify_warm(w), flush=True)
            for seed, a, b in timed:
                gate.wait(timeout=1200)
                stem = f"w{seed}{i}"
                run(stem, config(seed, first, hard, a, b, ports), "Ready")
                print(stem, "finished", flush=True)
    except BaseException:
        gate.abort()
        raise


if __name__ == "__main__":
    if not __debug__ or list(Path.cwd().glob("w*.log")):
        raise SystemExit("use fresh directory with assertions on")
    for k in list(os.environ):
        if k.startswith("GWENT_"):
            del os.environ[k]
    gate = threading.Barrier(4)
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        jobs = [pool.submit(lane, i, gate) for i in range(4)]
        for j in jobs:
            j.result()
