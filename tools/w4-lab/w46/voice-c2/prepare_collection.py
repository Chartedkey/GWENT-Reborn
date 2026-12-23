"""Build the private Russian 1.0.1 pack. Never put audio in source control."""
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
    seen, lines = set(), {}
    for t in templates.iter('Template'):
        card = int(t.get('Id'))
        if t.get('Availability') != '1':
            continue
        seen.add(card)
        cue = cues[t.find('ArtDefinition').get('AudioId')]
        reveal = cue.find('./Triggers/Trigger[@type="2"][@vo="True"]') is not None
        if reveal != (card in {142204, 142208, 142210, 142307, 201779}):
            raise ValueError("Unexpected ambush route")
        if not reveal and cue.find('./Triggers/Trigger[@type="3"][@vo="True"]') is None:
            continue
        for line in cue.findall('./Voiceovers/VoiceoverGroup/Voiceover'):
            key = line.get('key')
            if not re.fullmatch('[a-zA-Z0-9_.]+', key):
                raise ValueError('Invalid voice key')
            lines.setdefault(key, set()).add(card)
    if (len(seen) != 480 or len(lines) != 894 or len({key.lower() for key in lines}) != len(lines)
            or len(set.union(*lines.values())) != 308 or sum(map(len, lines.values())) != 1013):
        raise ValueError('Unexpected collection coverage')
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
            yield key, tuple(sorted(cards)), convert(blob, max_kib=1408)




def build(items, output):
    if output.resolve().is_relative_to(HERE.parents[3]):
        raise ValueError('Store private audio outside the source repository')
    pilot = runpy.run_path(str(PILOT))
    expected = pilot['C6_LINES']
    audio = pilot['C6_AUDIO']
    from zipfile import ZipInfo

    def write(name, data):
        entry = ZipInfo(name, (2026, 1, 1, 0, 0, 0))
        entry.create_system = 3
        bundle.writestr(entry, data, compress_type=ZIP_DEFLATED, compresslevel=5)

    seen = set()
    with output.open('xb') as destination:
        try:
            with ZipFile(destination, 'w') as bundle:
                for key, cards, data in items:
                    pin = len(data), sha256(data).hexdigest()
                    for card in cards:
                        if expected.get((card, key)) != pin or (card, key) in seen:
                            raise ValueError('Unexpected or duplicate PCM mapping')
                        seen.add((card, key))
                    write(key + '.ru.wav', data)
                if seen != set(expected) or len(bundle.namelist()) != len(audio):
                    raise ValueError('Incomplete collection')
                write('SHA256SUMS', ''.join(f'{pin}  {name}\n' for name, (_, pin)
                                            in sorted(audio.items())))
        except BaseException:
            destination.close()
            output.unlink(missing_ok=True)
            raise
    print('Verified RU 1.0.1', len(seen), 'routes, ZIP bytes', output.stat().st_size)


if __name__ == '__main__':
    definitions, archive, target = (Path(p).resolve() for p in sys.argv[1:])
    build(recordings(definitions, archive), target)
