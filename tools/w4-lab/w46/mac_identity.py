"""Public W4 identity for the local Mac backend. The launcher owns Keychain access."""
import json
import os

import linked
import multi_client
from profile_contract import parse, require
from storage_maintenance import path_at
from store import uuid_text

KEY = 'REBORN_MAC_W4_IDENTITY'


def validate(row, uid):
    require(type(row) is dict and set(row) == {'player', 'pin', 'installation'})
    require(row['player'] == str(uid) and isinstance(row['pin'], str) and
            linked.PIN.fullmatch(row['pin']))
    uuid_text(row['installation'])
    return row


def prepare(root, uid):
    """Run inside the application under the profile lock, before starting Wine."""
    if not multi_client.registered(root, uid):
        return ''
    require(multi_client.active(root) == uid)
    try:
        device = parse(linked.vault(path_at(root, 'Settings/LAN/Device.v1')))
        identity = validate(dict(player=str(uid), pin=device['pin'],
                                 installation=device['installation']), uid)
    except (OSError, KeyError, ValueError, TypeError, AttributeError):
        raise ValueError('REBORN_W4_KEYCHAIN') from None
    return json.dumps(identity, separators=(',', ':'))


def consume(root):
    """No Keychain fallback. Session and Cached still verify the local profile marker."""
    raw = os.environ.pop(KEY, '')
    uid = multi_client.active(root)
    if not multi_client.registered(root, uid):
        require(not raw)
        return {}
    try:
        return validate(parse(raw.encode()), uid)
    except (ValueError, TypeError, AttributeError):
        raise ValueError('REBORN_W4_IDENTITY') from None
