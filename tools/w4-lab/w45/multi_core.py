"""Experimental W4 host. DeviceLink authenticates the installation and its original player."""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import w4_core as base
from profile_contract import shape, require, encode, text
from store import uuid_text
import progression as w4


OriginalCore = base.core.Core


class Worker(base.Worker):
    def __init__(self, config, single_root=False):
        # A dedicated host can be restarted with both W4 files intact.
        OriginalCore.__init__(self, config, single_root)
        accounts = config.state / 'accounts'
        if accounts.exists():
            self.lab = w4.Lab(accounts / 'w4.sqlite3', accounts / 'w4-checkpoints.sqlite3')
            with self.lab.transaction() as db:
                for record in db.execute('SELECT installation_id,local_id,id FROM profile'):
                    w4.verified_owner(db, *record)
        else:
            require(not config.database.exists())
            self.lab = w4.create_lab(accounts)

    def bind(self, installation, local, profile, args):
        if profile is not None:
            shape(args, ('nickname',))
            owner, nickname = self.owner(installation, local)
            require(owner[2] == uuid_text(profile) and args['nickname'] == nickname)
            with self.lab.transaction() as db:
                require(w4.verified_owner(db, *owner) > 0)
        else:
            shape(args, ('nickname', 'catalog', 'choice', 'digest'))
            nickname = args['nickname']
            text(nickname, 40)
            require(nickname.strip() == nickname and args['catalog'] == w4.VERSION and
                    args['choice'] in w4.CANDIDATES)
            seed = w4._initial(int(local), args['choice'])
            require(encode(seed, int(local))[1] == args['digest'])
            # Retry a lost reply using the same (approved installation, local ID).
            # Never import a client balance, replace a starter or adopt a legacy v1 snapshot.
            row = self.command(dict(version=1, action='profile-create', args=dict(
                installation_id=installation, local_id=int(local), nickname=nickname)))
            profile = row['id']
            owner = installation, int(local), profile
            receipt = self.lab.choose(*owner, catalog=w4.VERSION, choice=args['choice'])
            require(receipt['choice'] == args['choice'])
        return dict(profile=profile, account=local, nickname=nickname, installation=installation)

    def profile(self, installation, player, body):
        if body.get('op') != 'w4.4':
            return super().profile(installation, player, body)
        shape(body, ('op', 'player', 'account', 'profile', 'action', 'args'))
        require(player == body['player'])
        self.owner(installation, player)
        local = body['account']
        require(type(local) is str and local.isascii() and local.isdecimal() and
                len(local) <= 19 and str(int(local)) == local and 0 < int(local) < 2**63)
        if body['action'] == 'bind':
            return self.bind(installation, local, body['profile'], body['args'])
        session, _ = self.owner(installation, local)
        require(session[2] == uuid_text(body['profile']) and body['action'] != 'start')
        if body['action'] == 'head':
            shape(body['args'], ())
            with self.lab.transaction() as db:
                revision = w4.verified_owner(db, *session)
                result = dict(revision=revision, digest=db.execute(
                    'SELECT digest FROM guard.heads WHERE profile_id=?', (session[2],)).fetchone()[0])
            return dict(profile=session[2], account=local, result=result)
        result = super().profile(installation, local, dict(op='w4.1', player=local,
                                action=body['action'], args=body['args']))
        return dict(profile=session[2], account=local, result=result)


if __name__ == '__main__':
    require(len(sys.argv) == 2)
    root = Path(sys.argv[1]).resolve(strict=True)
    state = root / 'w4-proof'
    if not state.exists():
        require(not any(root.iterdir()))
        state.mkdir(mode=0o700)
        (state / 'W4-ONLY').write_text('w4.4', encoding='ascii')
    else:
        require(not state.is_symlink() and (state / 'W4-ONLY').read_text(encoding='ascii') == 'w4.4')
        require((state / 'accounts').is_dir() and base.core.Config(state).database.is_file())
    base.core.Core = Worker
    base.core.run(base.core.Config(state))
