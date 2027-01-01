"""First transfer via the authenticated W4.4 device connection."""
from datetime import datetime, timezone
from profile_contract import require, shape
import progression as w4
import solo


def handle(service, installation, player, local, profile, args):
    require(profile is None)
    uid = int(local)
    mode = args.get('transfer')
    require(mode in ('check','commit','cancel'))
    shape(args, ('transfer','nickname','format') if mode=='check' else ('transfer','payload'))
    anchor = None
    with service.lab.transaction() as db:
        row = db.execute("SELECT id,nickname FROM profile WHERE installation_id=? AND local_id=?",
                         (installation,uid)).fetchone()
        if row and player==local:
            anchor = row[0]
        if mode=='check':
            require(args['format']==solo.FORMAT)
            available = row is None or (anchor is not None and row[1]==args['nickname'] and
                        w4.verified_owner(db,installation,uid,anchor)==0)
            return dict(account=local, installation=installation, ready=available, format=solo.FORMAT, appearance_v1=True)
    raw = args['payload']
    require(type(raw) is str and raw.isascii() and len(raw)<=solo.MAX_BYTES)
    try:
        remote = solo.accept(service.lab.database, installation, uid, raw.encode('ascii'),
                             now=datetime.now(timezone.utc), cancel=mode=='cancel', anchor=anchor)
    except (ValueError, KeyError, TypeError, IndexError, OverflowError):
        # A rejected transaction rolls back. The caller must receive a durable
        # cancellation before resuming the local writer.
        if mode=='cancel':
            raise
        remote = solo.accept(service.lab.database, installation, uid, raw.encode('ascii'),
                             now=datetime.now(timezone.utc), cancel=True, anchor=anchor)
    return dict(account=local, installation=installation, profile=remote,
                digest=solo.sha256(raw.encode('ascii')).hexdigest())
