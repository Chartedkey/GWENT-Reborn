"""Translate authenticated launcher commands into W4.6 operations."""
from datetime import datetime, timezone, timedelta
import json
import progression as w4
import delivery
import economy
import matches
import quests
import rewards
from profile_contract import shape, require, encode, text
from store import uuid_text

ZONE = timezone(timedelta(hours=3))
ACTIONS = frozenset(('open', 'choose', 'buy', 'mill', 'mill_selected', 'mill_spares', 'craft', 'upgrade'))


class Service:
    def __init__(self, core):
        self.lab = w4.Progress(core.config.database)
        self.command = core.command

    def owner(self, installation, player):
        with self.lab.transaction() as db:
            row = db.execute('SELECT id,nickname FROM profile WHERE installation_id=? AND local_id=?',
                             (installation, int(player))).fetchone()
            require(row is not None and str(int(player)) == player)
            return (installation, int(player), row['id']), row['nickname']

    def operation(self, installation, player, body):
        session, nickname = self.owner(installation, player)
        uid = session[2]
        shape(body, ('op', 'player', 'action', 'args'))
        require(body['op'] == 'w4.1' and body['player'] == player)
        args, action = body['args'], body['action']
        if action == 'sync':
            shape(args, ('events',))
            require(type(args['events']) is list and len(args['events']) <= 64)
            result = delivery.exchange(self.lab, *session, args['events'],
                                       at=datetime.now(timezone.utc), zone=ZONE,
                                       reset=rewards.DEFAULT_RESET, reserve=7, with_head=True)
            result['appearance_v1'] = True
            data = result.pop('data')
            result['snapshot'] = dict(status='read', profile=uid, player=player, nickname=nickname,
                                      head=[result.pop('revision'), encode(data, session[1])[1]],
                                      data=data)
            return result
        if action == 'friend':
            # Projection only. Ownership and the selected account were checked by profile().
            shape(args, ('game',))
            game = uuid_text(args['game'])
            with self.lab.transaction() as db:
                row = db.execute("""SELECT l.result FROM w4_game g
                    JOIN match m ON m.match_id=g.id AND m.p1=g.p1 AND m.p2=g.p2
                    JOIN w4_ledger l ON l.operation='match/' || g.id AND l.profile_id=?
                    WHERE g.id=? AND g.mode='friend' AND m.status='agreed'
                    AND ? IN (g.p1,g.p2)""", (uid, game, uid)).fetchone()
                return dict(receipt=json.loads(row[0]) if row else None)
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
            require(nickname.strip() == nickname and w4.accepts_catalog(args['catalog'], args['choice']))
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
        return dict(profile=profile, account=local, nickname=nickname, installation=installation, appearance_v1=True)

    def profile(self, installation, player, body):
        require(body.get('op') == 'w4.4' and isinstance(body.get('args'), dict))
        shape(body, ('op', 'player', 'account', 'profile', 'action', 'args'))
        require(player == body['player'])
        self.owner(installation, player)
        local = body['account']
        require(type(local) is str and local.isascii() and local.isdecimal() and
                len(local) <= 19 and str(int(local)) == local and 0 < int(local) < 2**63)
        if body['action'] == 'bind':
            if 'transfer' in body['args']:
                from first_import import handle
                return handle(self,installation,player,local,body['profile'],body['args'])
            return self.bind(installation, local, body['profile'], body['args'])
        session, _ = self.owner(installation, local)
        require(session[2] == uuid_text(body['profile']) and body['action'] != 'start')
        # A guessed legacy UUID must never become a W4 account.
        with self.lab.transaction() as db:
            require(w4.verified_owner(db, *session) > 0)
        if body['action'] == 'head':
            shape(body['args'], ())
            with self.lab.transaction() as db:
                revision = w4.verified_owner(db, *session)
                result = dict(revision=revision, digest=db.execute(
                    'SELECT digest FROM w4_heads WHERE profile_id=?', (session[2],)).fetchone()[0])
            return dict(profile=session[2], account=local, result=result)
        result = self.operation(installation, local, dict(op='w4.1', player=local,
                                action=body['action'], args=body['args']))
        return dict(profile=session[2], account=local, result=result)


def active(db, uid):
    return bool(db.execute("SELECT 1 FROM w4_heads WHERE profile_id=?", (uid,)).fetchone())


def settle(db, game, players, side, winner, reason, a, b, f1, f2, seconds):
    # Both the existing server history and W4 rewards commit or roll back together.
    if not all(active(db, uid) for uid in players):
        return
    received = db.execute('SELECT received FROM friend_v1 WHERE match_id=?', (game,)).fetchone()[0]
    matches._register(db, game, mode='friend', p1=players[0], p2=players[1],
                      finished=datetime.fromisoformat(received), zone=ZONE, reset=rewards.DEFAULT_RESET)
    sender = players[side-1]
    row = db.execute('SELECT installation_id,local_id FROM profile WHERE id=?', (sender,)).fetchone()
    return matches._submit(db, *row, sender, game=game, score=[a,b], winner=winner,
                           reason=reason, seconds=seconds, faction=str((f1,f2)[side-1]))


def describe(db, uid, view):
    if active(db, uid):
        day = rewards.game_day(datetime.now(timezone.utc), ZONE, rewards.DEFAULT_RESET)
        packet = quests.load(db, uid, day)
        tasks = []
        for q in packet['active'] if packet else []:
            label = 'Завершить матчи' if q['kind'] == 'play' else 'Выиграть матчи'
            tasks.append(f"{label}   {q['progress']}/{q['target']}   ·   {q['ore']} руды")
        view.update(w4=True, crowns=matches._crowns(db, uid, day), tasks=tasks)
    return view
