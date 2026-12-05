"""Compare complete local HTML responses, emitting IDs and field statuses only."""
import argparse
from collections import Counter, defaultdict
import csv
from html import unescape
import json
from pathlib import Path
import re
import unicodedata

from compare_archive import DIGESTS, LEGACY_DIGEST, kind, normalized, verified

VERSION = "0.9.24.3.432"
LOCALES = {"en": "en-US", "ru": "ru-RU"}
VERSION_CAPTION = {"en": "Game version: Public Beta", "ru": "Версия игры: Публичная бета"}
FACTIONS = ("neutral", "monster", "nilfgaard", "northern-realms", "scoiatael", "skellige")
FIELDS = (
    "archive_id", "indexed_faction", "en_page", "ru_page", "may_kind",
    "legacy_candidates", "legacy_exact_variant", "legacy_derived_candidates",
    "en_faction", "en_tier", "en_strength", "en_categories", "en_name", "en_ability",
    "ru_faction_tier_strength", "ru_categories", "ru_name", "ru_ability",
    "may_faction", "may_tier", "may_strength", "may_categories",
    "may_en_name", "may_en_ability", "may_ru_name", "may_ru_ability",
    "legacy_faction", "legacy_tier", "legacy_strength", "legacy_categories",
    "rows", "effect_behavior",
)
CATEGORIES = ("gscard__category", "gscard__title", "gscard__ability", "obgcard__strength")


def text(value):
    with_breaks = re.sub(r"<(?:br|/?p)\b[^>]*>", " ", value or "", flags=re.IGNORECASE)
    stripped = unescape(re.sub(r"<[^>]*>", "", with_breaks))
    return " ".join(unicodedata.normalize("NFC", stripped).split())


def field(html, name):
    pattern = rf'<div\b[^>]*\bclass\s*=\s*["\']{name}["\'][^>]*>(.*?)</div\s*>'
    match = re.search(pattern, html, re.DOTALL)
    return None if match is None else text(match[1])


def modal(path, card_id, locale):
    if not path.is_file():
        return "missing_response", None
    html = path.read_text(encoding="utf-8")
    direct = f"/{locale}/beta/card/{card_id}"
    root = re.search(r'class="gscard gscard--medium\s+(.*?)\s*p-0 m-0"', html, re.DOTALL)
    if f'{VERSION_CAPTION[locale]} {VERSION}' not in html or root is None or f'{direct}"' not in html:
        return "no_verified_card_page", None
    tags, name, ability, strength = (field(html, key) for key in CATEGORIES)
    variant = root[1].split()
    if not name or not variant:
        return "unclassified_or_empty_modal", None
    if strength and not strength.isdecimal():
        raise ValueError(f"{path}: unexpected strength field")
    return "verified", {
        "faction": " ".join(variant[:-1]),
        "tier": variant[-1],
        "strength": int(strength) if strength else None,
        "tags": tags,
        "name": name,
        "ability": ability,
    }


def index(snapshot, locale):
    entries = {}
    for faction in FACTIONS:
        html = (snapshot / f"{locale}-{faction}.html").read_text(encoding="utf-8")
        if f"v{VERSION}." not in html:
            raise ValueError(f"{locale}/{faction}: wrong index version")
        ids = set(re.findall(rf"/{locale}/beta/card/modal/(\d+)", html))
        if not ids or entries.keys() & ids:
            raise ValueError(f"{locale}/{faction}: empty index or duplicate ID across factions")
        entries.update(dict.fromkeys(ids, faction))
    return entries


def tags_set(value, references):
    if value is None:
        return None
    # GWENT.ONE renders the English categories as a single string without delimiters.
    escaped = sorted({text(label).casefold() for label in references if label}, key=lambda label: (-len(label), label))
    pattern = "|".join(re.escape(label) for label in escaped)
    return {normalized(tag) for tag in re.findall(rf"\b(?:{pattern}|\S+)(?=\s|$)", value.casefold())}


def status(left, right):
    if left is None or right is None:
        return "not_compared"
    return "same" if left == right else "differs"


def wording_status(observed, expected):
    if observed is None or expected is None:
        return "not_compared"
    if observed == expected:
        return "same"
    observed_words = re.findall(r"\w+", observed.casefold())
    expected_words = re.findall(r"\w+", expected.casefold())
    return "same_words" if observed_words == expected_words else "differs"


def localized(value):
    if value is None:
        return "not_checked"
    if not value:
        return "empty"
    if re.search(r"[А-Яа-яЁё]", value):
        return "cyrillic"
    return "no_cyrillic"


def present(value):
    if value is None:
        return "not_checked"
    return "present" if value else "empty"


def strength_status(observed, expected):
    if observed is None:
        return "not_displayed"
    return status(observed, expected)


