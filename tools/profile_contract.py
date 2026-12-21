"""Portable v1 projection of the local backend's users.data. No account secrets."""
from hashlib import sha256
import json
import re

FIELDS = {"cards", "decks", "next_card_id", "currencies", "inventory",
          "experience", "level", "filled_cells"}
MAX_SIZE = 20_000_000


def require(condition):
    if not condition:
        raise ValueError("Unsupported or incomplete profile snapshot")


def shape(obj, required, optional=()):
    require(type(obj) is dict and set(required) <= obj.keys() <= set(required) | set(optional))


def number(value, minimum=0):
    require(type(value) is int and minimum <= value < 2**63)
    return value


def text(value, limit=80):
    require(type(value) is str and 0 < len(value) <= limit and value.isprintable())
    value.encode("utf-8")


def items(value, limit):
    require(type(value) is list and len(value) <= limit)
    return value


def unique(mapping):
    obj = dict(mapping)
    require(len(obj) == len(mapping))
    return obj


def parse(raw):
    return json.loads(raw, object_pairs_hook=unique)


def project(data, player):
    require(type(data) is dict and data.get("card_packs", {}) == {})
    result = {k: v for k, v in data.items() if k in FIELDS}
    encode(result, player)
    return result


def encode(data, player):
    shape(data, ("cards", "decks", "currencies", "inventory", "next_card_id"), FIELDS)
    for key in ("experience", "level", "filled_cells"):
        if key in data:
            number(data[key], int(key == "level"))
    limit = number(data["next_card_id"], 1)
    cards = {}
    for card in items(data["cards"], 100000):
        shape(card, ("id", "card_definition", "state"))
        cid = number(card["id"], 1)
        require(cid < limit and cid not in cards)
        text(card["state"], 32)
        definition = card["card_definition"]
        shape(definition, ("id", "card_template_id", "premium", "rarity", "is_deleted"))
        require(type(definition["premium"]) is bool and type(definition["is_deleted"]) is bool)
        number(definition["rarity"])
        require(number(definition["id"]) == 100 * number(definition["card_template_id"], 1)
                + int(definition["premium"]))
        cards[cid] = definition
    decks = set()
    for deck in items(data["decks"], 256):
        shape(deck, ("id", "name", "faction", "is_current", "user_cards"),
              ("date_created", "date_modified", "user_id"))
        require(number(deck["id"], 1) not in decks and type(deck["is_current"]) is bool)
        decks.add(deck["id"])
        if "user_id" in deck:
            require(str(number(deck["user_id"], 1)) == str(player))
        for key in ("name", "faction", "date_created", "date_modified"):
            if key in deck:
                text(deck[key], 128)
        for ref in items(deck["user_cards"], 128):
            shape(ref, ("id",), ("card_definition", "state"))
            cid = number(ref["id"], 1)
            require(cid in cards and not cards[cid]["is_deleted"])
            if ref.get("card_definition") is not None:
                require(ref["card_definition"] == cards[cid])
            if "state" in ref:
                text(ref["state"], 32)
    currencies = {1: "Gold", 2: "Scraps", 3: "Powder"}
    for entry in items(data["currencies"], 3):
        shape(entry, ("currency", "amount", "expiration"))
        cur = entry["currency"]
        shape(cur, ("id", "name"))
        require(currencies.pop(number(cur["id"]), None) == cur["name"] and entry["expiration"] == [])
        number(entry["amount"])
    require(not currencies and type(data["inventory"]) is dict and len(data["inventory"]) <= 256)
    for key, value in data["inventory"].items():
        require(re.fullmatch("[1-9][0-9]{0,17}", key))
        number(value)
    raw = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)
    require(len(raw) <= MAX_SIZE)
    return raw, sha256(raw.encode("ascii")).hexdigest()
