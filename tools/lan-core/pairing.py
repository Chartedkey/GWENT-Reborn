"""One-time LAN enrollment and certificate pinning for launcher transports."""
import asyncio
from contextlib import suppress
from hashlib import sha256
import hmac
from ipaddress import IPv4Address
import json
from pathlib import Path
import re
import secrets
import ssl
import stat
import time
from tempfile import NamedTemporaryFile
from uuid import uuid4

from websockets.exceptions import ConnectionClosed
from websockets.legacy.client import connect

from core import VERSION
from gateway import Gateway, bind_address


PORT = 17443
PAIRING_LIFETIME = 180
PAIRING_ATTEMPTS = 5
SHORT_CODE = re.compile(r"[A-Z0-9]{6,12}", re.ASCII)
PIN = re.compile(r"[0-9a-f]{64}", re.ASCII)
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
FORMAT = re.compile(r"R1-([0-9a-f]{64})-([0-9a-f]{32})", re.ASCII)
PLAYER = re.compile(r"[1-9][0-9]{0,19}", re.ASCII)
CERTIFICATE_HELPER = "94d9ca3a4340fe476237ec829da0110f1a65816a0844be42a5f9e294131bd570"


class CertificateMismatch(ValueError):
    pass


def pairing_code(value):
    if not isinstance(value, str) or not value.isascii() or not SHORT_CODE.fullmatch(value.strip().upper()):
        raise ValueError("The code must contain 6 to 12 Latin letters or digits.")
    return value.strip().upper()


def server_card(address, fingerprint):
    return f"REBORN-LAN {bind_address(address)} {fingerprint}"


def card_pin(card, address):
    if not isinstance(card, str):
        raise ValueError("Invalid server card.")
    parts = card.strip().split()
    if len(parts) != 3 or parts[:2] != ["REBORN-LAN", bind_address(address)] or not PIN.fullmatch(parts[2]):
        raise ValueError("The server card does not match the entered IP address.")
    return parts[2]


def physical(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("Redirected LAN identity file.")


def identity_path(state, category, address):
    path = state / category / bind_address(address)
    for part in (state.parent, state, path.parent, path):
        physical(part)
    return path


def saved_pin(state, address):
    path = identity_path(state, "Trusted", address)
    try:
        with path.open(encoding="ascii") as stream:
            value = stream.read(66).strip()
    except FileNotFoundError:
        return None
    if not PIN.fullmatch(value):
        raise ValueError("Invalid saved LAN server identity.")
    return value


def remember_pin(state, address, fingerprint):
    path = identity_path(state, "Trusted", address)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="ascii", dir=path.parent, delete=False) as pending:
        temporary = Path(pending.name)
    try:
        temporary.write_text(fingerprint + "\n", encoding="ascii")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def player_id(value):
    if not isinstance(value, str) or not PLAYER.fullmatch(value) or int(value) >= 2**64:
        raise ValueError("Invalid local LAN profile ID.")
    return value


def new_certificate(helper, folder, address, persistent=False):
    """Reuse the pinned end-entity generator in a private module namespace."""
    address = bind_address(address)
    source = helper.read_bytes().replace(b"\r\n", b"\n")
    if sha256(source).hexdigest() != CERTIFICATE_HELPER:
        raise ValueError("Unexpected local certificate generator.")
    module = {"__name__": "lan_certificate", "__file__": str(helper)}
    exec(compile(source, str(helper), "exec"), module)
    module.update(ADDRESSES=(IPv4Address(address).packed,), COMMON_NAME="GWENT Reborn LAN", VALID_DAYS=365)
    if persistent:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        for file in ("fake.crt", "fake.key"):
            physical(folder / file)
        module["ensure"](folder, hosts=("reborn-lan.invalid",))
        der = ssl.PEM_cert_to_DER_cert((folder / "fake.crt").read_text(encoding="ascii"))
    else:
        der = module["write"](folder, hosts=("reborn-lan.invalid",))
    return sha256(der).hexdigest()


