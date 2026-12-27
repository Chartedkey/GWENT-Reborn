"""Transactional collection commands for the isolated W4 server lab only."""
from collections import defaultdict
from copy import deepcopy
import json
from random import SystemRandom
from typing import NamedTuple

from kegs import CARDS, DECK_CARDS, awarded, roll
from progression import Reconcile, _record, verified_owner
from profile_contract import encode, parse, shape
from store import Conflict, uuid_text


class Prices(NamedTuple):
    craft: int
    mill: int
    premium: int
    upgrade: int
    powder: int


PRICES = {
    1: Prices(30, 10, 200, 100, 20),
    2: Prices(80, 20, 400, 200, 50),
    4: Prices(200, 50, 800, 300, 80),
    8: Prices(800, 200, 1600, 400, 120),
}
KEG_COST = 100
MILL_LEVEL = 3
PREMIUM = "900001"  # Isolated fixture ID only, never send to a live game.
FIELDS = {
    "craft": ("template", "premium"), "upgrade": ("instance",), "mill": ("instance",),
    "mill_selected": ("ids",), "mill_spares": (), "buy": (), "open": (), "open_premium": (), "choose": ("opening", "index"),
}


def _change(data, currency, delta):
    account = next(x for x in data["currencies"] if x["currency"]["name"] == currency)
    if account["amount"] + delta < 0:
        raise ValueError("Insufficient " + currency)
    account["amount"] += delta


def _definition(full_id):
    template, premium = divmod(full_id, 100)
    if template not in DECK_CARDS or premium not in (0, 1) or (premium and template not in CARDS):
        raise ValueError("Unknown definition")
    return dict(id=full_id, card_template_id=template, premium=bool(premium),
                rarity=DECK_CARDS[template].rarity, is_deleted=False)


def _add(data, full_id):
    cid = data["next_card_id"]
    data["cards"].append(dict(id=cid, card_definition=_definition(full_id), state="New"))
    data["next_card_id"] += 1
    return cid


def _inventory(data):
    owned, copies = {}, defaultdict(list)
    for card in data["cards"]:
        info = card["card_definition"]
        if info["is_deleted"]:
            continue
        if info != _definition(info["id"]):
            raise Reconcile("Unexpected card metadata")
        owned[card["id"]] = info["id"]
        copies[info["id"]].append(card["id"])
    return owned, copies


