"""Negative controls. No installed service or customer profile is used."""
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from capacity_link import stage, listener, TOOLS, check


def run(root, command):
    import progression
    from linked import request
    from unified_profiles import database
    from w4_client import Client

    occupied = root / 'occupied'
    occupied.mkdir()
    sentinel = occupied / 'existing'
    sentinel.write_bytes(b'unchanged')
    result = subprocess.run([sys.executable, '-I', '-B', command[-1], str(occupied)],
                            stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    check(result.returncode and b'ValueError' in result.stderr and b'require(not any' in result.stderr,
          'Expected occupied-root rejection')
    check(list(occupied.iterdir()) == [sentinel] and sentinel.read_bytes() == b'unchanged',
          'Occupied root modified')

    # Use the staged v1 worker with the same temporary transport. No external connection.
    legacy = [*command[:-1], str(root / 'tools/reborn-server/windows/core.py')]
    with listener(legacy, root) as config:
        client = Client(root / 'test', config)
        before = request(config, 'profile', {'op': 'read'})
        try:
            client.start(progression.CANDIDATES[-1])
        except ValueError:
            pass
        else:
            raise AssertionError('Unexpected v1 acceptance')
        check(not database(client.root, 'offline').exists(), 'Unexpected client profile')
        check(before == request(config, 'profile', {'op': 'read'}) and before['head'] == [0, ''],
              'Unexpected v1 write')
    print('W4 occupied-root guard and v1 rejection OK')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        server = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else TOOLS / 'reborn-server'
        cmd = stage(root, Path(sys.argv[1]).resolve(), server, integration=True)
        run(root, cmd)
