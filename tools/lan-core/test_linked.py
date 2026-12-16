"""Exercise the packaged processes, including platform credential stores, on CI only."""
import asyncio
from contextlib import AsyncExitStack
import http.client
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import time

assert os.environ.get("GITHUB_ACTIONS")=="true"
service, source, admin_path = map(lambda s: Path(s).resolve(strict=True), sys.argv[1:])
proof = None
if admin_path.suffix == '.dll':
    proof=subprocess.Popen(['dotnet',admin_path,sys.executable,os.environ["REBORN_PROFILE_CORE"]],
                           env=dict(os.environ,TMPDIR=str(Path(tempfile.gettempdir()).resolve())),stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                           encoding="utf8",text=True)


def admin(op, value=""):
    if proof:
        proof.stdin.write(json.dumps(dict(op=op,value=value))+'\n')
        proof.stdin.flush()
        result=json.loads(proof.stdout.readline())
    else:
        result=json.loads(subprocess.check_output([admin_path,'devices',op,value],timeout=20))
    assert result['ok']
    return result['result']


class Launcher:
    def __init__(self, folder, uid):
        self.folder=folder/uid
        self.folder.mkdir()
        self.uid=uid

    def start(self, first):
        self.messages=queue.Queue()
        self.proc=subprocess.Popen([sys.executable,'-E','-s','-B','-u',service,'--source',source,
            '--database',self.folder/'matches.sqlite3','--cache',self.folder,'--state',self.folder/'LAN',
            '--diagnostics',self.folder/'lan-service.log'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,encoding='utf8',text=True)
        def collect():
            for line in self.proc.stdout:
                self.messages.put(json.loads(line))
            self.messages.put(None)
        threading.Thread(target=collect,daemon=True).start()
        self.proc.stdin.write(json.dumps(dict(command="linked",player=self.uid,nickname="Игрок "+self.uid,
            invitation=admin('invite')['card'] if first else ""))+'\n')
        self.proc.stdin.flush()
        if first:
            mark=self.expect("approval")["fingerprint"]
            pending=admin('status')['pending']
            assert pending['id'][:16].upper()==mark and pending['player']==self.uid
            admin('approve',pending['id'])
        self.local=self.expect('ready')
        assert self.local['linked']

    def expect(self,event,state=None):
        until=time.monotonic()+48
        while True:
            value=self.messages.get(timeout=max(.1,until-time.monotonic()))
            if not value or value['event'] in ['error','link_failed']:
                raise AssertionError('Link ended while waiting for '+event)
            if value['event']==event and (not state or value.get('state')==state):
                return value
            if time.monotonic()>=until:
                raise TimeoutError(event)

    def control(self, op, **kwargs):
        conn=http.client.HTTPConnection("127.0.0.1",self.local['port'],timeout=8)
        try:
            conn.request("POST","/"+self.local['token']+"/control",json.dumps(dict(op=op,**kwargs)))
            return json.loads(conn.getresponse().read())
        finally:
            conn.close()

    def close(self):
        self.proc.stdin.close()
        assert self.proc.wait(15)==0


def transfer(client):
    import shutil
    tools = service.parent.parent
    sys.path.insert(0,str(tools))
    from unified_profiles import database, connect, barrier
    root = client.folder.resolve()/"transfer"
    (root/"Integrity/Locks").mkdir(parents=True)
    (root/"Settings").mkdir(parents=True)
    shutil.copytree(client.folder/"LAN",root/"Settings/LAN")
    uid = int(client.uid)
    path = database(root,"offline")
    data = dict(cards=[],decks=[],inventory={"1":6},next_card_id=100001,level=2,experience=30,
                currencies=[dict(currency=dict(id=i,name=name),amount=99999,expiration=[])
                            for i,name in enumerate(["Gold","Scraps","Powder"],1)])
    def save():
        with connect(path) as db,db:
            barrier(db,False)
            db.execute("INSERT INTO users(id,username,created_date,data) VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
                       (uid,"Игрок "+client.uid,"test",json.dumps(data)))
    def invoke(intent,*stamp):
        command = ([tools/"prototype.py","--portable","--root",root,"profile-sync"] if proof
                   else [tools/"profile_sync.py",root])
        return json.loads(subprocess.check_output([sys.executable,"-E","-s","-X","utf8","-B",
                                                   *command,client.uid,intent,*stamp],timeout=25))
    save()
    assert invoke("sync")["code"]=="consent-required"
    assert invoke("preview")["code"]=="disabled"
    device=next(d["id"] for d in admin("status")["devices"] if d["player"]==client.uid)
    admin("sync-on",device)
    original=path.read_bytes()
    preview=invoke("preview")
    assert preview["code"]=="adopt" and original==path.read_bytes(),preview["code"]
    data["experience"]=40
    save()
    assert invoke("adopt",preview["stamp"])["code"]=="local-changed"
    assert invoke("adopt",invoke("preview")["stamp"])["code"]=="published"
    shutil.copyfile(path,root/"base")
    data["level"]=3
    save()
    assert invoke("sync")["code"]=="published"
    shutil.copyfile(root/"base",path)
    data["experience"]=50
    save()
    assert invoke("sync")["code"]=="conflict"
    choice=invoke("preview")
    assert choice["code"]=="choose"
    assert invoke("server",choice["stamp"])["code"]=="downloaded"
    with connect(path,read_only=True) as db:
        assert json.loads(db.execute("SELECT data FROM users").fetchone()[0])["level"]==3
    shutil.copyfile(root/"base",path)
    data["experience"]=55
    save()
    choice=invoke("preview")
    assert choice["code"]=="choose"
    assert invoke("local",choice["stamp"])["code"]=="published"
    archive, = (root/"Backups/ProfileSync").glob("*/server.json")
    assert json.loads(archive.read_bytes())["data"]["experience"]==40
    path.rename(root/"saved")
    assert invoke("restore",invoke("preview")["stamp"])["code"]=="restored"
    assert invoke("sync")["code"]=="current"
    print("PASS packaged credential store, consent, stale preview, automatic upload, conflict and restore",flush=True)


def exercise(a,b):
    for client in (a,b):
        client.expect('link_state','connected')
        assert client.control('presence',state='menu')['room'] is None
    for first,second in ((a,b),(b,a)):
        room=first.control('invite')['room']
        assert room['p1']==first.uid
        match=room['match_id']
        assert second.control('accept',match_id=match)['room']['phase']=='choosing'
        assert first.control('cancel',match_id=match)['room'] is None


async def check_game(host, guest, finish=False):
    sys.path[:0] = [str(service.parent), str(Path(__file__).resolve().parents[1]/"lan-b0")]
    from relay_probe import bundle_join
    from wire import load_wire
    from websockets.legacy.client import connect
    wire = load_wire(source/'server/deploy/relay.py')
    room = guest.control('invite')['room']
    match = room['match_id']
    host.control('accept', match_id=match)
    for client in (host, guest):
        client.control('ready', match_id=match)
    async with AsyncExitStack() as stack:
        sockets = []
        for client in (host, guest):
            conn = http.client.HTTPConnection('127.0.0.1', client.local['port'], timeout=8)
            try:
                conn.request('POST', '/'+client.local['token']+'/legacy',
                             json.dumps(['GET','/invitations/'+str(room['game_id']),{}]))
                endpoint = json.loads(conn.getresponse().read())['endpoint']
            finally:
                conn.close()
            ws = await stack.enter_async_context(connect(endpoint, close_timeout=1))
            await ws.send(bundle_join(wire, "local-adapter"))
            sockets.append(ws)
        for ws in sockets:
            frame = await asyncio.wait_for(ws.recv(), 4)
            assert frame[:2] == bytes((255, wire.CMD_SETUP_PLAYERS))
        assert host.control('status')['room']['phase'] == 'playing'
        if finish:
            sys.path.append(str(Path(__file__).parent))
            from test_lan import gameplay, finalization
            # The second computer invited first. Its socket is P1 regardless of host role.
            players = {host.uid:sockets[0], guest.uid:sockets[1]}
            for client, faction in ((guest,"Nilfgaard"), (host,32)):
                metadata=wire.build_player_initialized_payload("Fixture",9,{
                    "Deck":json.dumps({"FactionId":faction,"private":"NEVER_FORWARD"}),
                    "PlayerInfo":"{}"})
                await players[client.uid].send(wire.build_red_bundle(wire.CMD_PLAYER_INITIALIZED,metadata))
            for ws in sockets:
                for _ in range(7):
                    frame=await asyncio.wait_for(ws.recv(),5)
                assert wire.get_seq(frame)==8
            await gameplay(players,wire,guest.uid,host.uid)
            await finalization(players,wire,guest.uid,host.uid,room["game_id"],True)
            outcome=dict(winner="p1",rounds=[2,1],reason="conceded")
            for client,status in [(guest,'pending'),(guest,'pending'),(host,'agreed')]:
                assert client.control("receipt",match_id=match,outcome=outcome)=={"status":status}
            return match
        admin('revoke', next(d['id'] for d in admin('status')['devices'] if d['player']==host.uid))
        await asyncio.to_thread(host.expect,'link_state','revoked')
        assert host.control('invite').get('error') == 'peer_offline'
        for ws in sockets:
            await asyncio.wait_for(await ws.ping(),2)
        assert guest.control('status')['room']['match_id'] == match
    assert host.proc.wait(12)==0
    print('PASS both game sockets reached SetupPlayers, revocation blocked new invitations and drained the live channel',flush=True)


try:
    assert not admin('status')['enabled']
    address=(admin('status')['addresses'] or ['127.0.0.1'])[0] if not proof else '127.0.0.1'
    assert admin('enable',address)['active']
    with tempfile.TemporaryDirectory(prefix="Парные устройства ") as temp:
        a,b=Launcher(Path(temp),'1101'),Launcher(Path(temp),'2202')
        a.start(True)
        a.expect('link_state','waiting')
        assert a.control('status')['peer_state']=='offline'
        transfer(a)
        b.start(True)
        exercise(a,b)
        print('PASS two packaged linked services and both invitations',flush=True)
        b.close()
        a.expect('link_state','waiting')
        b.start(False)
        exercise(a,b)
        a.close()
        b.close()
        b.start(False)
        a.start(False)
        exercise(a,b)
        print('PASS rejoin with unchanged local bridge, reverse startup, persisted device keys',flush=True)
        mid=asyncio.run(check_game(a,b,True))
        for _ in range(60):
            if proof:
                reports=admin('reports')
                if {r['side'] for r in reports}=={1,2}:
                    assert all(r['match_id']==mid and r['f1']==4 and r['f2']==32 and
                               r['a']==2 and r['b']==1 and r['winner']=='p1' for r in reports)
                    break
            else:
                profiles=json.loads(subprocess.check_output([admin_path,'profile-list']))['result']
                histories=[json.loads(subprocess.check_output([admin_path,'history',p['id']]))['result'] for p in profiles]
                if all(len(h)==1 and h[0]['status']=='agreed' for h in histories):
                    for profile, (row,) in zip(profiles,histories):
                        assert row['match_id']==mid and row['seconds']>=0 and row['received']
                        assert (row['f1'],row['f2'],row['winner'],row['rounds'],row['reason'])==(4,32,'p1',[2,1],'conceded')
                        assert row['side']==(1 if profile['local_id']==2202 else 2)
                        assert "NEVER_FORWARD" not in str(row)
                    break
            time.sleep(.25)
        else:
            raise AssertionError("Two packaged results not received")
        print('PASS synthetic Friend Match: two authenticated reports, reverse P1, 2-1, factions, replay',flush=True)
        for _ in range(35):
            if a.control('status')['room'] is None: break
            time.sleep(.2)
        for client in (a,b):
            client.control('presence',state='menu')
        asyncio.run(check_game(a,b))
        b.close()
        if not proof:
            profiles=json.loads(subprocess.check_output([admin_path,'profile-list']))['result']
            assert sorted(p['local_id'] for p in profiles)==[1101,2202]
            print('PASS two approved server identities, no duplicate registration')
finally:
    admin('disable')
    if proof:
        proof.stdin.close()
        proof.wait(10)
