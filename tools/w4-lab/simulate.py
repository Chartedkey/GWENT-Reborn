"""Repeatable distribution audit of the actual roll and selection functions."""
from collections import Counter
import json
from math import sqrt
from random import Random

from kegs import CARDS, POOLS, awarded, roll


def simulate(total=1_000_000, seed=20261221):
    rng, picker = Random(seed), Random(seed + 1)
    first, trio, received, shown = Counter(), Counter(), Counter(), Counter()
    premium = [0] * 7
    selected = any_premium = got_premium = legendary = epic_plus = 0
    for _ in range(total):
        offers = roll(rng)
        cards = awarded(offers, picker.randrange(3))
        tiers = [CARDS[t // 100].rarity for t in offers]
        if (len({t // 100 for t in offers}) != 7 or len(set(tiers[4:])) != 1
                or len({CARDS[t // 100].faction for t in offers[4:]}) != 3):
            raise AssertionError("Invalid offer")
        first.update(tiers[:4])
        trio[tiers[4]] += 1
        shown.update(tiers)
        received.update(CARDS[t // 100].rarity for t in cards)
        for pos, definition in enumerate(offers):
            premium[pos] += definition % 100
        selected += cards[-1] % 100
        any_premium += any(t % 100 for t in offers)
        got_premium += any(t % 100 for t in cards)
        legendary += 8 in tiers
        epic_plus += max(tiers) >= 4

    def check(count, size, p):
        if abs(count - size * p) > 5 * sqrt(size * p * (1 - p)):
            raise AssertionError((count, size, p))

    for r, p, q in zip((1, 2, 4, 8), (.90, .08, .016, .004), (0, .80, .16, .04)):
        check(first[r], 4 * total, p)
        check(trio[r], total, q)
        if received[r] != first[r] + trio[r] or shown[r] != first[r] + 3 * trio[r]:
            raise AssertionError("Incorrect number of cards")
    for pos, count in enumerate(premium):
        check(count, total, .025 if pos < 4 else .04)
    check(selected, total, .04)
    check(legendary, total, 1 - .996**4 * .96)
    check(epic_plus, total, 1 - .98**4 * .80)
    check(any_premium, total, 1 - .975**4 * .96**3)
    check(got_premium, total, 1 - .975**4 * .96)
    return dict(seed=seed, choice_seed=seed + 1, selection="uniform", kegs=total,
                pool={r: len(ids) for r, ids in POOLS.items()}, first_four=first,
                choice_groups=trio, shown=shown, received=received, premium_by_slot=premium,
                premium_chosen=selected, premium_received=sum(premium[:4]) + selected,
                kegs_showing_premium=any_premium, kegs_receiving_premium=got_premium,
                kegs_receiving_legendary=legendary, kegs_receiving_epic_or_better=epic_plus)


if __name__ == "__main__":
    print(json.dumps(simulate(), sort_keys=True, indent=2))
