"""Restore only inside the disposable integration fixture."""
from pathlib import Path
import sys

root = Path(sys.argv[1]).resolve(strict=True)
sys.path[:0] = [str(Path(__file__).resolve().parent), str(root / 'tools/w4-lab'), str(root / 'tools')]
import cold
cold.LAB = root / 'tools/w4-lab'
state = root / 'out/W45-TestOnly'
backup = root / 'snapshot'
cold.require(cold.backup(state, backup) == 3)
try:
    cold.transfer(backup, state, restore=True)
except ValueError:
    pass
else:
    raise AssertionError('Replaced existing server')
state.rename(root / 'before')
cold.require(cold.transfer(backup, state, restore=True) == 3)
with (backup / cold.HEAD).open('ab') as stream:
    stream.write(b'corrupted')
try:
    cold.transfer(backup, root / 'broken', restore=True)
except ValueError:
    cold.require(not (root / 'broken').exists())
else:
    raise AssertionError('Accepted tampered checkpoint')
print('Cold backup, restore, occupied destination and damaged checkpoint OK')
