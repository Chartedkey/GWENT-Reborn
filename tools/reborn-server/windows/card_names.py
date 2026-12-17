"""Build only. Extract a title index from the pinned public v0.9.24 archive."""
from hashlib import sha256
import json
from pathlib import Path
import sys

raw = Path(sys.argv[1]).read_bytes()
if sha256(raw).hexdigest() != "c0aebbb908cc4ac874731096fd2691d337d430388c195f034fbd227fda8a99fc":
    raise ValueError("Card archive checksum mismatch")
names = {}
for key, card in json.loads(raw).items():
    title = card["name"].get("ru-RU") or card["name"].get("en-US")
    if title and key.isdecimal():
        names[key] = " ".join(title.split())
if names.get("112101") != "Цири" or len(names) < 480:
    raise ValueError("Unexpected card names")
Path(sys.argv[2]).write_text(json.dumps(names, ensure_ascii=False), encoding="utf-8")
