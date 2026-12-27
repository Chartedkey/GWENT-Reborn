"""Reproduce the numeric lab fixture from local W3.4 inputs. Never ship client data."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET
import zipfile

FACTIONS = {1: (4, "Nilfgaard"), 2: (16, "Scoiatael"), 3: (2, "Monster"),
            4: (8, "NorthernKingdom"), 5: (32, "Skellige")}


def extract(tavern, definitions):
    if hashlib.sha256(definitions.read_bytes()).hexdigest() != (
            "52a7a46a7bb076a420008be9b2b95647d59e40239059c56e4549654f13f83e1e"):
        raise ValueError("Unexpected client definitions")
    with zipfile.ZipFile(definitions) as source:
        cards = {int(e.attrib["Id"]): e for e in ET.fromstring(source.read("Templates.xml"))
                 if e.findtext("Rarity")}
    decks, rarity, legacy = {}, {}, []
    for d in json.loads(tavern.read_text("utf-8"))["decks"]:
        key = d["file"].removesuffix(".json")
        if 2 in d["tags"]:
            legacy.append(key)
        faction_id, faction = FACTIONS[d["f"]]
        leader = d["leader"]
        if key in decks or int(cards[leader].findtext("FactionId")) != faction_id:
            raise ValueError(key)
        if int(cards[leader].findtext("Tier")) != 1 or len(dict(d["cards"])) != len(d["cards"]):
            raise ValueError(key)
        rarity[leader] = int(cards[leader].findtext("Rarity"))
        tiers = Counter()
        for template, count in d["cards"]:
            entry = cards[template]
            tier = int(entry.findtext("Tier"))
            if (tier not in (2, 4, 8) or not 1 <= count <= (3 if tier == 2 else 1)
                    or int(entry.findtext("FactionId")) not in (1, faction_id)):
                raise ValueError(key)
            tiers[tier] += count
            rarity[template] = int(entry.findtext("Rarity"))
        if not (25 <= sum(tiers.values()) == d["count"] <= 40 and tiers[4] <= 6 and tiers[8] <= 4):
            raise ValueError(key)
        decks[key] = dict(name=d["name"], faction=faction, leader=leader, cards=d["cards"])
    if len(legacy) != 10 or len(decks) != 78 or len({d["faction"] for d in decks.values()}) != 5:
        raise ValueError("Unexpected W3.4 candidate set")
    return dict(decks=decks, rarity=rarity, legacy=sorted(legacy))


if __name__ == "__main__":
    result = extract(Path(sys.argv[1]), Path(sys.argv[2]))
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False, sort_keys=True) + "\n").encode())
