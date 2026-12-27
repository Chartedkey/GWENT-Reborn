"""Generate and build only inside the scratch lab, reusing W5.3.4 lifecycle."""

import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent))
from suite import client, host, pins, root


def build(watch=False, reference=False):
    if watch and reference:
        raise ValueError("use one mode")
    name = "Reference" if reference else "Observer" if watch else "Strategy"
    if not host.is_relative_to(root) or host == root:
        raise ValueError("use a disposable copy")
    for f, sha in pins.items():
        if hashlib.sha256(f.read_bytes()).hexdigest() != sha:
            raise ValueError(f.name)
    out = root / ("ref536" if reference else "observe536" if watch else "lab536")
    subprocess.run([sys.executable, here.parent / "stage.py", out, "batch", "--trace"], check=True)
    file = out / "Program.cs"
    s = file.read_text()

    def change(a, b):
        nonlocal s
        if s.count(a) != 1:
            raise ValueError(a)
        s = s.replace(a, b)

    change("    var prior = Roster.Load", "    Trial.Install();\n    var prior = Roster.Load")
    change(
        "SeatConfig P1, SeatConfig P2);",
        "SeatConfig P1, SeatConfig P2, bool ContinuePlay, int Salt);",
    )
    change(
        "    int Play(){",
        """    int Play(){
    Trial.Begin(config.Salt);
    using var process=Process.GetCurrentProcess();
    var startCpu=process.TotalProcessorTime;""",
    )
    change(
        '        Emit("MATCH",',
        """        Emit("COST",new { cpuMs=(process.TotalProcessorTime-startCpu).TotalMilliseconds,config.Salt,config.ContinuePlay,Trial.found });
        Emit("MATCH",""",
    )
    change(
        "            var state = Snapshot();",
        "            var state = Snapshot();\n" + (here / "check.txt").read_text(),
    )
    change(
        "hiddenFallbacks = result.HiddenFallbacks,",
        "tie=result.TieBreak, hiddenFallbacks = result.HiddenFallbacks,",
    )
    if reference:
        change("bool ContinuePlay, int Salt);", "bool ContinuePlay, int Salt, int ReferenceSeed);")
        change(
            "var agent = new FairAgent(settings, belief, checkFairness: false, search);",
            'var agent = new ReferenceAgent(settings,belief,side.Tier=="impossible"?config.ReferenceSeed:-1);',
        )
        s += """
sealed class ReferenceAgent : FairAgent {
    readonly int target;
    public ReferenceAgent(SearchSettings settings,Belief belief,int target):base(settings,belief,false,null){this.target=target;}
    protected override int DecisionBudget(int seed,out bool? full){
        full=null;
        return seed==target?400:0;
    }
}
"""
    if watch:
        change("    Trial.Install();", "    Watch.Install();\n    Trial.Install();")
        change('        Emit("COST",', '        Watch.Stats();\n        Emit("COST",')
        change("var batch = ", "Report.Attach();\nvar batch = ")
        s += (
            "\n"
            + (here / "watch.txt").read_text()
            + "\n"
            + (here.parent / "review" / "report.txt").read_text()
        )
        change("    public static bool changed;", "")
        change(
            '        if(kind!=null) inner.WriteLine("PHASE "+kind+" "+(searching?"search":"live"));',
            "        if(kind!=null) Watch.Signal();",
        )
    file.write_text(s + "\n" + (here / "policy.txt").read_text())
    proj = out / "Match.csproj"
    proj.write_text(proj.read_text().replace("<AssemblyName>Batch", "<AssemblyName>" + name))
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
    shutil.copyfile(out / "dest" / (name + ".dll"), host / (name + ".dll"))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    build("--watch" in sys.argv, "--reference" in sys.argv)
