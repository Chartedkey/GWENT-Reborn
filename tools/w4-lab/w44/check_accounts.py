"""Run against the staged Windows or macOS tree. Creates only disposable profiles."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

tools = Path(sys.argv.pop(1)).resolve(strict=True) / 'tools'
sys.path.insert(0, str(tools))
import w44_profiles as p
from unified_profiles import database, connect, TABLES


class LocalProfiles(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.path = database(self.root, 'offline')
        self.decks = self.act('list')['decks']
        self.assertFalse(self.path.exists())

    def act(self, *args):
        return p.command(self.root, *args)

    def cli(self, *args):
        return json.loads(subprocess.check_output([sys.executable, '-I', '-B', '-X', 'utf8',
            str(tools / 'unified_profiles.py'), '--root', str(self.root), 'w44', *args]))

    def create(self, name='New', index=0):
        self.act('create', p.VERSION, self.decks[index]['key'], name)
        return self.act('list')['active']

    def row(self, uid):
        with connect(self.path, read_only=True) as db:
            return p.read_account(db, uid)

    def load_old(self):
        old = self.create('Старый')
        with connect(self.path) as db, db:
            data = json.loads(p.read_account(db, old)['user'][4])
            for item in data['currencies']:
                item['amount'] = 99999
            db.execute("UPDATE users SET data=?,avatar_image_id='avatar' WHERE id=?", (json.dumps(data), old))
            db.execute("CREATE TABLE reborn_sync_v1(uid INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,"
                       "pin TEXT,profile TEXT UNIQUE,revision INTEGER,digest TEXT)")
            db.execute("INSERT INTO reborn_sync_v1 VALUES(?, 'pin','profile',12,'hash')", (old,))
            db.execute('INSERT INTO friends VALUES(?, 44, 1)', (old,))
            db.execute('INSERT INTO friends VALUES(44, ?, 1)', (old,))
        history = self.root / f'Profiles/History/ByProfile/{old}/match.json'
        history.parent.mkdir(parents=True)
        history.write_bytes(b'{}')
        return old, history

    def token(self, uid):
        return next(v['token'] for v in self.act('list')['profiles'] if v['id'] == uid)

    def test_all_starters(self):
        self.assertEqual(len(self.decks), 10)
        for i, deck in enumerate(self.decks):
            uid = self.create(f'Игрок {i}', i)
            d = json.loads(self.row(uid)['user'][4])
            self.assertEqual([x['amount'] for x in d['currencies']], [0, 0, 0])
            self.assertEqual((d['experience'], d['level'], d['inventory']), (0, 1, {'1':3}))
            self.assertEqual([v['name'] for v in d['decks']], [deck['name']])
            self.assertEqual(d['decks'][0]['user_id'], uid)
            self.assertEqual([r['id'] for r in d['cards']], [c['id'] for c in d['decks'][0]['user_cards']])
            self.assertTrue(all(not r['card_definition']['premium'] for r in d['cards']))
        self.assertEqual(len(self.act('list')['profiles']), 10)

    def test_launcher_round_trip(self):
        old, history = self.load_old()
        original = self.row(old)
        self.assertTrue(self.cli('create', p.VERSION, self.decks[2]['key'], 'Новый')['saved'])
        new = self.cli('list')['active']
        self.assertNotEqual(old, new)
        untouched = self.row(new)
        self.assertEqual(self.row(old), original)
        self.cli('remove', str(old), self.token(old))
        state = self.cli('list')
        self.assertEqual([r['id'] for r in state['profiles']], [new])
        self.assertEqual(state['active'], new)
        key = state['archives'][0]['token']
        self.assertEqual(json.loads(p.archive_path(self.root, key).read_bytes()), original)
        self.assertEqual(history.read_bytes(), b'{}')
        self.assertEqual(self.row(new), untouched)
        self.cli('restore', str(old), key)
        self.assertEqual(self.row(old), original)
        self.assertEqual(self.row(new), untouched)
        self.assertEqual(self.act('list')['active'], new)
        self.assertRaises(ValueError, self.act, 'restore', str(old), key)

    def test_no_accidental_delete_or_replacement(self):
        old, _ = self.load_old()
        self.assertRaises(ValueError, self.act, 'remove', str(old), self.token(old))
        self.assertRaises(ValueError, self.create, '  СТАРЫЙ  ')
        self.assertRaises(ValueError, self.create, '  ')
        self.assertRaises(ValueError, self.act, 'create', 'stale', self.decks[0]['key'], 'Test')
        self.assertRaises(ValueError, self.act, 'create', p.VERSION, 'unknown', 'Test')
        self.create()
        prior = self.token(old)
        with connect(self.path) as db, db:
            db.execute("UPDATE users SET avatar_image_id='changed' WHERE id=?", (old,))
        self.assertRaises(ValueError, self.act, 'remove', str(old), prior)
        self.assertEqual(self.act('list')['archives'], [])

    def test_archive_failure_and_rollback(self):
        old, _ = self.load_old()
        self.create()
        token = self.token(old)
        with patch.object(p, 'atomic_json', side_effect=OSError('full')):
            self.assertRaises(OSError, self.act, 'remove', str(old), token)
        with connect(self.path) as db, db:
            db.execute("CREATE TRIGGER stop_delete BEFORE DELETE ON users BEGIN SELECT RAISE(ABORT,'stop'); END")
        self.assertRaises(sqlite3.IntegrityError, self.act, 'remove', str(old), token)
        self.assertEqual(self.token(old), token)
        self.assertEqual(self.act('list')['archives'], [])

    def test_restore_refuses_collision_and_tamper(self):
        old, _ = self.load_old()
        self.create()
        self.act('remove', str(old), self.token(old))
        key = self.act('list')['archives'][0]['token']
        copy = p.archive_path(self.root, key)
        original = copy.read_bytes()
        copy.write_bytes(b'{}')
        self.assertRaises(ValueError, self.act, 'restore', str(old), key)
        copy.write_bytes(original)
        self.create('СТАРЫЙ')
        self.assertRaises(ValueError, self.act, 'restore', str(old), key)
        self.assertEqual(len(self.act('list')['archives']), 1)

    def test_pending_pack_and_migration(self):
        old = self.create('Old')
        self.create()
        with connect(self.path) as db, db:
            db.execute('UPDATE users SET data=? WHERE id=?', (json.dumps({'card_packs':{'3':{}}}),old))
        self.assertRaises(ValueError, self.act, 'remove', str(old), self.token(old))
        with connect(database(self.root, 'lan')) as db, db:
            db.execute('CREATE TABLE users (' + TABLES['users'] + ')')
            db.execute("INSERT INTO users(id,username,created_date) VALUES(5,'Legacy','test')")
        self.assertRaises(ValueError, self.act, 'list')


if __name__ == '__main__':
    unittest.main(verbosity=2)
