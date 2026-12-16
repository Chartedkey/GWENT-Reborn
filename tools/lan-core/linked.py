"""Opt-in W2.4. Device approval stays separate from native Friend Match invitations."""
import asyncio
from contextlib import AsyncExitStack, suppress
from hashlib import sha256
import hmac
import http.client
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import sys
import time
from uuid import UUID, uuid4

from websockets.exceptions import WebSocketException
from websockets.legacy.server import serve

from bridge import Bridge
from gateway import bind_address, server_context
from pairing import (CertificateMismatch, HostPairing, PIN, PORT, identity_path,
                     new_certificate, pair_guest, physical)
from wire import MAX_FRAME, load_wire


class Rejected(Exception):
    pass


def vault(path, data=None):
    """DPAPI CurrentUser on Windows, per-entry GUID in the login Keychain on Mac."""
    import ctypes as c
    physical(path)
    if sys.platform == 'win32':
        class Blob(c.Structure):
            _fields_ = [('size', c.c_uint32), ('ptr', c.c_void_p)]
        crypto = c.WinDLL('crypt32')
        routine = crypto.CryptProtectData if data else crypto.CryptUnprotectData
        raw = data or path.read_bytes()
        src = c.create_string_buffer(raw)
        out = Blob()
        if not routine(c.byref(Blob(len(raw), c.addressof(src))), None, None, None, None, 1, c.byref(out)):
            raise OSError('Credential protection unavailable')
        try:
            value = c.string_at(out.ptr, out.size)
        finally:
            c.windll.kernel32.LocalFree(c.c_void_p(out.ptr))
        if not data:
            return value
    elif sys.platform == 'darwin':
        security = c.CDLL('/System/Library/Frameworks/Security.framework/Security')
        service = b'GWENT Reborn Server'
        value = str(uuid4()).encode() if data else path.read_bytes()
        if data:
            if security.SecKeychainAddGenericPassword(None, len(service), service, len(value), value,
                                                     len(data), data, None):
                raise OSError('Keychain save failed')
        else:
            size, ptr = c.c_uint32(), c.c_void_p()
            if security.SecKeychainFindGenericPassword(None, len(service), service, len(value), value,
                                                      c.byref(size), c.byref(ptr), None):
                raise OSError('Keychain read failed')
            try:
                return c.string_at(ptr.value, size.value)
            finally:
                security.SecKeychainItemFreeContent(None, ptr)
    else:
        raise OSError('No supported credential store')
    temp = path.with_name(str(uuid4()))
    try:
        with temp.open('xb') as out:
            out.write(value)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def request(config, op, body):
    # Pin the exact leaf on the sending connection, before any bearer or ticket.
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    host = bind_address(config['address'])
    with socket.create_connection((host, 18766), timeout=4) as sock, ctx.wrap_socket(
            sock, server_hostname='reborn-server.invalid') as tls:
        if not hmac.compare_digest(config['pin'], sha256(tls.getpeercert(True)).hexdigest()):
            raise CertificateMismatch()
        conn = http.client.HTTPSConnection(host, 18766)
        conn.sock = tls
        conn.request('POST', '/v1/'+op, json.dumps(dict(body, player=config['player'])),
                     {'Authorization': 'Bearer '+config['token'], 'Content-Type': 'application/json'})
        with conn.getresponse() as result:
            if result.status == 403:
                raise Rejected()
            if result.status == 422 and op == 'profile':
                raise ValueError('Invalid profile')
            if result.status != 200:
                raise OSError('Server unavailable')
            limit = 2_000_000 if op == 'profile' else 4096
            raw = result.read(limit + 1)
            if len(raw) > limit:
                raise ValueError('Oversized response')
            response = json.loads(raw)
            if not isinstance(response, dict):
                raise ValueError()
            return response


async def enroll(state, data, emit):
    physical(state.parent)
    physical(state)
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = state/'Device.v1'
    physical(path)
    saved = json.loads(await asyncio.to_thread(vault, path)) if path.exists() else None
    card = data['invitation'].split()
    if not card:
        if not saved or saved['player'] != data['player']:
            raise Rejected()
        return saved
    if len(card)!=4 or card[0]!='RS1' or not PIN.fullmatch(card[2]) or not PIN.fullmatch(card[3]):
        raise ValueError()
    installation = saved['installation'] if saved and saved['pin']==card[2] else str(uuid4())
    config = dict(address=bind_address(card[1]), pin=card[2], token=secrets.token_hex(32),
                  player=data['player'], installation=installation)
    await asyncio.to_thread(request, config, 'enroll', dict(installation=installation, ticket=card[3],
                            nickname=data['nickname'], name='Windows' if sys.platform=='win32' else 'macOS'))
    emit('approval', fingerprint=sha256(bytes.fromhex(config['token'])).hexdigest()[:16].upper())
    async with asyncio.timeout(182):
        while True:
            await asyncio.sleep(2)
            check = await asyncio.to_thread(request, config, 'check', {})
            if check['status']=='linked':
                config['installation'] = str(UUID(check.get('installation', installation)))
                break
    await asyncio.to_thread(vault, path, json.dumps(config).encode())
    return config