def _spares(data, copies, requested=None):
    # Prefer keeping instances already in decks. Different decks may use different
    # copies of the same card. Redirect displaced references within each deck.
    used = {ref["id"] for d in data["decks"] for ref in d["user_cards"]}
    spare, keep = {}, {}
    for full_id, ids in copies.items():
        if full_id // 100 not in CARDS:
            continue
        limit = CARDS[full_id // 100].limit
        if len(ids) <= limit:
            continue
        ordered = sorted(ids, key=lambda i: (i in requested if requested is not None else i not in used, i))
        keep[full_id] = ordered[:limit]
        for cid in ordered[limit:]:
            spare[cid] = full_id
    if requested is not None and set(spare) != requested:
        raise ValueError("Refresh the spare preview")
    for deck in data["decks"]:
        occupied = {ref["id"] for ref in deck["user_cards"]}
        for ref in deck["user_cards"]:
            if ref["id"] in spare:
                full_id = spare[ref["id"]]
                replacement = next((i for i in keep[full_id] if i not in occupied), None)
                if replacement is None:
                    raise Reconcile("Deck exceeds the copy limit")
                ref["id"] = replacement
                occupied.add(replacement)
    return list(spare)


def _collection(data, action, args):
    owned, copies = _inventory(data)
    if action == "craft":
        template, premium = args["template"], args["premium"]
        if type(template) is not int or template not in CARDS or type(premium) is not bool:
            raise ValueError("Invalid card or version")
        full_id = template * 100 + int(premium)
        spec = CARDS[template]
        if len(copies[full_id]) >= spec.limit:
            raise ValueError("Copy limit reached")
        price = PRICES[spec.rarity]
        cost = price.premium if premium else price.craft
        _change(data, "Scraps", -cost)
        return dict(instance=_add(data, full_id), scraps=-cost)

    if action not in ("mill_spares", "mill_selected"):
        cid = args["instance"]
        if type(cid) is not int or cid not in owned:
            raise ValueError("Missing card instance")
        full_id = owned[cid]
        if full_id // 100 not in CARDS:
            raise ValueError("Starter-only instance")
        spec = CARDS[full_id // 100]
        if action == "upgrade":
            if full_id % 100 or len(copies[full_id + 1]) >= spec.limit:
                raise ValueError("Cannot upgrade this instance")
            cost = PRICES[spec.rarity].upgrade
            _change(data, "Powder", -cost)
            definition = _definition(full_id + 1)
            card = next(c for c in data["cards"] if c["id"] == cid)
            card["card_definition"] = definition
            for deck in data["decks"]:
                for ref in deck["user_cards"]:
                    if ref["id"] == cid and ref.get("card_definition") is not None:
                        ref["card_definition"] = definition.copy()
            return dict(instance=cid, powder=-cost)

    if data["level"] < MILL_LEVEL:
        raise ValueError("Milling locked")
    if action == "mill":
        for deck in data["decks"]:
            refs = deck["user_cards"]
            if spec.tier == 1 and any(x["id"] == cid for x in refs):
                raise ValueError("Leader in use")
            deck["user_cards"] = [x for x in refs if x["id"] != cid]
        remove = [cid]
    else:
        requested = None
        if action == "mill_selected":
            ids = args["ids"]
            if (type(ids) is not list or not 0 < len(ids) <= 100000
                    or any(type(i) is not int or i not in owned for i in ids)
                    or len(ids) != len(set(ids))):
                raise ValueError("Invalid spare list")
            requested = set(ids)
        remove = _spares(data, copies, requested)
        if not remove:
            raise ValueError("No spare copies")
    scraps = powder = 0
    for instance in remove:
        fid = owned[instance]
        price = PRICES[CARDS[fid // 100].rarity]
        scraps += price.mill
        if fid % 100:
            powder += price.powder
    _change(data, "Scraps", scraps)
    _change(data, "Powder", powder)
    removed = set(remove)
    data["cards"] = [c for c in data["cards"] if c["id"] not in removed]
    return dict(removed=remove, scraps=scraps, powder=powder)


def _opening(db, profile, revision):
    # The receipt is part of the backup but outside the v1 snapshot. Unrelated
    # future ledger rows (e.g. rewards) must not hide an unfinished choice.
    rows = db.execute("""SELECT result FROM w4_ledger
                         WHERE profile_id=? AND revision<=? AND operation LIKE 'economy/%'
                         ORDER BY revision DESC""", (profile, revision))
    for row in rows:
        receipt = parse(row[0])
        if receipt["action"] in ("open", "open_premium"):
            return receipt
        if receipt["action"] == "choose":
            break
    return None


def pending(lab, installation, player, profile):
    with lab.transaction() as db:
        head = verified_owner(db, installation, player, profile)
        return _opening(db, profile, head) if head else None


def _apply(data, action, args, request, opening, player):
    if opening and action != "choose":
        raise Conflict("Finish the pending keg first")
    if action == "choose":
        if not opening or opening["opening"] != args["opening"]:
            raise Conflict("Opening already completed or unknown")
        ids = awarded(opening["offers"], args["index"])
        return dict(opening=opening["opening"], cards=ids, instances=[_add(data, fid) for fid in ids])
    inventory = data["inventory"]
    count = inventory.get("1", 0)
    if action == "buy":
        _change(data, "Gold", -KEG_COST)
        inventory["1"] = count + 1
        return dict(ore=-KEG_COST, kegs=1)
    if action in ("open", "open_premium"):
        item = PREMIUM if action == "open_premium" else "1"
        count = inventory.get(item, 0)
        if count < 1:
            raise ValueError("No unopened keg")
        inventory[item] = count - 1
        offers = roll(SystemRandom())
        if item == PREMIUM:
            offers = [fid // 100 * 100 + 1 for fid in offers]
        # Do not consume a keg if even one branch cannot fit the portable format.
        for index in range(3):
            preview = deepcopy(data)
            for fid in awarded(offers, index):
                _add(preview, fid)
            encode(preview, player)
        return dict(opening=request, offers=offers, kegs=-1)
    return _collection(data, action, args)


def execute(lab, installation, player, profile, *, request, base, action, **args):
    """Retry with the same request UUID and arguments, even if the answer was lost."""
    key = "economy/" + uuid_text(request)
    if type(base) is not int or base < 1 or action not in FIELDS:
        raise ValueError("Invalid command")
    shape(args, FIELDS[action])
    with lab.transaction() as db:
        head = verified_owner(db, installation, player, profile)
        old = db.execute("SELECT result FROM w4_ledger WHERE profile_id=? AND operation=?",
                         (profile, key)).fetchone()
        command = json.dumps([action, args], sort_keys=True, allow_nan=False)
        if old:
            receipt = parse(old[0])
            if receipt["command"] != command:
                raise Conflict("Request UUID reused for a different operation")
            return receipt
        if head != base:
            raise Conflict("Refresh the profile revision")
        opening = _opening(db, profile, head)
        row = db.execute("SELECT payload FROM profile_state_v1 WHERE profile_id=?", (profile,)).fetchone()
        data = parse(row[0])
        result = _apply(data, action, args, request, opening, player)
        receipt = dict(action=action, command=command, revision=head + 1, **result)
        _record(db, profile, player, head, key, data, receipt)
        return receipt


def grant_premium(lab, installation, player, profile, *, award_id):
    """Trusted lab fixture, outside the player command set. No roll on grant."""
    key = "premium-award/" + uuid_text(award_id)
    with lab.transaction() as db:
        head = verified_owner(db, installation, player, profile)
        old = db.execute("SELECT result FROM w4_ledger WHERE profile_id=? AND operation=?",
                         (profile, key)).fetchone()
        if old:
            return parse(old[0])
        if not head or _opening(db, profile, head):
            raise Conflict("Complete starter selection and pending choices first")
        row = db.execute("SELECT payload FROM profile_state_v1 WHERE profile_id=?", (profile,)).fetchone()
        data = parse(row[0])
        inventory = data["inventory"]
        inventory[PREMIUM] = inventory.get(PREMIUM, 0) + 1
        receipt = dict(item=PREMIUM, count=1, revision=head + 1)
        _record(db, profile, player, head, key, data, receipt)
        return receipt
