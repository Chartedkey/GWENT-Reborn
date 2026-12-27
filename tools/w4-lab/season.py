"""Reproducible W4 economy study. No game files, profile writes or network calls."""
from collections import Counter
import csv
from functools import lru_cache
from random import Random
from statistics import median, quantiles
import sys
from typing import NamedTuple

import economy
import kegs
import progression
import quests
import rewards

SEED = 20261221
DAYS = (30, 90, 180, 365)
RUNS = 100
CARDS = kegs.CARDS
LIMIT = sum(c.limit for c in CARDS.values())
COST = {t: economy.PRICES[c.rarity].craft for t, c in CARDS.items()}


class Case(NamedTuple):
    name: str
    games: int
    win: int = 50
    first: bool = False
    fixed: bool = False
    swap: bool = False


CASES = [Case(str(n), n) for n in (2, 4, 6, 12, 20)] + [
    Case("6-low", 6, 30), Case("6-high", 6, 70), Case("6-first", 6, first=True),
    Case("6-fixed", 6, fixed=True), Case("1", 1),
    Case("1-swap", 1, swap=True)]


def stream(index, kind):
    # Same trial shares exogenous random draws across policies.
    return Random(f"{SEED}/{index}/{kind}")


def scores(case, rng):
    for i in range(case.games):
        won = i < 3 if case.fixed else rng.randrange(100) < case.win
        loser = 0 if case.fixed else rng.randrange(2)
        yield ((2, loser), "p1") if won else ((loser, 2), "p2")


def daily(rng, swap=False):
    active, spare = [], []
    for difficulty, ore, games, wins in quests.SLOTS:
        pair = [dict(kind=kind, target=target, progress=0, ore=ore, difficulty=difficulty,
                     id=difficulty + kind) for kind, target in (("play", games), ("win", wins))]
        pick = rng.randrange(2)
        active.append(pair[pick])
        spare.append(pair[1 - pick])
    packet = dict(active=active, spare=spare, issued="0", end="2", replaced=None)
    if swap and active[0]["kind"] == "play":
        if not quests.replace(packet, active[0]["id"], "0"):
            raise AssertionError("Unavailable replacement")
    return packet


# Keep the published economy study reproducible on its original ten starter decks.
def initial(index):
    return progression._initial(42, progression.LEGACY[index % len(progression.LEGACY)])


def templates(data):
    return Counter(c["card_definition"]["card_template_id"] for c in data["cards"])


DECKS = [templates(initial(i)) for i in range(len(progression.LEGACY))]


@lru_cache(None)
def xp(score, winner):
    return rewards.preview(0, 0, mode="casual", seat="p1", score=score,
                           winner=winner, reason="completed")["raw_xp"]


class Collection:
    """Aggregate copy counts. Milling value is quoted, never spent."""
    def __init__(self, data):
        self.by_id = Counter()
        self.by_template = Counter()
        self.spares = self.scraps = self.powder = self.premium = self.usable = 0
        self.cost = sum(COST.values())
        self.full_cost = sum(COST[t] * c.limit for t, c in CARDS.items())
        for card in data["cards"]:
            self.add(card["card_definition"]["id"])

    def add(self, fid):
        t, premium = divmod(fid, 100)
        spec = CARDS[t]
        if not self.by_template[t]:
            self.cost -= COST[t]
        if self.by_template[t] < spec.limit:
            self.usable += 1
            self.full_cost -= COST[t]
        self.premium += premium
        self.by_template[t] += 1
        self.by_id[fid] += 1
        # The lab's mass mill limits ordinary and premium versions separately.
        if self.by_id[fid] > spec.limit:
            price = economy.PRICES[spec.rarity]
            self.spares += 1
            self.scraps += price.mill
            self.powder += price.powder * premium

    def open(self, offers, first):
        def priority(i):
            t, premium = divmod(offers[i + 4], 100)
            return (not self.by_template[t], self.by_template[t] < CARDS[t].limit, premium)

        index = 0 if first else max(range(3), key=priority)
        for fid in kegs.awarded(offers, index):
            self.add(fid)

    def alternative(self, start):
        return min(sum(n * COST[t] for t, n in (deck - self.by_template).items())
                   for i, deck in enumerate(DECKS) if i != start)


