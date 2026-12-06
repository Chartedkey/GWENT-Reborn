"""Portable runtime smoke that takes no game files."""
import ctypes
from ctypes import wintypes
import importlib
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import sys
import time
from tempfile import TemporaryDirectory

def job_cleanup(python):
    fixture = (
        "import subprocess, sys, time, winjob; "
        "job = winjob.Job(); job.add_current(); "
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], "
        "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); print(child.pid, flush=True); time.sleep(60)"
    )
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.OpenProcess.restype = wintypes.HANDLE
    api.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    api.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    api.WaitForSingleObject.restype = wintypes.DWORD
    api.CloseHandle.argtypes = [wintypes.HANDLE]
    parent = subprocess.Popen([python, "-B", "-c", fixture], stdout=subprocess.PIPE, text=True)
    child = None
    try:
        child = api.OpenProcess(0x00100000, False, int(parent.stdout.readline()))
        if not child:
            raise ctypes.WinError(ctypes.get_last_error())
        parent.kill()
        parent.wait(timeout=10)
        if api.WaitForSingleObject(child, 10000) != 0:
            raise RuntimeError("A child process survived termination of its Windows job owner.")
    finally:
        if parent.poll() is None:
            parent.kill()
            parent.wait(timeout=10)
        if child:
            api.CloseHandle(child)


def check_tcp_audit(address):
    import os
    from windows_session import tcp_listeners
    for host in ("127.0.0.1", address):
        with socket.socket() as listener:
            listener.bind((host, 0))
            listener.listen()
            with socket.create_connection(listener.getsockname(), timeout=5) as outgoing:
                with listener.accept()[0]:
                    if host not in tcp_listeners({os.getpid()}, peers=True):
                        raise RuntimeError("The session TCP probe missed an established connection.")
    print("PASS: the session TCP probe sees loopback and non-loopback peers on actual Windows sockets.")


def check_packaged_backend(root, python):
    import selfsigned
    from windows_session import tcp_listeners
    with TemporaryDirectory() as temp:
        temp = Path(temp)
        data = temp / "data"
        data.mkdir()
        certs = temp / "certs"
        selfsigned.write(certs)
        env = dict(os.environ, GWENT_CERT_DIR=str(certs), GWENT_DATA_DIR=str(data),
                   GWENT_BIND_HOST="127.0.0.1", GWENT_SERVER_IP="127.0.0.1", GWENT_USE_SQLITE="1")
        script = root / "ai/server/deploy/server.py"
        with (temp / "backend.log").open("w+", encoding="utf-8") as log:
            backend = subprocess.Popen([python, "-B", str(script)], env=env, stdout=log, stderr=log)
            try:
                local_tls = ssl.create_default_context(cafile=str(certs / "fake.crt"))
                for _ in range(60):
                    if backend.poll() is not None:
                        log.seek(0)
                        raise RuntimeError(f"Packaged backend stopped: {log.read()}")
                    try:
                        sock = socket.create_connection(("127.0.0.1", 8443), 0.5)
                    except (ConnectionRefusedError, TimeoutError):
                        time.sleep(0.1)
                        continue
                    with sock:
                        sock.settimeout(4)
                        with local_tls.wrap_socket(sock, server_hostname="127.0.0.1"):
                            break
                else:
                    raise RuntimeError("Packaged backend did not start.")
                if not (data / "gwent.db").is_file() or set(tcp_listeners({backend.pid})) != {"127.0.0.1"}:
                    raise RuntimeError("Packaged backend did not use SQLite and loopback.")
                with socket.create_connection(("127.0.0.1", 8443), 1) as sock:
                    try:
                        with ssl.create_default_context().wrap_socket(sock, server_hostname="127.0.0.1"):
                            raise RuntimeError("Untrusted server certificate was accepted.")
                    except ssl.SSLCertVerificationError:
                        pass
            finally:
                if backend.poll() is None:
                    backend.terminate()
                    backend.wait(timeout=10)
        print("PASS: packaged Python started the real SQLite backend on Windows loopback and enforced TLS.")


def main():
    for name in ("websockets", "UnityPy", "TypeTreeGeneratorAPI", "tpk_ar", "PIL", "lz4"):
        importlib.import_module(name)
    root = Path(sys.executable).resolve().parent.parent
    subprocess.run([str(root / "dotnet/dotnet.exe"), "--list-runtimes"], check=True)
    python = str(root / "python/python.exe")
    subprocess.run([python, "-B", str(root / "RunRuntime.py"), "--help"], check=True)
    job_cleanup(python)
    check_packaged_backend(root, python)
    if len(sys.argv) > 1:
        check_tcp_audit(sys.argv[1])
    import host_core_deps
    with TemporaryDirectory() as temp:
        host = Path(temp) / "host-core"
        shutil.copytree(root / "ai/dist/host-core", host)
        host_core_deps.install(host_core=host, downloads=root / "ai/.local/downloads/nuget")
    print("PASS: abrupt job-owner exit terminates its child and locked worker dependencies materialize offline.")
    print("PASS: embedded Python and AI imports, bundled .NET and Windows entrypoint.")

if __name__ == "__main__":
    main()