class Link:
    """One fixed loopback endpoint survives the arrival and departure of the peer."""
    def __init__(self):
        self.local_token = secrets.token_hex(32)
        self.remote = None
        self.games = set()
        self.last_presence = 0
        self.activity = 'online'
        self.pair_id = None
        self.outbox = None

    def presence(self, remote):
        if (remote or {}).get('room') and remote['room']['phase']=='playing':
            return 'playing'
        return self.activity if time.monotonic()-self.last_presence < 12 else 'online'

    async def handler(self, local):
        if self.remote is None:
            await local.close(code=1008)
        elif local.path.startswith(f"/{self.local_token}/game/"):
            task = asyncio.current_task()
            self.games.add(task)
            try:
                await self.remote.handler(local)
            finally:
                self.games.discard(task)
        else:
            await self.remote.handler(local)

    async def drain(self):
        # A direct game already has its own authenticated channel. Deny all new
        # operations immediately, but keep its gateway alive until socket close.
        self.remote = None
        if self.games:
            await asyncio.wait(tuple(self.games))

    async def request(self, data):
        if isinstance(data,dict) and data.get('op')=='presence' and data.get('state') in ('menu','busy'):
            self.activity, self.last_presence = data['state'], time.monotonic()
        if self.remote is not None:
            pair_id = self.pair_id
            response = await self.remote.request(data)
            if isinstance(data,dict) and data.get('op')=='receipt' and 'status' in response:
                summary = response.pop('summary', None)
                if pair_id and summary and self.outbox:
                    # Local LAN validation already required a finished match and its participant.
                    await self.outbox.queue(pair_id, data, summary)
            return response
        return {'error':'peer_offline','peer_state':'offline','room':None,'peer_connected':False}


async def pair(stack, args, scratch, config, link, state, trace):
    address, player = bind_address(state['address']), config['player']
    if state['role']=='host':
        folder = identity_path(args.state, 'Hosts', address)
        pin = await asyncio.to_thread(new_certificate, args.source/'scripts/selfsigned.py', folder, address, True)
        cert = folder/'fake.crt'
        enrollment = HostPairing(args.database, load_wire(args.source/'server/deploy/relay.py'), player, pin, trace=trace)
        # Only the full, server-delivered invitation can authorize automatic acceptance.
        enrollment.code = secrets.token_hex(32)
        stack.push_async_callback(enrollment.close)
        context = server_context(cert, folder/'fake.key')
        for interface in dict.fromkeys((address,'127.0.0.1')):
            await stack.enter_async_context(serve(enrollment.handler, interface, PORT, ssl=context,
                max_size=MAX_FRAME, max_queue=8, ping_interval=10, ping_timeout=10, close_timeout=1, compression=None))
        async def publish(invitation):
            current = await asyncio.to_thread(request, config, 'presence',
                                              dict(session=state['session'], invitation=invitation))
            if current.get('session')!=state['session'] or current.get('peer')!=state['peer']:
                raise OSError('Rendezvous changed')
        await publish(enrollment.invitation)
        try:
            async with asyncio.timeout(12):
                while not enrollment.pending:
                    await asyncio.sleep(.1)
                pending = enrollment.pending
                if pending[1]!=state['peer']:
                    raise OSError('Wrong peer')
                await publish('')
                enrollment.decide(pending[0], True)
                enrollment.gateway.session.summaries = {}
        except BaseException:
            with suppress(Exception):
                await publish('')
            raise
        token = enrollment.host_token
    else:
        token, pem = await pair_guest(address, PORT, state['invitation'], player)
        cert = scratch/'server.crt'
        cert.write_text(pem, encoding='ascii')
    return Bridge(f'wss://{address}:{PORT}', token, cert, link.local_token,
                  local_gateway=state['role']=='host', trace=trace)


async def monitor(args, config, scratch, link, emit, trace):
    last = None
    def status(value):
        nonlocal last
        if value!=last:
            emit('link_state', state=value)
            last=value

    transient = (OSError, http.client.HTTPException, WebSocketException, ValueError, KeyError, TimeoutError)
    while True:
        async with AsyncExitStack() as stack:
            session = None
            lost = None
            try:
                while True:
                    remote = None
                    if link.remote:
                        try:
                            remote = await asyncio.wait_for(link.remote.request({'op':'launcher'}),7)
                        except transient:
                            pass
                        if not remote or not remote.get('peer_connected'):
                            if lost is None:
                                lost=time.monotonic()
                            if time.monotonic()-lost>16 and not (remote or {}).get('room'):
                                break
                        else:
                            lost=None
                    try:
                        state = await asyncio.to_thread(request,config,'presence',{'activity':link.presence(remote)})
                    except CertificateMismatch:
                        status('pin')
                        await link.drain()
                        return
                    except Rejected:
                        status('revoked')
                        await link.drain()
                        return
                    except transient:
                        status('unavailable')
                        await asyncio.sleep(4)
                        continue
                    if link.remote:
                        if state.get('session')!=session and not (remote or {}).get('room'):
                            break
                        status('connected' if lost is None else 'waiting')
                    elif state.get('session') and (state['role']=='host' or state.get('invitation')):
                        session=state['session']
                        link.pair_id=state.get('pair')
                        link.remote=await pair(stack,args,scratch,config,link,state,trace)
                        continue
                    else:
                        status('waiting')
                    await asyncio.sleep(2)
            except (Rejected,*transient):
                status('retry')
            finally:
                link.remote=None
        await asyncio.sleep(2)


