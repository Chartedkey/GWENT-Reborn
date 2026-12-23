"""Use the staged or installed Mac package, without personal Keychain data."""
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

base = Path(sys.argv[1]).resolve()
tools = base / 'tools' if (base / 'mac').is_dir() else base
sys.path[:0] = [str(base / 'mac'), str(tools), str(tools / 'w45'),
                str(tools / ('lan' if (tools / 'lan').exists() else 'lan-core'))]
import prototype
import mac_identity as identity
from tempfile import TemporaryDirectory
from uuid import uuid4


def reject(call):
    try:
        call()
    except ValueError as exc:
        assert str(exc) in ('REBORN_W4_KEYCHAIN', 'REBORN_W4_IDENTITY')
        return
    raise AssertionError('Invalid launch context accepted')


with TemporaryDirectory() as work:
    root = Path(work).resolve()
    store = prototype.portable.Storage(root)
    (root / 'Profiles/W4').mkdir(parents=True)
    (root / 'Settings/LAN').mkdir(parents=True)
    device = dict(player='22', pin='b'*64, installation=str(uuid4()), token='a'*64)
    with patch.object(identity.multi_client, 'active', return_value=56), patch.object(
            identity.multi_client, 'registered', return_value=True) as registered, patch.object(
            identity.linked, 'vault', return_value=json.dumps(device).encode()) as vault:
        raw = prototype.w4_identity(store, 56)
        public = json.loads(raw)
        assert public == dict(player='56', pin=device['pin'], installation=device['installation'])
        vault.side_effect = OSError('Keychain read failed')
        with patch.dict(os.environ, {identity.KEY: raw}):
            assert identity.consume(root) == public
            assert identity.KEY not in os.environ
            for value in ('', 'bad', json.dumps(device), json.dumps(dict(public, player='22')),
                          json.dumps(dict(public, token=device['token'])), json.dumps(dict(public, pin=''))):
                os.environ[identity.KEY] = value
                reject(lambda: identity.consume(root))
            assert vault.call_count == 1
            reject(lambda: prototype.w4_identity(store, 56))
            registered.return_value = False
            assert prototype.w4_identity(store, 56) == '' and identity.consume(root) == {}
            assert vault.call_count == 2
print('PASS Mac W4 profile selection, backend without Keychain, missing/wrong identity, legacy profile')
