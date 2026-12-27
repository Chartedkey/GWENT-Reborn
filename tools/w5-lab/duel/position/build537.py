"""Build the isolated W5.3.7 driver from the audited W5.3.6 layout."""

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
    out = root / "lab537"
    out.mkdir(exist_ok=True)
    s = (old / "Program.cs").read_text()
    s = s[: s.index("// Lab only, synchronous")]
    a = s.index("            var original=FairAgent.Seed")
    b = s.index("            string source", a)
    s = s[:a] + s[b:]

    def change(before, after):
        nonlocal s
        if s.count(before) != 1:
            raise ValueError(before)
        s = s.replace(before, after)

    change("    Trial.Install();", "")
    change("Trial.Begin(config.Salt);", "Reserve.Reset();")
    change(
        "config.Salt,config.ContinuePlay,Trial.found",
        "config.Experimental,Reserve.calls,Reserve.shifted,Reserve.adjustment",
    )
    change("bool ContinuePlay, int Salt", "bool Experimental")
    change(
        "        var belief = PracticeAI.DefaultBelief(prior);",
        """        if(side.Endpoint!="" || side.Limit!=(side.Tier=="impossible"?40:20))
            throw new InvalidOperationException("Fixed local budgets only");
        if(config.Experimental && side.Tier=="impossible")
            settings.Evaluator=new Reserve(settings.Evaluator,game,seat);
        var belief = PracticeAI.DefaultBelief(prior);""",
    )
    (out / "Program.cs").write_text(s + "\n" + (here / "reserve.txt").read_text())
    proj = out / "Match.csproj"
    proj.write_text(
        (old / proj.name).read_text().replace("<AssemblyName>Strategy", "<AssemblyName>Position")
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
    shutil.copyfile(out / "dest/Position.dll", host / "Position.dll")


if __name__ == "__main__":
    make()
