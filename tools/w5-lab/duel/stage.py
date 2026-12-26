"""Generate an isolated runner from the existing ai-harness. No production changes."""

from pathlib import Path
import sys
import shutil

base = Path(__file__).resolve().parents[2] / "ai-harness"
out = Path(sys.argv[1])
out.mkdir(exist_ok=True)
shutil.copyfile(base / "Match.csproj", out / "Match.csproj")
s = (base / "Program.cs").read_text()


def replace(a, b):
    global s
    assert s.count(a) == 1, a
    s = s.replace(a, b)


replace(
    "StartingPlayer = EStartingPlayer.Bottom,",
    'StartingPlayer = config.First == "P1" ? EStartingPlayer.Bottom : EStartingPlayer.Top,',
)
replace("record MatchConfig(string Client", "record MatchConfig(string First, string Client")
replace("string Endpoint);", "string Endpoint, int Clock, int Limit);")
replace(
    '    Environment.SetEnvironmentVariable("GWENT_AI_TIER"',
    '''    Environment.SetEnvironmentVariable("GWENT_REBORN_CLOCK_MS", side.Clock.ToString());
    Environment.SetEnvironmentVariable("GWENT_AI_TIER"''',
)
replace(
    "        if (settings.Oracle",
    """        if (settings.TimeBudgetMs != side.Clock || settings.Iterations != (side.Tier == "hard" ? 50000 : 100000))
            throw new Exception($"unexpected tier {side.Tier} {settings.TimeBudgetMs} {settings.Iterations}");
        if (side.Limit > 0) {
            settings.TimeBudgetMs=0;
            settings.Iterations=side.Limit;
            settings.Extend=1;
            settings.MulliganScale=1;
        }
        if (settings.Oracle""",
)
replace(
    "var search = new WorkerSearch([side.Endpoint]",
    "var search = side.Endpoint == \"\" ? null : new WorkerSearch(side.Endpoint.Split(',')",
)
replace(
    '        Emit("MATCH", new { winner',
    """        var rounds=game.RoundManager.Rounds.Where(r=>r!=null && r.Finished).ToArray();
        var scores=rounds.Select(r=>r.PlayerScores.ToArray()).ToArray();
        string opener=live.Moves.First(m=>m.Round==1 && (m.Move.Contains(" play ")||m.Move.EndsWith(" pass"))).Move.Substring(0,2);
        if (opener!=config.First) throw new Exception("opener mismatch "+opener+" vs "+config.First);
        Emit("MATCH", new { opener, scores, winner""",
)
if "--trace" in sys.argv:
    trace = Path(__file__).with_name("trace.cs.txt").read_text()
    replace("    bool finished = false", trace + "    bool finished = false")
    replace('            var result = decision.Result;', '            var result = decision.Result;\n            var state = Snapshot();')
    replace("hiddenFallbacks = result.HiddenFallbacks,", "state, hiddenFallbacks = result.HiddenFallbacks,")
(out / "Program.cs").write_text(s)
if len(sys.argv) > 2 and sys.argv[2] == "batch":
    replace(
        "var config = JsonSerializer.Deserialize<MatchConfig>",
        "var batch = JsonSerializer.Deserialize<MatchConfig[]>",
    )
    replace(
        "if (Host.Prepare(config.Client, config.Loader) != 0)",
        "var config=batch[0];\nif (Host.Prepare(config.Client, config.Loader) != 0)",
    )
    replace("return RunMatch(config);", """return RunMatch(batch);""")
    replace(
        "static int RunMatch(MatchConfig config)\n{",
        """static int RunMatch(MatchConfig[] batch)
{
    var config=batch[0];""",
    )
    replace(
        "    var first = ReadDeck(config.P1.Deck);",
        """    for(int k=0;k<batch.Length;k++) {
        config=batch[k];
        Emit("START",new { k,config.First,config.Seed });
        int status=Play();
        if(status!=0)return status;
    }
    return 0;
    int Play(){
    var first = ReadDeck(config.P1.Deck);""",
    )
    replace(
        "        return new FairPlayer(game.PlayerManager, seat, agent, config.Seed);",
        "        return new FairPlayer(game.PlayerManager, seat, agent, config.Seed);\n    }",
    )
    (out / "Program.cs").write_text(s)
    proj = out / "Match.csproj"
    proj.write_text(
        proj.read_text().replace("<OutputType>", "<AssemblyName>Batch</AssemblyName><OutputType>")
    )

elif len(sys.argv) > 2 and sys.argv[2] == "prior":
    replace("side.Clock.ToString()", 'side.Mode == "candidate" ? null : side.Clock.ToString()')
    (out / "Program.cs").write_text(s)
    proj = out / "Match.csproj"
    proj.write_text(
        proj.read_text().replace("<OutputType>", "<AssemblyName>Prior</AssemblyName><OutputType>")
    )
