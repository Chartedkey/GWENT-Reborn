"""Reproducible small-grant distribution check, without SQLite or real profiles."""
from collections import Counter
import json
from math import sqrt
from random import Random

import rewards as r


def simulate(total=1_000_000, seed=20261221):
    rng = Random(seed)
    rewards, rarity = Counter(), Counter()
    premium = 0
    data = {"cards": [], "next_card_id": 1}
    for i in range(total):
        award = r.crown_award(r.SMALL[i % len(r.SMALL)], rng)
        kind, = award
        rewards[kind] += 1
        if kind == "random_card":
            r._grant(data, award, rng)
            definition = data["cards"].pop()["card_definition"]
            rarity[definition["rarity"]] += 1
            premium += definition["premium"]

    def check(count, size, probability):
        deviation = sqrt(size * probability * (1 - probability))
        if abs(count - probability * size) > 5 * deviation:
            raise AssertionError((count, size, probability))

    cards = rewards["random_card"]
    for k, p in dict(Gold=.35, Scraps=.35, Powder=.20, random_card=.10).items():
        check(rewards[k], total, p)
    for k, p in zip((1, 2, 4, 8), (.90, .08, .016, .004)):
        check(rarity[k], cards, p)
    check(premium, cards, .025)
    return dict(seed=seed, grants=total, counts=rewards, rarity=rarity, premium=premium)


if __name__ == "__main__":
    print(json.dumps(simulate(), sort_keys=True, indent=2))
