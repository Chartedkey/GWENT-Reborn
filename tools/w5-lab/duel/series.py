from run import config, run

decks = [
    "53726",
    "53714",
    "skellige-veterans",
    "northernrealms-armor",
    "monsters-deathwish",
    "nilfgaard-alchemy",
]


# Each seat holds its deck throughout the four games of a block.
def schedule():
    for k in range(12):
        a, b = decks[k % 6], decks[k % 6 if k < 6 else (k + 1) % 6]
        for hard, first in [(1, 1), (1, 2), (2, 2), (2, 1)]:
            yield config(8101 + k, first, hard, a, b, limit=20)


if __name__ == "__main__":
    run("fast", list(schedule()), "Batch")
