"""Run with the server-win-v0.2.18 checkout as the sole argument."""
from pathlib import Path
from datetime import datetime, timezone, timedelta
from uuid import uuid4
import json
import shutil
import sys
import tempfile
import unittest

here=Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from prepare_solo import stage
scratch=tempfile.TemporaryDirectory()
source=Path(sys.argv.pop(1)).absolute()/'tools'
tools=Path(scratch.name)/'tools'
shutil.copytree(source,tools,ignore=shutil.ignore_patterns('__pycache__','.git','*.zip','*.png'))
w=tools/'reborn-server/windows'
stage(w/'w4')
sys.path[:0]=[str(p) for p in (w,w/'w4',w.parent,tools)]
import core, store, progression, economy, delivery, quests, solo, solo_draws
from test_progress import Integration as ServerTests
from random import SystemRandom

def event(at,action,**args):
    return dict(id=str(uuid4()),at=quests.stamp(at),action=action,args=args)

class FirstDay(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        # On macOS TMPDIR may start with /var, an alias for /private/var.
        # Canonicalize only the private temporary root created by this fixture.
        self.root=Path(folder.name).resolve(strict=True)
        self.uid=12345
        self.local=solo.Local(self.root/'solo.sqlite3')
        self.at=datetime(2026,1,1,12,tzinfo=timezone.utc)
        self.local.create(self.uid,'New',progression.CANDIDATES[0],self.at)
        self.inst=str(uuid4())

    def connect(self):
        self.config=core.Config(self.root/'server')
        self.config.state.mkdir()
        core.prepare(self.config)
        self.db=self.config.database

    def send(self,raw):
        return solo.accept(self.db,self.inst,self.uid,raw,now=self.at)

    def verify(self,raw):
        before=self.local.read()
        uid=self.send(raw)
        core.prepare(self.config)
        self.assertEqual(self.send(raw),uid)
        with store.connection(self.db) as db:
            self.assertEqual(solo.state(db,(self.inst,self.uid,uid)),before)
            self.assertEqual(db.execute("SELECT count(*) FROM w4_ledger WHERE operation='starter'").fetchone()[0],1)
        return uid

    def win(self):
        self.at+=timedelta(minutes=5)
        ids=[q['id'] for q in self.local.read()['calendar'][0]['active']]
        cmd=event(self.at,'casual',score=[2,1],reason='completed',winner='p1',eligible=ids)
        answer=self.local.submit(cmd)
        self.assertEqual(answer,self.local.submit(cmd))

    def test_from_scratch(self):
        data=self.local.read()['data']
        self.assertEqual(data['inventory'],{'1':3})
        self.assertEqual(len(data['decks']),1)
        for i in range(3):
            opening=self.local.submit(event(self.at,'open'))
            self.local=solo.Local(self.local.path)
            self.local.submit(event(self.at,'choose',opening=opening['opening'],index=i))
        self.assertEqual(len(self.local.read()['data']['cards']),len(data['cards'])+15)
        for _ in range(14): self.win()
        data=self.local.read()['data']
        self.assertEqual(data['experience'],1750)
        self.assertEqual(data['level'],4)
        self.local.submit(event(self.at,'buy'))
        self.local.submit(event(self.at,'manage',update=dict(kind='seen',ids=[100001])))
        self.local.submit(event(self.at,'manage',update=dict(kind='favourite_faction',value=data['decks'][0]['faction'])))
        self.at+=timedelta(days=12)
        self.local.submit(event(self.at,'refresh'))
        self.assertEqual(len(self.local.read()['calendar']),16)
        raw=self.local.transfer(self.inst)
        self.assertEqual(raw,solo.Local(self.local.path).transfer(self.inst))
        self.connect()
        uid=self.verify(raw)
        with store.connection(self.db) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM w4_game WHERE p1=?',(uid,)).fetchone()[0],14)
        with self.assertRaises(ValueError): self.local.submit(event(self.at,'open'))

    def test_pending(self):
        opening=self.local.submit(event(self.at,'open'))
        self.win()
        self.connect()
        uid=self.verify(self.local.transfer(self.inst))
        lab=progression.Progress(self.db)
        owner=(self.inst,self.uid,uid)
        self.assertEqual(economy.pending(lab,*owner),opening)
        kwargs=dict(request=str(uuid4()),base=self.local.read()['revision'],action='choose',
                    opening=opening['opening'],index=2)
        record=economy.execute(lab,*owner,**kwargs)
        self.assertEqual(economy.execute(lab,*owner,**kwargs),record)
        self.assertIsNone(economy.pending(lab,*owner))

    def test_conflict(self):
        self.win()
        raw=self.local.transfer(self.inst)
        self.connect()
        with store.connection(self.db) as db:
            other=store.create_profile(db,self.inst,self.uid,'Old')
        with self.assertRaises(ValueError): self.send(raw)
        with store.connection(self.db) as db:
            self.assertEqual(store.get_profile(db,other['id'])['nickname'],'Old')
            self.assertEqual(db.execute("SELECT count(*) FROM w4_ledger").fetchone()[0],0)

        reply=solo.accept(self.db,self.inst,self.uid,raw,now=self.at,cancel=True)
        self.local.finalize(self.inst,raw,reply)
        self.win()
        with self.assertRaises(ValueError): self.send(raw)

    def test_lost_ack(self):
        self.win()
        self.connect()
        raw=self.local.transfer(self.inst)
        uid=self.send(raw)
        self.local=solo.Local(self.local.path)
        with self.assertRaises(ValueError): self.local.transfer(str(uuid4()))
        with self.assertRaises(ValueError): self.local.submit(event(self.at,'open'))
        self.assertEqual(self.send(self.local.transfer(self.inst)),uid)
        ack=solo.accept(self.db,self.inst,self.uid,raw,now=self.at,cancel=True)
        self.assertEqual(ack,uid)
        self.local.finalize(self.inst,raw,ack)
        self.local.finalize(self.inst,raw,ack)
        with self.assertRaises(ValueError): self.local.finalize(self.inst,raw,None)
        self.assertEqual(self.local.read()['crowns'],{'2026-01-01':2})
        self.verify(raw)

    def test_cancel_before_delivery(self):
        self.connect()
        raw=self.local.transfer(self.inst)
        reply=solo.accept(self.db,self.inst,self.uid,raw,now=self.at,cancel=True)
        self.assertIsNone(reply)
        self.local.finalize(self.inst,raw,reply)
        with self.assertRaises(ValueError): self.send(raw)
        current=self.local.transfer(self.inst)
        self.assertNotEqual(current,raw)
        with self.assertRaises(ValueError): self.local.finalize(self.inst,raw,reply)
        self.verify(current)

    def test_failed_creation(self):
        another=solo.Local(self.root/'new.db')
        with self.assertRaises(ValueError):
            another.create(self.uid,'New','bad-deck',self.at)
        self.assertFalse(another.path.exists())
        another.create(self.uid,'New',progression.CANDIDATES[-1],self.at)
        with self.assertRaises(FileExistsError):
            another.create(self.uid,'New',progression.CANDIDATES[0],self.at)
        self.assertNotEqual(another.read()['data']['decks'],self.local.read()['data']['decks'])

    def test_collection_and_quest(self):
        state=self.local.read()
        quest=state['calendar'][0]['active'][0]['id']
        self.local.submit(event(self.at,'replace',quest=quest))
        deck=state['data']['decks'][0]
        self.local.submit(event(self.at,'deck',key=deck['id'],before=deck,
            name='Моя колода',instances=[r['id'] for r in deck['user_cards']]))
        self.assertEqual(self.local.read()['data']['decks'][0]['name'],'Моя колода')
        for _ in range(14): self.win()
        for i in range(2):
            opening=self.local.submit(event(self.at,'open'))
            self.local.submit(event(self.at,'choose',opening=opening['opening'],index=i))
        current=self.local.read()['data']
        owned,copies=economy._inventory(current)
        extras=[cid for cid in owned if cid not in economy._inventory(state['data'])[0]]
        for cid in extras[:3]:
            self.local.submit(event(self.at,'mill',instance=cid))
        template=next(t for t,s in economy.CARDS.items() if s.rarity==1 and not copies.get(t*100))
        self.local.submit(event(self.at,'craft',template=template,premium=False))
        self.connect()
        self.verify(self.local.transfer(self.inst))

    def test_reject(self):
        self.win()
        raw=self.local.transfer(self.inst)
        self.connect()
        for change in (lambda p:p.update(expected='bad'),
                       lambda p:p['events'].append(p['events'][0]),
                       lambda p:p.update(balance=2),
                       lambda p:p['events'][0].update(action='open_premium'),
                       lambda p:p['seed'].update(player=777),
                       lambda p:p['events'][0].update(at='2099-12-01T10:00:00.000000+00:00')):
            payload=json.loads(raw)
            change(payload)
            with self.assertRaises(ValueError): self.send(solo.dump(payload).encode())
            with store.connection(self.db) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM profile").fetchone()[0],0)
        self.verify(raw)
        self.inst=str(uuid4())
        with self.assertRaises(ValueError): self.send(raw)
        self.assertIsInstance(solo_draws.drawing(),SystemRandom)

if __name__=="__main__":
    try: unittest.main(verbosity=2)
    finally: scratch.cleanup()
