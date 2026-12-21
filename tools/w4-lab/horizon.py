"""Extended six-match scenario. Stop at the first day over the v1 card count."""
from collections import Counter
from copy import deepcopy
import json
from statistics import median, quantiles

import season as s
import economy as e

LIMIT_V1 = 10_000


def inventory(data):
    return Counter(c["card_definition"]["id"] for c in data["cards"])


def materialize(trial):
    # Rebuild an ordinary snapshot, preserving starter instance references.
    data = s.initial(trial.start)
    for k in ("experience", "filled_cells", "level", "inventory", "currencies"):
        data[k] = deepcopy(trial.data[k])
    for fid, count in (trial.collection.by_id - inventory(data)).items():
        for _ in range(count):
            e._add(data, fid)
    return data


def horizon(index):
    trial = s.Trial(s.Case("6", 6), index)
    result = {}
    for day in range(1, 2001):
        trial.play_day(day)
        c = trial.collection
        if trial.budget() >= c.full_cost:
            result.setdefault("can_craft_full_set", day)
        if day == 365:
            result["day365_cards"] = sum(c.by_id.values())
            funds = trial.budget()
            count = len(c.by_template)
            for price in sorted(s.COST[t] for t in s.CARDS if not c.by_template[t]):
                if price > funds:
                    break
                funds -= price
                count += 1
            result["day365_unique_if_crafted"] = count
        size = trial.start_count + trial.totals["direct"] + 5 * trial.totals["opened"]
        if size > LIMIT_V1:
            assert sum(c.by_id.values()) == size
            result.update(first_over_limit=day, level_at_limit=trial.data["level"])
            return result
    raise AssertionError("Limit not reached in test window")


def main():
    trials = [horizon(i) for i in range(s.RUNS)]
    summary = {}
    for key in ("day365_cards", "day365_unique_if_crafted", "can_craft_full_set",
                "first_over_limit", "level_at_limit"):
        values = [sample[key] for sample in trials if key in sample]
        q = quantiles(values, n=10, method="inclusive")
        summary[key] = dict(count=len(values), median=median(values), p10=q[0], p90=q[-1],
                            minimum=min(values), maximum=max(values))
    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
