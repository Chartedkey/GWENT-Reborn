"""W5.6.2: disposable Windows staging, real loopback handler and no trusted device required."""
import asyncio
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'w554'))
import test_journey as j


class KegTest(unittest.TestCase):
    setUp = j.Journey.setUp
    close = j.Journey.close
    create = j.Journey.create
    backend_fixture = j.Journey.backend_fixture

    def select(self):
        reply = j.menu.command(self.root,'keg-test')
        self.assertTrue(reply['saved'] and not reply['refresh'])
        uid = j.m.active(self.root)
        self.assertTrue(j.local.is_keg_test(self.root,uid))
        self.assertEqual(j.m.resume_target(self.root)['mode'],'local')
        return uid, reply['name']

    def test_isolation(self):
        main = self.uid
        self.create('KegTest',0)
        existing = self.uid
        with self.assertRaises(ValueError):
            j.menu.command(self.root,'keg-test',str(existing))
        uid, name = self.select()
        self.assertNotIn(uid,[main,existing])
        self.assertEqual(name,'KegTest2')
        self.assertEqual((uid,name),self.select())
        test = j.local.LocalGame(self.root,uid)
        self.assertEqual(test.account.read()['data']['inventory'],{'1':3,'900001':1})
        network = Mock(side_effect=AssertionError('unexpected network'))
        with self.assertRaises(ValueError):
            j.local.handoff(self.root,uid,self.config,network)
        with self.assertRaises(ValueError):
            test.account.transfer(str(uuid4()))
        network.assert_not_called()
        import linked
        with patch.object(linked,'request',network), patch.object(linked,'vault',network):
            for invitation in ('', 'RS1 127.0.0.1 ' + 'a'*64 + ' ' + 'b'*64):
                data=dict(player=str(uid),invitation=invitation,nickname=name)
                with self.assertRaisesRegex(ValueError,'KegTest'):
                    asyncio.run(linked.enroll(self.root/'Settings/LAN',data,network))
            with self.assertRaisesRegex(ValueError,'KegTest'):
                j.menu.command(self.root,'sync',str(uid))
        network.assert_not_called()
        self.assertFalse((self.root/'Settings/LAN/Device.v1').exists())
        for other in (existing,main):
            self.assertFalse(j.local.is_keg_test(self.root,other))
            regular = j.local.solo.Local(j.local.path_for(self.root,other))
            self.assertEqual(regular.read()['data']['inventory'],{'1':3})
        self.create('AfterTest',2)
        rows=j.menu.command(self.root,'list')['profiles']
        target,=[p for p in rows if p['kegTest']]
        self.assertEqual(target['id'],uid)
        j.menu.command(self.root,'remove',str(uid),target['token'])
        archived,=j.menu.command(self.root,'list')['archives']
        j.menu.command(self.root,'restore',str(uid),archived['token'])
        self.assertEqual((uid,name),self.select())
        self.assertEqual(test.account.read()['data']['inventory'],{'1':3,'900001':1})

    def test_open_restart_choose(self):
        main=j.local.LocalGame(self.root,self.uid).account
        initial=main.read()
        uid,name=self.select()
        serve,boot=self.backend_fixture()
        account=f'/users/{uid}'
        login=dict(id=uid,username=name)
        def kegs(req):
            return [x for x in req('GET',account+'/items')['items']
                    if x['item_definition']['item_template']['category']=='CardPack']
        with serve(boot()['GwentHandler']) as req:
            req('POST','/login',login)
            before=req('GET',account+'/cards')['total_count']
            stock=kegs(req)
            self.assertEqual([x['id'] for x in stock],[uid+3000000000,1001,1002,1003])
            self.assertTrue(all(x['item_definition']['id']==1 for x in stock))
            self.assertEqual(kegs(req),stock)
            path=account+'/items/'+str(stock[0]['id'])+'/consumption'
            consumed=req('POST',path,{})
            self.assertEqual(req('POST',path,{}),consumed)
            pack=account+'/card_packs/'+str(consumed['user_card_pack_id'])
            original=req('GET',pack)
            fixed=original['non_choosable_card_definitions']
            choices=original['choosable_card_definitions']
            self.assertEqual((len(fixed),len(choices)),(4,3))
            self.assertTrue(all(c['id']%100==1 for c in fixed+choices))
        self.assertEqual(self.select(),(uid,name))
        with serve(boot()['GwentHandler']) as req:
            req('POST','/login',login)
            stock=kegs(req)
            self.assertEqual(len(stock),4)
            pending,=[x for x in stock if x['state']=='Opened']
            resumed,=req('GET',account+'/card_packs?user_item_id='+str(pending['id']))['items']
            for field in ('id','choosable_card_definitions','non_choosable_card_definitions'):
                self.assertEqual(original[field],resumed[field])
            req('POST',pack+'/choice',dict(chosen_card_index=3),409)
            cards=req('POST',pack+'/choice',dict(chosen_card_index=2))['items']
            self.assertEqual([c['card_definition']['id'] for c in cards],[c['id'] for c in fixed+[choices[2]]])
            self.assertTrue(all(c['card_definition']['premium'] for c in cards))
            self.assertEqual(req('GET',account+'/cards')['total_count'],before+5)
            req('POST',pack+'/choice',dict(chosen_card_index=2),409)
            req('POST',path,{},409)
            self.assertEqual([x['id'] for x in kegs(req)],[1001,1002,1003])
            ordinary=req('POST',account+'/items/1001/consumption',{})
            req('POST',account+'/card_packs/'+str(ordinary['user_card_pack_id'])+'/choice',dict(chosen_card_index=0))
        self.assertEqual(self.select(),(uid,name))
        data=j.local.LocalGame(self.root,uid).account.read()['data']
        self.assertEqual(data['inventory'],{'1':2,'900001':0})
        self.assertEqual(len(data['cards']),before+10)
        self.assertEqual(main.read(),initial)


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]],verbosity=2)
