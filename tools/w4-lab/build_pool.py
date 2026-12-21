"""Export only the numeric availability groups from a verified local definitions archive."""
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET
from zipfile import ZipFile


def extract(path):
    if sha256(path.read_bytes()).hexdigest() != (
            "52a7a46a7bb076a420008be9b2b95647d59e40239059c56e4549654f13f83e1e"):
        raise ValueError("Unexpected client definitions")
    groups = defaultdict(list)
    with ZipFile(path) as source:
        for item in ET.fromstring(source.read("Templates.xml")):
            if (item.get("Type") == "CardTemplate" and item.get("Availability") == "1"
                    and item.findtext("Kind") == "1" and item.findtext("Rarity") in {"1","2","4","8"}):
                key = "/".join(item.findtext(field) for field in ("Rarity", "Tier", "FactionId"))
                groups[key].append(int(item.get("Id")))
    return {key: sorted(ids) for key, ids in groups.items()}


if __name__ == "__main__":
    print(json.dumps(extract(Path(sys.argv[1])), sort_keys=True))
