"""Fresh Windows runner. Pair two synthetic installations once and repeat LAN setup."""
import asyncio
import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import zipfile
import uuid
from urllib.request import urlopen

here = Path(__file__).resolve().parent
lan = here.parents[1] / "lan-core"
sys.path.insert(0, str(lan))
from test_launcher_service import send, expect

assert os.environ.get('GITHUB_ACTIONS') == 'true'
proof = None
private = []


def run(*args, fail=False):
    if proof:
        assert args[0] == 'devices'
        proof.stdin.write(json.dumps(dict(op=args[1], value=args[2] if len(args)>2 else ""))+'\n')
        proof.stdin.flush()
        reply = proof.stdout.readline()
        assert json.loads(reply)['ok'] != fail
        return reply
    p = subprocess.run([cli, *args], capture_output=True, timeout=60)
    if (p.returncode != 0) != fail:
        raise AssertionError('Unexpected command result: ' + args[0])
    return p.stdout.decode('utf-8-sig')


def admin(*args):
    return json.loads(run('devices', *args))['result']


class Client:
    def __init__(self, player):
        self.player = player
        self.token = secrets.token_hex(32)
        self.identity = hashlib.sha256(bytes.fromhex(self.token)).hexdigest()
        private.append(self.token)

    def request(self, path='presence', *, denied=False, **body):
        # Connect first, verify the exact approved leaf on this socket before
        # allowing any HTTP request. No redirects, OS trust changes or proxies.
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        with socket.create_connection((self.address, 18766), timeout=6) as sock, ctx.wrap_socket(
                sock, server_hostname='reborn-server.invalid') as tls:
            if not hmac.compare_digest(self.pin, hashlib.sha256(tls.getpeercert(True)).hexdigest()):
                raise ssl.CertificateError('server pin mismatch')
            connection = http.client.HTTPSConnection(self.address, 18766)
            connection.sock = tls
            connection.request('POST', '/v1/'+path, json.dumps(body or {'player': self.player}),
                               {'Authorization': 'Bearer '+self.token, 'Content-Type': 'application/json'})
            response = connection.getresponse()
            assert response.status == (403 if denied else 200), response.status
            if not denied:
                return json.loads(response.read())

    def enroll(self, name, approve=True):
        version, self.address, self.pin, ticket = admin('invite')['card'].split()
        assert version == 'RS1'
        private.append(ticket)
        details=dict(ticket=ticket,name=name,player=self.player,nickname='Игрок '+name,installation=str(uuid.uuid4()))
        assert self.request('enroll', **details)['id'] == self.identity
        assert self.request('check')['status']=='pending'
        self.request('enroll', **details, denied=True)
        self.request(denied=True)
        info = admin('status')
        assert info['pending']['id'] == self.identity and info['card'] is None
        run('devices', 'approve', '0'*64, fail=True)
        if approve:
            admin('approve', self.identity)
            assert self.request('check')['status']=='linked'
        else:
            admin('cancel')
            self.request(denied=True)


def control(local, op, **args):
    conn = http.client.HTTPConnection('127.0.0.1',local['port'],timeout=8)
    try:
        conn.request('POST','/'+local['token']+'/control',json.dumps(dict(op=op,**args)),{'Content-Type':'application/json'})
        response = conn.getresponse()
        assert response.status == 200
        return json.loads(response.read())
    finally:
        conn.close()


async def connect(clients, folder, source):
    # Each test adapter sees only its own device token and the server replies.
    async def adapter(client, proc):
        data = client.request()
        for _ in range(100):
            if data['status'] == 'paired' and (data['role']=='host' or data['invitation']):
                break
            await asyncio.sleep(.25)
            data = client.request()
        else:
            raise TimeoutError('No pair')
        if data['role']=='host':
            await send(proc, command='host', address=data['address'], player=client.player)
            offer = (await expect(proc,'invitation'))['invitation']
            private.append(offer)
            client.request(session=data['session'], player=client.player, invitation=offer)
            approval = await expect(proc,'confirm_guest')
            current = client.request(session=data['session'], player=client.player, invitation='')
            assert current['peer']==approval['player'] and current['session']==data['session']
            await send(proc,command='decision',request_id=approval['request_id'],accept=True)
        else:
            await send(proc,command='join',address=data['address'],invitation=data['invitation'],player=client.player)
        local = await expect(proc,'ready')
        await expect(proc,'presence',connected=True)
        return local

    procs = []
    try:
        for client in clients:
            procs.append(await asyncio.create_subprocess_exec(
                sys.executable,'-E','-s','-B',str(lan/'launcher_service.py'),'--source',str(source),
                '--cache',str(folder),'--state',str(folder/client.player/'LAN'),
                '--database',str(folder/(client.player+'.db')),stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL))
        local = await asyncio.gather(*(adapter(c,p) for c,p in zip(clients,procs)))
        for side in local:
            assert control(side,'presence',state='menu')['room'] is None
        for i in (0,1):
            room = control(local[i],'invite')['room']
            assert room['p1']==clients[i].player
            accepted = control(local[1-i],'accept',match_id=room['match_id'])
            assert accepted['room']['phase']=='choosing'
            assert control(local[i],'cancel',match_id=room['match_id'])['room'] is None
        assert clients[1].request()['invitation'] is None
        print('PASS automatic host/join via two real LAN services, menu, both initiators, accept and cancel',flush=True)
    finally:
        for process in procs:
            process.stdin.close()
        for process in procs:
            if await asyncio.wait_for(process.wait(), 15) != 0:
                raise RuntimeError('LAN service failed')


