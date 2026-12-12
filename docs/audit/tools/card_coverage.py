"""Generate the LegacyGwent registry from pinned checkouts and probe TSVs."""
import argparse
from collections import Counter
import csv
from pathlib import Path
import re
import subprocess

COMMON = "src/Cynthia.Card/src/Cynthia.Card.Common"
MAP = f"{COMMON}/GwentGame/GwentMap.cs"
FIELDS = (
    "legacy_id", "legacy_card_id", "art_id", "card_type", "faction", "rarity",
    "base_strength", "row_or_target", "is_derive", "tags", "effect_class",
)
METADATA = FIELDS[1:-1]


def registry(path):
    rows = {}
    with path.open(encoding="utf-8") as handle:
        for values in csv.reader(handle, delimiter="\t"):
            if len(values) != len(FIELDS) or values[0] in rows:
                raise ValueError(f"Unexpected registry row: {values}")
            rows[values[0]] = dict(zip(FIELDS, values))
    return rows


def source_index(checkout):
    sources = subprocess.check_output(
        ["git", "-C", str(checkout), "ls-tree", "-r", "HEAD", "--", f"{COMMON}/CardEffects"],
        text=True,
    )
    files = {}
    for entry in sources.splitlines():
        metadata, name = entry.split("\t", 1)
        if name.endswith(".cs") and (checkout / name).is_file():
            files.setdefault(Path(name).stem, []).append((metadata.split()[2], name))
    return files


def card_map_lines(checkout):
    return {
        match.group(1): number
        for number, line in enumerate((checkout / MAP).read_text(encoding="utf-8-sig").splitlines(), 1)
        if (match := re.match(r'^\s*CardId\s*=\s*"([^"]+)"', line))
    }


def card_kind(row):
    if row["rarity"] == "Leader":
        return "leader"
    return "derived_or_token" if row["is_derive"] == "True" else "collectible_candidate"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("master", "diy", "master_tsv", "diy_tsv", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    master, diy = registry(args.master_tsv), registry(args.diy_tsv)
    master_effects, diy_effects = source_index(args.master), source_index(args.diy)
    lines = card_map_lines(args.master)
    art_counts = Counter(row["art_id"] for row in master.values())
    counts = Counter()

    extra = (
        "legacy_kind", "master_source", "legacy_effect_source", "legacy_effect_registration",
        "shared_legacy_art_id", "official_id", "official_kind", "archive_version",
        "archive_en", "archive_ru", "beta_data_status", "beta_effect_status",
        "beta_tests", "diy_data_delta", "diy_effect_delta",
    )
    with args.output.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS + extra, lineterminator="\n")
        writer.writeheader()
        for key, row in sorted(master.items()):
            other = diy.get(key)
            effect = row["effect_class"]
            source = master_effects.get(effect, [])
            diy_source = diy_effects.get(other["effect_class"], []) if other else []
            data_delta = "missing_in_diy"
            effect_delta = data_delta
            if other:
                data_delta = "|".join(field for field in METADATA if row[field] != other[field]) or "same_sampled_fields"
                if effect != other["effect_class"]:
                    effect_delta = "different_class"
                elif len(source) == len(diy_source) == 1:
                    effect_delta = "same_source_blob" if source[0][0] == diy_source[0][0] else "changed_source_blob"
                else:
                    effect_delta = "unresolved_source"
            kind = card_kind(row)
            counts.update([kind, f"effect:{effect_delta}", "diy_data_changed" if other and data_delta != "same_sampled_fields" else data_delta])
            writer.writerow(dict(
                row, legacy_kind=kind, master_source=f"{MAP}:{lines[key]}",
                legacy_effect_source="|".join(name for _, name in source) or "unknown",
                legacy_effect_registration="fallback_none" if effect == "NoneEffect" else "registered",
                shared_legacy_art_id=str(bool(row["art_id"] and art_counts[row["art_id"]] > 1)).lower(),
                official_id="unknown", official_kind="unknown", archive_version="0.9.24.3.432",
                archive_en="https://gwent.one/en/beta/", archive_ru="https://gwent.one/ru/beta/",
                beta_data_status="unverified_archive_unavailable", beta_effect_status="unverified",
                beta_tests="not_run", diy_data_delta=data_delta, diy_effect_delta=effect_delta,
            ))
    print(f"master={len(master)} diy={len(diy)} common={len(master.keys() & diy.keys())} "
          f"master_only={len(master.keys() - diy.keys())} diy_only={len(diy.keys() - master.keys())}")
    print(dict(sorted(counts.items())))


if __name__ == "__main__":
    main()