class HostPairing:
    def __init__(self, database, wire, host_id, fingerprint, code=None, *, trace=lambda *_: None):
        self.database = database
        self.wire = wire
        self.trace = trace
        self.host_id = player_id(host_id)
        self.host_token = secrets.token_hex(32)
        self.secret = secrets.token_hex(16)
        self.code = pairing_code(code) if code else "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
        self.attempts = PAIRING_ATTEMPTS
        self.fingerprint = fingerprint
        self.expires = time.monotonic() + PAIRING_LIFETIME
        self.pending = None
        self.gateway = None

    @property
    def invitation(self):
        return f"R1-{self.fingerprint}-{self.secret}" if self.secret else None

    def decide(self, request_id, accept):
        pending = self.pending
        if not pending or pending[0] != request_id or pending[2].done() or time.monotonic() >= self.expires:
            raise ValueError("The guest confirmation has expired.")
        if accept:
            guest_token = secrets.token_hex(32)
            self.gateway = Gateway(self.database, {self.host_id: self.host_token, pending[1]: guest_token}, self.wire, self.trace)
        else:
            guest_token = None
        self.secret = self.code = None
        pending[2].set_result(guest_token)

    async def handler(self, socket):
        if socket.path != "/pair":
            if self.gateway is None:
                await socket.close(code=1008, reason="not_paired")
            else:
                await self.gateway.handler(socket)
            return
        try:
            if (self.secret is None or self.pending or time.monotonic() >= self.expires
                    or socket.request_headers.get_all("X-Reborn-LAN") != [VERSION]):
                raise ValueError()
            message = await asyncio.wait_for(socket.recv(), 5)
            if not isinstance(message, str) or len(message) > 1024:
                raise ValueError()
            body = json.loads(message)
            if not isinstance(body, dict):
                raise ValueError()
            guest = player_id(body.get("player"))
            if (self.secret is None or self.pending or self.host_id == guest
                    or time.monotonic() >= self.expires):
                raise ValueError()
            expected, supplied = (self.code, body.get("code")) if "code" in body else (self.secret, body.get("proof"))
            if not isinstance(supplied, str) or not hmac.compare_digest(expected.encode(), supplied.encode()):
                self.attempts -= 1
                if self.attempts == 0:
                    self.secret = self.code = None
                raise ValueError()
            decision = asyncio.get_running_loop().create_future()
            self.pending = (str(uuid4()), guest, decision)
            closed = asyncio.create_task(socket.wait_closed())
            try:
                finished, _ = await asyncio.wait((closed, decision),
                    timeout=max(0, self.expires - time.monotonic()), return_when=asyncio.FIRST_COMPLETED)
                token = decision.result() if decision in finished else None
                if not token:
                    await socket.close(code=1008, reason="not_approved")
                    return
                await socket.send(json.dumps({"token": token, "session": self.gateway.session.id}))
            finally:
                self.pending = None
                decision.cancel()
                closed.cancel()
                await asyncio.gather(closed, return_exceptions=True)
        except (ValueError, asyncio.TimeoutError):
            await socket.close(code=1008, reason="pairing_unavailable")
        except ConnectionClosed:
            pass

    async def close(self):
        if self.pending:
            self.pending[2].cancel()
        if self.gateway:
            session = self.gateway.session
            if session.room and session.room.task:
                session.room.task.cancel()
                await asyncio.gather(session.room.task, return_exceptions=True)
            session.db.close()


async def pinned_context(address, port, fingerprint):
    """Read only the public leaf on the probe connection, then pin it before sending credentials."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    _, writer = await asyncio.wait_for(asyncio.open_connection(
        address, port, ssl=context, ssl_handshake_timeout=5, ssl_shutdown_timeout=1
    ), 5)
    try:
        leaf = writer.get_extra_info("ssl_object").getpeercert(binary_form=True)
        if not hmac.compare_digest(sha256(leaf).hexdigest(), fingerprint):
            raise CertificateMismatch("The LAN server certificate fingerprint does not match the trusted identity.")
    finally:
        writer.close()
        with suppress(OSError, asyncio.TimeoutError):
            await asyncio.wait_for(writer.wait_closed(), 2)
    certificate = ssl.DER_cert_to_PEM_cert(leaf)
    pinned = ssl.create_default_context(cadata=certificate)
    pinned.minimum_version = ssl.TLSVersion.TLSv1_2
    return pinned, certificate


async def pair_guest(address, port, invitation, local_profile):
    address = bind_address(address)
    player_id(local_profile)
    parsed = FORMAT.fullmatch(invitation.strip())
    if not parsed:
        raise ValueError("Invalid LAN invitation.")
    return await enroll(address, port, parsed[1], {"proof": parsed[2]}, local_profile)


async def pair_guest_code(address, port, code, fingerprint, local_profile):
    return await enroll(bind_address(address), port, fingerprint, {"code": pairing_code(code)}, player_id(local_profile))


async def enroll(address, port, fingerprint, credentials, local_profile):
    if not PIN.fullmatch(fingerprint):
        raise ValueError("Invalid server fingerprint.")
    context, certificate = await pinned_context(address, port, fingerprint)
    async with connect(f"wss://{address}:{port}/pair", ssl=context, max_size=2048,
                       extra_headers={"X-Reborn-LAN": VERSION}, open_timeout=5, close_timeout=1) as socket:
        await socket.send(json.dumps(credentials | {"player": local_profile}))
        response = json.loads(await asyncio.wait_for(socket.recv(), PAIRING_LIFETIME))
    token = response.get("token")
    if not isinstance(token, str) or not re.fullmatch(r"[a-f0-9]{64}", token):
        raise ValueError("Invalid LAN session credential.")
    return token, certificate
