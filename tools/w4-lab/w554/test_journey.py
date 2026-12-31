"""Launch staged W4 client against a separate, disposable server worker."""
from pathlib import Path
from datetime import datetime, timezone, timedelta
from uuid import uuid4
import json
import sys
import os
import tempfile
import subprocess
import unittest


def worker():
    sys.path.insert(0,str(Path(sys.argv[2]).resolve()/'tools/reborn-server/windows'))
    from test_progress import Integration
    unit=Integration()
    try:
        unit.setUp()
        print(unit.home,flush=True)
        for line in sys.stdin:
            op,body=json.loads(line)
            if op=='create':
                v=unit.send('profile-create',installation_id=unit.home,**body)
            elif op=='view':
                v=unit.send('profile-view',id=body)
            else:
                v=unit.link(unit.home,body)
            print(json.dumps(v),flush=True)
    finally:
        unit.doCleanups()


if sys.argv[1]=='worker':
    worker()
    sys.exit(0)

tools=Path(sys.argv[1]).resolve()/'tools'
server=Path(sys.argv[2]).resolve()
sys.path[:0]=[str(tools),str(tools/'w45'),str(tools/'lan-core')]
import w44_profiles as menu
import multi_client as m
import first_local as local
import w46_runtime as runtime
import reports
import delivery


class Journey(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        (self.root/'Profiles/ServerData').mkdir(parents=True)
        self.cat=menu.command(self.root,'list')
        self.assertEqual(len(self.cat['decks']),78)
        self.create('Новичок',-1)
        self.service=subprocess.Popen([sys.executable,'-I','-B',__file__,'worker',str(server)],
            text=True,stdin=subprocess.PIPE,stdout=subprocess.PIPE)
        self.addCleanup(self.close)
        self.config=dict(installation=self.service.stdout.readline().strip(),pin='a'*64,player='1')
        self.fail=None

    def close(self):
        self.service.stdin.close()
        self.assertEqual(self.service.wait(8),0)
        self.service.stdout.close()

    def create(self,name,index):
        reply=menu.command(self.root,'begin',self.cat['catalog'],self.cat['decks'][index]['key'],name)
        self.assertTrue(reply['saved'] and not reply['refresh'])
        self.uid=m.active(self.root)

    def send(self,op,data):
        print(json.dumps([op,data]),file=self.service.stdin,flush=True)
        return json.loads(self.service.stdout.readline())

    def transport(self,config,route,body):
        self.assertEqual(route,'profile')
        stage=body['args'].get('transfer')
        if self.fail=='before' and stage=='commit':
            raise OSError('link unavailable')
        answer=self.send('profile',dict(body,player=config['player']))
        if self.fail=='after' and stage=='commit':
            raise OSError('acknowledgement lost')
        return answer

    def connect(self):
        c=m.Session(self.root,self.config,self.uid,transport=self.transport)
        self.assertFalse(c.sync()['conflicts'])
        return c

    def play(self):
        game=local.LocalGame(self.root,self.uid)
        game.sync()
        data=game.device.view(m.now())
        self.assertEqual(len(data['goals']),3)
        self.assertEqual(data['data']['level'],1)
        folder=self.root/f'Profiles/History/ByProfile/{self.uid}'
        folder.mkdir(parents=True,exist_ok=True)
        start=m.now()
        key=start.strftime('%Y%m%d-%H%M%S-123.json')
        record=dict(kind='casual',file=key,schema=1,profile_id=self.uid,started=start.isoformat(),
                    human='P2',ai='P1',winner='P2',seed=123,end_reason='completed',round_winners=['P1','P2','P2'])
        (folder/key).write_text(json.dumps(record))
        stamp=m.now().timestamp()
        os.utime(folder/key,(stamp,stamp))
        reports.after_session(folder,self.uid)
        reports.after_session(folder,self.uid)
        self.assertEqual(game.device.view(m.now())['data']['experience'],125)
        return game

    def test_primary_enrollment(self):
        player=self.uid
        self.config['player']=str(player)
        anchor=self.send('create',dict(local_id=player,nickname='Новичок'))
        game=self.play()
        pack=game.execute('open')
        game.execute('choose',opening=pack['opening'],index=1)
        view=game.device.view(m.now())
        game.device.replace(next(q['id'] for q in view['goals'] if q['progress'] < q['target']),at=m.now())
        game.sync()
        data=game.device.view(m.now())['data']
        deck=data['decks'][0]
        game.device.edit(deck['id'],'Личная колода',[r['id'] for r in deck['user_cards']],at=m.now())
        game.sync()
        snapshot=game.device.view(m.now())
        session=self.connect()
        self.assertEqual(session.owner[2],anchor['id'])
        self.assertEqual(session.device.view(m.now())['data'],snapshot['data'])
        self.assertEqual(session.device.view(m.now())['goals'],snapshot['goals'])
        self.assertEqual(self.connect().device.view(m.now())['preview_crowns'],2)
        self.assertFalse(local.pending(self.root,player))
        self.assertEqual(len(list((self.root/'Backups/FirstSync').glob('*/*/*.sqlite3'))),1)

    def test_secondary_lost_reply(self):
        game=self.play()
        pack=game.execute('open')
        self.fail='after'
        with self.assertRaises(OSError): self.connect()
        with self.assertRaises(ValueError): local.LocalGame(self.root,self.uid)
        self.fail=None
        session=self.connect()
        self.assertEqual(session.call('pending')['opening'],pack)
        session.execute('choose',opening=pack['opening'],index=2)
        self.assertIsNone(self.connect().call('pending')['opening'])
        self.assertEqual(session.device.view(m.now())['data']['experience'],125)

    def test_cancel(self):
        game=self.play()
        self.fail='before'
        with self.assertRaises(OSError): self.connect()
        self.fail=None
        self.assertIsNone(local.handoff(self.root,self.uid,self.config,self.transport,cancel=True))
        local.LocalGame(self.root,self.uid).sync()
        self.assertEqual(self.connect().device.view(m.now())['data']['experience'],125)

    def test_conflict(self):
        game=self.play()
        self.send('create',dict(local_id=self.uid,nickname='Existing'))
        with self.assertRaises(ValueError): self.connect()
        local.LocalGame(self.root,self.uid).sync()
        self.assertEqual(game.account.read()['data']['experience'],125)


unittest.main(argv=[sys.argv[0]],verbosity=2)
