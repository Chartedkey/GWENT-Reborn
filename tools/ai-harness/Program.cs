using System.Diagnostics;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Text.Json;
using GwentAI.Practice;
using GwentAI.Search;
using GwentCore;
using GwentGameplay;
using GwentGameplay.Settings;
using GwentHost;

if (args is not [var configPath])
    throw new ArgumentException("Expected one match configuration JSON.");

var config = JsonSerializer.Deserialize<MatchConfig>(File.ReadAllText(configPath))
    ?? throw new InvalidDataException("Missing match configuration.");
if (Host.Prepare(config.Client, config.Loader) != 0)
    return 1;
return RunMatch(config);

// The game's assemblies are resolved by Host.Prepare before the JIT sees these types.
[MethodImpl(MethodImplOptions.NoInlining)]
static int RunMatch(MatchConfig config)
{
    var shared = Host.Engine(config.Client, out _, out var logger);
    var prior = Roster.Load(Path.Combine(config.Prior, "roster"),
        Path.Combine(config.Prior, "layers.json")).Prior(null);
    if ((config.P1.Mode == "candidate" || config.P2.Mode == "candidate")
        && typeof(WorkerSearch).GetMethod("RebornMulligan", BindingFlags.Instance | BindingFlags.NonPublic) is null)
        throw new InvalidOperationException("Candidate requires the existing Reborn 4A Mulligan patch.");

    var first = ReadDeck(config.P1.Deck);
    var second = ReadDeck(config.P2.Deck);
    var battle = new BattleSettings
    {
        P1 = new PlayerSettings(new PlayerInfo { Name = first.Name }, first.ToBattleDeck()),
        P2 = new PlayerSettings(new PlayerInfo { Name = second.Name }, second.ToBattleDeck()),
        StartingPlayer = EStartingPlayer.Bottom,
        ShowIntro = false,
        EnableTimers = false,
        EnableTimeout = false,
        GameID = (ulong)(uint)config.Seed,
        VisualSeed = config.Seed,
    };
    using var match = new GameInstance(logger, EGameMode.SinglePlayer, shared, battle);
    var game = match.GameController;
    var p1 = Player(EPlayerId.P1, config.P1);
    var p2 = Player(EPlayerId.P2, config.P2);

    game.Setup(EPlayerId.P1, p1, p2);
    game.RandomGenerator.Copy(new MersenneTwisterRandom(config.Seed));
    var live = LiveGame.Begin(game, config.Seed);
    bool finished = false;
    int ended = 0, turnsP1 = 0, turnsP2 = 0, turnsEnded = 0;
    game.EventManager.OnTurnStarted.CoreEvent.AddListener(seat =>
    {
        if (seat == EPlayerId.P1) turnsP1++;
        else if (seat == EPlayerId.P2) turnsP2++;
    });
    game.EventManager.OnTurnEnded.CoreEvent.AddListener(_ => turnsEnded++);
    string? winner = null, finishReason = null;
    game.EventManager.OnGameEnded.CoreEvent.AddListener((victor, reason) =>
    {
        finished = true;
        ended++;
        winner = Winner(victor);
        finishReason = reason.ToString();
    });
    var timer = Stopwatch.StartNew();
    try
    {
        match.Start();
        int moves = 0, stall = 0, requestsP1 = 0, requestsP2 = 0;
        while (!finished)
        {
            match.Update();
            // Phase and tier are read from process settings. Think is synchronous,
            // so applying the seat's settings here also covers all secondary searches.
            if (!finished)
            {
                SetMode(config.P1);
                if (p1.Think()) requestsP1++;
            }
            if (!finished)
            {
                SetMode(config.P2);
                if (p2.Think()) requestsP2++;
            }
            if (live.Moves.Count > moves)
            {
                stall = 0;
                moves = live.Moves.Count;
            }
            else if (!finished && ++stall > Replica.StallUpdates)
            {
                Console.Error.WriteLine($"Engine stalled after {moves} recorded moves.");
                return 2;
            }
        }
        timer.Stop();
        // Read only the live game after the engine's final update. A tied
        // round has both winner flags and awards a crown to both players.
        var manager = game.RoundManager;
        var rounds = manager.Rounds.Where(r => r != null && r.Finished).Select(r => new
        {
            id = r.Id, p1 = r.PlayerScores[0], p2 = r.PlayerScores[1],
            winner = Winner(r.WinnerId), turnIndex = r.TurnIndex
        }).ToArray();
        Emit("MATCH", new
        {
            winner, finishReason, ended, engineWinner = Winner(manager.GetWinner()),
            crownsP1 = game.PlayerManager.GetPlayer(EPlayerId.P1).Crowns,
            crownsP2 = game.PlayerManager.GetPlayer(EPlayerId.P2).Crowns,
            rounds, turns = turnsP1 + turnsP2, turnsP1, turnsP2, turnsEnded,
            moves, requestsP1, requestsP2, seconds = timer.Elapsed.TotalSeconds
        });
        return 0;
    }
    finally
    {
        live.End();
    }

    FairPlayer Player(EPlayerId seat, SeatConfig side)
    {
        SetMode(side);
        Environment.SetEnvironmentVariable("GWENT_AI_THINK_MS", side.ThinkMs.ToString());
        var settings = PracticeAI.DefaultSettings(typeof(PracticeAI).Assembly);
        Tiers.Apply(Tiers.Parse(side.Tier), settings);
        if (settings.Oracle || settings.HandOracle || settings.ListOracle)
            throw new InvalidOperationException("An oracle setting is enabled.");
        var belief = PracticeAI.DefaultBelief(prior);
        var search = new WorkerSearch([side.Endpoint], settings, belief, prior, Console.Error.WriteLine);
        var agent = new FairAgent(settings, belief, checkFairness: false, search);
        agent.OnDecision = decision =>
        {
            var result = decision.Result;
            string source = result.Source ?? "";
            Emit("DECISION", new
            {
                seat = seat.ToString(), request = decision.Stat.Request, index = decision.Stat.Index,
                seed = decision.Seed, round = decision.Stat.Round, choice = result.Action.Key,
                milliseconds = decision.Stat.Ms, simulations = result.Iterations, unfinished = result.Unfinished,
                fallback = source.StartsWith("local: ", StringComparison.Ordinal)
                    || source == "mulligan: workers unavailable",
                budgetKeep = source == "mulligan: budget exhausted",
                hiddenFallbacks = result.HiddenFallbacks, source,
            });
        };
        Emit("SETTINGS", new
        {
            seat = seat.ToString(), mode = side.Mode, tier = side.Tier, timeBudgetMs = settings.TimeBudgetMs,
            settings.Iterations, settings.Extend, settings.MulliganScale,
        });
        return new FairPlayer(game.PlayerManager, seat, agent, config.Seed);
    }
}

