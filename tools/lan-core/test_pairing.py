"""TLS enrollment regression tests, with the production certificate generator."""
import asyncio
from hashlib import sha256
from pathlib import Path
import ssl
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))

from websockets.exceptions import ConnectionClosed
from websockets.legacy.server import serve

from gateway import server_context
from launcher_service import local_bridge
from pairing import HostPairing, PAIRING_ATTEMPTS, new_certificate, pair_guest, pair_guest_code
from wire import load_wire

HOST, GUEST = "1000000000101", "1000000000102"


async def pending(host):
    async with asyncio.timeout(3):
        while host.pending is None:
            await asyncio.sleep(.01)
    return host.pending[0]


async def refused(awaitable, error):
    try:
        await awaitable
    except error:
        return
    raise AssertionError("Enrollment should have failed")


async def test(source, folder):
    fingerprint = new_certificate(source / "scripts/selfsigned.py", folder, "127.0.0.1")
    cert = folder / "fake.crt"
    assert fingerprint == sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
    wire = load_wire(source / "server/deploy/relay.py")
    enrollment = HostPairing(folder / "lan.db", wire, HOST, fingerprint)
    tls = server_context(cert, folder / "fake.key")
    try:
        async with serve(enrollment.handler, "127.0.0.1", 0, ssl=tls, close_timeout=1) as listener:
            port = listener.sockets[0].getsockname()[1]
            invitation = enrollment.invitation
            address = "127.0.0.1"
            await refused(pair_guest(address, port, "R1-" + "0" * 64 + invitation[67:], GUEST), ValueError)
            await refused(pair_guest(address, port, invitation[:-32] + "0" * 32, GUEST), ConnectionClosed)
            assert enrollment.pending is None and enrollment.gateway is None
            guest = asyncio.create_task(pair_guest(address, port, invitation, GUEST))
            request_id = await pending(enrollment)
            assert not guest.done() and enrollment.gateway is None
            await refused(pair_guest(address, port, invitation, "1000000000103"), ConnectionClosed)
            try:
                enrollment.decide("old-confirmation", True)
            except ValueError:
                pass
            else:
                raise AssertionError("Stale guest consent accepted")
            enrollment.decide(request_id, True)
            token, certificate = await asyncio.wait_for(guest, 4)
            assert certificate == cert.read_text() and token != enrollment.host_token
            await refused(pair_guest(address, port, invitation, GUEST), ConnectionClosed)
            async with local_bridge(address, port, enrollment.host_token, cert, HOST) as (a, a_env):
                async with local_bridge(address, port, token, cert, GUEST) as (b, b_env):
                    assert a_env["port"] != b_env["port"] and a_env["token"] != b_env["token"]
                    assert not (await a.request({"op": "launcher"}))["peer_connected"]
                    assert (await b.request({"op": "launcher"}))["peer_connected"]
                    status = await a.request({"op": "status"})
                    assert status["peer_connected"] and status["peer_state"] == "offline"
                    assert status["room"] is None
    finally:
        await enrollment.close()

    denied = HostPairing(folder / "denied.db", wire, HOST, fingerprint)
    async with serve(denied.handler, "127.0.0.1", 0, ssl=tls, close_timeout=1) as listener:
        port = listener.sockets[0].getsockname()[1]
        guest = asyncio.create_task(pair_guest("127.0.0.1", port, denied.invitation, GUEST))
        denied.decide(await pending(denied), False)
        await refused(guest, ConnectionClosed)
        assert denied.gateway is None and not (folder / "denied.db").exists()
        await denied.close()


    for limited in (False, True):
        host = HostPairing(folder / "short.db", wire, HOST, fingerprint, code="a5k8r2")
        async with serve(host.handler, "127.0.0.1", 0, ssl=tls, close_timeout=1) as listener:
            port = listener.sockets[0].getsockname()[1]
            await refused(pair_guest_code("127.0.0.1", port, "a5k8r2", "0" * 64, GUEST), ValueError)
            assert host.attempts == PAIRING_ATTEMPTS and host.pending is None
            if limited:
                for _ in range(PAIRING_ATTEMPTS):
                    await refused(pair_guest_code("127.0.0.1", port, "aaaaaa", fingerprint, GUEST), ConnectionClosed)
                assert not host.attempts and host.invitation is None
            else:
                host.expires = 0
            await refused(pair_guest_code("127.0.0.1", port, "a5k8r2", fingerprint, GUEST), ConnectionClosed)
            assert host.gateway is None
            await host.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        asyncio.run(test(Path(sys.argv[1]), Path(work)))
    print("PASS: certificate pin, one-time proof, explicit consent, abuse cases and launcher presence.")
