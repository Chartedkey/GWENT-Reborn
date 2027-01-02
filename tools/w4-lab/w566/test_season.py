"""Private in-process test commands exist only on the subprocess test pipe."""
import json,sys,unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

def worker():
    sys.path.insert(0,str(Path(sys.argv[2]).resolve()/'tools/reborn-server/windows'))
    from test_progress import Integration
    from service_progress import Service
    unit=Integration()
    try:
        unit.setUp()
        service=Service(unit.worker)
        print(unit.home,flush=True)
        for line in sys.stdin:
            op,body=json.loads(line)
            try:
                if op=='grant':
                    result=service.grant_season_keg(**body)
                elif op=='view':
                    result=unit.send('profile-view',id=body)
                else:
                    result=unit.link(unit.home,body)
            except ValueError:
                result='rejected'
            print(json.dumps(result),flush=True)
    finally:
        unit.doCleanups()

if sys.argv[1]=='worker':
    worker()
    sys.exit(0)

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'w554'))
import test_journey as j
import linked,backend

class Seasonal(j.Journey):
    # Only inherit fixture helpers. Run the existing journey suite separately.
    def setUp(self):
        with patch.object(j,'__file__',__file__):
            super().setUp()
        self.c=self.connect()
        self.award=dict(profile=self.c.owner[2],season=str(uuid4()),level=4,slot=str(uuid4()))
        self.path=f'/users/{self.uid}'

    def grant(self,**changes):
        return self.send('grant',dict(self.award,**changes))

    def stock(self):
        v=self.send('view',self.c.owner[2])
        return v['kegs'],v['premium_kegs']

    def test_scoped(self):
        self.assertEqual(self.stock(),(3,0))
        self.assertEqual(self.grant(level=True),'rejected')
        one=self.grant()
        self.assertEqual(one['count'],1)
        self.assertEqual(one,self.grant())
        self.grant(slot=str(uuid4()))
        self.grant(season=str(uuid4()))
        self.assertEqual(self.stock(),(3,3))
        self.create('Second',0)
        self.c=self.connect()
        self.assertEqual(self.stock(),(3,0))
        self.grant(profile=self.c.owner[2])
        self.assertEqual(self.stock(),(3,1))
        for action in ('grant_season_keg','grant_premium'):
            data=dict(op='w4.4',player='1',account=str(self.uid),profile=self.c.owner[2],action=action,args={})
            self.assertEqual(self.send('profile',data),'rejected')
            self.assertEqual(linked.w4_request(dict(w4=self.c.owner[2], player=str(self.uid)),{k:v for k,v in data.items() if k!='player'})[0],403)
        self.assertEqual(self.stock(),(3,1))

    def test_lost_reply(self):
        self.grant()
        self.c.sync()
        requests=[]
        def lost(config,route,body):
            reply=self.transport(config,route,body)
            if body['action']=='open_premium':
                requests.append(reply['result']['receipt'])
                raise OSError('lost acknowledgement')
            return reply
        self.c.transport=lost
        with self.assertRaises(OSError):self.c.execute('open_premium')
        self.c=self.connect()
        pack=self.c.call('pending')['opening']
        self.assertEqual(requests,[pack])
        self.assertEqual(self.stock(),(3,0))
        self.assertEqual(self.grant()['count'],1)
        self.assertEqual(self.grant(level=5),'rejected')
        self.c.execute('choose',opening=pack['opening'],index=0)
        self.assertEqual(self.grant(level=5)['count'],1)
        self.assertEqual(self.stock(),(3,1))

    def test_http(self):
        self.grant()
        self.grant(level=5)
        self.c.sync()
        self.assertEqual(self.stock(),(3,2))
        serve,boot=self.backend_fixture()
        def handler():
            # Use the actual authenticated account selector and LAN command allowlist.
            config=dict(player=str(self.uid),w4=self.c.owner[2],w4_anchor='1')
            def send(cfg,route,body):
                with patch.object(linked,'request',self.transport):
                    status,reply=linked.w4_request(config,body)
                    if status!=200:raise ValueError('bridge refused')
                    return reply
            self.c.transport=send
            with patch.object(backend,'install',lambda scope:j.runtime.Pilot(self.c).install(scope)):
                return boot()['GwentHandler']
        def start(req):
            req('POST','/login',dict(id=self.uid,username='Новичок'))
            return [x for x in req('GET',self.path+'/items')['items'] if x['item_definition']['id']==1]
        def consume(i):return self.path+'/items/'+str(i)+'/consumption'
        with serve(handler()) as req:
            items=start(req)
            ids=[x['id'] for x in items]
            self.assertEqual(len(set(ids)),5)
            self.assertEqual(ids[2:],[1001,1002,1003])
            self.assertEqual([x['id'] for x in start(req)],ids)
            before=req('GET',self.path+'/cards')['total_count']
            req('POST',consume(ids[1]+1),{},409)
            result=req('POST',consume(ids[0]),{})
            self.assertEqual(result,req('POST',consume(ids[0]),{}))
            path=self.path+'/card_packs/'+str(result['user_card_pack_id'])
            pack=req('GET',path)
            cards=pack['non_choosable_card_definitions']+pack['choosable_card_definitions']
            self.assertEqual(len(cards),7)
            self.assertTrue(all(c['id']%100==1 for c in cards))
        self.c=self.connect()
        with serve(handler()) as req:
            items=start(req)
            opened,=[x for x in items if x['state']=='Opened']
            resumed,=req('GET',self.path+'/card_packs?user_item_id='+str(opened['id']))['items']
            for key in ('non_choosable_card_definitions','choosable_card_definitions'):
                self.assertEqual(resumed[key],pack[key])
            selected=req('POST',path+'/choice',dict(chosen_card_index=1))['items']
            self.assertEqual(len(selected),5)
            self.assertTrue(all(c['card_definition']['premium'] for c in selected))
            req('POST',path+'/choice',dict(chosen_card_index=1),409)
            self.assertEqual(self.stock(),(3,1))
            for item in [items[0]['id'],1001]:
                result=req('POST',consume(item),{})
                path=self.path+'/card_packs/'+str(result['user_card_pack_id'])
                req('POST',path+'/choice',dict(chosen_card_index=2))
                req('POST',consume(item),{},409)
            self.assertEqual(req('GET',self.path+'/cards')['total_count'],before+15)
        self.assertEqual(self.stock(),(2,0))
        self.assertEqual(self.grant()['count'],1)
        self.assertEqual(self.stock(),(2,0))

    def test_old_server(self):
        self.grant()
        self.c.sync()
        p=j.runtime.Pilot(self.c)
        self.assertEqual(p.reward_rows(str(self.uid),False),[])
        with self.assertRaises(ValueError):p.open_keg(p.FIRST_PREMIUM)
        self.assertEqual(self.stock(),(3,1))
        self.assertEqual(j.runtime.Pilot(j.runtime.Cached(self.root,self.uid,self.config)).reward_rows(str(self.uid),True),[])

if __name__=='__main__':
    tests=unittest.TestSuite(Seasonal(n) for n in vars(Seasonal) if n.startswith('test_'))
    sys.exit(not unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful())