def fetch(folder):
    registry=json.loads(Path('dependencies/registry.json').read_text(encoding='utf8'))
    dep=next(d for d in registry['components'] if d['id']=='gwent-ai')
    archive=folder/'source.zip'
    with urlopen(dep['target_url'], timeout=60) as source:
        archive.write_bytes(source.read())
    assert hashlib.sha256(archive.read_bytes()).hexdigest()==dep['sha256']
    with zipfile.ZipFile(archive) as z:
        z.extractall(folder)



def portable():
    global proof
    proof = subprocess.Popen(['dotnet',str(Path(sys.argv[1]).resolve())],stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE,text=True,encoding='utf-8')
    try:
        assert admin('enable','127.0.0.1')['active']
        one,two=Client('101'),Client('202')
        one.enroll('Win')
        two.enroll('Mac')
        if sys.platform=='darwin':
            with tempfile.TemporaryDirectory() as temp:
                folder=Path(temp)
                fetch(folder)
                asyncio.run(connect([one,two],folder,folder/'gwent-ai'))
                two.request('leave')
                asyncio.run(connect([two,one],folder,folder/'gwent-ai'))
        assert one.request() and two.request()['role']=='join'
        admin('revoke',one.identity)
        one.request(denied=True)
        assert admin('disable')['active'] is False
        print('PASS isolated DeviceLink TLS and revocation')
    finally:
        proof.stdin.close()
        assert proof.wait(12)==0


