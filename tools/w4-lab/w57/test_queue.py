"""Both staged clients, real 0.2.21 worker, disposable profile and queues only."""
import json,os,sys,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'w554'))
import test_journey as j
import catchup, diagnostic_export as diag, w473_daily
class Test(unittest.TestCase):
    setUp=j.Journey.setUp
    close=j.Journey.close
    create=j.Journey.create
    connect=j.Journey.connect
    send=j.Journey.send
    transport=j.Journey.transport
    def queue(self,*arg):
        return j.menu.command(self.root,'outbox',*arg)
    def test_solo_no_automatic_transfer(self):
        uid=str(self.uid)
        with patch.object(j.m,'vault',side_effect=AssertionError) as read:
            self.assertEqual(self.queue()['panel'],uid)
            self.assertEqual(self.queue(uid)['mode'],'solo')
            read.assert_not_called()
        if hasattr(j.local,'is_keg_test'):
            j.menu.command(self.root,'keg-visual')
            self.assertEqual(self.queue()['panel'],'')
    def test_offline(self):
        c=self.connect()
        uid=str(self.uid)
        self.assertEqual(self.queue()['panel'],uid)
        cache=j.runtime.Cached(self.root,self.uid,self.config)
        pilot=j.runtime.Pilot(cache)
        folder=self.root/f'Profiles/History/ByProfile/{uid}'
        folder.mkdir(parents=True,exist_ok=True)
        for seed,rounds in [(101,['P1','P1']),(102,['P2','P1','P2'])]:
            start=j.m.now()
            name=start.strftime('%Y%m%d-%H%M%S-')+str(seed)+'.json'
            row=dict(kind='casual',file=name,schema=1,profile_id=self.uid,started=start.isoformat(),
                human='P1',ai='P2',winner=rounds[-1],seed=seed,end_reason='Normal',round_winners=rounds)
            (folder/name).write_text(json.dumps(row))
            stamp=j.m.now().timestamp()
            os.utime(folder/name,(stamp,stamp))
            pilot.poll()
            v=cache.device.view(j.m.now())
            self.assertEqual(v['pending'],seed-100)
            self.assertEqual(len(w473_daily.assignments(self.uid,v)),3)
            for goal in v['goals']:
                self.assertEqual(goal['progress'],1 if goal['kind']=='win' else seed-100)
        self.assertEqual(v['preview_xp'],175)
        self.assertEqual(v['preview_crowns'],3)
        self.assertEqual(self.queue()['matches'],2)
        self.assertEqual(self.queue(str(self.uid+1))['result'],'changed')
        report=self.root/'test.zip'
        diag.export(self.root,'Windows','0.3.3-test.63',report)
        with zipfile.ZipFile(report) as z:
            info=json.loads(z.read('manifest.json'))['offline_queue']
            self.assertEqual(info['matches'],2)
            self.assertEqual(set(info),{'mode','matches','commands','goals','complete','conflicts','reserve'})
            self.assertNotIn(uid,json.dumps(info))
        real=j.m.Session
        def transport(config,route,body):
            reply=self.transport(config,route,body)
            if self.fail=='drop' and body['action']=='sync':
                raise OSError('lost acknowledgement')
            return reply
        with patch.object(j.m,'Session',side_effect=lambda *a: real(*a,transport=transport)),patch.object(j.m,'vault',return_value=json.dumps(self.config).encode()):
            self.fail='drop'
            q=self.queue(uid)
            self.assertEqual(q['result'],'retry')
            self.assertEqual(self.queue()['matches'],2)
            self.fail=None
            self.assertEqual(self.queue(uid)['result'],'sent')
            self.assertEqual(self.queue(uid)['result'],'empty')
        self.assertEqual(self.queue()['matches'],0)
        final=c.device.view(j.m.now())
        self.assertEqual(final['data']['experience'],175)
        self.assertEqual(final['preview_crowns'],3)
        self.assertEqual(final['goals'],v['goals'])
        self.assertFalse(final['conflicts'])
if __name__=='__main__':unittest.main(argv=[sys.argv[0]],verbosity=2)
