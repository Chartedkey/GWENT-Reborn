"""Reproduce the private, offline Windows leader pack from verified local inputs."""
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys
import wave
import xml.etree.ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED

HERE = Path(__file__).resolve().parent
PILOT = HERE.parents[2] / 'voice_pilot.py'


def verified(path, digest):
    with path.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != digest:
            raise ValueError(f'Unexpected input {path.name}')
    return path


def convert(data, max_kib=1280):
    pcm = subprocess.run([
        'ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-protocol_whitelist', 'pipe',
        '-f', 'mp3', '-i', 'pipe:0', '-t', '8', '-map', '0:a:0', '-ar', '48000',
        '-ac', '2', '-f', 's16le', 'pipe:1'
    ], input=data, stdout=subprocess.PIPE, timeout=12, check=True).stdout
    if len(pcm) > max_kib * 1024 - 44 or len(pcm) % 4 or not any(pcm):
        raise ValueError('Invalid or oversized PCM')
    out = io.BytesIO()
    with wave.open(out, 'wb') as audio:
        audio.setparams((2, 2, 48000, 0, 'NONE', 'NONE'))
        audio.writeframes(pcm)
    return out.getvalue()


def collect(defs, source):
    templates = ET.parse(verified(defs / 'Templates.xml',
        '33c487dc6069c531adef05c8e43144186cd447884dffb6aec1ec667e84be6e68'))
    audio = ET.parse(verified(defs / 'CardAudio.xml',
        '25ad7c2cc49d832434f7a8001fe455a9f1edf0b7660e65fefbf79e5b85b39eb0'))
    cues = {c.get('id'): c for c in audio.iter('CardAudio')}
    clips, keys, silent = {}, set(), set()
    with ZipFile(verified(source, 'b47f10caf74ceea7d7352968dd0f9e2d4468ecd35edf674191f7ae706b8c19a3')) as z:
        registry = io.StringIO(z.read('Registry/original-client.csv').decode('utf-8-sig'))
        native = {r['key']: r['client_asset'] for r in csv.DictReader(registry)
                  if r['category'] == 'card' and r['language'] == 'en'}
        for t in templates.iter('Template'):
            if t.get('Availability') != '1' or t.findtext('Tier') != '1':
                continue
            card = int(t.get('Id'))
            cue = cues[t.find('ArtDefinition').get('AudioId')]
            if cue.find('./Triggers/Trigger[@type="3"]').get('vo') != 'True':
                silent.add(card)
                continue
            for line in cue.findall('./Voiceovers/VoiceoverGroup/Voiceover'):
                key = line.get('key')
                if (not re.fullmatch('[a-zA-Z0-9_.]+', key) or key.lower() in keys or
                        native[key] != 'Assets/Audio/Converted/HighEnd/Battlecries/en-US/' + key + '.bytes'):
                    raise ValueError('Unexpected or duplicate battlecry key')
                keys.add(key.lower())
                meta = json.loads(z.read('Registry/imports/ru/card/' + key + '.json'))
                blob = z.read(meta['object'])
                if ((meta['key'], meta['category'], meta['language']) != (key, 'card', 'ru') or
                        len(blob) != meta['bytes'] or hashlib.sha256(blob).hexdigest() != meta['sha256']):
                    raise ValueError('Russian archive mismatch')
                clips[card, key] = convert(blob)
    if silent != {200158, 201743} or len(clips) != 60 or len({i for i, _ in clips}) != 19:
        raise ValueError('Unexpected leader coverage')
    return clips


def build(defs, source, output):
    if output.is_relative_to(HERE.parents[3]):
        raise ValueError('Store private audio outside the source repository')
    clips = collect(defs, source)
    pilot = runpy.run_path(str(PILOT))
    refs = {(card, key): (len(raw), hashlib.sha256(raw).hexdigest()) for (card, key), raw in clips.items()}
    if refs != pilot['C3_LINES']:
        raise ValueError('PCM differs from approved recordings. Check decoder version.')
    with ZipFile(output, 'x', compression=ZIP_DEFLATED, compresslevel=6) as z:
        for (_, key), raw in clips.items():
            z.writestr(key + '.ru.wav', raw)
        z.writestr('SHA256SUMS', ''.join(f'{pin}  {name}\n' for name, (_, pin) in sorted(pilot['C3_AUDIO'].items())))
    print('19 leaders, 60 verified clips, ZIP bytes', output.stat().st_size)


if __name__ == '__main__':
    build(*(Path(p).resolve() for p in sys.argv[1:]))
