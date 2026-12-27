"""Only build in a private copy, reusing W5.3.6 seeds and the signed-off inputs."""

import shutil
import subprocess
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
lab = here.parent
sys.path.insert(0, str(lab))
from suite import client, host, root


def make():
    subprocess.run([sys.executable, lab / "strategy" / "build_strategy.py"], check=True)
    old = root / "lab536"
    out = root / "lab538"
    out.mkdir(exist_ok=True)
    s = (old / "Program.cs").read_text()
    a = s.index('            if(side.Tier=="impossible" && !Trial.found')
    b = s.index("            string source", a)
    s = s[:a] + (here / "change.txt").read_text() + "\n" + s[b:]

    def change(before, after):
        nonlocal s
        if s.count(before) != 1:
            raise ValueError(before)
        s = s.replace(before, after)

    change("bool ContinuePlay, int Salt", "bool ContinuePlay, int Salt, string Test")
    change(
        "Trial.Begin(config.Salt);",
        """Trial.Begin(config.Salt);
    if(config.Test is not ("row" or "slot" or "target")) throw new InvalidDataException("test");""",
    )
    change("choice = result.Action.Key,", "choice = result.Action.Key, slot = result.Next?.Key,")
    change(
        "config.Salt,config.ContinuePlay,Trial.found",
        "config.Salt,config.ContinuePlay,config.Test,Trial.found",
    )
    s += """
static class Tactical {
    public static bool OnBoard(GameAction a) => a.Location.ToString() is "Melee" or "Ranged" or "Siege";
}
"""
    (out / "Program.cs").write_text(s)
    proj = out / "Match.csproj"
    proj.write_text(
        (old / proj.name).read_text().replace("<AssemblyName>Strategy", "<AssemblyName>Tactics")
    )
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
    shutil.copyfile(out / "dest/Tactics.dll", host / "Tactics.dll")


if __name__ == "__main__":
    make()
