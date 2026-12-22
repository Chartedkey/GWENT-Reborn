"""Opt-in client bridge. Caller holds the launcher session lock, game closed during sync."""
from contextlib import closing
from datetime import datetime, timezone, timedelta
from pathlib import Path
import json
import sqlite3
from uuid import uuid4

import progression
import offline
import rewards
from profile_contract import require, encode
from dependency_archive import ordinary
import profile_sync
from linked import request

ZONE = timezone(timedelta(hours=3))


def now():
    return datetime.now(timezone.utc)


class Client:
    def __init__(self, path, config, *, resume=False, transport=request):
        self.config = dict(config)
        require(config['address'] == '127.0.0.1')
        self.transport = transport
        self.root = ordinary(Path(path).absolute())
        self.player = int(config['player'])
        self.identity = self.root / 'w4-test.json'
        self.device = offline.Device(self.root / 'queue.sqlite3')
        self.owner = None
        if resume:
            require(ordinary(self.device.path).is_file() and ordinary(self.identity).is_file())
            self.owner = json.loads(self.identity.read_text(encoding='utf8'))
            require(self.owner[:2] == [config['pin'], self.player])
        else:
            self.root.mkdir(mode=0o700)

    def call(self, action, **args):
        return self.transport(self.config, 'profile', dict(op='w4.1', action=action, args=args))

    def start(self, choice):
        require(not self.owner)
        result = self.call('start', choice=choice, catalog=progression.VERSION)
        self.owner = [self.config['pin'], self.player, result['profile']]
        with self.identity.open('x', encoding='utf8') as file:
            json.dump(self.owner, file)
        self.refresh()
        return result

    def _install(self, snapshot):
        require(snapshot['profile'] == self.owner[2] and
                encode(snapshot['data'], self.player)[1] == snapshot['head'][1])

        def read(config, route, body):
            # Reject the launcher's normal automatic local publication path.
            require(route == 'profile' and body == {'op': 'read'})
            return snapshot

        status = profile_sync.sync(self.root, self.config, 'sync', read)
        if status == 'restore-required':
            preview = profile_sync.sync(self.root, self.config, 'preview', read)
            status = profile_sync.sync(self.root, self.config, 'restore', read, preview['stamp'])
        require(status in ('current', 'downloaded', 'acknowledged', 'restored'))

    def refresh(self):
        require(self.owner)
        def fetch(events):
            replies = []
            for start in range(0, max(1, len(events)), 64):
                batch = events[start:start + 64]
                result = self.call('sync', events=batch)
                require(len(result['responses']) == len(batch))
                replies.extend(result['responses'])
            snapshot = result.pop('snapshot')
            self._install(snapshot)
            return dict(result, data=snapshot['data'], revision=snapshot['head'][0], responses=replies)
        return self.device.refresh(self.owner, fetch, at=now(), zone=ZONE, reset=rewards.DEFAULT_RESET)

    def recover(self):
        path = ordinary(self.root / 'operations.sqlite3')
        if not path.exists():
            return None
        with closing(sqlite3.connect(path)) as db:
            row = db.execute('SELECT payload FROM pending WHERE id=1').fetchone()
        if row:
            op = json.loads(row[0])
            return self.execute(op['action'], **op['args'])

    def execute(self, action, **args):
        """One durable in-flight request. Lost network replies never produce a fresh UUID."""
        require(action in ('open', 'choose', 'buy', 'mill', 'mill_selected', 'mill_spares', 'craft', 'upgrade'))
        with closing(sqlite3.connect(ordinary(self.root / 'operations.sqlite3'))) as db:
            with db:
                db.execute('BEGIN IMMEDIATE')
                db.execute('CREATE TABLE IF NOT EXISTS pending(id INTEGER PRIMARY KEY, payload TEXT)')
                row = db.execute('SELECT payload FROM pending WHERE id=1').fetchone()
                if row:
                    op = json.loads(row[0])
                    require(op['args'] == args and op['action'] == action)
                else:
                    with self.device._transaction() as (_, state):
                        require(state['owner'] == self.owner and not state['queue'])
                        op = dict(action=action, args=args, request=str(uuid4()), base=state['revision'])
                    db.execute('INSERT INTO pending VALUES (1,?)', (json.dumps(op),))
            ack = self.call(action, request=op['request'], base=op['base'], **args)
            require(ack['request'] == op['request'])
            if ack['status'] == 'rejected':
                with db:
                    db.execute('DELETE FROM pending WHERE id=1')
                raise ValueError('W4 operation rejected')
            require(ack['status'] == 'committed')
            reply = ack['receipt']
            require(reply['action'] == action and reply['revision'] == op['base'] + 1)
            self.refresh()
            with db:
                db.execute('DELETE FROM pending WHERE id=1')
            return reply
