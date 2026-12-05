"""Generate an ID/field-status crosswalk without copying archive card content."""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import re

DIGESTS = {
    "cards.json": "c0aebbb908cc4ac874731096fd2691d337d430388c195f034fbd227fda8a99fc",
    "categories.json": "4ee7e1bc1568fe4e169e2bc6f3244895db0ec948c6dad3477f0e9de644f248ff",
    "keywords.json": "5ed9662dd80f95a0caf9cc07ee1255b869449e99a512de106554d7d7be10af06",
}
LEGACY_DIGEST = "2502b9bcca95659fc08db1236ec058155e27a9ee2f85caeb9151dddc90773d31"
FIELDS = (
    "legacy_id", "legacy_art_id", "legacy_kind", "archive_id_candidates",
    "archive_kind", "variation_matches", "padded_art_matches", "join",
    "archive_field_differences", "effect_status",
)


def verified(path, digest):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Checksum mismatch: {path}")
    return data


def normalized(value):
    return re.sub(r"[^a-z0-9]", "", (value or "").lower())


def kind(card):
    if not card["released"]:
        return "unreleased"
    if card["type"] == "Leader":
        return "released_leader"
    if any(v["collectible"] for v in card["variations"].values()):
        return "released_collectible"
    if "card_category_73" in card["categoryIds"]:
        return "released_token_tag"
    return "released_noncollectible_other"


def differences(old, card, categories):
    tags = {normalized(tag) for tag in old["tags"].split("|") if tag}
    translated = {normalized(categories[tag]["en-US"]) for tag in card["categoryIds"] if tag in categories}
    return "|".join(
        name for name, differs in (
            ("strength", int(old["base_strength"]) != card["strength"]),
            ("tier", normalized(old["rarity"].replace("Copper", "Bronze")) != normalized(card["type"])),
            ("faction", normalized(old["faction"].replace("Monsters", "Monster")) != normalized(card["faction"])),
            ("tags_normalized", tags != translated),
        ) if differs
    ) or "none_in_compared_fields"


def compare(archive, legacy, path):
    payload = {name: json.loads(verified(archive / name, digest)) for name, digest in DIGESTS.items()}
    cards = payload["cards.json"]
    variation_index, art_index = defaultdict(set), defaultdict(set)
    for card_id, card in cards.items():
        if card_id != card["ingameId"]:
            raise ValueError(f"Key and ingameId disagree: {card_id}")
        for key, variant in card["variations"].items():
            if key != variant["variationId"]:
                raise ValueError(f"Key and variationId disagree: {key}")
            variation_index[key].add(card_id)
            art = variant["art"]["ingameArtId"]
            if art != "0":
                art_index[art + "0"].add(card_id)

    records = list(csv.DictReader(verified(legacy, LEGACY_DIGEST).decode().splitlines()))
    candidates = set()
    single_candidates = set()
    joins = Counter()
    compared = Counter()
    flags = Counter()
    omitted = Counter()
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        for old in records:
            art = old["art_id"]
            exact = variation_index.get(art, set())
            by_art = art_index.get(art, set())
            linked = exact | by_art
            candidates.update(linked)
            link = "legacy_only"
            if linked:
                link = "variation_id" if exact else "ingame_art_id_padded"
                if len(linked) > 1:
                    link = "ambiguous_archive_id"
                elif old["shared_legacy_art_id"] == "true":
                    link += "_shared_legacy_art"
            joins[link] += 1
            archive_kind, delta = "unknown", "not_compared"
            if len(linked) == 1:
                archive_id = next(iter(linked))
                single_candidates.add(archive_id)
                card = cards[archive_id]
                archive_kind = kind(card)
                delta = differences(old, card, payload["categories.json"])
                compared["equal_sample" if delta == "none_in_compared_fields" else "differing_sample"] += 1
                flags.update(delta.split("|"))
            writer.writerow(dict(
                legacy_id=old["legacy_id"], legacy_art_id=art, legacy_kind=old["legacy_kind"],
                archive_id_candidates="|".join(sorted(linked)), archive_kind=archive_kind, join=link,
                variation_matches="|".join(sorted(exact)), padded_art_matches="|".join(sorted(by_art)),
                archive_field_differences=delta, effect_status="unverified",
            ))

        for card_id, card in sorted(cards.items(), key=lambda item: int(item[0])):
            if card_id in candidates:
                continue
            classification = kind(card)
            omitted[classification] += 1
            if classification in ("released_collectible", "released_leader", "released_token_tag"):
                writer.writerow(dict(archive_id_candidates=card_id, archive_kind=classification,
                                     join="archive_only", archive_field_differences="not_compared",
                                     effect_status="unverified"))
    print("Archive:", dict(sorted(Counter(kind(card) for card in cards.values()).items())))
    print("Legacy joins:", dict(sorted(joins.items())))
    print("Compared:", dict(sorted(compared.items())), "field flags:", dict(sorted(flags.items())))
    print("Singly linked archive IDs:", dict(sorted(Counter(kind(cards[key]) for key in single_candidates).items())))
    print("Unique archive candidates:", len(candidates), "unlinked archive IDs:", dict(sorted(omitted.items())))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("legacy_csv", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    compare(args.archive, args.legacy_csv, args.output)
