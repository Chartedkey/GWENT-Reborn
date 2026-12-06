"""Portable runtime smoke that takes no game files."""
import importlib
from pathlib import Path
import subprocess
import sys

def main():
    for name in ("websockets", "UnityPy", "TypeTreeGeneratorAPI", "tpk_ar", "PIL", "lz4"):
        importlib.import_module(name)
    root = Path(sys.executable).resolve().parent.parent
    subprocess.run([str(root / "dotnet/dotnet.exe"), "--list-runtimes"], check=True)
    subprocess.run([str(root / "python/python.exe"), str(root / "ai/scripts/windows_play.py"), "--help"], check=True)
    print("PASS: embedded Python and AI imports, bundled .NET and Windows entrypoint.")

if __name__ == "__main__":
    main()
