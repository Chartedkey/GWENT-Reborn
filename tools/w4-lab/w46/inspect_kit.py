"""Run under the Python runtime actually delivered to the tester."""
from pathlib import Path
import sys

base = Path(sys.argv[1]).resolve(strict=True)
sys.path[:0] = [str(base), str(base / 'w45'), str(base / 'lan')]
import backend
import w46_runtime
import w44_profiles
import local_profiles
import multi_client

if not callable(backend.install) or not callable(w46_runtime.install):
    raise ValueError('Missing backend startup')
for module, marker in ((local_profiles, 'after_session'), (w44_profiles, 'synchronize'),
                       (multi_client, 'collect(')):
    if marker not in Path(module.__file__).read_text(encoding='utf8'):
        raise ValueError('Missing launcher hook')
print('Packaged interpreter and W4.6 adapters OK')

import linked
if not callable(linked._connect):
    raise ValueError('Missing paired discovery')

import bridge
if not (callable(linked.w4_request) and callable(w46_runtime.loopback) and
        'bridge.w4(' in Path(bridge.__file__).read_text(encoding='utf8')):
    raise ValueError('Missing W4 loopback adapter')
