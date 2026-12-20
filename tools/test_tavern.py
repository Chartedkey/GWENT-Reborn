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
    assert tavern.lz4(b'\x32abc\x03\x00\x10!', 10) == b'abcabcabc!'
    assert tavern.thumbnail(bytes(131072)).startswith('iVBORw0KGgo')
print('PASS: historical decks, read-only fallback, LZ4 and BC1')
