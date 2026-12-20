"""Read-only launcher catalogue. No profile, client writes, downloads or disk cache."""
import base64
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import struct
import sys
import xml.etree.ElementTree as ET
import zipfile
import zlib

INDEX = json.loads(Path(__file__).with_suffix('.json').read_text('utf-8'))
DEFINITIONS = (1267924, '52a7a46a7bb076a420008be9b2b95647d59e40239059c56e4549654f13f83e1e')
MEDIUM = (21767100, '2de9b7bcae9f3893a10e62e559c23b619ca289aa2da62056380961f5828706a1')


def verified(path, spec):
    size, digest = spec
    with path.open('rb') as stream:
        data = stream.read(size + 1)
    if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('Different client build')
    return data


def rules_text(value):
    # The beta strings contain a mix of real and escaped line breaks.
    return re.sub('<[^>]+>', '', value).replace(r'\n', '\n').strip()


def details(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        templates = {x.get('Id'): x for x in ET.fromstring(archive.read('Templates.xml'))}
        abilities = {x.get('Template'): x for x in ET.fromstring(archive.read('Abilities.xml'))}
        locale = io.StringIO(archive.read('Localization/ru_ru.csv').decode('utf-8-sig'))
        strings = {(row[0], row[1]): row[2] for row in csv.reader(locale, delimiter=';') if len(row) == 3}
    result = {}
    for key in INDEX['names']:
        item, ability = templates[key], abilities.get(key, ET.Element('empty'))
        variables = {v.get('Name'): v.get('V') for group in ('TemporaryVariables', 'PersistentVariables')
                     for v in ability.findall(group + '/*') if v.get('V')}
        text = strings['tooltips', key + '_tooltip']
        text = re.sub(r'\{(.*?)\}', lambda m: variables.get(m[1], m[0]), text)
        tier = {'1': 'Лидер', '2': 'Бронза', '4': 'Серебро', '8': 'Золото'}[item.findtext('Tier')]
        power = item.findtext('Power')
        result[key] = dict(name=strings['cards', key + '_name'], text=rules_text(text),
                           info=tier + (' · Сила ' + power if power != '0' else ''),
                           art=item.find('ArtDefinition').get('ArtId') + '0')
    return result


def lz4(data, size):
    # Only called for the pinned UnityFS bundle, never for arbitrary input.
    pos, out = 0, bytearray()

    def length(n):
        nonlocal pos
        if n == 15:
            while True:
                extra = data[pos]
                pos += 1
                n += extra
                if extra < 255:
                    break
        return n

    while pos < len(data):
        flag = data[pos]
        pos += 1
        literals = length(flag >> 4)
        out.extend(data[pos:pos + literals])
        pos += literals
        if pos == len(data):
            break
        distance = data[pos] | (data[pos + 1] << 8)
        pos += 2
        n = length(flag & 15) + 4
        if not 0 < distance <= len(out) or len(out) + n > size:
            raise ValueError('Invalid LZ4 match')
        start = len(out) - distance
        out.extend(out[start:start + n] if n <= distance else (out[start:] * (n // distance + 1))[:n])
    if len(out) != size:
        raise ValueError('Invalid LZ4 size')
    return out


def thumbnail(blocks):
    # BC1, read the full 248 x 352 portrait within the 512 x 512 tile.
    def rgb(value):
        return ((value >> 11) * 255 // 31, ((value >> 5) & 63) * 255 // 63, (value & 31) * 255 // 31)

    rows = bytearray()
    for y in range(127, 39, -1):
        scan = [bytearray([0]) for _ in range(4)]
        for a, b, bits in struct.iter_unpack('<HHI', blocks[y * 1024:y * 1024 + 62 * 8]):
            c, d = rgb(a), rgb(b)
            if a > b:
                palette = (c, d, tuple((2*x+y)//3 for x, y in zip(c, d)), tuple((x+2*y)//3 for x, y in zip(c, d)))
            else:
                palette = (c, d, tuple((x+y)//2 for x, y in zip(c, d)), (0, 0, 0))
            for shift, row in zip((24, 16, 8, 0), scan):
                for pixel in range(shift, shift + 8, 2):
                    row.extend(palette[bits >> pixel & 3])
        rows.extend(b''.join(scan))

    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data))

    png = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 248, 352, 8, 2, 0, 0, 0))
           + chunk(b'IDAT', zlib.compress(rows, 1)) + chunk(b'IEND', b''))
    return base64.b64encode(png).decode('ascii')


def pictures(data, cards, deck):
    # Version 0.9.24.3.432 has one 128 KiB stream block per standard texture.
    header = data.index(b'2017.3.1p2') + 11
    csize, size = struct.unpack_from('>II', data, header + 8)
    pos = header + 20
    meta = lz4(data[pos:pos+csize], size)
    pos += csize
    count, = struct.unpack_from('>I', meta, 16)
    blocks = []
    for index in range(count):
        raw, packed, flags = struct.unpack_from('>IIH', meta, 20 + index * 10)
        if flags != 3 or raw > 131072:
            raise ValueError('Unexpected block')
        blocks.append((pos, packed, raw))
        pos += packed

    def unpack(index):
        pos, packed, raw = blocks[index]
        return lz4(data[pos:pos+packed], raw)

    base = 0x2881c  # size of the first CAB directory entry
    info = (unpack(0) + unpack(1))[:base]
    output = {}
    for key in [deck['leader']] + [pair[0] for pair in deck['cards']]:
        art = cards[str(key)]['art'].encode('ascii')
        start = info.index(struct.pack('<I', len(art)) + art) + 4
        if struct.unpack_from('<IIII', info, start+16) != (512, 512, 131072, 10):
            raise ValueError('Unsupported texture')
        offset, = struct.unpack_from('<I', info, start+84)
        # Only the top 352 lines are needed.
        index, skip = divmod(base + offset + 160*256, 131072)
        tile = unpack(index)[skip:skip+352*256]
        if len(tile) != 352*256:
            tile.extend(unpack(index+1)[:352*256-len(tile)])
        output[key] = thumbnail(bytes(40*1024) + tile)
    return output


def catalog(root, selection=None):
    assets = root / 'Game/Client/Gwent_Data/StreamingAssets'
    try:
        cards = details(verified(assets / 'data_definitions', DEFINITIONS))
    except (OSError, ValueError):
        cards = {}
    if selection is None:
        return dict(INDEX, details=cards)
    if not cards:
        return {}
    try:
        data = verified(assets / 'AssetBundles/cardassets/textures/standard/medium', MEDIUM)
        return pictures(data, cards, INDEX['decks'][selection])
    except (OSError, ValueError):
        return {}


if __name__ == '__main__':
    result = catalog(Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else None)
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode('utf-8'))