def compare(args):
    indexed = index(args.snapshot, "en")
    if indexed != index(args.snapshot, "ru"):
        raise ValueError("Faction index coverage differs between EN and RU")
    may = json.loads(verified(args.may / "cards.json", DIGESTS["cards.json"]))
    categories = json.loads(verified(args.may / "categories.json", DIGESTS["categories.json"]))
    category_names = {key: value.get("en-US", "") for key, value in categories.items()}
    old_rows = list(csv.DictReader(verified(args.legacy, LEGACY_DIGEST).decode().splitlines()))
    legacy = {row["legacy_id"]: row for row in old_rows}
    candidates = defaultdict(set)
    exact = defaultdict(set)
    with args.crosswalk.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            for target in filter(None, row["archive_id_candidates"].split("|")):
                if row["legacy_id"]:
                    candidates[target].add(row["legacy_id"])
            for target in filter(None, row["variation_matches"].split("|")):
                if row["legacy_id"]:
                    exact[target].add(row["legacy_id"])

    counts = defaultdict(Counter)
    with args.output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        for card_id in sorted(set(may) | indexed.keys() | candidates.keys(), key=int):
            candidate = sorted(candidates[card_id])
            exact_matches = sorted(exact[card_id])
            pages = {}
            row = dict(
                archive_id=card_id, indexed_faction=indexed.get(card_id, ""),
                legacy_candidates="|".join(candidate), legacy_exact_variant="|".join(exact_matches),
                legacy_derived_candidates="|".join(
                    value for value in candidate if legacy[value]["legacy_kind"] == "derived_or_token"
                ), rows="unverified", effect_behavior="unverified",
            )
            for locale in LOCALES:
                folder = locale if card_id in indexed else f"extra-{locale}"
                row[f"{locale}_page"], pages[locale] = modal(
                    args.snapshot / folder / f"{card_id}.html", card_id, locale
                )
            en, ru = pages["en"], pages["ru"]
            if card_id in indexed and (en is None or ru is None):
                raise ValueError(f"Indexed entry {card_id} is missing a verified modal")
            if en:
                row.update(en_faction=en["faction"], en_tier=en["tier"], en_strength=en["strength"],
                           en_categories=present(en["tags"]), en_name=present(en["name"]),
                           en_ability=present(en["ability"]))
            if ru:
                row.update(ru_categories=localized(ru["tags"]), ru_name=localized(ru["name"]),
                           ru_ability=localized(ru["ability"]))
            if en and ru:
                keys = ("faction", "tier", "strength")
                row["ru_faction_tier_strength"] = status(tuple(en[k] for k in keys), tuple(ru[k] for k in keys))

            may_card = may.get(card_id)
            if may_card:
                row["may_kind"] = kind(may_card)
                if en:
                    en_tags = tags_set(en["tags"], category_names.values())
                    may_tags = {normalized(category_names[key]) for key in may_card["categoryIds"]
                                if category_names.get(key)}
                    row.update(
                        may_faction=status(normalized(en["faction"]), normalized(may_card["faction"])),
                        may_tier=status(normalized(en["tier"]), normalized(may_card["type"])),
                        may_strength=strength_status(en["strength"], may_card["strength"]),
                        may_categories=status(en_tags, may_tags),
                    )
                for locale, source_locale in LOCALES.items():
                    page = pages[locale]
                    if page:
                        for field_name, archive_field in (("name", "name"), ("ability", "info")):
                            archive_value = may_card[archive_field].get(source_locale)
                            expected = text(archive_value) if archive_value is not None else None
                            row[f"may_{locale}_{field_name}"] = wording_status(page[field_name], expected)

            if en and len(candidate) == 1 and candidate == exact_matches:
                old = legacy[candidate[0]]
                en_tags = tags_set(en["tags"], category_names.values())
                row.update(
                    legacy_faction=status(normalized(en["faction"]), normalized(old["faction"].replace("Monsters", "Monster"))),
                    legacy_tier=status(normalized(en["tier"]), normalized(old["rarity"].replace("Copper", "Bronze"))),
                    legacy_strength=strength_status(en["strength"], int(old["base_strength"])),
                    legacy_categories=status(en_tags, {normalized(tag) for tag in old["tags"].split("|") if tag}),
                )
            writer.writerow(row)
            for key, value in row.items():
                if key != "archive_id":
                    counts[key][value] += 1
            if en and card_id in indexed:
                counts["indexed_tier"][en["tier"]] += 1
                for field_name in ("en_ability", "ru_name", "ru_ability", "ru_faction_tier_strength", "may_kind"):
                    counts[f"indexed_{field_name}"][row.get(field_name, "not_compared")] += 1

    for key in ("indexed_faction", "indexed_tier", "en_page", "ru_page", "indexed_may_kind",
                "indexed_en_ability", "indexed_ru_name", "indexed_ru_ability", "indexed_ru_faction_tier_strength",
                "may_strength", "may_faction", "may_tier", "may_categories", "may_en_ability",
                "may_ru_ability", "legacy_strength", "legacy_categories", "effect_behavior"):
        print(f"{key}: {dict(sorted(counts[key].items()))}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("may", type=Path)
    parser.add_argument("legacy", type=Path)
    parser.add_argument("crosswalk", type=Path)
    parser.add_argument("output", type=Path)
    compare(parser.parse_args())
