"""Exercise the actual staged W4 HTTP adapter and a separate server process."""
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch
import json
import os
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'w554'))
import test_journey as journey
from test_journey import local, m, runtime
import appearance


class Cosmetics(journey.Journey):
    def test_appearance(self):
        serve, boot = self.backend_fixture()
        account = f'/users/{self.uid}'
        login = dict(id=self.uid, username='Новичок')
        url = account+'/items'
        scope = boot()
        self.assertEqual(len(scope['VANITY_ITEMS']), 255)
        catalog = {v['id']:v['category'] for v in scope['VANITY_ITEMS']}
        self.assertTrue(all(catalog.get(i)==category for i,category in appearance.CATEGORIES.items()))

        def wardrobe(req, equipped):
            result = req('GET',url+'?_version=14')
            rows = result['items']
            self.assertEqual(len(rows), result['total_count'])
            owned = [r for r in rows if r['item_definition']['item_template']['category'] in appearance.START]
            self.assertCountEqual([v['id'] for v in owned], [40008,40001,40002,39999,30000,29999,20000])
            self.assertCountEqual([v['id'] for v in owned if v['state']=='Equipped'], equipped)
            self.assertCountEqual([v['id'] for v in req('GET',account)['equipped_items']],equipped)
            return [r['id'] for r in rows if r['item_definition']['id']==1]

        with serve(scope['GwentHandler']) as req:
            req('POST','/login',login)
            self.assertEqual(wardrobe(req,[40008,39999,29999]),[1001,1002,1003])
            for item in (40110,30100,20100,20007,99999):
                req('PUT',url+'/'+str(item),dict(state='Equipped'),409)
            req('PUT','/users/1/items/40001',dict(state='Equipped'),409)
            req('PUT',url+'/40001',dict(state='Owned'),409)
            req('PUT',url+'/40001',dict(state='Seen'))
            self.assertEqual(wardrobe(req,[40008,39999,29999]),[1001,1002,1003])
            before=local.LocalGame(self.root,self.uid).account.read()
            for item in (40001,30000,20000,20000):
                reply=req('PUT',url+'/'+str(item)+'?_version=14',dict(state='Equipped'))
                self.assertEqual(reply['id'],item)
                self.assertEqual(reply['item_definition']['item_template']['category'],catalog[item])
            self.assertEqual(wardrobe(req,[40001,30000,20000]),[1001,1002,1003])
            after=local.LocalGame(self.root,self.uid).account.read()
            self.assertEqual(after['revision'],before['revision']+3)
            for key in ('data','crowns','calendar','opening'):
                self.assertEqual(after[key],before[key])
        with serve(boot()['GwentHandler']) as req:
            req('POST','/login',login)
            self.assertEqual(wardrobe(req,[40001,30000,20000]),[1001,1002,1003])
            pack=req('POST',url+'/1001/consumption',{})
            req('PUT',url+'/40002',dict(state='Equipped'))
            req('POST',account+'/card_packs/'+str(pack['user_card_pack_id'])+'/choice',
                dict(chosen_card_index=1))
            self.assertEqual(len(wardrobe(req,[40002,30000,20000])),2)
        session=self.connect()
        def prefs(client):
            return client.device.view(m.now())['collection48']['appearance']
        self.assertEqual(prefs(session),dict(Avatar=40002, Border=30000, Title=20000))
        cached=runtime.Cached(self.root,self.uid,self.config)
        runtime.Pilot(cached).update_collection(dict(kind='equip',value=40008))
        self.assertEqual(prefs(self.connect()),dict(Avatar=40008,Border=30000,Title=20000))
        with self.assertRaises(ValueError):
            session.device.manage(dict(kind='equip',value=40110),at=m.now())
        at=m.now()
        from w4_client import ZONE
        import quests, rewards
        forged=dict(id=str(uuid4()),action='manage',at=quests.stamp(at),
                    day=rewards.game_day(at,ZONE),update=dict(kind='equip',value=40110))
        self.assertEqual(session.call('sync',events=[forged])['responses'][0]['status'],'conflict')
        self.assertEqual(prefs(self.connect())['Avatar'],40008)
        self.create('Другой',0)
        another=local.LocalGame(self.root,self.uid)
        another.sync()
        self.assertEqual(appearance.selected(another.device.view(m.now())['collection48']),appearance.DEFAULT)

    def test_connected_and_public(self):
        serve,boot = self.backend_fixture()
        session = self.connect()
        account = f'/users/{self.uid}'
        # Friend revision is served by the launcher before requests reach DeviceLink.
        identity = dict(self.config, player=str(self.uid))
        bridge = runtime.w471_view.Results(dict(identity, w4=session.owner[2]),
            lambda body: (200, self.transport(self.config, 'profile', body)))
        def loopback(config,route,body):
            code, result = bridge(body)
            self.assertEqual(code,200)
            return result
        real_install = runtime.install
        def attach(scope,root,config=None):
            with patch.object(runtime,'loopback',return_value=loopback):
                return real_install(scope,root,config or identity)
        with patch.object(runtime,'install',attach), patch.dict(os.environ,REBORN_MAC_W4_IDENTITY=json.dumps(identity)):
            scope = boot()
            class Public(scope['GwentHandler']):
                def do_GET(handler):
                    if handler.path.endswith('/public'):
                        handler.headers.replace_header("Host","inventory")
                    super().do_GET()
            with serve(Public) as req:
                req('POST','/login',dict(id=self.uid,username='Новичок'))
                req('PUT',account+'/items/40001',dict(state='Equipped'))
                self.assertCountEqual([v['id'] for v in req('GET',account+'/public')['equipped']],
                                      [40001,39999,29999])
            with serve(boot()['GwentHandler']) as req:
                self.assertCountEqual([v['id'] for v in req('GET',account)['equipped_items']],
                                      [40001,39999,29999])

    def test_preserve_native_selection(self):
        serve,boot = self.backend_fixture()
        with local.connect(local.database(self.root,'offline')) as db,db:
            data=json.loads(db.execute('SELECT data FROM users WHERE id=?',(self.uid,)).fetchone()[0])
            data['equipped_vanity']=[dict(id=40110,category='Avatar'),dict(id=99999,category='Title')]
            db.execute('UPDATE users SET data=? WHERE id=?',(json.dumps(data),self.uid))
        account = f'/users/{self.uid}'
        with serve(boot()['GwentHandler']) as req:
            req('POST','/login',dict(id=self.uid,username='Новичок'))
            self.assertCountEqual([v['id'] for v in req('GET',account)['equipped_items']],
                                  [40110,39999,29999])
            req('PUT',account+'/items/40111',dict(state='Equipped'),409)
            req('PUT',account+'/items/40002',dict(state='Equipped'))
        with serve(boot()['GwentHandler']) as req:
            self.assertCountEqual([v['id'] for v in req('GET',account)['equipped_items']],
                                  [40002,39999,29999])

    def test_unmanaged_profile(self):
        serve,boot = self.backend_fixture()
        journey.menu.command(self.root,'create',self.cat['catalog'],self.cat['decks'][0]['key'],'Песочница')
        uid=m.active(self.root)
        self.assertNotEqual(uid,self.uid)
        with serve(boot()['GwentHandler']) as req:
            req('POST','/login',dict(id=uid,username='Песочница'))
            rows=req('GET',f'/users/{uid}/items')['items']
            self.assertEqual(len([v for v in rows if v['item_definition']['item_template']['category']
                                  in appearance.START]),255)

    def test_server_without_feature(self):
        game = local.LocalGame(self.root,self.uid)
        game.sync()
        runtime.Pilot(game).update_collection(dict(kind='equip',value=40001))
        def old(config,route,body):
            self.assertEqual(body['args']['transfer'],'check')
            reply=self.transport(config,route,body)
            reply.pop('appearance_v1',None)
            return reply
        with self.assertRaises(ValueError):
            local.handoff(self.root,self.uid,self.config,old)
        self.assertIsNone(local.details(game.account,self.uid)[1])
        self.assertEqual(self.connect().device.view(m.now())['collection48']['appearance']['Avatar'],40001)


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]], verbosity=2)