class ResultOutbox:
    """Small per-device retry journal, independent of the game socket and local receipts."""
    def __init__(self, state, config, trace):
        self.folder = state/'PendingResults'
        self.config, self.trace = config, trace
        self.wake = asyncio.Event()
        self.prefix = sha256(bytes.fromhex(config['token'])).hexdigest()[:16]+'-'

    @staticmethod
    def valid(body):
        if not isinstance(body,dict) or set(body)!={
            'match_id','p1','p2','a','b','winner','reason','f1','f2','seconds','pair'
        }:
            return False
        if not isinstance(body['match_id'],str) or not isinstance(body['pair'],str) or not PIN.fullmatch(body['pair']):
            return False
        try:
            if str(UUID(body['match_id']))!=body['match_id']:
                return False
        except ValueError:
            return False
        if not all(isinstance(x,str) and x.isascii() and x.isdigit() and 1<=len(x)<=19
                   for x in (body['p1'],body['p2'])) or body['p1']==body['p2']:
            return False
        a,b = body['a'],body['b']
        if any(type(n) is not int or not 0<=n<=2 for n in (a,b)):
            return False
        if any(type(n) is not int or n not in (0,2,4,8,16,32) for n in (body['f1'],body['f2'])):
            return False
        if type(body['seconds']) is not int or not 0<=body['seconds']<=86400:
            return False
        if body['reason']=='conceded':
            return body['winner'] in ('p1','p2')
        return (body['reason']=='completed' and max(a,b)==2 and
                body['winner']==('draw' if a==b else 'p1' if a>b else 'p2'))

    def save(self, payload):
        physical(self.folder)
        self.folder.mkdir(mode=0o700, exist_ok=True)
        name = self.prefix+sha256(payload).hexdigest()+'.json'
        path = self.folder/name
        temp = self.folder/str(uuid4())
        try:
            with temp.open('xb') as out:
                out.write(payload)
                out.flush()
                os.fsync(out.fileno())
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)

    async def queue(self, pair, data, summary):
        try:
            outcome = data['outcome']
            a,b = outcome['rounds']
            record = dict(pair=pair, match_id=data['match_id'], winner=outcome['winner'],
                          reason=outcome['reason'], a=a, b=b,
                          **{k:summary[k] for k in ('p1','p2','seconds','f1','f2')})
            if not self.valid(record):
                raise ValueError()
            await asyncio.to_thread(self.save, json.dumps(record, sort_keys=True).encode())
            self.wake.set()
        except (ValueError, OSError, KeyError, TypeError):
            self.trace(data['match_id'],0,'result_unavailable','')

    def flush(self):
        physical(self.folder)
        for path in self.folder.glob(self.prefix+'*.json'):
            physical(path)
            if path.stat().st_size>960:
                continue
            payload = path.read_bytes()
            if path.name!=self.prefix+sha256(payload).hexdigest()+'.json':
                continue
            try:
                body = json.loads(payload)
            except ValueError:
                continue
            if not self.valid(body):
                continue
            try:
                reply = request(self.config,'result',body)
            except Rejected:
                # A revoked/changed pair cannot submit to its successor.
                path.rename(path.with_suffix('.rejected'))
                continue
            if reply.get('status')=='stored':
                path.unlink(missing_ok=True)
                self.trace(body['match_id'],0,'result_stored','')

    async def run(self):
        while True:
            self.wake.clear()
            try:
                await asyncio.to_thread(self.flush)
                await self.wake.wait()
            except (OSError, ValueError, KeyError, http.client.HTTPException):
                await asyncio.sleep(8)


async def linked(args, data, inbox, scratch, emit, local_bridge, trace):
    config = None
    async def work():
        nonlocal config
        try:
            config=await enroll(args.state,data,emit)
        except (ValueError,OSError,KeyError,Rejected,TimeoutError,http.client.HTTPException):
            emit('link_failed')
            return
        link=Link()
        async with local_bridge(None,None,None,None,data['player'],bridge=link) as (_,environment):
            emit('ready',linked=True,**environment)
            link.outbox=ResultOutbox(args.state,config,trace)
            sender=asyncio.create_task(link.outbox.run())
            try:
                await monitor(args,config,scratch,link,emit,trace)
            finally:
                sender.cancel()
                await asyncio.gather(sender,return_exceptions=True)
    task=asyncio.create_task(work())
    stop=asyncio.create_task(inbox.get())
    try:
        await asyncio.wait((task,stop),return_when=asyncio.FIRST_COMPLETED)
        if task.done():
            task.result()
    finally:
        task.cancel()
        stop.cancel()
        await asyncio.gather(task,stop,return_exceptions=True)
        if config and task.cancelled():
            with suppress(Exception):
                await asyncio.to_thread(request,config,'leave',{})
