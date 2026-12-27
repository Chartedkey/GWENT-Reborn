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

    def test_catalog_binding(self):
        import delivery
        self.assertEqual((len(w4.LEGACY), len(w4.CANDIDATES)), (10, 78))
        for i, key in enumerate(w4.CANDIDATES):
            with self.subTest(key=key):
                local = str(500 + i)
                body = bind("1", local, i, f"Starter {i}")
                args = body["args"]
                args["catalog"] = w4.LEGACY_VERSION
                if key not in w4.LEGACY:
                    with self.assertRaises(ValueError):
                        self.link(self.home, body)
                    args["catalog"] = w4.VERSION
                result = self.link(self.home, body)
                args["catalog"] = w4.VERSION
                self.assertEqual(result, self.link(self.home, body))
                user = dict(body, profile=result["profile"])
                data = self.link(self.home, packet(user))["result"]["snapshot"]["data"]
                self.assertEqual(data, w4._initial(int(local), key))
                deck, = data["decks"]
                delivery.edit(data, 1, deck["name"], [r["id"] for r in deck["user_cards"]])
        bad = bind("1", "599", 11)
        bad["args"]["digest"] = bind("1", "599", 12)["args"]["digest"]
        with self.assertRaises(ValueError):
            self.link(self.home, bad)

    def test_collection_commands(self):
        import delivery
        def sync(*events):
            return self.link(self.home, packet(self.p,events=list(events)))['result']
        def command(kind, **fields):
            at=datetime.now(timezone.utc)
            return dict(id=uid(), action='manage', at=quests.stamp(at),
                        day=rewards.game_day(at, ZONE, rewards.DEFAULT_RESET),
                        update=dict(kind=kind, **fields))
        def data():
            return sync()['snapshot']['data']
        first, = data()['decks']
        ids = [r['id'] for r in first['user_cards']]
        fields = dict(key=2, name='Вторая', active=True, faction=first['faction'],
                      instances=ids, before=delivery.roster_stamp(data()))
        invalid = command('create', **dict(fields, instances=ids[:-1]))
        self.assertEqual(sync(invalid)['responses'][0]['status'], 'conflict')
        create = command('create', **fields)
        one = sync(create)
        self.assertEqual(sync(create)['snapshot'], one['snapshot'])
        self.assertEqual(sync(command('create',**fields))['responses'][0]['status'],'conflict')
        self.assertEqual([d['is_current'] for d in data()['decks']],[False,True])
        self.assertEqual(sync(command('favourite_faction',value=first['faction']))['collection48']['favourite_faction'], first['faction'])
        sync(command('seen',ids=[ids[1]]))
        self.assertEqual(data()['cards'][1]['state'],'Seen')
        backup = self.send('backup')
        drop = command('delete',key=2,before=delivery.roster_stamp(data()))
        sync(drop)
        self.assertEqual(data()['decks'],[first])
        self.assertEqual(sync()['collection48']['last_deck'],2)
        core.recovery.replace(self.worker, backup['name'], backup['sha256'])
        core.prepare(self.config)
        self.assertEqual(len(data()['decks']),2)
        self.assertEqual(sync()['collection48']['favourite_faction'],first['faction'])
        sync(drop)
        self.assertEqual(data()['decks'],[first])
        self.assertFalse(self.link(self.peer,packet(self.q))['result']['collection48'])
        draft = dict(fields, key=3, active=False, instances=[], faction='Neutral')
        self.assertEqual(sync(command('create', **draft))['responses'][0]['status'], 'accepted')
        self.assertFalse(delivery.playable(data(), data()['decks'][1]))
        self.assertEqual(sync(command('edit', **dict(fields, key=3,
                         before=delivery.roster_stamp(data()))))['responses'][0]['status'], 'accepted')
        self.assertTrue(delivery.playable(data(), data()['decks'][1]))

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

    def test_terminal_surrender_history_and_retries(self):
        for device, account in ((self.home, self.p), (self.peer, self.q)):
            self.link(device, packet(account))
        def history(account):
            return self.send('history',id=account['profile'],mode='friend',page=1)
        def state():
            return [self.view(account) for account in (self.p, self.q)]
        before = state()
        info = dict(first=dict(installation=self.home,player='11'),
                    second=dict(installation=self.peer,player='22'),
                    reason='conceded',f1=16,f2=32,seconds=37,
                    finished_ms=int(datetime.now(timezone.utc).timestamp()*1000))
        for a,b,winner in [(0,2,'p2'),(2,0,'p1'),(1,2,'p2'),(2,1,'p1'),(0,0,'p2')]:
            game = uid()
            def send(side):
                self.send('friend-result',match_id=game,side=side,a=a,b=b,winner=winner,**info)
            send(2)
            send(2)
            self.assertEqual(history(self.p)['totals']['friend']['pending'],1)
            for side in (1,2,1):
                send(side)
            for account in (self.p,self.q):
                row, = [r for r in history(account)['items'] if r['match_id']==game]
                self.assertEqual((row['status'],row['winner'],row['reason'],row['rounds']),
                                 ('agreed',winner,'conceded',[a,b]))
                self.assertNotIn('xp',row)
        self.assertEqual(history(self.p)['totals']['friend']['losses'],3)
        self.assertEqual(history(self.q)['totals']['friend']['wins'],3)
        for a,b in [(2,2),(2,0),(2,1)]:
            with self.assertRaises(ValueError):
                self.send('friend-result',match_id=uid(),side=1,a=a,b=b,winner='p2',**info)
        self.assertEqual(history(self.q)['totals']['friend']['total'],5)
        game = uid()
        self.send('friend-result', match_id=game, side=1, a=0,b=2,winner='p2',**info)
        self.send('friend-result', match_id=game, side=2, a=1,b=2,winner='p2',**info)
        self.assertEqual(history(self.q)['totals']['friend']['conflicted'],1)
        self.assertEqual(before,state())

    def test_friend_end_and_private_receipt(self):
        from datetime import timedelta
        end = datetime.now(timezone.utc).replace(hour=0, minute=59, second=59, microsecond=0) - timedelta(days=1)
        game = uid()
        info = dict(match_id=game, first=dict(installation=self.home,player='11'),
                    second=dict(installation=self.peer,player='22'), winner='p2',
                    reason='completed', a=1,b=2,f1=2,f2=4,seconds=60, historical=True,
                    finished_ms=int(end.timestamp()*1000))
        def read(device, account):
            return self.link(device, packet(account, 'friend', game=game))['result']['receipt']
        with self.assertRaises(ValueError):
            self.send('friend-result', side=2, **dict(info, finished_ms=True))
        self.send('friend-result', side=2, **info)
        self.assertIsNone(read(self.home,self.p))
        self.send('friend-result', side=1, **dict(info, finished_ms=info['finished_ms']+3000))
        self.send('friend-result', side=2, **info)
        for device,account,xp in ((self.home,self.p,50),(self.peer,self.q,125)):
            row = read(device,account)
            self.assertEqual((row['profile'],row['credited'],row['day'],row['finished']),
                             (account['profile'],xp,(end.date()-timedelta(days=1)).isoformat(),end.isoformat()))
        self.assertIsNone(read(self.home, self.start(self.home,'1','44')))
        self.send('friend-result', side=2, **dict(info, winner='p1',a=2,b=1))
        self.assertIsNone(read(self.home,self.p))
        self.assertEqual(self.view(self.p)['experience'],50)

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

    def test_combined_history(self):
        me, other = self.p['profile'], self.q['profile']
        snapshot = self.link(self.home, packet(self.p))['result']
        event = victory(snapshot)
        batch = packet(self.p, events=[event])
        self.link(self.home, batch)
        self.link(self.home, batch)
        row, = self.send('history',id=me)
        self.assertEqual((row['mode'], row['match_id'], row['p2'], row['rounds']),
                         ('casual', event['id'], 'Бот', [2,1]))
        self.assertEqual((row['xp'], row['crowns'], row['seconds']), (125,2,None))
        self.assertNotIn('instance',row['goods'])
        self.assertEqual(self.send('history',id=other), [])
        info = dict(match_id=uid(),first=dict(installation=self.home,player='11'),
                    second=dict(installation=self.peer,player='22'), winner='p2',
                    reason='completed',a=1,b=2,f1=2,f2=4,seconds=60)
        def page(profile=me,mode='all'):
            return self.send('history',id=profile,mode=mode,page=1)
        self.send('friend-result', side=2, **info)
        pending = page()
        self.assertEqual(pending['totals']['all']['pending'],1)
        self.assertEqual(pending['totals']['all']['wins'],1)
        self.assertNotIn('xp',page(mode='friend')['items'][0])
        for side in (1,1,2):
            self.send('friend-result', side=side, **info)
        before = self.view(self.p)
        both = page()
        self.assertEqual([x['mode'] for x in both['items']], ['friend','casual'])
        self.assertEqual(page(mode='casual')['items'],[row])
        self.assertEqual(page(other)['items'][0]['xp'],125)
        self.assertEqual(page(other)['totals']['friend']['wins'],1)
        self.assertEqual(both['items'][0]['xp'],50)
        self.assertEqual((both['totals']['all']['total'],both['totals']['all']['losses']), (2,1))
        self.assertEqual((both['totals']['all']['xp'],both['totals']['all']['crowns']), (175,3))
        self.assertEqual(before,self.view(self.p))
        self.send('friend-result',side=2,**dict(info,a=2,b=1,winner='p1'))
        dispute = page()
        self.assertEqual(dispute['totals']['all']['conflicted'],1)
        self.assertEqual(dispute['totals']['all']['xp'],125)
        self.assertNotIn('winner',dispute['items'][0])
        self.assertEqual(dispute['items'][0]['xp'],50)
        self.assertEqual(before['experience'],self.view(self.p)['experience'])

    def test_history_pages(self):
        snap = self.link(self.home,packet(self.p))['result']
        events = [victory(snap) for _ in range(23)]
        events[0].update(score=[1,1],winner='draw')
        events[1].update(score=[0,1],winner='p2',reason='conceded')
        events[2].update(score=[0,0],winner='p2',reason='conceded')
        self.link(self.home, packet(self.p, events=events))
        def page(n,mode='casual'):
            return self.send('history',id=self.p['profile'],mode=mode,page=n)
        first,last = page(1),page(2)
        self.assertEqual((first['pages'],len(first['items']),len(last['items'])),(2,20,2))
        self.assertEqual(last,page(100))
        self.assertEqual(first['totals'],last['totals'])
        totals=first['totals']['casual']
        self.assertEqual((totals['draws'],totals['losses'],totals['wins']),(1,1,20))
        rows=first['items']+last['items']
        self.assertEqual({row['match_id'] for row in rows},{e['id'] for e in events if e is not events[2]})
        self.assertEqual(sum(r['xp'] for r in rows),self.view(self.p)['experience'])
        self.assertEqual(sum(r['goods'].get('Gold',0) for r in rows),self.view(self.p)['Gold'])
        self.assertEqual(page(1,'friend')['items'],[])
        for n, mode in [(1,'arena'),(1,'ranked'),(0,'all'),(False,'all')]:
            with self.assertRaises(ValueError):
                page(n,mode)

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


