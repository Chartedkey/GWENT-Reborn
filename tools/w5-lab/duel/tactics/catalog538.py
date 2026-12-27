"""Join the curated W3.4 labels to real AI deck files. No live profile writes."""

import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path


def inventory(catalog, roster):
    seen = set()
    rows = []
    for line in catalog.splitlines():
        if not (line.startswith("| [") and ".json)" in line):
            continue
        cols = [col.strip() for col in line.split("|")]
        title = cols[1].split("]")[0][1:]
        path = cols[1].split(".json)")[0].split("/")[-1] + ".json"
        if not re.fullmatch(r"[a-zA-Z0-9._-]+\.json", path) or path in seen:
            raise ValueError(path)
        seen.add(path)
        deck = json.loads((roster / path).read_text())
        cards = sum(c["count"] for c in deck["cards"])
        if int(cols[3]) != cards or any(c["count"] <= 0 for c in deck["cards"]):
            raise ValueError("count mismatch " + path)
        power = cols[4].startswith("Open №7") or cols[4] == "Snapshot · Tier 1"
        unusual = "**Необычная**" in cols[1]
        rows.append(
            dict(
                title=title,
                faction=deck["faction"],
                leader=cols[2],
                cards=cards,
                reference=cols[4],
                strategist=int(power),
                experimenter=int(unusual),
                roster_kind=deck["kind"],
                file=path,
            )
        )
    return rows


def check(rows):
    assert len(rows) == len({r["file"] for r in rows}) == 78
    assert len({r["faction"] for r in rows}) == 5
    for field in ("strategist", "experimenter"):
        group = [r for r in rows if int(r[field])]
        print(field, len(group), Counter(r["faction"] for r in group))
    print("both", [r["title"] for r in rows if int(r["strategist"]) and int(r["experimenter"])])
    print("tournament", Counter(r["faction"] for r in rows if r["reference"].startswith("Open №7")))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    rows = inventory(Path(sys.argv[1]).read_text(), Path("runtime/ai/data/decks/roster"))
    check(rows)
    with open("W5_3_8_DECKS.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
