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

import w471_view
import w473_daily
from hashlib import sha256
dll = base / ('session-assets' if base.name == 'mac' else 'lan') / 'RebornLan.dll'
progress = Path(__file__).parent / 'progress'
if base.name == 'mac':
    progress /= 'mac'
    assert (base / 'FontLicense.txt').read_bytes() == (progress/'FontLicense.txt').read_bytes()
    assert 'mac_voice_drive' in (base / 'prototype.py').read_text('utf8')
    assert all(term.encode('utf-16-le') in dll.read_bytes() for term in ('[W4] F8 atlas ready', 'friend_receipt_created'))
expected = (progress / 'RebornLan.sha256').read_text('ascii').strip()
if (sha256(dll.read_bytes()).hexdigest() != expected or
        len(w473_daily.definitions()) != 6 or len(w471_view.definitions()) != 108 or
        len(w471_view.plan(1)['levels']) != 100 or
        'w471.plan' not in Path(bridge.__file__).read_text(encoding='utf8')):
    raise ValueError('Missing W4.7.1 menu or progression data')
print('W4.7.1 packaged menu and reward definitions OK')
if (not callable(w471_view.Results.read) or
        'w472.result' not in Path(bridge.__file__).read_text(encoding='utf8') or
        'Results(config,' not in Path(linked.__file__).read_text(encoding='utf8')):
    raise ValueError('Missing W4.7.2 receipt adapter')
print('W4.7.2 results adapter OK')

import profile_contract
import delivery
if not (profile_contract.MAX_SIZE == 20_000_000 and callable(delivery.manage)
        and "24_000_000" in Path(linked.__file__).read_text()
        and callable(w46_runtime.Pilot.change_deck)):
    raise ValueError("Missing W4.8 profile integration")
print("Packaged W4.8 collection and profile limits OK")

# The updater must replace the W4.8 adapter even on an already prepared client.
tested = Path('candidate/tools/w45').resolve(strict=True)
import first_local, solo, solo_draws
for path in tested.iterdir():
    if path.suffix in ('.py', '.json'):
        if (base/'w45'/path.name).read_text(encoding='utf8') != path.read_text(encoding='utf8'):
            raise ValueError(f'Packaged progression module differs from tested file: {path.name}')
expected = (tested/'w46_runtime.py').read_text(encoding='utf8')
if Path(w46_runtime.__file__).read_text(encoding='utf8') != expected:
    raise ValueError('Packaged W4 deck adapter differs from the tested module')
import game_bridge
# Windows W5.6.4 applies the diagnostic overlay before running the tests.
source = Path(__file__).parent.parent / 'game_bridge.py'
if base.name != 'mac' and (tested/'game_bridge.py').is_file():
    source = tested/'game_bridge.py'
    if sha256(source.read_text(encoding='utf8').encode('utf8')).hexdigest() != '4d88671e8c52507b4839c48e566612d817f5011390a4682f0c3112235a095bab':
        raise ValueError('Unexpected W5.6.4 item handler')
if Path(game_bridge.__file__).read_text(encoding='utf8') != source.read_text(encoding='utf8'):
    raise ValueError('Packaged W4 item handler differs from the tested module')
print('W4.8.2 shop and deck adapters verified')

import wire
if ('finished_ms' not in Path(wire.__file__).read_text(encoding='utf8')
        or not callable(w471_view.Results.friend)
        or 'pending_root' not in Path(linked.__file__).read_text(encoding='utf8')):
    raise ValueError('Missing W4.9 result path')
print('W4.9 Friend result delivery and receipt view verified')

import voice_pilot
voice_base = base / 'session-assets' if base.name == 'mac' else base
if (not {voice_pilot.FOLTEST, voice_pilot.LEADERS, voice_pilot.STARTERS, voice_pilot.COLLECTION}.issubset(voice_pilot.MODES) or
        sha256((voice_base / voice_pilot.C2_DLL).read_bytes()).hexdigest() != voice_pilot.C2_SHA or
        any((voice_base / name).exists() for name in voice_pilot.C6_AUDIO)):
    raise ValueError('Missing or invalid voice module or unexpected private content')
print('Voice C.8.2 local module verified')
