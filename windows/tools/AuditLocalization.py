"""Generate a private, offline localization audit from a verified 0.9.24.3.432 client."""
import argparse
from collections import defaultdict
import csv
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
import tempfile
import xml.etree.ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED

CONTAINER = Path("Gwent_Data/StreamingAssets/data_definitions")
DIGEST = "52a7a46a7bb076a420008be9b2b95647d59e40239059c56e4549654f13f83e1e"
FACTIONS = {"0": "", "1": "neutral", "2": "monsters", "4": "nilfgaard",
            "8": "northern_realms", "16": "scoiatael", "32": "skellige"}
TIERS = {"0": "", "1": "leader", "2": "bronze", "4": "silver", "8": "gold"}
TYPES = {"0": "", "2": "event", "4": "unit", "8": "unit_event"}
PRODUCERS = {"SpawnCardNode", "TransformCardsNode", "SummonCardsNode"}


def localization(archive, locale):
    data = archive.read(f"Localization/{locale}.csv")
    rows = csv.DictReader(StringIO(data.decode("utf-8-sig"), newline=""), delimiter=";")
    result = {}
    seen = set()
    for row in rows:
        key = row["Key"]
        if not key or key in seen or None in row:
            raise ValueError(f"Invalid or duplicate localization key in {locale}")
        seen.add(key)
        result[row["source file"], key] = row[locale]
    return result


def pack(values):
    return "|".join(sorted(values))


def manifest_keys(client_archive):
    groups = {}
    for name in client_archive.namelist():
        if "/vo/" not in name or not name.endswith("/en-us.manifest"):
            continue
        category = name.split("/vo/")[-1].removesuffix("en-us.manifest").strip("/") or "card"
        assets = client_archive.read(name).decode().splitlines()
        groups[category] = {
            Path(line.removeprefix("- ").strip()).stem
            for line in assets if line.startswith("- Assets/") and line.strip().endswith(".bytes")
        }
    return groups


def graph_evidence(archive, cards):
    references, producers = defaultdict(set), defaultdict(set)
    for ability in ET.fromstring(archive.read("Abilities.xml")):
        owner = ability.get("Template") or "row:" + ability.attrib["LocationToken"]
        for value in ability.iter("V"):
            target = value.get("TemplateId")
            if target in cards and target != owner:
                references[target].add(owner)

        nodes = ability.findall("./Nodes/*")
        ports = {port.get("Id"): (node, port) for node in nodes for port in node if port.get("Id")}
        connections = defaultdict(list)
        for link in ability.findall("./Connections/*"):
            connections[link.get("DstId")].append(link.get("SrcId"))
        variables = {var.get("Id"): var for var in (
            ability.findall("./TemporaryVariables/*") + ability.findall("./PersistentVariables/*"))}
        mutable = {node.get("VarId") for node in nodes if node.get("Type", "").startswith("SetVar")}

        def targets(port, visited=frozenset()):
            port_id = port.get("Id")
            if port_id in visited:
                return set()
            upstream = connections.get(port_id)
            if not upstream:
                return {item.get("TemplateId") for item in port.iter() if item.get("Type") == "CardDefinition"}
            found = set()
            for source_id in upstream:
                if source_id not in ports:
                    continue
                node, output = ports[source_id]
                kind = node.get("Type")
                if kind == "GetVarNode" and output.tag == "Out" and node.get("VarId") not in mutable:
                    variable = variables.get(node.get("VarId"))
                    if variable is not None:
                        found.update(item.get("TemplateId") for item in variable.iter()
                                     if item.get("Type") == "CardDefinition")
                    continue
                field = {
                    ("RequestTemplateChoiceNode", "SelectedChoices"): "ValidChoices",
                    ("CardDefinitionListGetElementNode", "DV"): "DS",
                }.get((kind, output.tag))
                if field and node.find(field) is not None:
                    found.update(targets(node.find(field), visited | {port_id}))
            return found

        for node in nodes:
            kind = node.get("Type")
            if kind not in PRODUCERS:
                continue
            for port in node:
                if port.get("Type") not in ("CardDefinitionVar", "CardDefinitionListVar"):
                    continue
                for target in targets(port):
                    if target in cards and target != owner:
                        producers[target].add(f"{owner}:{kind}")
    return references, producers


