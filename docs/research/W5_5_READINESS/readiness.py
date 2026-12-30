"""Run from a disposable checkout of server-win-v0.2.18. Synthetic accounts only."""
import os, sys, unittest, subprocess
from pathlib import Path
from datetime import datetime
w = Path(__file__).resolve().parent / "tools/reborn-server/windows"
sys.path[:0]=[str(x) for x in (w,w/"w4",w.parent,w.parent.parent)]
import test_progress as base
from test_progress import core, packet, uid, victory
import economy

class Readiness(base.Integration):
    def sync(self,*events):
        return self.link(self.home,packet(self.p,events=list(events)))['result']
    def cmd(self,action,**kw):
        return packet(self.p,action,request=uid(),base=self.sync()['snapshot']['head'][0],**kw)
    def op(self,command):
        return self.link(self.home,command)['result']
    def restart(self):
        core.prepare(self.config)
        self.worker=core.Core(self.config)
    def restore(self,b):
        back=core.recovery.replace(self.worker,b['name'],b['sha256'])
        self.restart()
        return back
    def test_w55_pending_and_second_player(self):
        initial=self.sync()
        other=self.link(self.peer,packet(self.q))['result']
        op=self.cmd('open')
        opened=self.op(op)['receipt']
        self.restart()
        self.assertEqual(opened,self.op(op)['receipt'])
        event=victory(initial)
        at_save=self.sync(event)
        self.assertEqual(self.view(self.p)['experience'],125)
        self.assertEqual(self.view(self.p)['kegs'],2)
        b=self.send('backup')
        self.link(self.peer,packet(self.q,events=[victory(other)]))
        choose=self.cmd('choose',opening=opened['opening'],index=1)
        self.assertEqual('committed',self.op(choose)['status'])
        latest=self.sync()['snapshot']
        self.assertEqual(len(latest['data']['cards']),len(initial['snapshot']['data']['cards'])+5)
        safety=self.restore(b)
        self.assertEqual(self.view(self.q)['experience'],0)
        self.assertEqual(self.sync(event)['snapshot'],at_save['snapshot'])
        self.assertEqual(self.op(packet(self.p,'pending'))['opening'],opened)
        once=self.op(choose)
        self.assertEqual(self.op(choose),once)
        self.assertEqual(self.op(self.cmd('choose',opening=opened['opening'],index=1))['status'],'rejected')
        self.assertEqual(self.sync()['snapshot'],latest)
        self.restore(safety)
        self.assertEqual(self.view(self.q)['experience'],125)
        self.assertEqual(self.sync()['snapshot'],latest)
    def test_w55_automatic_and_damage(self):
        self.sync()
        self.worker.daily(datetime(2026,1,1,23,59))
        self.worker.daily(datetime(2026,1,1,23,59))
        items=self.worker.inventory(self.worker.cycle.local)['items']
        self.assertEqual(len(items),1)
        first=items[0]
        self.assertTrue(first['valid'])
        self.sync(victory(self.sync()))
        old=self.sync()['snapshot']
        target=self.worker.cycle.local/first['name']/core.DATABASE
        target.write_bytes(b'broken test copy')
        with self.assertRaises((ValueError, OSError,core.sqlite3.Error)):
            self.restore(first)
        self.assertEqual(self.sync()['snapshot'],old)
        self.worker.daily(datetime(2026,1,2,23,59))
        self.assertTrue(any(x['valid'] for x in self.worker.inventory(self.worker.cycle.local)['items']))
    def test_w55_casual_to_purchase(self):
        start=self.sync()
        matches=[victory(start) for _ in range(6)]
        result=self.sync(*matches)
        data=result['snapshot']['data']
        self.assertEqual((data['level'],data['experience'],data['inventory']['1']),(2,750,4))
        self.assertEqual(self.view(self.p)['crowns'],12)
        gold=lambda r: next(x['amount'] for x in r['snapshot']['data']['currencies'] if x['currency']['name']=='Gold')
        self.assertGreaterEqual(gold(result),240)
        self.assertEqual(self.sync(*matches)['snapshot'],result['snapshot'])
        buy=self.cmd('buy')
        first=self.op(buy)
        self.assertEqual(first['status'],'committed')
        self.restart()
        self.assertEqual(self.op(buy),first)
        stale=dict(buy,args=dict(buy['args'],request=uid()))
        self.assertEqual(self.op(stale)['status'],'rejected')
        after=self.sync()
        self.assertEqual(gold(after),gold(result)-100)
        self.assertEqual(after['snapshot']['data']['inventory']['1'],5)
        self.assertEqual(self.view(self.q)['kegs'],3)
    def test_w55_crash(self):
        before=self.sync()['snapshot']
        op=self.cmd('open')
        # Separate process. Terminate after the ledger and snapshot writes but before commit.
        import json
        probe="""import os,sys,json
from pathlib import Path
sys.path[:0]=json.loads(sys.argv[1])
import core,economy
orig=economy._record
def stop(*args,**kwargs):
    orig(*args,**kwargs)
    os._exit(73)
economy._record=stop
worker=core.Core(core.Config(Path(sys.argv[2])))
worker.command(json.loads(sys.stdin.read()))
"""
        msg=dict(version=1,action="profile-sync",args=dict(installation=self.home,player=op['player'],body=op))
        status=subprocess.run([sys.executable,'-B','-c',probe,json.dumps(sys.path),str(self.config.state)],
                              input=json.dumps(msg),text=True,timeout=20)
        self.assertEqual(status.returncode,73)
        self.restart()
        self.assertEqual(self.sync()['snapshot'],before)
        self.assertIsNone(self.op(packet(self.p,'pending'))['opening'])
        first=self.op(op)
        self.assertEqual(first["status"],"committed")
        self.restart()
        self.assertEqual(self.op(op),first)
        self.assertEqual(self.view(self.p)['kegs'],2)
    def test_w55_rollback_batch(self):
        first=self.sync()
        win=victory(first)
        bad=dict(win,score=[1,2],winner='p2')
        with self.assertRaises(ValueError):
            self.sync(win,bad)
        self.assertEqual(self.sync()['snapshot'],first['snapshot'])
        self.sync(win,win)
        self.restart()
        self.sync(win)
        self.assertEqual(self.view(self.p)['experience'],125)
        self.assertEqual(self.view(self.p)['crowns'],2)
if __name__=="__main__":
    unittest.main(verbosity=2)
