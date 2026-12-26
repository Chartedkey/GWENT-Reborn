"""Only generate lab runners in the disposable directory, never in the installation."""

import hashlib
import shutil
import subprocess as sp
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent))

from suite import client, host, pins, root


def build(name):
    if name not in (
        "Ready",
        "Probe",
        "Scope",
        "SettleLab",
        "TargetLab",
        "LinkLab",
        "FinishLab",
        "InspectLab",
    ):
        raise ValueError(name)
    if not host.is_relative_to(root) or host == root:
        raise ValueError("use a disposable host below the working directory")
    for f, sha in pins.items():
        if hashlib.sha256(f.read_bytes()).hexdigest() != sha:
            raise ValueError(f.name)
    mode = "clock" if name == "Ready" else "batch"
    out = root / ("review-" + name)
    sp.run([sys.executable, here.parent / "stage.py", out, mode, "--trace"], check=True)
    cs = out / "Program.cs"
    s = cs.read_text()

    def sub(a, b):
        nonlocal s
        assert s.count(a) == 1, a
        s = s.replace(a, b)

    sub(
        "hiddenFallbacks = result.HiddenFallbacks,",
        "tie=result.TieBreak, hiddenFallbacks = result.HiddenFallbacks,",
    )
    if name == "Ready":
        sub(
            "    var p1 = Player",
            """    bool warm = config.Seed == 99991;
    var ready = new HashSet<EPlayerId>();
    var p1 = Player""",
        )
        sub(
            "        var agent = new FairAgent",
            """        if (warm) {
            search!.ReadyGraceMs=30000;
            settings.TimeBudgetMs=700;
        }
        var agent = new FairAgent""",
        )
        sub(
            '            string source = result.Source ?? "";',
            """            string source = result.Source ?? "";
            if (warm && decision.Stat.Request.ToString()=="PlayCard" && source.StartsWith("workers 1/1/1 "))
                ready.Add(seat);""",
        )
        sub(
            "            if (live.Moves.Count > moves)",
            """            if (warm && ready.Count==2) {
                Emit("READY",new { seconds=timer.Elapsed.TotalSeconds, moves=live.Moves.Count });
                return 0;
            }
            if (live.Moves.Count > moves)""",
        )
    elif name in ("Probe", "Scope", "SettleLab", "TargetLab", "LinkLab", "FinishLab", "InspectLab"):
        if name in ("FinishLab", "InspectLab"):
            sub("    var prior = Roster.Load", "    Finish.Install();\n    var prior = Roster.Load")
            sub('        Emit("MATCH",', '        Finish.Stats();\n        Emit("MATCH",')
            s += "\n" + (here / "finish.txt").read_text()
        if name == "InspectLab":
            sub(
                "    static int selected, redundant, sent;",
                "    static int selected, redundant, sent; public static string step=string.Empty;",
            )
            sub(
                "                return !full;",
                '                step=$"{r.GetType().Name} min={r.MinTargets} max={r.MaxTargets} picked={selectedAtFinish} skipped={full} active={!r.Expired} options={(r is RequestCardTargetsAction c ? c.ValidTargets.Count() : -1)}";\n                return true;',
            )
            sub(
                "                bool full=",
                "                int selectedAtFinish=ReferenceEquals(previous,r)?selected:r.GetNumSelectedTargets();\n                bool full=",
            )
        if name in ("LinkLab", "InspectLab"):
            sub("    var prior = Roster.Load", "    Link.Install();\n    var prior = Roster.Load")
            sub('        Emit("MATCH",', '        Link.Stats();\n        Emit("MATCH",')
            s += "\n" + (here / "link.txt").read_text()
        if name in ("SettleLab", "TargetLab"):
            sub("    var prior = Roster.Load", "    Settle.Install();\n    var prior = Roster.Load")
            sub('        Emit("MATCH",', '        Settle.Stats();\n        Emit("MATCH",')
            s += "\n" + (here / "settle.txt").read_text()
            if name == "TargetLab":
                sub(
                    "__0 is not RequestPlayCardAction",
                    "(__0 is not RequestPlayCardAction && __0 is not ARequestTargetsAction)",
                )
        if name != "Probe":
            sub(
                "        agent.OnDecision = decision =>",
                "        agent.ObserveSearch = (_,_) => new Report.Scope();\n        agent.OnDecision = decision =>",
            )
            sub(
                "        var belief = PracticeAI.DefaultBelief(prior);",
                '        settings.CloneExact = Environment.GetEnvironmentVariable("LAB_COPY")=="1";\n        Emit("COPY",new {seat=seat.ToString(),settings.CloneExact});\n        var belief = PracticeAI.DefaultBelief(prior);',
            )
        sub("var batch = ", "Report.Attach();\nvar batch = ")
        sub("    int Play(){", "    int Play(){ Report.changed=false;")
        sub(
            "            var state = Snapshot();",
            "            var state = Snapshot();\n" + (here / "observe.txt").read_text(),
        )
        s += "\n" + (here / "report.txt").read_text()
        if name == "Probe":
            # The paired replay records stacks but has no search-phase observer.
            s = (
                s[: s.index("    public static bool searching;")]
                + s[s.index("    public Report(TextWriter sink)") :]
            )
            sub(
                '        if(kind!=null) inner.WriteLine("PHASE "+kind+" "+(searching?"search":"live"));\n',
                "",
            )
        if name in ("LinkLab", "InspectLab"):
            sub(
                "        if(kind!=null && printed.Add(kind))",
                "        if(kind!=null) inner.WriteLine(Link.Describe(value,kind));\n        if(kind!=null && printed.Add(kind))",
            )
        if name == "InspectLab":
            sub(
                "new{kind, move, same, valid, parsed=m.Success}",
                "new{kind,move,same,valid,parsed=m.Success,detail=Finish.step}",
            )
    else:
        raise ValueError(name)
    cs.write_text(s)
    proj = out / "Match.csproj"
    proj.write_text(
        proj.read_text()
        .replace("<AssemblyName>Batch</AssemblyName>", "")
        .replace("<OutputType>", f"<AssemblyName>{name}</AssemblyName><OutputType>")
    )
    sp.run(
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
        raise RuntimeError("enable assertions")
    build(sys.argv[1])
