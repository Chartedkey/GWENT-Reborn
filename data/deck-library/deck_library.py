"""Read-only validation and DeckSpec export for the historical deck library."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
VERSION = "0.9.24.3.432"
CATALOGS = {"MetaDeckPresets", "HistoricalMetaDecks", "AIStressTestDecks"}
FACTIONS = {"Monsters", "Nilfgaard", "NorthernRealms", "Scoiatael", "Skellige"}
TIERS = {"leader", "bronze", "silver", "gold"}
SNAPSHOT3_PROVIDER = "Team Aretuza / Team Nova"
SNAPSHOT3_URL = "http://web.archive.org/web/20180820172642/http://teamaretuza.com/meta-snapshot/"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def is_sha(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def positive_integer(value):
    return type(value) is int and value > 0


def read_json(data):
    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, f"Duplicate JSON key: {key}")
            result[key] = value
        return result

    return json.loads(data, object_pairs_hook=unique_keys)


def index_rows(rows, field):
    result = {}
    for row in rows:
        key = row[field]
        require(isinstance(key, str) and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", key),
                f"Invalid {field}: {key!r}")
        require(key not in result, f"Duplicate {field}: {key}")
        result[key] = row
    return result


def read_library(root=ROOT):
    library = read_json((root / "library.json").read_bytes())
    require(library["schema_version"] == 1 and library["rules_version"] == VERSION,
            "Unsupported library schema or rules version")
    archetypes = index_rows(library["archetypes"], "archetype_id")
    decks = index_rows(library["decks"], "deck_id")
    require(all(row["name"].strip() for row in archetypes.values()), "Missing archetype name")
    require(set(library["catalogs"]) == CATALOGS, "Unknown or missing logical catalog")
    for name, entries in library["catalogs"].items():
        require(len(set(entries)) == len(entries), f"Duplicate deck reference in {name}")
        require(set(entries) <= decks.keys(), f"Unknown deck reference in {name}")

    raw_index = (root / "card-index.json").read_bytes()
    require(library["card_index_sha256"] == sha256(raw_index), "Card index checksum mismatch")
    index = read_json(raw_index)
    require(index["rules_version"] == VERSION and is_sha(index["client_data_sha256"]),
            "Invalid version or source checksum for the card index")
    cards = {}
    for card_id, card in index["cards"].items():
        require(re.fullmatch(r"[1-9][0-9]*", card_id), f"Invalid indexed card ID: {card_id}")
        require(card["faction"] in FACTIONS | {"Neutral"} and card["tier"] in TIERS
                and type(card["collectible"]) is bool, f"Invalid indexed card: {card_id}")
        cards[int(card_id)] = card

    source_paths, source_ids = set(), set()
    for deck_id, entry in decks.items():
        archetype = entry["archetype_id"]
        require(archetype is None or archetype in archetypes, f"Unknown archetype for {deck_id}")
        require(positive_integer(entry["revision"]), f"Invalid revision for {deck_id}")
        require(entry["rules_version"] == VERSION, f"Wrong rules version for {deck_id}")
        origin = (entry["source"]["provider"], entry["source"]["id"])
        require(origin not in source_ids, f"Duplicate external deck ID for {deck_id}")
        source_ids.add(origin)
        path = (root / entry["source_file"]).resolve()
        require(path.is_relative_to((root / "sources").resolve()) and path not in source_paths,
                f"Invalid or duplicate composition path for {deck_id}")
        source_paths.add(path)
    return decks, cards


def read_deck(root, entry):
    deck_id = entry["deck_id"]
    raw = (root / entry["source_file"]).read_bytes()
    require(sha256(raw) == entry["source"]["sha256"], f"Source file checksum mismatch: {deck_id}")
    deck = read_json(raw)
    require(isinstance(deck["name"], str) and deck["name"].strip(), f"Missing deck name: {deck_id}")
    require(isinstance(deck["faction"], str), f"Missing deck faction: {deck_id}")
    require(isinstance(deck["cards"], list), f"Invalid card list: {deck_id}")
    for card in [deck["leader"], *deck["cards"]]:
        require(positive_integer(card["id"]), f"Invalid template ID: {deck_id}")
        require(isinstance(card["name"], str) and card["name"].strip(), f"Missing card name: {deck_id}")
        require(positive_integer(card.get("count", 1)), f"Invalid card count: {deck_id}")
    require(all("count" in card for card in deck["cards"]), f"Missing explicit card count: {deck_id}")
    require(deck["leader"].get("count", 1) == 1, f"Unexpected leader count: {deck_id}")
    require(ordered_digest(deck) == entry["ordered_sha256"], f"Ordered composition mismatch: {deck_id}")
    return deck


def ordered_digest(deck):
    cards = [[card["id"], card["count"]] for card in deck["cards"]]
    payload = [VERSION, deck["faction"], deck["leader"]["id"], cards]
    return sha256(json.dumps(payload, ensure_ascii=True, separators=(",", ":")).encode("ascii"))


def deckspec_digest(deck):
    payload = [VERSION, to_deckspec(deck)]
    return sha256(json.dumps(payload, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode("ascii"))


def validate_history(entry, deck, archive_dir=None):
    """Check correspondence to the recorded archive audit, independently of legality."""
    history = entry.get("history")
    if not history or history.get("status") != "archive_matched":
        return {"status": "unverified"}
    provider = entry["source"]["provider"]
    external_id = entry["source"]["id"]
    url = history["snapshot_url"]
    if (url != deck.get("source") or not is_sha(history["snapshot_sha256"])
            or history["deckspec_sha256"] != deckspec_digest(deck)):
        return {"status": "mismatch"}
    source_file = Path(entry["source_file"])
    if provider == "GwentDB":
        if (not positive_integer(external_id) or history["patch_label"] != "Swap Update"
                or not re.fullmatch(r"https://web\.archive\.org/web/[0-9]+(?:id_)?/https://www\.gwentdb\.com/decks/"
                                    + str(external_id) + r"-[a-z0-9-]+", url)):
            return {"status": "mismatch"}
        snapshot_name = source_file.with_suffix(".html").name
    elif provider == SNAPSHOT3_PROVIDER:
        if (url != SNAPSHOT3_URL or history["patch_label"] != VERSION
                or not re.fullmatch(r"snapshot3-[a-z0-9-]+", source_file.stem)
                or external_id != source_file.stem):
            return {"status": "mismatch"}
        snapshot_name = "aretuza.html"
    else:
        return {"status": "mismatch"}
    if archive_dir is not None:
        snapshot = archive_dir / snapshot_name
        if not snapshot.is_file():
            return {"status": "unverified", "reason": "local snapshot missing"}
        if sha256(snapshot.read_bytes()) != history["snapshot_sha256"]:
            return {"status": "mismatch", "reason": "local snapshot checksum mismatch"}
    return {"status": "archive_matched", "same_name_alternatives": history["same_name_alternatives"]}


def validate_legality(deck, cards):
    """Check deck construction with the 0.9.24.3.432 metadata projection."""
    problems = []
    faction = deck["faction"]
    leader_id = deck["leader"]["id"]
    counts = Counter()
    for card in deck["cards"]:
        counts[card["id"]] += card["count"]
    total = sum(counts.values())
    if not 25 <= total <= 40:
        problems.append(f"deck size {total} outside 25–40")
    if faction not in FACTIONS:
        problems.append(f"unknown deck faction {faction}")
    unknown = sorted(({leader_id} | counts.keys()) - cards.keys())
    leader = cards.get(leader_id)
    if leader and (not leader["collectible"] or leader["tier"] != "leader" or leader["faction"] != faction):
        problems.append(f"invalid leader {leader_id} for {faction}")

    tiers = Counter()
    for card_id, count in counts.items():
        card = cards.get(card_id)
        if card is None:
            continue
        tier = card["tier"]
        tiers[tier] += count
        if not card["collectible"] or tier == "leader" or card_id == leader_id:
            problems.append(f"unavailable or leader card {card_id} in main deck")
        if card["faction"] not in (faction, "Neutral"):
            problems.append(f"card {card_id} belongs to {card['faction']}")
        limit = 3 if tier == "bronze" else 1
        if count > limit:
            problems.append(f"card {card_id} has {count} copies, maximum {limit}")
    for tier, limit in (("gold", 4), ("silver", 6)):
        if tiers[tier] > limit:
            problems.append(f"{tiers[tier]} {tier} cards, maximum {limit}")
    return {
        "status": "invalid" if problems else "unverified" if unknown else "valid",
        "counts": {"size": total, **{tier: tiers[tier] for tier in ("bronze", "silver", "gold")}},
        "problems": problems,
        "unknown_template_ids": unknown,
    }


def to_deckspec(deck):
    return {
        "name": deck["name"], "faction": deck["faction"],
        "leader": {key: deck["leader"][key] for key in ("id", "name")},
        "cards": [{key: card[key] for key in ("id", "name", "count")} for card in deck["cards"]],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("validate")
    check.add_argument("--archive-dir", type=Path)
    commands.add_parser("export").add_argument("deck_id")
    args = parser.parse_args()
    try:
        decks, cards = read_library()
        if args.command == "export":
            deck = read_deck(ROOT, decks[args.deck_id])
            technical = validate_legality(deck, cards)
            require(technical["status"] == "valid", f"Cannot export a deck with legality {technical['status']}")
            print(json.dumps(to_deckspec(deck), ensure_ascii=False, indent=2))
            return 0
        results = []
        for deck_id, entry in decks.items():
            deck = read_deck(ROOT, entry)
            technical = validate_legality(deck, cards)
            history = validate_history(entry, deck, args.archive_dir)
            engine = entry.get("engine_check")
            if engine and engine.get("status") == "valid" and technical["status"] == "valid":
                require(technical["counts"] == {key: engine[key] for key in technical["counts"]},
                        f"Technical counts differ from the original engine report: {deck_id}")
            results.append({"deck_id": deck_id, "historical": history, "technical": technical})
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return 0 if all(row["historical"]["status"] == "archive_matched"
                        and row["technical"]["status"] == "valid" for row in results) else 1
    except (OSError, KeyError, TypeError, ValueError) as error:
        print(f"Deck library: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
