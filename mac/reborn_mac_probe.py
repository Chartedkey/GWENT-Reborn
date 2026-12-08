"""Probes only the two local TLS endpoints. No system trust changes."""
import base64
import hashlib
from pathlib import Path
import socket
import ssl
import subprocess
import tempfile


def certificate_pin(path):
    certificate = ssl.PEM_cert_to_DER_cert(path.read_text(encoding="ascii"))
    return base64.b64encode(hashlib.sha256(certificate).digest()).decode("ascii")


def verify_tls(frontend, backend):
    trusted = Path(__file__).resolve().parents[1] / ".runtime/certs/fake.crt"

    def connect(port, ca):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cafile=str(ca))
        with socket.create_connection(("127.0.0.1", port), timeout=5) as conn:
            with context.wrap_socket(conn, server_hostname="localhost") as tls:
                return tls.getpeercert(binary_form=True)

    with tempfile.TemporaryDirectory() as work:
        cert = Path(work) / "unexpected.crt"
        subprocess.run(["/usr/bin/openssl", "req", "-x509", "-newkey", "rsa:2048",
                        "-nodes", "-days", "1", "-subj", "/CN=localhost",
                        "-keyout", str(Path(work) / "unexpected.key"), "-out", str(cert)],
                       check=True, capture_output=True)
        expected = ssl.PEM_cert_to_DER_cert(trusted.read_text(encoding="ascii"))
        for port in (frontend, backend):
            if connect(port, trusted) != expected:
                raise RuntimeError(f"Unexpected certificate on port {port}")
            try:
                connect(port, cert)
            except ssl.SSLCertVerificationError:
                print(f"PASS: TLS accepts the installation certificate and rejects unrelated trust on {port}", flush=True)
            else:
                raise RuntimeError(f"Unexpected trust on port {port}")
