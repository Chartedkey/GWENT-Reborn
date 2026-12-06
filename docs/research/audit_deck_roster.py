"""Audit a pinned external roster and optional archived HTML. Output deck-level evidence only."""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
from hashlib import sha256
from html import unescape
import json
from pathlib import Path
import re
import subprocess
import unicodedata

from compare_archive import DIGESTS, verified

ROSTER_SHA = "a2fefd2eed67bb9e520f1ef74064e09691fb067f"
CATALOGUE_SHA = "092489a85c5331caaca4ab19a3e4846aea495838a2dd4e3d323f8f1ceea62f30"
TIER_LIMITS = {"Bronze": 3, "Silver": 1, "Gold": 1}
SNAPSHOT_FACTIONS = {"ng": "nilfgaard", "sc": "scoiatael", "sk": "skellige", "nr": "northernrealms", "mo": "monster"}


def norm(value):
    decomposed = unicodedata.normalize("NFKD", unescape(value).casefold())
    return "".join(char for char in decomposed if char.isalnum())


def faction(value):
    return norm(value).replace("monsters", "monster")


def category(deck):
    source = deck["source"]
    if source.startswith("generated from "):
        return "generated"
    if "teamaretuza.com/meta-snapshot/" in source:
        return "snapshot"
    if "gwentdb.com/decks/" in source and "gwent-open-7" in source:
        return "tournament"
    return {"meme": "community_meme", "low": "community_low", "netdeck": "community_netdeck"}[deck["kind"]]


def snapshot_lists(path):
    if not path.is_file():
        return set()
    html = path.read_text(encoding="utf-8")
    if "Meta Snapshot #3" not in html or "Patch 0.9.24.3.432" not in html:
        raise ValueError("Unexpected Snapshot HTML")
    decks = set()
    for block in re.split(r'<button class="btn btn-link full-width deck-title"', html)[1:]:
        badge = re.search(r'/factionBadges/(\w+)Badge\.png', block)
        leader = None
        cards = Counter()
        for row in re.findall(r'<li class="arena-card-parent"\s+data-rarity=.*?</li>', block, re.S):
            card_id = re.search(r'/cardsFullLow/(\d+)\.png', row).group(1)
            quantity = re.search(r'class="card-quantity">x(\d+)', row)
            if 'data-rarity="leader"' in row:
                leader = card_id
            else:
                cards[card_id] += int(quantity[1]) if quantity else 1
        if leader is None or not cards or badge is None:
            raise ValueError("Incomplete Snapshot list")
        decks.add((SNAPSHOT_FACTIONS[badge[1]], leader, tuple(sorted(cards.items()))))
    return decks


def gwentdb_evidence(path, deck, catalog, card_id):
    if not path.is_file():
        return "unavailable", ""
    html = path.read_text(encoding="utf-8")
    if f'data-deck-id="{card_id}"' not in html:
        return "unexpected_page", ""
    tiers = {}
    leaders = []
    observed = Counter()
    for group, block in re.findall(r'<ul class="deck-card-listing" data-card-type="([^"]+)">(.*?)</ul>', html, re.S):
        for row in re.findall(r"<li\b[^>]*>(.*?)</li>", block, re.S):
            copies = re.search(r"<span>\s*x(\d+)\s*</span>", row)
            label = norm(re.sub(r"<[^>]*>", "", row[:copies.start()] if copies else row))
            count = int(copies[1]) if copies else 1
            if group == "Leader":
                leaders.append(label)
            else:
                observed[label] += count
                tiers[label] = group.removesuffix(" Cards")
    expected = Counter()
    problems = []
    for entry in deck["cards"]:
        key = norm(entry["name"])
        expected[key] += entry["count"]
        if tiers.get(key) != catalog.get(str(entry["id"]), {}).get("en_tier"):
            problems.append("tier")
    header = re.search(r'class="deck-faction ([^"]+)"', html)
    if not header or faction(header[1]) != faction(deck["faction"]):
        problems.append("faction")
    if leaders != [norm(deck["leader"]["name"])]:
        problems.append("leader")
    if expected != observed:
        problems.append("cards_or_counts")
    build = re.search(r'<span class="deck-build[^"]*">([^<]+)</span>', html)
    updated = re.search(r'class="last-updated">.*?data-epoch="(\d+)"', html, re.S)
    date = datetime.fromtimestamp(int(updated[1]), timezone.utc).date().isoformat() if updated else ""
    if problems:
        return "differs:" + "|".join(sorted(set(problems))), date
    return ("match_swap_update" if build and build[1] == "Swap Update" else "match_other_build", date)


