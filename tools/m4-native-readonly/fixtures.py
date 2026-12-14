"""Synthetic read models for the original beta client. No account or game state."""

from datetime import datetime, timedelta, timezone

PLAYER = 420001
FACTION = "Nilfgaard"
KNOWN_ACCOMPLISHMENT = "challenge_fundamentals_1"
OLD_SEASON, ACTIVE_SEASON = 910, 920
TABLE = "all_platforms"
LEADER = 200162
VANITY = ((40008, "Avatar"), (39999, "Border"), (29999, "Title"))
DAILIES = {
    # Definition ID, threshold, preview progress, optional result/faction filters.
    "matches": (9401, 5, 2, {}),
    "wins": (9402, 4, 2, {"player_results": ["win"]}),
    "wins-by-faction": (9403, 3, 2, {"player_results": ["win"], "deck_factions": [FACTION]}),
}
UNITS = (
    (162301, 2), (162303, 2), (162304, 2), (162311, 2), (162312, 1),
    (162313, 2), (162315, 1), (162316, 1), (200115, 2),
)


def date(when):
    return when.isoformat(timespec="seconds").replace("+00:00", "Z")


def collection(items, *, page=1, limit=100):
    start = (page - 1) * limit
    end = start + limit
    return {
        "items": items[start:end], "total_count": len(items), "limit": limit,
        "page_token": str(page), "next_page_token": str(page + 1) if end < len(items) else None,
    }


def card(instance, template, rarity, premium=False):
    return {
        "id": instance, "state": "New",
        "card_definition": {
            "id": template * 100 + int(premium), "card_template_id": template,
            "rarity": rarity, "premium": premium, "is_deleted": False,
        },
    }


def item_definition(item, category):
    parameters = {}
    if category == "CardPack":
        parameters = {"chooseable_count": 1, "non_chooseable_count": 4,
                      "chooseable_restrictions": {"rarity": 2, "premium": False}}
    return {
        "id": item, "parameters": parameters,
        "item_template": {"id": item, "category": category, "consumable": category == "CardPack"},
    }


def reward(definition, event, params, *, currency=(), items=(), cards=()):
    return {
        "id": definition, "event_type": event, "event_params": params,
        "rewards": {"options": [{"chance": 1.0, "rewards": {
            "currencies": [{"id": item, "amount": amount} for item, amount in currency],
            "item_definitions": [{"id": item} for item in items],
            "cards": [{"card_definition_id": item, "amount": 1} for item in cards],
        }}]},
    }


def season(sid, name, starts, ends):
    return {
        "id": sid, "name": name, "date_starts": date(starts), "date_ends": date(ends),
        "ranking_type": "standard",
        "ranks": [
            {"id": sid * 10 + 1, "name": "Rank 1", "score_from": 0, "score_to": 999},
            {"id": sid * 10 + 2, "name": "Rank 2", "score_from": 1000, "score_to": 2999},
        ],
    }


def standings(sid):
    players = [
        (420002, "[M4] Ada", "EU"), (420003, "[M4 BOT] Rivet", "EU"),
        (PLAYER, "[M4] Мира", "EU"), (420004, "[M4] Bao", "AS"),
        (420005, "[M4] Noa", "NA"), (420006, "[M4] Ela", "EU"),
        (420007, "[M4] Ina", "EU"), (420008, "[M4] Hao", "AS"),
    ]
    if sid == OLD_SEASON:
        players = [players[0], players[2], players[1], *players[3:]]
    counts = {}
    records = {}
    for index, (uid, name, region) in enumerate(players, 1):
        counts[region] = counts.get(region, 0) + 1
        score = 1250 - 50 * index
        records[uid] = {
            "username": name, "score": score, "position": str(index),
            "rank_id": sid * 10 + (2 if score >= 1000 else 1), "level": 12,
            "wins_count": 10 - index, "losses_count": index, "draws_count": 0,
            "leaderboard": TABLE, "platform": "GOG", "continent": region,
            "continental_position": str(counts[region]),
        }
    return records


