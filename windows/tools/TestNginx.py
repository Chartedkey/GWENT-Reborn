"""Test nginx upstream authentication with two disposable loopback servers."""
import hashlib
import http.client
import json
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.request
from zipfile import ZipFile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

base = Path(sys.argv[1]).resolve()
pins = json.loads(Path("security/dependencies.json").read_text())["gameRuntimeCandidates"]["nginx"]
version = pins["version"]
name = f"nginx-{version}"
download = urllib.request.urlopen(f"https://nginx.org/download/{name}.zip", timeout=30).read(32 * 1024 * 1024)
if hashlib.sha256(download).hexdigest() != pins["zipSha256"]:
    raise RuntimeError("Unexpected nginx SHA-256.")
archive = base / "nginx.zip"
archive.write_bytes(download)
with ZipFile(archive) as zipped:
    (base / "nginx.exe").write_bytes(zipped.read(f"{name}/nginx.exe"))
(base / "logs").mkdir()
(base / "temp").mkdir()

class Origin(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"local-server")

def endpoint(cert):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Origin)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(base / f"{cert}.crt", base / f"{cert}.key")
    server.socket = tls.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server

def response(port, route):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        connection.request("GET", route)
        result = connection.getresponse()
        return result.status, result.read()
    finally:
        connection.close()

with endpoint("local") as good, endpoint("unexpected") as bad:
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    config = f"""
    daemon off;
    master_process off;
    events {{ worker_connections 32; }}
    http {{
        access_log off;
        client_body_temp_path temp/client;
        proxy_temp_path temp/proxy;
        fastcgi_temp_path temp/fastcgi;
        uwsgi_temp_path temp/uwsgi;
        scgi_temp_path temp/scgi;
        server {{
            listen 127.0.0.1:{port};
            proxy_ssl_verify on;
            proxy_ssl_server_name on;
            proxy_ssl_name localhost;
            proxy_ssl_verify_depth 1;
            proxy_ssl_trusted_certificate "{(base / 'local.crt').as_posix()}";
            location /local {{ proxy_pass https://127.0.0.1:{good.server_port}; }}
            location /unexpected {{ proxy_pass https://127.0.0.1:{bad.server_port}; }}
        }}
    }}
    """
    (base / "nginx.conf").write_text(config, encoding="utf-8")
    process = subprocess.Popen([str(base / "nginx.exe"), "-p", base.as_posix() + "/", "-c", "nginx.conf"], cwd=base)
    try:
        for attempt in range(60):
            if process.poll() is not None:
                raise RuntimeError(f"nginx exited early: {(base / 'logs/error.log').read_text()}")
            try:
                status, body = response(port, "/local")
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise TimeoutError("nginx did not open its loopback listener.")
        if (status, body) != (200, b"local-server"):
            raise RuntimeError(f"nginx did not accept the expected certificate: {status}")
        status, _ = response(port, "/unexpected")
        if status != 502:
            raise RuntimeError(f"nginx accepted an unexpected certificate: {status}")
        print("PASS: nginx accepted only the expected local upstream TLS certificate.")
    finally:
        process.terminate()
        process.wait(timeout=10)
        good.shutdown()
        bad.shutdown()