def check():
    assert not admin('status')['enabled']
    for addr in ['0.0.0.0','8.8.8.8','::1','127.0.0.2']:
        run('devices','enable',addr,fail=True)
    run('devices','invite',fail=True)
    addr = (admin('status')['addresses'] or ['127.0.0.1'])[0]
    assert admin('enable',addr)['active']
    one,two = Client('1000000000010'),Client('1000000000020')
    one.enroll('Windows',False)
    assert not json.loads(run('profile-list'))['result']
    admin('invite')
    for _ in range(5):
        one.request('enroll',ticket='0'*64,name='Test',denied=True)
    assert not admin('status')['card']
    one.enroll('Windows')
    if sys.argv[1:] == ['--upgrade-025']:
        assert one.request()['status'] == 'waiting'
        before = json.loads(run('profile-list'))['result']
        assert len(before) == 1
        admin('invite')
        subprocess.run([str(Path('candidate/RebornServerSetup.exe').resolve()),'--ci'],
                       env=dict(os.environ, REBORN_CI_VOLUME=volume), check=True, timeout=160)
        state = admin('status')
        assert state['active'] and not state['card'] and state['address'] == addr
        assert json.loads(run('profile-list'))['result'] == before
        assert one.request()['status'] == 'waiting'
        print('PASS 0.2.20 upgrade preserved approved identity, certificate and network, expired old ticket',flush=True)
    two.enroll('Mac')
    if sys.argv[1:] == ['--upgrade-025']:
        assert two.request()['peer'] == one.player
        # The upgrade check advertised Windows presence. Exercise departure
        # before the existing guest-first startup and access checks.
        assert one.request('leave')['status'] == 'offline'
    run('devices','invite',fail=True)
    snapshot = one.request("bots",player=one.player,schema="1")
    assert set(snapshot)=={"schema","revision","token","bots"} and snapshot["schema"]==1
    assert len(snapshot["bots"])==26 and snapshot["bots"][5]["name"]=="Стратег"
    assert two.request("bots",player=two.player,schema="1")==snapshot
    one.request("bots",player=two.player,schema="1",denied=True)
    one.request("bots",player=one.player,schema="1",action="bots-save",denied=True)
    one.request("bots",player=one.player,schema="2",denied=True)
    print("PASS read-only shared Casual roster for two approved devices",flush=True)
    pin,one.pin=one.pin,'0'*64
    try:
        one.request()
    except ssl.CertificateError:
        pass
    else:
        raise AssertionError('Pin mismatch accepted')
    one.pin=pin
    for op in ['backup','profile-list','receipt','healthz','devices','restore','profile-restore','profile-events','profile-label','profile-copy']:
        one.request(op,denied=True)
    assert two.request()['status']=='waiting'
    one.request(player=two.player,denied=True)
    assert one.request()['role']=='host'
    one.request(player='99',session='stale',invitation='',denied=True)
    assert two.request()['peer']==one.player
    session=two.request()['session']
    two.request(player=two.player,session=session,invitation='',denied=True)
    if not proof:
        pair = two.request(player=two.player, activity='menu')['pair']
        one.request(player=one.player, activity='playing')
        assert [d['activity'] for d in admin('status')['devices']]==['playing','menu']
        report = dict(pair=pair, match_id=str(uuid.uuid4()), p1=two.player, p2=one.player,
                      winner='p2', a=1, b=2, f1=2, f2=8, seconds=90, reason='completed')
        one.request('result',player=two.player,denied=True,**report)
        one.request('result',player=one.player,denied=True,**(report|dict(pair='0'*64)))
        for client in [one,one,two]:
            assert client.request('result', player=client.player, **report)=={'status':'stored'}
            for profile in json.loads(run('profile-list'))['result']:
                item, = json.loads(run('history',profile['id']))['result']
                assert item['status']==('agreed' if client is two else 'pending')
                assert item.get('rounds')==([1,2] if client is two else None)
        print('PASS presence and two independently authenticated results, reverse P1, replay and identity checks')
    print('PASS certificate pin, enrollment, wrong code, replay, explicit approval, private routes and role isolation',flush=True)
    assert two.request()['session']==session
    if addr!='127.0.0.1':
        print('PASS TLS on assigned private IPv4',flush=True)
    with tempfile.TemporaryDirectory() as temp:
        folder=Path(temp)
        fetch(folder)
        asyncio.run(connect([two,one],folder,folder/'gwent-ai'))
        old=one.request()['session']
        run('restart')
        assert one.request()['status']=='waiting'
        assert two.request()['session']!=old
        one.request(player=one.player,session=old,invitation='',denied=True)
        asyncio.run(connect([one,two],folder,folder/'gwent-ai'))
    time.sleep(21)
    assert not any(x['online'] for x in admin('status')['devices'])
    assert one.request()['status']=='waiting'
    assert two.request()['status']=='paired'
    two.request('leave')
    assert one.request()['status']=='waiting'
    sys.path.insert(0,str(here))
    from test_progress import installed
    installed(sys.modules[__name__], one, two)
    admin('revoke',two.identity)
    two.request(denied=True)
    assert admin('disable')['enabled'] is False
    run('restart')
    assert not admin('status')['active']
    with socket.socket() as s:
        s.settimeout(2)
        assert s.connect_ex((addr,18766))!=0
    assert admin('enable',addr)['active']
    two.request(denied=True)
    assert one.request()['status']=='waiting'
    admin('disable')
    assert {str(p['local_id']) for p in json.loads(run('profile-list'))['result']}=={one.player,two.player,'401','402','403'}
    assert json.loads(run('health'))['status']=='ok'
    logs=run('logs')+(root/'Data/devices-v1.json').read_text()
    assert not any(v in logs for v in private)
    print('PASS offline timeout, restart, revoke, disable, two preserved profiles and no secret logging')
    # Synthetic, disposable installation. Exercise boot before the chosen
    # interface is available, including access to the local admin channel.
    local = admin('status')['addresses']
    other = next(f'192.168.77.{n}' for n in range(1,255) if f'192.168.77.{n}' not in local)
    run('stop')
    path = root / 'Data/devices-v1.json'
    settings = json.loads(path.read_bytes())
    path.write_text(json.dumps(dict(settings, address=other, enabled=True, binding=None)), encoding='utf8')
    run('start')
    state=admin('status')
    assert state['awaitingAddress'] and not state['active']
    assert json.loads(run('health'))['status']=='ok'
    admin('disable')
    assert not admin('status')['awaitingAddress']
    print('PASS unavailable interface at service start, no wildcard fallback')


if __name__ == "__main__":
    if os.name!='nt':
        portable()
        sys.exit(0)

    assert os.name == 'nt' and os.environ.get('GITHUB_ACTIONS') == 'true'
    volume = Path(os.environ['RUNNER_TEMP']).anchor
    root = Path(volume) / 'Reborn Server'
    assert volume.lower() != Path(os.environ['SystemRoot']).anchor.lower() and not root.exists()
    cli = root / 'App/RebornServer.exe'
    try:
        base = Path('original') if sys.argv[1:] == ['--upgrade-025'] else Path('.')
        subprocess.run([str((base/'candidate/RebornServerSetup.exe').resolve()),'--ci'],
                       env=dict(os.environ, REBORN_CI_VOLUME=volume), check=True,timeout=140)
        check()
    finally:
        if cli.exists():
            run('uninstall')