def seed_casual(state, account):
    """Use the installed core, including the previous release, on isolated Windows runners."""
    worker = core.Core(core.Config(state))
    player = str(account['local_id'])
    def send(body):
        return worker.command(dict(version=1,action='profile-sync',args=dict(
            installation=account['installation_id'],player=player,body=body)))
    user = bind(player,player,nickname=account['nickname'])
    user['profile'] = send(user)['profile']
    first = send(packet(user))['result']
    event = victory(first)
    send(packet(user,events=[event]))
    return event['id']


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
    connect(one,'401')
    two.request('result',player='403',**details)
    assert two.request('profile',**packet(z,'friend',game=details['match_id']))['result']['receipt']['credited']==50
    assert result('profile-view',x['profile'])['experience']==125
    connect(one,'402')
    assert result('profile-view',y['profile'])['experience']==125
    assert result('profile-view',z['profile'])['experience']>0
    casual = result('history',x['profile'],'casual','1')
    assert len(casual['items'])==1 and casual['totals']['all']['wins']==1
    assert result('history',z['profile'],'friend','1')['totals']['friend']['losses']==1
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
    assert result('history',x['profile'],'casual','1')==casual
    for client in (one,two):
        api.admin('sync-off',client.identity)
    print('PASS W4 on installed service, same pairing, multiple profiles, Friend, panel and full restore',flush=True)


if __name__ == '__main__':
    unittest.main()
