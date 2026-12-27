"""Resolve ambiguous first recorded changes in independent, untimed replays."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

from audit537 import data, seat
from run import run
from series537 import lane
from suite import client, host, root


def ambiguous(a, b):
    for x, y in zip(a[2], b[2]):
        if any(
            x[k] != y[k] for k in ("state", "seat", "index", "seed", "request", "choice", "round")
        ):
            return (
                x["seat"] != seat(a[0])
                or x["round"] != 1
                or any(x[k] != y[k] for k in ("state", "seat", "index", "seed", "request", "round"))
            )
    return True


def cases():
    return [
        i
        for i, (x, y) in enumerate(zip(data("reserve0"), data("reserve1"), strict=True))
        if ambiguous(x, y)
    ]


def build():
    if not host.is_relative_to(root) or host == root:
        raise ValueError("use a scratch directory")
    old = root / "lab537"
    out = root / "slots537"
    out.mkdir()
    proj = out / "Match.csproj"
    proj.write_text(
        (old / proj.name).read_text().replace("<AssemblyName>Position", "<AssemblyName>Slots")
    )
    s = (old / "Program.cs").read_text()
    assert s.count("choice = result.Action.Key,") == 1
    s = s.replace(
        "choice = result.Action.Key,", "choice = result.Action.Key, slot = result.Next?.Key,"
    )
    (out / "Program.cs").write_text(s)
    subprocess.run(
        [
            "dotnet",
            "build",
            proj,
            "-o",
            out / "dest",
            "-c",
            "Release",
            "-p:HostDir=" + str(host),
            "-p:ClientDir=" + str(client),
            "-p:NuGetAudit=false",
        ],
        check=True,
    )
    shutil.copyfile(out / "dest/Slots.dll", host / "Slots.dll")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    if sys.argv[1] == "build":
        build()
    else:
        for key in list(os.environ):
            if key.startswith("GWENT_"):
                del os.environ[key]
        l = int(sys.argv[1])
        ids = cases()
        name = f"slots{l}"
        if Path(name + ".log").exists():
            raise FileExistsError(name)
        print(ids, flush=True)
        if ids:
            run(name, [v for i, v in enumerate(lane(l)) if i in ids], "Slots")
