"""Server-side lab rules. Rolls are independent of inventory and earlier openings."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from typing import NamedTuple


class Template(NamedTuple):
    rarity: int
    tier: int
    faction: int

    @property
    def limit(self):
        return 3 if self.tier == 2 else 1


def load_pool():
    raw = Path(__file__).with_name("pool.json").read_bytes().strip()
    if sha256(raw + b"\n").hexdigest() != (
            "7155021996d0c02cfa02dbe2dd0a778d20ed41b2d10e61d16eb212e27032e007"):
        raise ValueError("Unexpected lab pool")
    cards = {}
    groups = {r: [] for r in (1, 2, 4, 8)}
    for key, ids in json.loads(raw).items():
        spec = Template(*map(int, key.split("/")))
        for tid in ids:
            if tid in cards:
                raise ValueError("Duplicate template")
            cards[tid] = spec
            groups[spec.rarity].append(tid)
    # Even removing the first four templates cannot exhaust three groups.
    for pool in groups.values():
        sizes = Counter(cards[t].faction for t in pool)
        if sum(n > 4 for n in sizes.values()) < 3:
            raise ValueError("Insufficient faction diversity")
    return cards, groups


CARDS, POOLS = load_pool()
# Poor Infantry (200234) is in Radovid's roster, outside the 479 rollable
# templates. Allow the original non-premium copies in inventory and decks only.
DECK_CARDS = {**CARDS, 200234: Template(2, 2, 8)}


def basic_rarity(rng):
    n = rng.randrange(1000)
    return 1 if n < 900 else 2 if n < 980 else 4 if n < 996 else 8


def roll(rng):
    """Seven full definition IDs. The last three share one rarity draw."""
    seen, factions, offers = set(), set(), []
    for pos in range(7):
        if pos < 4:
            rarity = basic_rarity(rng)
        elif pos == 4:
            n = rng.randrange(100)
            rarity = 2 if n < 80 else 4 if n < 96 else 8
        # Lab assumptions: unique base template, neutral counts as one faction.
        # Retry only the template, never rarity or premium probability.
        pool = POOLS[rarity]
        for _ in range(32):
            tid = rng.choice(pool)
            if tid not in seen and CARDS[tid].faction not in factions:
                break
        else:
            tid = rng.choice([t for t in pool if t not in seen and CARDS[t].faction not in factions])
        seen.add(tid)
        if pos >= 4:
            factions.add(CARDS[tid].faction)
        premium = rng.randrange(1000) < (25 if pos < 4 else 40)
        offers.append(100 * tid + int(premium))
    return offers


def awarded(offers, index):
    if type(index) is not int or not 0 <= index < 3 or len(offers) != 7:
        raise ValueError("Invalid choice")
    return offers[:4] + [offers[4 + index]]