class Trial:
    def __init__(self, case, index):
        self.case = case
        self.start = index % len(DECKS)
        self.data = initial(index)
        self.collection = Collection(self.data)
        self.start_count = len(self.data["cards"])
        self.battles, self.goals, self.grants, self.rolls = (
            stream(index, kind) for kind in ("match", "quest", "grant", "keg"))
        self.totals = Counter()
        self.last = self.alt_day = self.max_day = 0
        self.open_all()

    def open_all(self):
        data = self.data
        ore = data["currencies"][0]["amount"]
        buy = ore // economy.KEG_COST
        economy._change(data, "Gold", -buy * economy.KEG_COST)
        self.totals["bought"] += buy
        for _ in range(buy + data["inventory"]["1"]):
            self.collection.open(kegs.roll(self.rolls), self.case.first)
            self.totals["opened"] += 1
        data["inventory"]["1"] = 0

    def budget(self):
        return self.data["currencies"][1]["amount"] + (
            self.collection.scraps if self.data["level"] >= economy.MILL_LEVEL else 0)

    def play_day(self, day):
        packet = daily(self.goals, self.case.swap)
        crowns = 0
        data = self.data
        for score, winner in scores(self.case, self.battles):
            plan = rewards.preview(data["experience"], crowns, mode="casual", seat="p1",
                                   score=score, winner=winner, reason="completed")
            crowns = plan["end"]
            for grant in rewards.apply(data, plan, self.grants):
                goods = grant["goods"]
                source = "level" if "level" in grant else "crown"
                self.totals[source + "_ore"] += goods.get("Gold", 0)
                self.totals["free"] += goods.get("kegs", 0)
                if "definition" in goods:
                    self.collection.add(goods["definition"])
                    self.totals["direct"] += 1
            for _, goal in quests.advance(packet, "1", winner == "p1"):
                economy._change(data, "Gold", goal["ore"])
                self.totals["quest_ore"] += goal["ore"]
                self.totals["quests"] += 1
        self.totals["crowns"] += crowns
        self.open_all()
        if not self.max_day and data["level"] == 100:
            self.max_day = day
        if not self.alt_day and self.budget() >= self.collection.alternative(self.start):
            self.alt_day = day
        if day == 335:
            self.last = len(self.collection.by_template)

    def snapshot(self, day):
        c, a = self.collection, self.totals
        ore, scraps, dust = [entry["amount"] for entry in self.data["currencies"]]
        earned = a["quest_ore"] + a["level_ore"] + a["crown_ore"]
        assert earned == ore + a["bought"] * economy.KEG_COST
        assert a["opened"] == 3 + a["free"] + a["bought"]
        assert sum(c.by_id.values()) == self.start_count + a["direct"] + 5 * a["opened"]
        assert 0 <= ore < economy.KEG_COST and c.usable <= LIMIT
        budget = self.budget()
        return dict(level=self.data["level"], xp=self.data["experience"], crowns=a["crowns"],
                    quests=a["quests"], ore=earned, quest_ore=a["quest_ore"],
                    crown_ore=a["crown_ore"], level_ore=a["level_ore"], left=ore,
                    kegs=a["opened"], free=a["free"], bought=a["bought"], direct=a["direct"],
                    unique=len(c.by_template), usable=c.usable, premium=c.premium,
                    legends=sum(CARDS[t].rarity == 8 for t in c.by_template),
                    spares=c.spares, scraps=scraps, budget=budget, dust=dust,
                    mill_dust=c.powder if self.data["level"] >= economy.MILL_LEVEL else 0,
                    gap=max(0, c.cost - budget), full_gap=max(0, c.full_cost - budget),
                    all_affordable=int(c.cost <= budget), set_affordable=int(c.full_cost <= budget),
                    alternative=int(bool(self.alt_day)), maxed=int(bool(self.max_day)))

    def run(self):
        result = {}
        for day in range(1, DAYS[-1] + 1):
            self.play_day(day)
            if day in DAYS:
                result[day] = self.snapshot(day)
        # Extrapolate only XP. All outcomes here are completed games with positive XP.
        score = self.data["experience"]
        while score < rewards.XP[-1]:
            day += 1
            score += sum(xp(s, w) for s, w in scores(self.case, self.battles))
            self.max_day = day
        result[365].update(max_day=self.max_day, alt_day=self.alt_day or 366,
                           last30=len(self.collection.by_template) - self.last)
        return result


def summarize(case, runs=RUNS):
    trials = [Trial(case, index).run() for index in range(runs)]
    for day in DAYS:
        row = dict(case=case.name, day=day, runs=runs)
        for metric in trials[0][day]:
            values = [sample[day][metric] for sample in trials]
            if metric in ("all_affordable", "set_affordable", "alternative", "maxed"):
                row[metric + "_pct"] = round(100 * sum(values) / runs, 2)
            else:
                row[metric] = median(values)
                if metric in ("unique", "budget", "level", "max_day", "alt_day"):
                    deciles = quantiles(values, n=10, method="inclusive")
                    row[metric + "_p10"], row[metric + "_p90"] = round(deciles[0], 1), round(deciles[-1], 1)
        yield row


def main():
    writer = None
    for case in CASES:
        rows = list(summarize(case))
        if writer is None:
            writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[-1]), lineterminator="\n")
            writer.writeheader()
        writer.writerows(rows)
        sys.stdout.flush()


if __name__ == "__main__":
    main()
