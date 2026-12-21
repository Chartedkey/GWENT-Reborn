"""Fresh databases only. Also called against the installed Windows service in test_devices."""
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
import uuid

import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import core
from service_progress import w4, ZONE, rewards, quests
from profile_contract import encode


def uid():
    return str(uuid.uuid4())


def bind(player, local, index=0, nickname='Test'):
    choice = w4.CANDIDATES[index]
    args = dict(nickname=nickname, choice=choice, catalog=w4.VERSION,
                digest=encode(w4._initial(int(local), choice), int(local))[1])
    return dict(player=player, op='w4.4', account=local, profile=None, action='bind', args=args)


def packet(row, action='sync', **kwargs):
    if action == 'sync':
        kwargs.setdefault('events', [])
    return dict(row, action=action, args=kwargs)


def victory(snapshot):
    at = datetime.now(timezone.utc)
    day = rewards.game_day(at, ZONE, rewards.DEFAULT_RESET)
    goals = next(d['active'] for d in snapshot['days'] if d['day'] == day)
    return dict(id=uid(), action='casual', at=quests.stamp(at), day=day,
                score=[2,1], winner='p1', reason='completed', eligible=[q['id'] for q in goals])


class Integration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = core.Config(Path(tmp.name).resolve())
        core.prepare(self.config)
        self.worker = core.Core(self.config)
        self.home, self.peer = uid(), uid()
        for installation, anchor in [(self.home,1),(self.peer,2)]:
            self.send('profile-create', installation_id=installation, local_id=anchor, nickname='Old')
        self.p = self.start(self.home, '1', '11')
        self.q = self.start(self.peer, '2', '22')

    def send(self, op, **args):
        return self.worker.command(dict(version=1, action=op, args=args))

    def link(self, installation, body):
        return self.send('profile-sync', installation=installation, player=body['player'], body=body)

    def start(self, installation, anchor, local):
        body = bind(anchor, local)
        account = self.link(installation, body)
        self.assertEqual(self.link(installation, body), account)
        return dict(body, profile=account['profile'])

    def view(self, user):
        return self.send('profile-view', id=user['profile'])

    def test_isolation_backup_replay(self):
        user = self.p
        first = self.link(self.home, packet(user))['result']
        self.assertEqual(first['snapshot']['data']['inventory'], {'1':3})
        self.assertEqual(len(first['days']), 8)
        self.assertEqual(len(self.view(user)['tasks']), 3)
        event = packet(user, events=[victory(first)])
        self.link(self.home, event)
        more = self.start(self.home, '1', '12')
        self.assertEqual(self.view(more)['experience'], 0)
        self.assertEqual(self.view(user)['experience'], 125)
        self.assertEqual(self.view(user)['crowns'], 2)
        with self.assertRaises(ValueError):
            self.link(self.peer, dict(packet(user),player='2',account='22'))
        with self.assertRaises(ValueError):
            self.send('profile-restore',id=user['profile'],revision=1,value='dummy')
        backup = self.send('backup')
        self.link(self.home, packet(user, events=[victory(first)]))
        self.assertEqual(self.view(user)['experience'], 250)
        core.recovery.replace(self.worker, backup['name'], backup['sha256'])
        core.prepare(self.config)
        self.link(self.home, event)
        self.assertEqual(self.view(user)['experience'], 125)

    def test_two_confirmations(self):
        info = dict(match_id=uid(),first=dict(installation=self.home,player='11'),
                    second=dict(installation=self.peer,player='22'), winner='p1',
                    reason='completed',a=2,b=1,f1=2,f2=4,seconds=60)
        self.send('friend-result', side=1, **info)
        self.assertEqual(self.view(self.p)['experience'], 0)
        for side in (2,1,2):
            self.send('friend-result', side=side, **info)
        self.assertEqual(self.view(self.p)['experience'], 125)
        self.assertGreater(self.view(self.q)['experience'], 0)
        self.assertEqual(self.send('history',id=self.p['profile'])[0]['status'],'agreed')

    def test_anchor_and_keg(self):
        user = bind('1','1',nickname='Old')
        user['profile'] = self.link(self.home,user)['profile']
        response = self.link(self.home,packet(user))['result']
        snap = response['snapshot']
        op = packet(user, 'open', request=uid(), base=snap['head'][0])
        first = self.link(self.home,op)
        self.assertEqual(first,self.link(self.home,op))
        self.assertEqual(self.view(user)['kegs'],2)
        # A v1 snapshot cannot replace an opted-in account even with a current base.
        current = self.link(self.home,packet(user))['result']['snapshot']
        with self.assertRaises((ValueError,core.sqlite3.IntegrityError)):
            self.link(self.home,dict(player='1',op='publish',profile=user['profile'],base=current['head'],
                                     data=snap['data'], digest=snap['head'][1]))
        self.assertEqual(self.view(user)['kegs'],2)


def installed(api, one, two):
    """Existing enrollment across 0.2.9 -> 0.2.10. Verify the panel's own queries."""
    import json
    def result(*args):
        return json.loads(api.run(*args))['result']
    def connect(client, account):
        api.admin('sync-on',client.identity)
        config = bind(client.player,account)
        config['profile'] = client.request('profile',**config)['profile']
        return config

    x = connect(one,'401')
    first = one.request('profile',**packet(x))['result']
    cmd = packet(x, events=[victory(first)])
    one.request('profile',**cmd)
    y = connect(one,'402')
    assert result('profile-view',y['profile'])['experience']==0
    assert result('profile-view',x['profile'])['experience']==125
    z = connect(two,'403')
    one.request(player='402',activity='menu')
    pair = two.request(player='403',activity='menu')['pair']
    details = dict(pair=pair,match_id=uid(),p1='402',p2='403',winner='p1',reason='completed',
                   a=2,b=1,f1=2,f2=4,seconds=65)
    one.request('result',player='402',**details)
    assert result('profile-view',y['profile'])['experience']==0
    two.request('result',player='403',**details)
    assert result('profile-view',y['profile'])['experience']==125
    assert result('profile-view',z['profile'])['experience']>0
    api.admin('disable')
    saved = result('backup')
    result('restore-all',saved['name'],saved['sha256'],'--confirm')
    api.admin('enable',one.address)
    again = connect(one,'401')
    assert again==x
    one.request('profile',**cmd)
    view = result('profile-view',x['profile'])
    assert view['experience']==125 and view['w4'] and view['crowns']==2 and len(view['tasks'])==3
    assert result('profile-view',y['profile'])['experience']==125
    for client in (one,two):
        api.admin('sync-off',client.identity)
    print('PASS W4 on installed service, same pairing, multiple profiles, Friend, panel and full restore',flush=True)


if __name__ == '__main__':
    unittest.main()
