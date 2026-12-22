"""Private W4 worker for the two-device proof host. Never run on a service root."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
sys.path[:0] = [str(HERE), str(TOOLS), str(TOOLS / 'reborn-server' / 'windows')]
import core
import progression
import delivery
import economy
import matches
import rewards
from profile_contract import shape, require, encode
from store import connection

# Fixed test clock on both platforms. Never take the reset or zone from a report.
ZONE = timezone(timedelta(hours=3))
ACTIONS = frozenset(('open', 'choose', 'buy', 'mill', 'mill_selected', 'mill_spares', 'craft', 'upgrade'))


class Worker(core.Core):
    def __init__(self, config, single_root=False):
        super().__init__(config, single_root)
        self.lab = progression.create_lab(config.state / 'accounts')

    def owner(self, installation, player):
        with self.lab.transaction() as db:
            row = db.execute('SELECT id,nickname FROM profile WHERE installation_id=? AND local_id=?',
                             (installation, int(player))).fetchone()
            require(row is not None and str(int(player)) == player)
            return (installation, int(player), row['id']), row['nickname']

    def profile(self, installation, player, body):
        session, nickname = self.owner(installation, player)
        uid = session[2]
        shape(body, ('op', 'player', 'action', 'args'))
        require(body['op'] == 'w4.1' and body['player'] == player)
        args, action = body['args'], body['action']
        if action == 'start':
            shape(args, ('catalog', 'choice'))
            return self.lab.choose(*session, **args)
        if action == 'sync':
            shape(args, ('events',))
            require(type(args['events']) is list and len(args['events']) <= 64)
            result = delivery.exchange(self.lab, *session, args['events'],
                                       at=datetime.now(timezone.utc), zone=ZONE,
                                       reset=rewards.DEFAULT_RESET, reserve=7, with_head=True)
            data = result.pop('data')
            result['snapshot'] = dict(status='read', profile=uid, player=player, nickname=nickname,
                                      head=[result.pop('revision'), encode(data, session[1])[1]],
                                      data=data)
            return result
        if action == 'pending':
            shape(args, ())
            return dict(opening=economy.pending(self.lab, *session))
        require(action in ACTIONS)
        shape(args, ('request', 'base') + economy.FIELDS[action])
        try:
            receipt = economy.execute(self.lab, *session, action=action, **args)
        except ValueError:
            # A rejected transaction has rolled back. Transport errors or missing
            # checkpoints are never acknowledgements.
            return dict(request=args['request'], status='rejected')
        return dict(request=args['request'], status='committed', receipt=receipt)

    def friend(self, args):
        # The host validated both participants, sender, result and match ID. Use the
        # first recorded receipt even on retry across the 04:00 boundary.
        game = args['match_id']
        with connection(self.config.database) as db:
            received = db.execute('SELECT received FROM friend_v1 WHERE match_id=?', (game,)).fetchone()[0]
        owners = [self.owner(**args[k])[0] for k in ('first', 'second')]
        with self.lab.transaction() as db:
            matches._register(db, game, mode='friend', p1=owners[0][2], p2=owners[1][2],
                              finished=datetime.fromisoformat(received), zone=ZONE,
                              reset=rewards.DEFAULT_RESET)
            return matches._submit(db, *owners[args['side'] - 1], game=game,
                                   score=[args['a'], args['b']], winner=args['winner'],
                                   reason=args['reason'], seconds=args['seconds'],
                                   faction=str(args['f1'] if args['side'] == 1 else args['f2']))

    def command(self, request):
        require(request['version'] == 1)
        action, args = request['action'], request['args']
        try:
            if action == 'profile-sync':
                return self.profile(**args)
            require(action in ('profile-create', 'friend-result'))
            result = super().command(request)
            if action == 'friend-result':
                return self.friend(args)
            with self.lab.transaction() as db:
                db.execute('INSERT OR IGNORE INTO profile VALUES (?,?,?,?)',
                           tuple(result[k] for k in ('id', 'installation_id', 'local_id', 'nickname')))
                progression.verified_owner(db, result['installation_id'], result['local_id'], result['id'])
            return result
        except (progression.Reconcile, OverflowError, IndexError) as error:
            raise ValueError('W4 request rejected') from error


if __name__ == '__main__':
    require(len(sys.argv) == 2)
    root = Path(sys.argv[1]).resolve(strict=True)
    require(not any(root.iterdir()))
    state = root / 'w4-proof'
    state.mkdir(mode=0o700)
    core.Core = Worker
    core.run(core.Config(state))