static string Winner(EPlayerId id) => id switch
{
    EPlayerId.P1 => "P1",
    EPlayerId.P2 => "P2",
    EPlayerId.AllPlayers => "draw",
    _ => "invalid"
};

static void SetMode(SeatConfig side)
{
    Environment.SetEnvironmentVariable("GWENT_AI_TIER", side.Tier);
    Environment.SetEnvironmentVariable("GWENT_REBORN_MULLIGAN", side.Mode == "candidate" ? "phase" : null);
}

static void Emit(string kind, object value)
{
    Console.WriteLine(kind + " " + JsonSerializer.Serialize(value));
    Console.Out.Flush();
}

static DeckSpec ReadDeck(string path)
{
    using var data = JsonDocument.Parse(File.ReadAllText(path));
    var deck = data.RootElement;
    var leader = deck.GetProperty("leader");
    return new DeckSpec
    {
        Name = deck.GetProperty("name").GetString(),
        Faction = deck.GetProperty("faction").GetString(),
        Leader = new CardRef { Id = leader.GetProperty("id").GetInt32(), Name = leader.GetProperty("name").GetString() },
        // Worker reconstruction indexes individual copies. Keep their source order.
        Cards = deck.GetProperty("cards").EnumerateArray().SelectMany(card => Enumerable.Repeat(
            new CardRef { Id = card.GetProperty("id").GetInt32(), Name = card.GetProperty("name").GetString(), Count = 1 },
            card.GetProperty("count").GetInt32())).ToList(),
    };
}

record MatchConfig(string Client, string Loader, string Prior, int Seed, SeatConfig P1, SeatConfig P2);
record SeatConfig(string Deck, string Tier, string Mode, int ThinkMs, string Endpoint);