def audit(archive, voice_manifests):
    en, ru = (localization(archive, locale) for locale in ("en_us", "ru_ru"))
    if en.keys() != ru.keys():
        raise ValueError("English and Russian localization key sets differ")
    cards = {item.attrib["Id"]: item for item in ET.fromstring(archive.read("Templates.xml"))}
    audio = {}
    for wrapper in ET.fromstring(archive.read("CardAudio.xml")):
        entry = wrapper if wrapper.get("id") else wrapper.find("CardAudio")
        audio[entry.attrib["id"]] = {voice.attrib["key"] for voice in entry.iter("Voiceover")}
    references, producers = graph_evidence(archive, cards)
    audio_users, voice_users = defaultdict(set), defaultdict(set)
    for identifier, card in cards.items():
        audio_id = card.find("ArtDefinition").attrib["AudioId"]
        if audio_id != "0":
            audio_users[audio_id].add(identifier)
        for key in audio.get(audio_id, ()):
            voice_users[key].add(identifier)
    rows = []
    for identifier, card in sorted(cards.items(), key=lambda item: int(item[0])):
        art = card.find("ArtDefinition")
        audio_id = art.attrib["AudioId"]
        keys = audio.get(audio_id, set())
        base = card.get("Availability") == "1"
        tier = TIERS[card.findtext("Tier")]
        name, tooltip = ("cards", identifier+"_name"), ("tooltips", identifier+"_tooltip")
        en_text, ru_text = en.get(tooltip, ""), ru.get(tooltip, "")
        state = ("original_ru" if ru_text.strip() else "missing_ru" if en_text.strip()
                 else "empty_in_en_and_ru" if tooltip in en else "no_key")
        service = int(identifier) in range(100, 106)
        reachability = ("base_set" if base else "faction_placeholder" if service else
                        "static_producer_target" if producers[identifier] else "unverified")
        rows.append(dict(
            game_definition_id=identifier, card_id="" if service else identifier,
            art_id=art.attrib["ArtId"], shared_art_id=art.attrib["SharedArtId"],
            premium_state=art.attrib["PremiumState"], faction=FACTIONS[card.findtext("FactionId")],
            card_type=TYPES[card.findtext("Type")], tier=tier, availability=card.attrib["Availability"],
            collectible="leader" if base and tier=="leader" else "yes" if base else "no",
            match_availability=reachability, linked_template_id=card.findtext("LinkedTemplateId"),
            producer_evidence=pack(producers[identifier]), graph_references=pack(references[identifier]),
            name_key=name[1], en_name=en.get(name,""), ru_name=ru.get(name,""),
            description_key=tooltip[1] if tooltip in en else "", en_description=en_text,
            ru_description=ru_text, original_ru_source="client:Localization/ru_ru.csv" if ru_text else "",
            version="0.9.24.3.432", translation_status=state,
            needs_translation="yes" if state=="missing_ru" else "no",
            audio_id=audio_id, expected_voice_count=len(keys), voice_keys=pack(keys),
            shared_audio_id_with=pack(audio_users[audio_id]-{identifier}),
            ru_audio="not_probed_offline" if keys else
            "missing_audio_configuration" if audio_id!="0" and audio_id not in audio else "no_voice_declared",
        ))
    text = [dict(group=group,key=key,english=en[group,key],russian=ru[group,key])
            for group,key in en]
    voice_configs = defaultdict(set)
    for audio_id, keys in audio.items():
        for key in keys:
            voice_configs[key].add(audio_id)
    all_voice = [dict(group="card", key=key, template_ids=pack(voice_users[key]),
                      audio_ids=pack(voice_configs[key]), verification="client_card_audio")
                 for key in sorted(voice_configs)]
    for group, keys in sorted(voice_manifests.items()):
        if group != "card":
            all_voice.extend(dict(group=group,key=key,template_ids="",audio_ids="",verification="english_manifest")
                             for key in sorted(keys))
    return {
        "CARD_LOCALIZATION.csv": rows,
        "MISSING_RU_TOOLTIPS.csv": [r for r in rows if r["translation_status"]=="missing_ru"],
        "MISSING_NAMES.csv": [r for r in rows if not r["ru_name"].strip()],
        "TEXT_KEYS.csv": text,
        "VOICE_KEYS.csv": all_voice,
    }


def create_export(client, output, replace=False):
    client, output = client.resolve(), output.resolve()
    if client == output or client in output.parents:
        raise ValueError("Choose an export path outside the original client")
    if output.exists() and not replace:
        raise FileExistsError("Output exists; choose a different path or pass --replace")
    voices = {}
    if client.is_file():
        with ZipFile(client) as original:
            candidates = [n for n in original.namelist() if n.endswith(CONTAINER.as_posix())]
            if len(candidates) != 1:
                raise ValueError("Expected one original definitions container")
            info = original.getinfo(candidates[0])
            if not 0 < info.file_size < 2 * 1024 * 1024:
                raise ValueError("Invalid original definitions container size")
            data = original.read(info)
            voices = manifest_keys(original)
    else:
        container = client/CONTAINER
        if not 0 < container.stat().st_size < 2 * 1024 * 1024:
            raise ValueError("Invalid original definitions container size")
        data = container.read_bytes()
        for path in (client/"Gwent_Data/StreamingAssets/AssetBundles/audio").glob("*/vo/**/en-us.manifest"):
            parts = path.parts
            category = "/".join(parts[parts.index("vo")+1:-1]) or "card"
            voices[category] = {Path(line[2:].strip()).stem for line in path.read_text().splitlines()
                                if line.startswith("- Assets/") and line.strip().endswith(".bytes")}
    if sha256(data).hexdigest() != DIGEST:
        raise ValueError("Unsupported or changed original definitions container")
    with ZipFile(BytesIO(data)) as original:
        files = audit(original, voices)
    with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as pending:
        staged = Path(pending.name)
    try:
        with ZipFile(staged, "w", ZIP_DEFLATED) as export:
            checksums = []
            for name, rows in files.items():
                with StringIO(newline="") as stream:
                    writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
                    writer.writeheader()
                    writer.writerows(rows)
                    contents = stream.getvalue().encode("utf-8-sig")
                export.writestr(name, contents)
                checksums.append(f"{sha256(contents).hexdigest()}  {name}")
            export.writestr("SHA256SUMS", "\n".join(checksums)+"\n")
            export.writestr("AUDIT_TOTALS.json", json.dumps({
                "version": "0.9.24.3.432", "definitions_sha256": DIGEST,
                "counts": {name:len(rows) for name,rows in files.items()},
                "network_probes": False, "runtime_reachability_tested": False
            },indent=2))
        staged.replace(output)
    finally:
        staged.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("client", type=Path, help="Original client ZIP or an imported client folder")
    parser.add_argument("output", type=Path, help="Private ZIP path for the full registry")
    parser.add_argument("--replace", action="store_true", help="Replace a previously exported ZIP")
    arguments = parser.parse_args()
    create_export(arguments.client, arguments.output, arguments.replace)
