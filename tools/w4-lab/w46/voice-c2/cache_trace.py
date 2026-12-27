"""Reproducible LRU comparison using real clip lengths, without loading audio."""
from collections import OrderedDict, defaultdict
from pathlib import Path
import json
import random
import runpy

here = Path(__file__).resolve().parent
source = json.loads((here.parents[1] / 'candidates.json').read_text('utf8'))
decks = [source['decks'][k] for k in source['legacy']]
lines = defaultdict(list)
for (card, _), (size, pin) in runpy.run_path(str(here.parents[2] / 'voice_pilot.py'))['C6_LINES'].items():
    lines[card].append((pin, size))


def trace():
    rng = random.Random(6)
    for game in range(40):
        for deck in (decks[0], decks[game % len(decks)]):
            cards = [c for c, count in deck['cards'] for _ in range(count)]
            for card in [deck['leader']] + rng.sample(cards, 15) + [deck['leader']]:
                if lines[card]:
                    yield rng.choice(lines[card])


if __name__ == '__main__':
    samples = list(trace())
    for limit in (16, 32, 64, 128, 256):
        cache = OrderedDict()
        used = peak = misses = 0
        for pin, size in samples:
            if pin in cache:
                cache.move_to_end(pin)
                continue
            misses += 1
            while used + size > limit * 1024**2:
                used -= cache.popitem(last=False)[1]
            cache[pin] = size
            used += size
            peak = max(peak, used)
        print(limit, 'MiB, loads', misses, '/', len(samples), 'peak bytes', peak)
