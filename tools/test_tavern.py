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
    assert len(decks) == 78 and {d['f'] for d in decks} == set(range(1, 6))
    assert len(result['names']) == 342 and not result['details']
    for d in decks:
        assert d['tip'] and str(d['leader']) in result['names']
        assert 25 <= d['count'] == sum(n for k, n in d['cards']) <= 40
        assert all(str(k) in result['names'] and n in (1, 2, 3) for k, n in d['cards'])
    assert len(result["categories"]) == 7
    assert (path / "tavern-notices.txt").is_file()
    assert len({(d["f"], d["leader"], tuple(sorted(map(tuple, d["cards"])))) for d in decks}) == 78
    assert len({d["file"] for d in decks}) == len({d["name"] for d in decks}) == 78
    assert {str(i) for d in decks for i in [d["leader"]] + [p[0] for p in d["cards"]]} == set(result["names"])
    families = {}
    for d in decks:
        assert len(dict(d["cards"])) == len(d["cards"])
        assert d["tags"] == sorted(set(d["tags"])) and set(d["tags"]) <= set(range(1,7))
        assert len(set(d["tags"]) & {3,4,5}) == 1
        assert d["family"] and d["source"] and len(d["sha256"]) == 64
        family = families.setdefault(d["family"], [])
        assert bool(family) == bool(d["change"])
        if family:
            assert d["leader"] == family[0]["leader"] and d["f"] == family[0]["f"]
        family.append(d)
    assert len(families) == 51 and sum(len(g)>1 for g in families.values()) == 13
    assert [sum(t in d["tags"] for d in decks) for t in range(1,7)] == [10,10,35,9,34,19]
    for f in range(1,6):
        assert all(sum(d["f"] == f and t in d["tags"] for d in decks) == 2 for t in [1,2])
    assert sum(201781 in dict(d["cards"]) for d in decks if 6 in d["tags"]) == 3
    assert "Мардрём" in next(d["change"] for d in decks if "53732" in d["source"])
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
