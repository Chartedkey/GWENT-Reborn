"""Probe TCP and UDP using sockets owned by the account running this process."""
import socket
import subprocess
import sys

helper, mode, lan = sys.argv[1:]
restricted = mode == "restricted"
status = subprocess.run([helper, "verify"], capture_output=True, text=True)
if restricted and status.returncode:
    raise RuntimeError(status.stderr)
if not restricted and status.returncode == 0:
    raise RuntimeError("Unrestricted account unexpectedly verified the game policy")

def probe(family, host, port, transport, expected):
    with socket.socket(family, transport) as server, socket.socket(family, transport) as client:
        server.settimeout(1.0)
        client.settimeout(1.0)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((host, port))
        if transport == socket.SOCK_STREAM:
            server.listen()
        try:
            if transport == socket.SOCK_STREAM:
                client.connect(server.getsockname())
                with server.accept()[0] as peer:
                    client.sendall(b"probe")
                    accepted = peer.recv(5) == b"probe"
            else:
                client.sendto(b"probe", server.getsockname())
                accepted = server.recvfrom(5)[0] == b"probe"
        except (TimeoutError, PermissionError, ConnectionRefusedError):
            accepted = False
        if accepted != expected:
            raise RuntimeError(f"Unexpected result: family={family}; host={host}; port={port}; transport={transport}; accepted={accepted}")

for family, local in ((socket.AF_INET,"127.0.0.1"), (socket.AF_INET6,"::1")):
    probe(family, local, 39057, socket.SOCK_STREAM, True)
    probe(family, local, 39058, socket.SOCK_STREAM, not restricted)
    probe(family, local, 39057, socket.SOCK_DGRAM, not restricted)
if lan:
    probe(socket.AF_INET, lan, 39057, socket.SOCK_STREAM, not restricted)
    probe(socket.AF_INET, lan, 39057, socket.SOCK_DGRAM, not restricted)
print(f"PASS: WFP {mode} TCP/UDP IPv4/IPv6")
