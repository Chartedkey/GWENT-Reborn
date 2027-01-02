"""Use the same loopback fixture as W5.6.2. All databases are temporary."""
import sys,unittest,contextlib,io,zipfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'w562'))
import test_keg as prior
from test_keg import j
import diagnostic_export as diag

class Visual(prior.KegTest):
    # Re-run the W5.6.2 isolation and full opening tests with this profile.
    def select(self):
        reply=j.menu.command(self.root,'keg-visual')
        self.assertTrue(reply['saved'] and not reply['refresh'])
        uid=j.m.active(self.root)
        row,=[r for r in j.menu.command(self.root,'list')['profiles'] if r['id']==uid]
        self.assertTrue(row['kegTest'] and row['kegVisual'] and not row['linked'])
        self.assertEqual(j.m.resume_target(self.root)['mode'],'local')
        return uid,reply['name']

    def test_isolation(self):
        # The old test expects a specific display name, covered by the original suite.
        main=j.local.LocalGame(self.root,self.uid).account
        initial=main.read()
        old,_=super().select()
        prior_account=j.local.LocalGame(self.root,old).account
        old_snapshot=prior_account.read()
        self.create('KegTestGold',1)
        self.assertFalse(j.local.is_keg_test(self.root,self.uid))
        uid,name=self.select()
        self.assertEqual(name,'KegTestGold2')
        self.assertNotIn(uid,[old,self.uid])
        with self.assertRaises(ValueError):j.menu.command(self.root,'sync',str(uid))
        with self.assertRaises(ValueError):j.menu.command(self.root,'keg-visual',str(self.uid))
        self.assertEqual(super().select()[0],old)
        self.assertEqual(self.select()[0],uid)
        self.assertEqual(prior_account.read(),old_snapshot)
        self.assertEqual(main.read(),initial)
        self.assertFalse((self.root/'Settings/LAN/Device.v1').exists())

    def test_receipts_and_export(self):
        capture=io.StringIO()
        with contextlib.redirect_stdout(capture):super().test_open_restart_choose()
        raw=capture.getvalue()
        folder=self.root/'Logs/Windows'
        folder.mkdir(parents=True,exist_ok=True)
        (folder/'server.log').write_text(raw+'\n[KegTest] saved count=5 animated=5 SECRET\n')
        (folder/'game.log').write_text('[13:01:02.321] [RebornKegGold] [KegVisual] gold_fx\n[KegVisual] armed SECRET\n')
        output=self.root/'diagnostics.zip'
        diag.export(self.root,'Windows','0.3.3-test.62',output)
        with zipfile.ZipFile(output) as z:
            log='\n'.join(z.read(k).decode() for k in z.namelist() if k.endswith('.log'))
        for event in ('open_premium','pending','offer count=7 animated=7','resume','choice_rejected',
                      'saved count=5 animated=5','open_rejected','open_regular'):
            self.assertIn('event=keg action='+event,log)
        self.assertEqual(log.count('event=keg action=saved'),2)
        self.assertIn('event=keg visual=gold_fx',log)
        for forbidden in ('SECRET','/users/','KegTestGold','visual=armed'):
            self.assertNotIn(forbidden,log)
        self.assertIsNone(diag.keg_event('[KegTest] saved count=5 animated=7','server'))

    def test_bad_output(self):
        import builtins
        old=builtins.print
        def fail(*args,**kw):
            if args and str(args[0]).startswith('[KegTest]'):raise OSError('disk')
            return old(*args,**kw)
        with patch.object(builtins,'print',fail):super().test_open_restart_choose()

if __name__=='__main__':unittest.main(argv=[sys.argv[0]],verbosity=2)
