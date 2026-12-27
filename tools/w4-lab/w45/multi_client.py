"""Explicit W4 selection on a single authorized device. Run under the launcher's session lock."""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import progression
import offline
import profile_sync
from dependency_archive import ordinary
from profile_contract import encode, parse, project, require
from store import uuid_text
from unified_profiles import database, connect, users, migration_id, PENDING, path_at
from w4_client import Client, now
from linked import request, vault


def active(root):
    row = parse(path_at(root, 'Profiles/profile.json').read_bytes())
    require(type(row['id']) is int and 0 < row['id'] < 2**63)
    return row['id']


def local(root, uid):
    require(active(root) == uid and not path_at(root, PENDING).exists())
    path = database(root, 'offline')
    require(migration_id(path) or not users(database(root, 'lan')))
    with connect(path, read_only=True) as db:
        db.execute('BEGIN')
        row, marker = profile_sync.local(db, uid)
        require(row)
        name, raw = row
        snapshot = project(parse(raw), uid)
        digest = encode(snapshot, uid)[1]
        return name, marker, digest


def starter(uid, digest):
    for choice in progression.CANDIDATES:
        if encode(progression._initial(uid, choice), uid)[1] == digest:
            return choice
    raise ValueError('W4 requires an unchanged starter profile.')


class Queue(offline.Device):
    def __init__(self, client, path):
        super().__init__(path)
        self.client = client

    def _transaction(self):
        self.client.guard()
        return super()._transaction()


class Session(Client):
    def __init__(self, root, config, uid, *, transport=request):
        self.game = ordinary(Path(root).absolute())
        self.player = uid
        self.transport = transport
        self.anchor = dict(config)
        self.config = dict(config, player=str(uid))
        name, marker, digest = local(self.game, uid)
        self.name = name
        self.seed = digest
        if marker:
            require(marker[0] == config['pin'] and marker[3] == digest)
            profile = uuid_text(marker[1])
            args = dict(nickname=name)
        else:
            profile = None
            choice = starter(uid, digest)
            # Original starters can still bind against a pre-W4.11 server.
            catalog = progression.LEGACY_VERSION if choice in progression.LEGACY else progression.VERSION
            args = dict(nickname=name, catalog=catalog, choice=choice, digest=digest)
        selected = self._send(profile, 'bind', args)
        require(selected['account'] == str(uid) and selected['nickname'] == name and
                selected['installation'] == config['installation'])
        server_id = uuid_text(selected['profile'])
        require(profile is None or server_id == profile)
        self.owner = [config['pin'], uid, server_id]
        self.root = path_at(self.game, 'Profiles/W4/' + server_id)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.device = Queue(self, ordinary(self.root / 'queue.sqlite3'))
        self.bound = marker is not None
        self.guard()

    def guard(self):
        require(active(self.game) == self.player)

    def _send(self, profile, action, args):
        self.guard()
        return self.transport(self.anchor, 'profile', dict(op='w4.4', account=str(self.player),
                              profile=profile, action=action, args=args))

    def call(self, action, **args):
        reply = self._send(self.owner[2], action, args)
        require(reply['account'] == str(self.player) and reply['profile'] == self.owner[2])
        return reply['result']

    def _install(self, snapshot):
        self.guard()
        require(snapshot['profile'] == self.owner[2] and snapshot['nickname'] == self.name and
                snapshot['player'] == str(self.player) and snapshot['status'] == 'read')
        def read(config, route, body):
            require(route == 'profile' and body == {'op': 'read'})
            return snapshot
        name, marker, digest = local(self.game, self.player)
        require(name == self.name)
        if marker:
            require(list(marker[:2]) == [self.owner[0], self.owner[2]] and digest == marker[3])
            status = profile_sync.sync(self.game, self.config, 'sync', read)
        else:
            require(not self.bound and digest == self.seed)
            preview = profile_sync.sync(self.game, self.config, 'preview', read)
            require(preview['code'] in ('choose', 'adopt'))
            status = profile_sync.sync(self.game, self.config, 'server', read, preview['stamp'])
        require(status in ('current', 'downloaded', 'acknowledged'))
        self.bound = True

    def compare(self):
        # A preview must not flush pending matches, claim rewards or install a snapshot.
        _, marker, digest = local(self.game, self.player)
        require(marker and marker[:2] == (self.owner[0], self.owner[2]))
        head = self.call('head')
        return 'current' if (head['revision'], head['digest']) == (marker[2], digest) else 'diverged'

    def sync(self):
        self.guard()
        if self.recover() is None:
            self.refresh()
        view = self.device.view(now())
        data = view['data']
        return dict(player=self.player, profile=self.owner[2], name=self.name, level=data['level'],
                    xp=data['experience'], crowns=view['preview_crowns'], pending=view['pending'],
                    conflicts=len(view['conflicts']))


def command(root, uid):
    try:
        config = parse(vault(path_at(root, 'Settings/LAN/Device.v1')))
        return Session(root, config, int(uid)).sync()
    except Exception:
        # Keep server responses, tokens and local paths out of the launcher's stderr.
        raise ValueError('W4: check the server and selected profile. First connection requires a fresh starter.') from None


def registered(root, uid):
    """Only opt in if an explicit W4 connection has created the local account directory."""
    path = database(root, 'offline')
    if not path.is_file():
        return False
    with connect(path, read_only=True) as db:
        row, marker = profile_sync.local(db, uid)
    if not row or not marker:
        return False
    return path_at(root, 'Profiles/W4/' + uuid_text(marker[1])).is_dir()


def for_play(root, config, uid):
    """Called before opening LAN. Re-bind only, never install a snapshot during play."""
    if not registered(root, uid):
        require(config['player'] == str(uid))
        return config
    session = Session(root, config, uid)
    return dict(session.config, w4=session.owner[2])