class Fixtures:
    def __init__(self, daily="wins-by-faction", empty=False, now=None):
        now = now or datetime.now(timezone.utc)
        self.empty = empty
        tomorrow = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        progress = {
            "level": 12, "filled_cells": 1, "wins_count": 2, "crown_pieces": 4,
            "date_created": date(tomorrow - timedelta(days=1)), "date_expires": date(tomorrow),
            "expires_in": int((tomorrow - now).total_seconds()),
        }
        accomplishments = [] if empty else [{"id": 8101, "type": KNOWN_ACCOMPLISHMENT}]
        self.user = {"id": PLAYER, "experience": 300, "progress_bar": progress,
                     "accomplishments": accomplishments, "blockings": []}
        wins = {key: 0 for key in ("Monster", FACTION, "NorthernKingdom", "Scoiatael", "Skellige")}
        if not empty:
            wins[FACTION] = 17
        self.public_profile = {
            "progress_bar": {"level": 12}, "accomplishments": accomplishments,
            "stats": {"wins": wins, "ggs_sent_count": 0, "ggs_received_count": 0},
            "public_profile_hidden": False,
        }

        # A synthetic 25-card Nilfgaard deck and its leader using stock template IDs.
        self.cards = [] if empty else [card(101, LEADER, 8)]
        if not empty:
            pool = [entry for entry in UNITS for _ in range(3)][:25]
            self.cards.extend(card(idx, template, rarity) for idx, (template, rarity) in enumerate(pool, 102))
            self.cards.append(card(127, 112101, 8, premium=True))
        common = {faction: 0 for faction in ("Neutral", *wins)}
        standard = {**common, FACTION: len(self.cards[:26])}
        premium = {**common, "Neutral": int(not empty)}
        self.public_collection = {
            "collection": {"any": standard, "non_premium": standard, "premium": premium},
            "favourite_faction": "Neutral" if empty else FACTION,
        }
        if not empty:
            self.public_collection["favourite_card"] = self.cards[-1]
        self.decks = [] if empty else [{
            "id": 401, "user_id": PLAYER, "name": "M4 Test • Нильфгаард", "faction": FACTION,
            "is_current": True, "date_created": date(now), "date_modified": date(now),
            "user_cards": [{"id": owned["id"], "state": owned["state"]} for owned in self.cards[:26]],
        }]
        self.item_definitions = [item_definition(item, category) for item, category in ((1, "CardPack"), *VANITY)]
        self.equipped = [] if empty else [
            {"id": definition["id"], "user_id": PLAYER, "state": "Equipped", "item_definition": definition}
            for definition in self.item_definitions[1:]
        ]
        self.items = [] if empty else [
            {"id": 1001, "user_id": PLAYER, "state": "New", "item_definition": self.item_definitions[0]},
            *self.equipped,
        ]
        self.currencies = [
            {"currency": {"id": cid, "name": name}, "amount": 0 if empty else amount, "expiration": []}
            for cid, name, amount in ((1, "Gold", 420), (2, "Scraps", 160), (3, "Powder", 80))
        ]

        qid, needed, current, filters = DAILIES[daily]
        objective = {"id": 1, "required": True, "type": "finish_game", "value": needed,
                     "global": False, "filters": filters}
        self.quest = {
            "id": qid + 100, "user_id": PLAYER, "state": "active",
            "date_created": date(now), "date_modified": date(now),
            "quest_definition": {"id": qid, "type": "daily_quest"},
            "user_quest_objectives": [{
                "current_value": current, "current_percentage": current * 100 // needed,
                "quest_objective_definition": objective,
            }], "global_quest_objectives": [],
        }
        self.quest_definitions = [] if empty else [{
            "id": qid, "group_id": 0, "name": "M4 Daily", "type": "daily_quest",
            "date_from": date(now - timedelta(minutes=5)), "date_created": date(now),
            "date_to": date(tomorrow), "objective_definitions": [objective],
        }]
        # These are display definitions only. The first Daily reward is Ore,
        # because the native Daily slot renders that amount as Ore.
        self.rewards = [] if empty else [
            reward(9501, "quest_complete", {"quest_definition_id": qid}, currency=[(1, 30)]),
            reward(9502, "accomplishment", {"accomplishment": KNOWN_ACCOMPLISHMENT}, cards=[LEADER * 100 + 1]),
            reward(9503, "level_up", {"level": 13}, currency=[(2, 25)], items=[1], cards=[11210100]),
            reward(9504, "rank_up", {"season_id": ACTIVE_SEASON, "rank_id": 9202}, currency=[(3, 50)]),
            reward(9505, "season_end", {"season_id": OLD_SEASON, "rank_id": 9102},
                   items=[item for item, _ in VANITY]),
        ]
        boundary = now - timedelta(days=2)
        self.seasons = {} if empty else {
            OLD_SEASON: season(OLD_SEASON, "M4 Test 01", boundary - timedelta(days=28), boundary),
            ACTIVE_SEASON: season(ACTIVE_SEASON, "M4 Test 02", boundary, boundary + timedelta(days=28)),
        }
        self.standings = {sid: standings(sid) for sid in self.seasons}

    def season_status(self, sid):
        return {"season_id": sid, "rank_id": self.standings[sid][PLAYER]["rank_id"], "leaderboard": TABLE}