def audit(args):
    checkout = subprocess.check_output(["git", "-C", str(args.checkout), "rev-parse", "HEAD"], text=True).strip()
    if checkout != ROSTER_SHA:
        raise ValueError("Unexpected roster commit")
    roster_dir = args.checkout / "data/decks/roster"
    if subprocess.check_output(["git", "-C", str(args.checkout), "status", "--porcelain", "--", "data/decks/roster"]):
        raise ValueError("The roster differs from the pinned commit")
    base = {r["archive_id"]: r for r in csv.DictReader(verified(args.catalogue, CATALOGUE_SHA).decode().splitlines())}
    may = json.loads(verified(args.may_cards, DIGESTS["cards.json"]))
    names = defaultdict(set)
    for cid, row in base.items():
        if row["en_page"] == "verified":
            names[(norm(may[cid]["name"]["en-US"]), row["en_tier"], row["en_faction"])].add(cid)
    snapshot_archive = args.evidence / "aretuza.html"
    archived_snapshots = snapshot_lists(snapshot_archive)
    roster = {path.name: json.loads(path.read_bytes()) for path in sorted(roster_dir.glob("*.json"))}
    rows = []
    for filename, deck in roster.items():
        origin = category(deck)
        ids = Counter()
        issues = set()
        tiers = Counter()
        known = set()
        aliases = []
        source_deck = deck["source"].split("/decks/", 1)[1].split("-", 1)[0] if "gwentdb.com/decks/" in deck["source"] else ""
        for entry in deck["cards"]:
            cid, count = str(entry["id"]), entry["count"]
            if type(count) is not int or count < 1:
                raise ValueError(f"{filename}: invalid count")
            if cid in ids:
                issues.add(f"duplicate_entry:{cid}")
            ids[cid] += count
        leader_id = str(deck["leader"]["id"])
        for entry in [deck["leader"], *deck["cards"]]:
            cid = str(entry["id"])
            row = base.get(cid)
            if row is None or row["en_page"] != "verified" or row["ru_page"] != "verified":
                issues.add(f"unverified_catalogue:{cid}")
                continue
            known.add(cid)
            name = norm(entry["name"])
            if name != norm(may[cid]["name"]["en-US"]):
                issues.add(f"name_differs:{cid}")
            if source_deck:
                alternatives = names[(name, row["en_tier"], row["en_faction"])] - {cid}
                if alternatives:
                    aliases.append(f"{cid}=" + "+".join(sorted(alternatives)))
                    if any(base[alias]["indexed_faction"] or base[alias]["may_kind"] != "unreleased"
                           for alias in alternatives):
                        issues.add(f"ambiguous_id:{cid}")
            if row["may_kind"] != ("released_leader" if entry is deck["leader"] else "released_collectible") or not row["indexed_faction"]:
                issues.add(f"eligibility_open:{cid}")
            if faction(row["en_faction"]) not in ({faction(deck["faction"])} if entry is deck["leader"]
                                                 else {"neutral", faction(deck["faction"])}):
                issues.add(f"faction:{cid}")
        if base.get(leader_id, {}).get("en_tier") != "Leader":
            issues.add(f"leader_tier:{leader_id}")
        for cid, count in ids.items():
            tier = base.get(cid, {}).get("en_tier", "")
            tiers[tier] += count
            if tier not in TIER_LIMITS or count > TIER_LIMITS[tier]:
                issues.add(f"tier_or_copies:{cid}")
        if not 25 <= ids.total() <= 40 or tiers["Bronze"] < 15 or tiers["Silver"] > 6 or tiers["Gold"] > 4:
            issues.add("deck_limits")
        evidence, date, archive_digest, parent, added, removed = "secondary_only", "", "", "", "", ""
        if origin == "snapshot":
            lookup = (faction(deck["faction"]), leader_id, tuple(sorted(ids.items())))
            evidence = ("match_exact_patch" if lookup in archived_snapshots else
                        "archive_list_differs" if archived_snapshots else "unavailable")
            date = "2018-07-27" if archived_snapshots else ""
            archive_digest = sha256(snapshot_archive.read_bytes()).hexdigest() if archived_snapshots else ""
        elif source_deck:
            archived = args.evidence / "gwentdb" / Path(filename).with_suffix(".html").name
            if not archived.is_file():
                archived = args.evidence / f"{source_deck}.html"
            evidence, date = gwentdb_evidence(archived, deck, base, source_deck)
            if archived.is_file():
                archive_digest = sha256(archived.read_bytes()).hexdigest()
        elif origin == "generated":
            evidence = "generated_variant"
            parent = deck["source"].split()[2]
            if parent not in roster:
                issues.add("missing_variant_parent")
            else:
                parent_ids = Counter({str(card["id"]): card["count"] for card in roster[parent]["cards"]})
                added, removed = (ids - parent_ids).total(), (parent_ids - ids).total()
        period = ("patch_window" if "2018-05-22" <= date < "2018-10-23" else
                  "outside_or_release_day" if date else "unknown")
        rows.append(dict(file=filename, category=origin, faction=deck["faction"], leader_id=leader_id,
                         size=ids.total(), unique=len(ids), bronze=tiers["Bronze"], silver=tiers["Silver"],
                         gold=tiers["Gold"], catalogue_verified=len(known), issues="|".join(sorted(issues)),
                         source_evidence=evidence, source_date=date, period=period, archive_sha256=archive_digest,
                         variant_parent=parent, added=added, removed=removed,
                         same_name_alternatives="|".join(sorted(aliases)), source=deck["source"]))
    with args.output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print("Categories:", Counter(r["category"] for r in rows))
    print("Evidence:", Counter((r["category"], r["source_evidence"]) for r in rows))
    print("Issues:", Counter(flag.split(":")[0] for r in rows for flag in r["issues"].split("|") if flag))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("checkout", "catalogue", "may_cards", "evidence", "output"):
        parser.add_argument(name, type=Path)
    audit(parser.parse_args())
