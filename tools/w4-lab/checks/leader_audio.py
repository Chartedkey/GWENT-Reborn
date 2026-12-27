"""Read-only check of starter leader voice metadata against a local Voice A.3 archive.

Run with paths to the game's definitions directory and the user's private ZIP.
Does not extract, write, play or distribute clips. Requires ffmpeg on PATH.
"""
import csv
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET
from zipfile import ZipFile


def verify(definitions, archive):
    starter = Path(__file__).resolve().parents[1] / "candidates.json"
    source = json.loads(starter.read_bytes())
    leaders = {str(source["decks"][k]["leader"]) for k in source["legacy"]}
    templates = {t.get("Id"): t for t in ET.parse(definitions / "Templates.xml").iter("Template")}
    audio = {a.get("id"): a for a in ET.parse(definitions / "CardAudio.xml").iter("CardAudio")
             if "id" in a.attrib}
    with ZipFile(archive) as z:
        def read(name, limit):
            if z.getinfo(name).file_size > limit:
                raise ValueError("Oversized input")
            return z.read(name)

        index = read("Registry/original-client.csv", 4_000_000).decode("utf-8-sig")
        english = {r["key"] for r in csv.DictReader(io.StringIO(index))
                   if r["category"] == "card" and r["language"] == "en"
                   and r["version"] == "0.9.24.3.432"}
        for template in sorted(leaders):
            leader = templates[template]
            entries = audio[leader.find("ArtDefinition").get("AudioId")]
            text = leader.get("DebugName")
            trigger = entries.find('./Triggers/Trigger[@type="3"]')
            if trigger is None or trigger.get("vo") != "True":
                print(template, text, "no placement VO")
                continue
            clips = entries.findall("./Voiceovers/VoiceoverGroup/Voiceover")
            if not clips:
                raise ValueError("No line for " + text)
            for clip in clips:
                key = clip.get("key")
                meta = json.loads(read("Registry/imports/ru/card/" + key + ".json", 65536))
                if key not in english or meta["key"] != key or meta["language"] != "ru":
                    raise ValueError("Registry mismatch for " + key)
                blob = read(meta["object"], 2_000_000)
                if meta["sha256"] != hashlib.sha256(blob).hexdigest() or len(blob) != meta["bytes"]:
                    raise ValueError("Bad clip for " + key)
                result = subprocess.run(
                    ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-protocol_whitelist", "pipe",
                     "-f", "mp3", "-i", "pipe:0", "-ac", "2", "-ar", "48000", "-t", "30",
                     "-f", "s16le", "pipe:1"], input=blob, stdout=subprocess.PIPE,
                    check=True, timeout=10)
                if not any(result.stdout) or len(result.stdout) + 44 > 1024**2:
                    raise ValueError("Check pilot PCM limits for " + key)
                print(template, text, key, clip.get("likelihood"), len(result.stdout), "PCM bytes")


if __name__ == "__main__":
    verify(Path(sys.argv[1]), Path(sys.argv[2]))
