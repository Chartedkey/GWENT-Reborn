"""Control: same wrapper, zero change in values. Check actual C# formula before replay."""

import os
import shutil
import subprocess
from pathlib import Path

from run import run
from series537 import lane
from suite import client, host, root


def neutral():
    if not host.is_relative_to(root) or host == root or Path("neutral.log").exists():
        raise ValueError("use a new scratch directory")
    old = root / "lab537"
    out = root / "neutral537"
    out.mkdir()
    proj = out / "Match.csproj"
    proj.write_text(
        (old / proj.name).read_text().replace("<AssemblyName>Position", "<AssemblyName>Neutral")
    )
    s = (old / "Program.cs").read_text()
    assert s.count("return value;\n    }\n}") == 1
    s = s.replace("return value;\n    }\n}", "return p;\n    }\n}")
    s = s.replace(
        "    Reserve.Reset();",
        """    Reserve.Reset();
    for(int q=0;q<=100;q++)
    for(int gap=-6;gap<=6;gap++)
    for(int r=-8;r<=8;r++) {
        double p=q/100.0;
        var a=Reserve.Adjust(p,gap,r*.15,true);
        var b=Reserve.Adjust(1-p,-gap,-r*.15,false);
        if(!double.IsFinite(a) || a<0 || a>1 || Math.Abs(a-p)>0.0400001 || Math.Abs(a+b-1)>1e-10
           || a>Reserve.Adjust(p,gap+1,r*.15,true)
           || a>Reserve.Adjust(p,gap,r*.15,false))
            throw new InvalidOperationException("Bad reserve adjustment");
    }""",
    )
    assert "Bad reserve adjustment" in s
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
    shutil.copyfile(out / "dest/Neutral.dll", host / "Neutral.dll")
    controls = [dict(c, Experimental=True) for i, c in enumerate(lane(0)) if i in (0, 1, 24, 25)]
    for key in list(os.environ):
        if key.startswith("GWENT_"):
            del os.environ[key]
    run("neutral", controls, "Neutral")


if __name__ == "__main__":
    neutral()
