"""Run the pinned backend's invitation path with two disposable SQLite users."""
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from relay_probe import make_tls, HOST

BACKEND_HASH = "354931967f957d44d3e52484dd2931cf09600fcff8db80c8e5e303864a54a258"


def run(root, folder):
    certs = folder / "certs"
    _, client_tls = make_tls(root, certs)
    data = folder / "profiles"
    data.mkdir()
    os.environ.update(GWENT_BIND_HOST=HOST, GWENT_SERVER_IP=HOST, GWENT_USE_SQLITE="1",
                      GWENT_DATA_DIR=str(data), GWENT_CERT_DIR=str(certs))
    file = root / "server/deploy/server.py"
    source = file.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(source).hexdigest() != BACKEND_HASH:
        raise ValueError("Expected the pinned Gwent AI 0.5.0 backend source")
    text = source.decode("utf-8")
    # Keep handlers and TLS intact. The harness owns thread lifetime and ports.
    edits = {
        "(BIND_HOST, 8443)": "(BIND_HOST, 0)",
        '("127.0.0.1", 8444)': '("127.0.0.1", 0)',
        "(BIND_HOST, 8447)": "(BIND_HOST, 0)",
        "_threading.Thread(target=internal_server.serve_forever, daemon=True).start()": "",
        "_threading.Thread(target=internal_server2.serve_forever, daemon=True).start()": "",
        "\nserver.serve_forever()": "\n",
    }
    for old, new in edits.items():
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    namespace = {"__file__": str(file), "__name__": "b0_backend"}
    sys.path.insert(0, str(file.parent))
    exec(compile(text, str(file), "exec"), namespace)
    servers = [namespace[name] for name in ("server", "internal_server", "internal_server2")]
    threads = [threading.Thread(target=s.serve_forever, daemon=True) for s in servers]
    for thread in threads:
        thread.start()
    try:
        verify(servers[0].server_port, servers[2].server_port, client_tls)
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
        for thread in threads:
            thread.join(3)
            assert not thread.is_alive()


def verify(api_port, delivery_port, tls):
    def request(path, data=None, token=None, delivery=False):
        encoded = None if data is None else json.dumps(data).encode("utf-8")
        headers = {"Host": "auth.gog.com", "Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        base = f"http://{HOST}:{delivery_port}" if delivery else f"https://{HOST}:{api_port}"
        with urlopen(Request(base + path, encoded, headers=headers),
                     context=None if delivery else tls, timeout=4) as response:
            payload = response.read()
            return json.loads(payload) if payload else None

    def profile(name):
        registered = request("/register", {"username": name})
        logged = request("/login", {"username": name, "id": registered["id"]})
        auth = request("/token?" + urlencode({"refresh_token": logged["refresh_token"]}))
        return registered["id"], auth["access_token"]

    alice, bob = profile("B0-Alice"), profile("B0-Bob")

    def send(owner, guest):
        invitation = request("/invitations", {"game_version": "14", "invited_user_id": guest[0]}, owner[1])
        address = f"/internal/game_invitations/{guest[0]}"
        request(address, {"sender_id": owner[0], "connection_string": str(invitation["id"])}, delivery=True)
        pending = request(f"/internal/game_invitations/pending/{guest[0]}", delivery=True)
        assert pending["inv_id"] == str(invitation["id"])
        assert "inv_id" not in request(f"/internal/game_invitations/pending/{guest[0]}", delivery=True)
        return f"/invitations/{invitation['id']}"

    rejected = send(alice, bob)
    request(rejected + "/declination", {}, bob[1])
    status = request(rejected, token=alice[1])
    assert status["lobby_id"] is None and bob[0] in status["declined_by"]
    for owner, guest in ((alice, bob), (bob, alice)):
        accepted = send(owner, guest)
        request(accepted + "/acceptance", {}, guest[1])
        request(accepted + "/confirmation", {}, guest[1])
        assert request(accepted, token=owner[1])["lobby_id"] is None
        request(accepted + "/confirmation", {}, owner[1])
        first = request(accepted, token=owner[1])
        second = request(accepted, token=guest[1])
        assert first["lobby_id"] is not None and first["lobby_id"] == second["lobby_id"]
        assert first["access_key"] == f"host-key-{owner[0]}"
        assert second["access_key"] == f"client-key-{guest[0]}"
    print("Pinned backend: two SQLite logins, delivery, decline, accept, both confirmations and swapped owner PASS")


if __name__ == "__main__":
    import subprocess
    import tempfile

    if len(sys.argv) == 4 and sys.argv[1] == "--worker":
        run(Path(sys.argv[2]).resolve(), Path(sys.argv[3]))
    elif len(sys.argv) == 2:
        # Keep the temporary directory in the parent. SQLite's Windows file
        # handles are released before the parent removes the fixture.
        with tempfile.TemporaryDirectory(prefix="reborn-b0-invite-") as directory:
            subprocess.run(
                [sys.executable, "-X", "utf8", "-B", __file__, "--worker", sys.argv[1], directory],
                check=True,
                timeout=45,
            )
    else:
        raise SystemExit("Usage: invitation_probe.py <extracted Gwent AI 0.5.0 package>")
