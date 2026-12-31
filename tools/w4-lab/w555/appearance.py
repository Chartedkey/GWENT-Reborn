"""W5.5.5. Shared W4 cosmetic policy. Only the server can extend ownership."""
from profile_contract import require, shape

DEFAULT = {"Avatar": 40008, "Border": 39999, "Title": 29999}
START = {"Avatar": (40008, 40001, 40002), "Border": (39999, 30000), "Title": (29999, 20000)}
CATEGORIES = {item: category for category, items in START.items() for item in items}


def choose(prefs, update):
    """Same validation on the device, during first import and during ordinary sync."""
    shape(update, ("kind", "value"))
    item = update["value"]
    require(update["kind"] == "equip" and type(item) is int and item in CATEGORIES)
    prefs.setdefault("appearance", {})[CATEGORIES[item]] = item


def selected(prefs, legacy=()):
    result = DEFAULT.copy()
    # Read-only fallback for a profile with previously saved native selections.
    # These are never accepted as new grants in a client command.
    for row in legacy:
        result[row["category"]] = row["id"]
    for category, item in (prefs or {}).get("appearance", {}).items():
        if type(item) is int and CATEGORIES.get(item) == category:
            result[category] = item
    return result


def legacy_choices(catalog, saved):
    if not isinstance(saved, list):
        return []
    valid = {row["id"]: row["category"] for row in catalog}
    kept = {}
    for entry in saved:
        if isinstance(entry, dict):
            item, category = entry.get("id"), entry.get("category")
            if type(item) is int and category in DEFAULT and valid.get(item) == category:
                kept[category] = item
    return [dict(category=k, id=v) for k,v in kept.items()]


def inventory(rows, equipped):
    result = []
    for row in rows:
        category = row["item_definition"]["item_template"]["category"]
        if category in START:
            item = row["id"]
            active = equipped[category] == item
            if not active and CATEGORIES.get(item) != category:
                continue
            row = dict(row, state="Equipped" if active else "New")
        result.append(row)
    return result


def item_row(uid, item, category, state="Equipped"):
    template = dict(id=item, name="", category=category, consumable=False)
    return dict(id=item, item_definition=dict(id=item, item_template=template, parameters={}),
                state=state, user_id=str(uid))


def equipped_rows(uid, equipped):
    return [item_row(uid, item, category) for category, item in equipped.items()]


def change(pilot, item, body, equipped):
    state = body.get("state")
    require(state in ("Equipped", "Seen", "New"))
    category = CATEGORIES.get(item)
    if category is None:
        category = next((k for k, v in equipped.items() if v == item), None)
    require(category is not None)
    if state == "Equipped" and equipped[category] != item:
        from w4_client import now
        require(pilot.client.device.view(now()).get("appearance_v1"))
        pilot.update_collection(dict(kind="equip", value=item))
    return item_row(pilot.client.player, item, category, state)
