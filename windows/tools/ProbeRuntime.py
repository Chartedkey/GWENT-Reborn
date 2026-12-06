"""Portable runtime smoke that takes no game files."""
import ctypes
from ctypes import wintypes
import importlib
from pathlib import Path
import shutil
import subprocess
import sys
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


def main():
    for name in ("websockets", "UnityPy", "TypeTreeGeneratorAPI", "tpk_ar", "PIL", "lz4"):
        importlib.import_module(name)
    root = Path(sys.executable).resolve().parent.parent
    subprocess.run([str(root / "dotnet/dotnet.exe"), "--list-runtimes"], check=True)
    python = str(root / "python/python.exe")
    subprocess.run([python, "-B", str(root / "RunRuntime.py"), "--help"], check=True)
    job_cleanup(python)
    import host_core_deps
    with TemporaryDirectory() as temp:
        host = Path(temp) / "host-core"
        shutil.copytree(root / "ai/dist/host-core", host)
        host_core_deps.install(host_core=host, downloads=root / "ai/.local/downloads/nuget")
    print("PASS: abrupt job-owner exit terminates its child and locked worker dependencies materialize offline.")
    print("PASS: embedded Python and AI imports, bundled .NET and Windows entrypoint.")

if __name__ == "__main__":
    main()
