"""Reproduce the W5.3.3 lab using an already prepared, private test directory."""

import concurrent.futures
import contextlib
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
import time

root = Path.cwd()
lab = Path(__file__).resolve().parent
host = Path(os.environ.get("H", root / "runtime/ai/dist/host-core")).resolve()
client = root / "client"
loader = root / "loader" / "MelonLoader"
deckroot = root / "runtime" / "ai" / "data" / "decks"
pins = {
    host / "GwentAI.dll": "06f537d507333787d09872bdcd894d435f7af5d3643020feb59e00d45c184988",
    host / "GwentHost.Core.dll": "011391f0b43a3ac6a353e729fd078af6da739e0d9e6e4691d9b7ed537b577488",
    client
    / "Gwent_Data/Managed/Assembly-CSharp.dll": "0f77d0b7ac9d00445a47c2921f6e003f7f0aaab081a47d2f2706a21c10d5b42f",
    client
    / "Gwent_Data/StreamingAssets/data_definitions": "52a7a46a7bb076a420008be9b2b95647d59e40239059c56e4549654f13f83e1e",
}


def build(trace=False):
    if not host.is_relative_to(root):
        raise ValueError("use a disposable host below this lab directory")
    for path, sha in pins.items():
        if hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            raise ValueError(f"unverified lab input {path.name}")
    for path in [
        loader / "MelonLoader.dll",
        deckroot / "layers.json",
        client / "UserData/GwentAI/cards/roles.json",
    ]:
        if not path.is_file():
            raise FileNotFoundError(path)
    for mode, name in [("clock", "Match"), ("batch", "Batch"), ("prior", "Prior")]:
        if trace and mode == "prior":
            continue
        out = root / ("build-" + mode)
        sp.run([sys.executable, lab / "stage.py", out, mode, *(["--trace"] if trace else [])], check=True)
        sp.run(
            [
                "dotnet",
                "build",
                out / "Match.csproj",
                "-c",
                "Release",
                "-o",
                out / "bin-out",
                "-p:HostDir=" + str(host),
                "-p:ClientDir=" + str(client),
                "-p:NuGetAudit=false",
            ],
            check=True,
        )
        shutil.copyfile(out / "bin-out" / (name + ".dll"), host / (name + ".dll"))


@contextlib.contextmanager
def worker(i):
    path = root / f"p{i}"
    with path.open("wb") as stream:
        p = sp.Popen(
            [
                "dotnet",
                host / "GwentHost.Core.dll",
                "--client",
                client,
                "--loader",
                loader,
                "--search-worker",
                "--port",
                "0",
                "--memory-limit",
                "2048",
            ],
            stdout=stream,
            stderr=sp.STDOUT,
        )
        try:
            until = time.monotonic() + 120
            while not re.search(rb"listening [0-9]+", path.read_bytes()):
                if p.poll() is not None or time.monotonic() >= until:
                    raise RuntimeError(f"worker {i} did not start")
                time.sleep(0.2)
            yield p
        finally:
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=10)
                except sp.TimeoutExpired:
                    p.kill()
                    p.wait()


def lane(i):
    for extra in [[], ["prior"]]:
        sp.run([sys.executable, lab / "run.py", str(i), *extra], check=True)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("do not disable assertions")
    if any(
        (root / f).exists() for f in ["p0", "p1", "p2", "p3", "matches.csv", "full01.log", "fast.log"]
    ):
        raise FileExistsError("run in a fresh lab directory")
    for key in list(os.environ):
        if key.startswith("GWENT_"):
            del os.environ[key]
    build()
    with contextlib.ExitStack() as stack:
        for i in range(4):
            stack.enter_context(worker(i))
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            jobs = [pool.submit(lane, i) for i in (0, 1)]
            jobs.append(pool.submit(sp.run, [sys.executable, lab / "series.py"], check=True))
            for job in jobs:
                job.result()
    files = sorted(
        p.stem for pattern in ["full??.log", "prior??????.log", "fast.log"] for p in root.glob(pattern)
    )
    sp.run([sys.executable, lab / "analyze.py", *files], check=True)
