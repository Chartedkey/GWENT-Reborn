"""Exercise the real profile command in a fresh interpreter, as on Windows."""
import sys, subprocess, json, sqlite3, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'w562'))
from test_keg import j
import diagnostic_export as diag

class Probe(unittest.TestCase):
    setUp=j.Journey.setUp
    close=j.Journey.close
    create=j.Journey.create

    def status(self):
        script=Path(sys.argv[1]).resolve()/'tools/unified_profiles.py'
        return json.loads(subprocess.check_output([sys.executable,'-B',str(script),
                          '--root',str(self.root),'w44','outbox']))
    def test_existing_profile_and_restart(self):
        self.assertNotIn('gold',self.status())
        j.menu.command(self.root,'keg-test')
        self.assertNotIn('gold',self.status())
        j.menu.command(self.root,'keg-visual')
        old=j.m.active(self.root)
        # Reproduce the test.62 schema on a disposable account.
        path=j.local.path_for(self.root,old)
        db=sqlite3.connect(path)
        with db: db.execute('DROP TABLE w565_preview')
        db.close()
        self.assertNotIn('gold',self.status())
        old_account=j.local.LocalGame(self.root,old).account
        saved=old_account.read()
        j.menu.command(self.root,'keg-visual')
        uid=j.m.active(self.root)
        self.assertNotEqual(uid,old)
        state=self.status()
        self.assertEqual((state['mode'],state['panel'],state['gold'],state['result']),('other','',str(uid),'read'))
        self.assertEqual(self.status(),state)
        self.assertNotIn('gold',j.menu.command(self.root,'outbox',str(uid)))
        self.assertEqual(old_account.read(),saved)
        self.assertEqual(j.local.LocalGame(self.root,uid).account.read()['data']['inventory'],{'1':3,'900001':1})
        self.create('OtherPlayer',2)
        self.assertNotIn('gold',self.status())
        j.menu.command(self.root,'keg-visual')
        self.assertEqual(self.status(),state)
        db=sqlite3.connect(j.local.path_for(self.root,uid))
        with db: db.execute('UPDATE w565_preview SET player=?',(old,))
        db.close()
        self.assertNotIn('gold',self.status())
    def test_diagnostics(self):
        entry=r"Melon Assembly loaded: '.\Mods\RebornKegGold.dll'"
        self.assertEqual(diag.keg_event(entry,'melonloader'),'event=keg visual=loaded')
        self.assertIsNone(diag.keg_event(entry+' private','melonloader'))
        for step in ('attached','gate_denied','target_busy','source_invalid','attach_failed','opening','caption','no_shop'):
            raw='[KegVisual] '+step
            self.assertEqual(diag.keg_event(raw,'runtime'),'event=keg visual='+step)
            self.assertIsNone(diag.keg_event(raw+' private','runtime'))
if __name__=='__main__':unittest.main(argv=[sys.argv[0]],verbosity=2)
