"""Public CI exercises the catalogue without a game client or private profiles."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

path = Path(sys.argv[1])
sys.path.insert(0, str(path))
import tavern

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    result = json.loads(subprocess.check_output([sys.executable, '-B', path / 'tavern.py', root]))
    decks = result['decks']
    assert len(decks) == 9 and {d['f'] for d in decks} == set(range(1, 6))
    assert len(result['names']) == 112 and not result['details']
    for d in decks:
        assert d['tip'] and str(d['leader']) in result['names']
        assert 25 <= d['count'] == sum(n for k, n in d['cards']) <= 40
        assert all(str(k) in result['names'] and n in (1, 2, 3) for k, n in d['cards'])
    assert not list(root.iterdir())
    bad = root / 'Game/Client/Gwent_Data/StreamingAssets/data_definitions'
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b'unknown client')
    assert not tavern.catalog(root, 0) and bad.read_bytes() == b'unknown client'
    assert tavern.rules_text('<b>А</b>\\nБ\nВ') == 'А\nБ\nВ'
    assert tavern.lz4(b'\x32abc\x03\x00\x10!', 10) == b'abcabcabc!'
    import base64, struct, zlib
    # Red, green, two interpolated colours. Verify BC1 pixel order and vertical orientation.
    tile = bytearray(131072)
    struct.pack_into('<HHI', tile, 127*1024, 0xf800, 0x07e0, 0xe4010203)
    png = base64.b64decode(tavern.thumbnail(tile))
    assert png[:8] == b'\x89PNG\r\n\x1a\n'
    assert struct.unpack_from('>II', png, 16) == (248, 352)
    pixels = zlib.decompress(png[41:])
    assert len(pixels) == 745*352
    assert pixels[1:13] == bytes([255,0,0, 0,255,0, 170,85,0, 85,170,0])
    assert pixels[746:749] == bytes([0,255,0])
print('PASS: historical decks, read-only fallback, LZ4 and BC1')
