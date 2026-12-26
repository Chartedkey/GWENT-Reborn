"""Per-seed paired contrasts. Run after analyze.py using matches.csv."""

import csv
from collections import Counter, defaultdict
from pathlib import Path
from analyze import blocks


def contrast(group, fixed, measure):
    pairs = defaultdict(list)
    for r in group:
        pairs[r[fixed]].append(r[measure])
    assert len(pairs) == 2 and all(len(pair) == 2 for pair in pairs.values())
    return Counter(
        a if a == b else "with_draw" if "draw" in [a, b] else "split" for a, b in pairs.values()
    )


def inspect(games):
    print(
        "matches",
        len(games),
        "decisions",
        sum(int(x["decisions"]) for x in games),
        "search responses",
        sum(int(x["worker_replies"] or 0) for x in games),
        "budget keeps",
        sum(int(x["budget_keeps"] or 0) for x in games),
    )
    by_seed = blocks(games)
    print("opening swapped, both outcomes", sum((contrast(g, "p1", "side") for g in by_seed), Counter()))
    print(
        "levels swapped, both outcomes", sum((contrast(g, "opener", "tier") for g in by_seed), Counter())
    )
    for fixed in ("p1", "opener"):
        print(fixed, Counter((r[fixed], r["winner"]) for r in games))
    for mode in ("mirror", "mixed"):
        chunk = [r for r in games if (r["deck1"] == r["deck2"]) == (mode == "mirror")]
        if chunk:
            print(mode, Counter(r["side"] for r in chunk), Counter(r["tier"] for r in chunk))


if __name__ == "__main__":
    with Path("matches.csv").open(newline="") as src:
        items = list(csv.DictReader(src))
    for mode in ("clock", "prior", "short"):
        rows = [r for r in items if r["mode"] == mode]
        if rows:
            print(mode)
            inspect(rows)
