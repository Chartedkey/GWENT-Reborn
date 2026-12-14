"""Reconcile local Voice A.1 evidence with the pinned client. No network access."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
from xml.etree import ElementTree

from voice_archive import encoded_csv, local_path, mp3_identity, preserve, read_csv

FIELDS = ("language", "category", "key", "filename", "url", "original_client_key",
          "site_page_ids", "evidence", "http_status", "bytes")


def records(path):
    with path.open("rb") as stream:
        return read_csv(stream)


def card_map(root, definitions, native):
    audio = {}
    for wrapper in ElementTree.parse(definitions / "CardAudio.xml").getroot():
        entry = wrapper if wrapper.get("id") else wrapper.find("CardAudio")
        if entry is None:
            raise ValueError("Invalid card audio definition")
        audio[entry.attrib["id"]] = {v.attrib["key"] for v in entry.iter("Voiceover")}
    if set().union(*audio.values()) != {key for category, key in native if category == "card"}:
        raise ValueError("CardAudio.xml does not match the pinned client key set")
    rows = []
    for template in ElementTree.parse(definitions / "Templates.xml").getroot():
        audio_id = template.find("ArtDefinition").attrib["AudioId"]
        rows.extend({"template_id": template.attrib["Id"], "audio_id": audio_id, "key": key}
                    for key in sorted(audio.get(audio_id, ())))
    preserve(root / "Registry/card-key-map.csv", encoded_csv(rows, ("template_id", "audio_id", "key")))


def site_catalog(root, audit, card_cache, en_taunts):
    originals = records(root / "Registry/original-client.csv")
    native = {(row["category"], row["key"]) for row in originals}
    card_map(root, audit / "work/definitions", native)
    pages = defaultdict(set)
    probes = {}

    def add_pages(language, category, folder, route):
        pattern = re.compile(rf'/audio/{route}/ob/{language}/([^"\s<>]+)\.mp3')
        for path in folder.glob("*.html"):
            if not path.stem.isdecimal():
                continue
            for key in set(pattern.findall(path.read_text(encoding="utf-8"))):
                pages[mp3_identity(language, category, key)].add(path.stem)

    for language in ("ru", "en"):
        for folder in (language, "extra-" + language):
            add_pages(language, "card", card_cache / folder, "card")
    add_pages("ru", "announcers", audit / "inputs/taunt-cards", "taunt")
    for page, keys in json.loads(en_taunts.read_bytes()).items():
        if not page.isdecimal():
            raise ValueError("Invalid English taunt page ID")
        for key in keys:
            pages[mp3_identity("en", "announcers", key)].add(page)

    for filename, category in (("CARD_VOICES.csv", "card"), ("ANNOUNCER_VOICES.csv", "announcers")):
        for record in records(audit / "private" / filename):
            identity = mp3_identity("ru", category, record["voice_key"])
            probes[identity] = (record["http_status"], record["content_length"])
    for row in records(audit / "voice-030/metadata.csv"):
        # Retain the native category route or the English counterpart of the
        # previously probed Russian reactions. Other negative guesses are not URLs of record.
        category = row["group"]
        if (category, row["route"], row["language"]) == ("announcer", "taunt", "en"):
            category = "announcers"
        elif category not in ("shop", "tutorial") or category != row["route"]:
            continue
        identity = mp3_identity(row["language"], category, row["key"])
        probes[identity] = (row["status"], row["length"])

    card_extras = {key for (_, category, key) in pages if category == "card" and (category, key) not in native}
    if len(card_extras) != 54:
        raise ValueError("The A.1 HTML cache must include 54 additional card keys")
    entries = []
    for identity in sorted(pages.keys() | probes.keys()):
        language, category, key = identity
        status, size = probes.get(identity, ("", ""))
        evidence = []
        if pages.get(identity):
            evidence.append("html_link")
        if status:
            evidence.append("historical_head_" + status)
        route = "taunt" if category == "announcers" else category
        entries.append(dict(language=language, category=category, key=key, filename=key + ".mp3",
                            url=f"https://gwent.one/audio/{route}/ob/{language}/{key}.mp3",
                            original_client_key=(category, key) in native,
                            site_page_ids="|".join(sorted(pages.get(identity, ()))),
                            evidence="+".join(evidence), http_status=status, bytes=size))
    preserve(root / "Registry/gwent-one.csv", encoded_csv(entries, FIELDS))
    print(f"Recorded {len(entries)} locale-specific site entries, including {len(card_extras)} site-only card keys.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("root", "voice_a1_audit", "card_html_cache", "en_taunt_index"):
        parser.add_argument(name, type=Path)
    site_catalog(*(local_path(path) for path in vars(parser.parse_args()).values()))
