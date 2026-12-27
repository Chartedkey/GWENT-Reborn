"""Build the combined local-only C.4 pack. Never put audio in source control."""
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import runpy
import sys
import xml.etree.ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED

from prepare_leaders import verified, convert, HERE, PILOT


def mapping(defs):
    templates = ET.parse(verified(defs / 'Templates.xml',
        '33c487dc6069c531adef05c8e43144186cd447884dffb6aec1ec667e84be6e68'))
    audio = ET.parse(verified(defs / 'CardAudio.xml',
        '25ad7c2cc49d832434f7a8001fe455a9f1edf0b7660e65fefbf79e5b85b39eb0'))
    cues = {c.get('id'): c for c in audio.iter('CardAudio')}
    source = json.loads((HERE.parents[1] / 'candidates.json').read_bytes())
    decks = {k: source['decks'][k] for k in source['legacy']}
    starters = {card for d in decks.values() for card, count in d['cards'] if count > 0}
    seen, lines = set(), {}
    for t in templates.iter('Template'):
        card = int(t.get('Id'))
        leader = t.findtext('Tier') == '1'
        if t.get('Availability') != '1' or (not leader and card not in starters):
            continue
        seen.add(card)
        cue = cues[t.find('ArtDefinition').get('AudioId')]
        if cue.find('./Triggers/Trigger[@type="3"][@vo="True"]') is None:
            continue
        for line in cue.findall('./Voiceovers/VoiceoverGroup/Voiceover'):
            key = line.get('key')
            if not re.fullmatch('[a-zA-Z0-9_.]+', key):
                raise ValueError('Invalid voice key')
            lines.setdefault(key, set()).add(card)
    if (len(decks) != 10 or len(starters) != 127 or not starters <= seen or
            len(lines) != 320 or len({key.lower() for key in lines}) != len(lines)
            or len(set.union(*lines.values()) & starters) != 83):
        raise ValueError('Unexpected deck coverage')
    return lines


def recordings(defs, source):
    routes = mapping(defs)
    with ZipFile(verified(source, 'b47f10caf74ceea7d7352968dd0f9e2d4468ecd35edf674191f7ae706b8c19a3')) as z:
        registry = io.StringIO(z.read('Registry/original-client.csv').decode('utf-8-sig'))
        native = {r['key']: r['client_asset'] for r in csv.DictReader(registry)
                  if r['category'] == 'card' and r['language'] == 'en'}
        for key, cards in sorted(routes.items()):
            if native[key] != 'Assets/Audio/Converted/HighEnd/Battlecries/en-US/' + key + '.bytes':
                raise ValueError('Unexpected client key')
            meta = json.loads(z.read('Registry/imports/ru/card/' + key + '.json'))
            blob = z.read(meta['object'])
            if ((meta['key'], meta['category'], meta['language']) != (key, 'card', 'ru')
                    or len(blob) != meta['bytes'] or sha256(blob).hexdigest() != meta['sha256']):
                raise ValueError('Russian archive mismatch')
            yield key, tuple(sorted(cards)), convert(blob)


def build(defs, source, output):
    if output.is_relative_to(HERE.parents[3]):
        raise ValueError('Store private audio outside the source repository')
    pilot = runpy.run_path(str(PILOT))
    expected = pilot['C4_LINES']
    approved = {}
    for card, key in expected:
        approved.setdefault(key, set()).add(card)
    if mapping(defs) != approved:
        raise ValueError('Client and approved card mappings differ')
    created = False
    try:
        with ZipFile(output, 'x', compression=ZIP_DEFLATED, compresslevel=5) as z:
            created = True
            for key, cards, data in recordings(defs, source):
                if any(expected[card, key] != (len(data), sha256(data).hexdigest()) for card in cards):
                    raise ValueError('PCM differs from approved recordings. Check decoder version.')
                z.writestr(key + '.ru.wav', data)
            z.writestr('SHA256SUMS', ''.join(f'{pin}  {name}\n' for name, (_, pin)
                                           in sorted(pilot['C4_AUDIO'].items())))
    except BaseException:
        if created:
            output.unlink(missing_ok=True)
        raise
    print('Verified 10 starter decks and leaders, ZIP bytes', output.stat().st_size)


if __name__ == '__main__':
    build(*(Path(p).resolve() for p in sys.argv[1:]))
