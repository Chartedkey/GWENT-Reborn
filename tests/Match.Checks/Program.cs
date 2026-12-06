using System.Net;
using System.Net.Sockets;
using System.Text.Json;
using Reborn.Local;
using Reborn.Match;
using FixtureMatch = Reborn.Match.Match;

var checks = new (string Name, Func<Task> Run)[]
{
    ("turns, rejects, duplicates and detached views", () => { Commands(); return Task.CompletedTask; }),
    ("leader, row effect, round cleanup and win", () => { Effects(); return Task.CompletedTask; }),
    ("configurable deck constraints with definition IDs", () => { DeckConstraints(); return Task.CompletedTask; }),
    ("original decks, queued triggers, draw schedule and replay", () => { OriginalChecks.Run(); return Task.CompletedTask; }),
    ("three tied rounds and serialized replay", () => { DrawAndReplay(); return Task.CompletedTask; }),
    ("both seats: paired hidden states and bot decisions over TCP", Privacy),
    ("full TCP match and spectator rejection", TcpMatch),
    ("authenticated room, stable IDs, reconnection and replay", RoomChecks.PlayAndResumeAsync),
    ("room certificate pin and bounded frames", RoomChecks.TransportAsync)
};
foreach (var (name, check) in checks)
{
    try
    {
        await check();
        Console.WriteLine($"PASS {name}");
    }
    catch (Exception exception)
    {
        Console.Error.WriteLine($"FAIL {name}: {exception}");
        if (Environment.GetEnvironmentVariable("GITHUB_ACTIONS") == "true")
            Console.WriteLine($"::error::{name}: {exception.GetType().Name}: {exception.Message.Replace("\r", "%0D").Replace("\n", "%0A")}");
        return 1;
    }
}
Console.WriteLine($"{checks.Length} checks passed.");
return 0;

static void DeckConstraints()
{
    bool Allowed(string id) => id is "lab/a" or "lab/b";
    int? Copies(string id) => id == "lab/a" ? 1 : null;

    Require(DeckValidator.Check(new[] { "lab/a", "lab/b" }, 2, 4, Allowed, Copies) is null,
        "Expected lower size boundary to be valid");
    Require(DeckValidator.Check(new[] { "lab/a", "lab/b", "lab/b", "lab/b" }, 2, 4, Allowed, Copies) is null,
        "Expected upper size boundary and uncapped definition to be valid");
    Require(DeckValidator.Check(new[] { "lab/b" }, 2, 4, Allowed, Copies)
        is { Kind: DeckIssueKind.SizeOutOfRange, Actual: 1, Limit: 2 }, "Undersized deck");
    Require(DeckValidator.Check(Enumerable.Repeat("lab/b", 5).ToArray(), 2, 4, Allowed, Copies)
        is { Kind: DeckIssueKind.SizeOutOfRange, Actual: 5, Limit: 4 }, "Oversized deck");
    Require(DeckValidator.Check(new[] { "lab/a", "lab/z" }, 2, 4, Allowed, Copies)
        is { Kind: DeckIssueKind.CardNotAllowed, Card: "lab/z" }, "Unknown definition");
    Require(DeckValidator.Check(new[] { "lab/a", "lab/a" }, 2, 4, Allowed, Copies)
        is { Kind: DeckIssueKind.CopyLimitExceeded, Card: "lab/a", Actual: 2, Limit: 1 }, "Per-definition cap");

    DeckQuota<string>[] quotas = [new("primary", id => id == "lab/a", 1, 2), new("all", Allowed, 3, 4)];
    Require(DeckValidator.Check(new[] { "lab/a", "lab/a", "lab/b" }, 2, 4, Allowed, quotas: quotas) is null,
        "Expected overlapping quota boundaries to be valid");
    Require(DeckValidator.Check(new[] { "lab/b", "lab/b", "lab/b" }, 2, 4, Allowed, quotas: quotas)
        is { Kind: DeckIssueKind.QuotaOutOfRange, QuotaId: "primary", Actual: 0, Limit: 1 }, "Empty quota");
    Require(DeckValidator.Check(new[] { "lab/a", "lab/a", "lab/a" }, 2, 4, Allowed, quotas: quotas)
        is { Kind: DeckIssueKind.QuotaOutOfRange, QuotaId: "primary", Actual: 3, Limit: 2 }, "Exceeded quota");
    Require(DeckValidator.Check(new[] { "lab/a", "lab/a" }, 2, 4, Allowed, quotas: quotas)
        is { Kind: DeckIssueKind.QuotaOutOfRange, QuotaId: "all", Actual: 2, Limit: 3 }, "Second quota applies independently");
    Require(DeckValidator.Check(new[] { "lab/a", "lab/a", "lab/a" }, 2, 4, Allowed, Copies, quotas)
        is { Kind: DeckIssueKind.CopyLimitExceeded, Card: "lab/a" }, "Copy limit retains precedence");
}

static void Require(bool condition, string message)
{
    if (!condition)
        throw new InvalidOperationException(message);
}

static PlayerView Current(FixtureMatch match) => match.Observe(match.Observe(Seat.First).Turn);

static void Act(FixtureMatch match, ActionChoice action)
{
    var current = Current(match);
    Require(match.Apply(current.Seat, new(current.Revision, action)).Accepted, $"Failed: {action}");
}

static void Commands()
{
    var match = FixtureMatch.CreateFixture(42);
    var view = Current(match);
    var other = view.Seat == Seat.First ? Seat.Second : Seat.First;
    Require(view.Hand.Length == 3 && view.Own.DeckCount == 3 && view.Own.Rows.Length == 3, "Initial setup");
    string before = Wire.Write(match.GetJournal());
    Require(!match.Apply(other, new(0, new(Move.Pass))).Accepted, "Out-of-turn pass");
    Require(!match.Apply(view.Seat, new(0, new(Move.Play, Hand: 9, Row: 0))).Accepted, "Invalid hand index");
    Require(!match.Apply(view.Seat, new(0, new(Move.Play, Hand: 0, Row: 3))).Accepted, "Invalid row");
    Require(!match.Apply(view.Seat, new(0, new(Move.Pass, Target: 0))).Accepted, "Excess argument");
    Require(Wire.Write(match.GetJournal()) == before, "Rejected command entered journal");
    Require(Wire.Write(Current(match)) == Wire.Write(view), "Rejected command mutated position");
    view.Hand[0] = Card.Invalid;
    Require(Current(match).Hand[0] != Card.Invalid, "View hand aliases private state");
    var pass = new Command(0, new(Move.Pass));
    Require(match.Apply(view.Seat, pass).Accepted, "Opening seat can pass");
    Require(match.Apply(view.Seat, pass).Error == "stale_revision", "Duplicate must be rejected");
    Require(Current(match).Seat == other, "Other seat takes turn");
    Act(match, new(Move.Play, Hand: 0, Row: 0));
    Require(Current(match).Seat == other, "Passing ends that seat's actions until next round");
}

static void Effects()
{
    Card[] deck = [Card.Beacon, Card.Lookout, Card.Porter, Card.Lookout, Card.Porter, Card.Lookout];
    var match = new FixtureMatch(0, deck, deck);
    var player = Current(match).Seat;
    var hand = Current(match).Hand;
    Require(hand.Contains(Card.Beacon) && hand.Any(card => card != Card.Beacon), "Effect fixture");
    Act(match, new(Move.Play, Hand: Array.IndexOf(hand, Card.Beacon), Row: 0));
    Act(match, new(Move.Pass));
    hand = Current(match).Hand;
    Act(match, new(Move.Play, Hand: Array.FindIndex(hand, card => card != Card.Beacon), Row: 0));
    var lane = Current(match).Own.Rows[0];
    Require(lane.Lit && lane.Score == lane.Units[0].Power + 1, "Beacon scores its row");
    Act(match, new(Move.Lead, Row: 0, Target: 0));
    var view = Current(match);
    Require(!view.Own.LeaderAvailable && view.Own.Rows[0].Score == lane.Score + 2, "Leader boosts and exhausts");
    var secondLead = match.Apply(player, new(view.Revision, new(Move.Lead, Row: 0, Target: 0)));
    Require(!secondLead.Accepted && Wire.Write(Current(match)) == Wire.Write(view), "Leader cannot be reused");
    Act(match, new(Move.Pass));

    var next = match.Observe(player);
    Require(next.Round == 2 && !next.Own.LeaderAvailable && next.Own.DeckCount == 2, "Draw and leader persistence");
    Require(next.Own.Rows.All(row => !row.Lit && row.Units.Length == 0) &&
        next.Own.Discard.Contains(Card.Beacon) && next.Own.Discard.Length == 2, "Cleanup with effect");
    if (Current(match).Seat != player)
        Act(match, new(Move.Pass));
    var secondHand = Current(match).Hand;
    Act(match, new(Move.Play, Hand: Array.FindIndex(secondHand, card => card != Card.Beacon), Row: 0));
    Act(match, new(Move.Pass));
    next = match.Observe(player);
    Require(next.Rounds.Length == 2 && next.Own.Wins == 2 && next.Outcome != Outcome.InProgress &&
        next.Outcome != Outcome.Draw && next.LegalActions.Length == 0, "Win after two rounds");
}

static void DrawAndReplay()
{
    var match = FixtureMatch.CreateFixture(uint.MaxValue);
    var opening = Current(match);
    var repeated = FixtureMatch.CreateFixture(uint.MaxValue);
    Require(Wire.Write(opening) == Wire.Write(Current(repeated)), "Fixed seed opening");
    for (var index = 0; index < 6; index++)
        Act(match, new(Move.Pass));

    var final = Current(match);
    Require(final.Outcome == Outcome.Draw && final.Rounds.SequenceEqual(Enumerable.Repeat(new RoundResult(0, 0), 3)),
        "Three ties award no wins");
    Require(!match.Apply(final.Seat, new(final.Revision, new(Move.Pass))).Accepted, "Terminal match rejects play");
    var serialized = Wire.Write(match.GetJournal());
    var replay = FixtureMatch.Replay(Wire.Read<MatchJournal>(serialized));
    foreach (var seat in Enum.GetValues<Seat>())
        Require(Wire.Write(match.Observe(seat)) == Wire.Write(replay.Observe(seat)), "Replay diverged");
    var invalid = match.GetJournal() with { Rules = "unknown" };
    try
    {
        FixtureMatch.Replay(invalid);
        throw new InvalidOperationException("Unknown rules accepted");
    }
    catch (ArgumentException) { }
}

static async Task<LocalClient> Connect(IPEndPoint endpoint, CancellationToken token)
{
    var tcp = new TcpClient();
    try
    {
        await tcp.ConnectAsync(endpoint, token);
        return new(tcp);
    }
    catch
    {
        tcp.Dispose();
        throw;
    }
}

static async Task Privacy()
{
    // Seed 0 opens first, seed 1000 opens second. Change only the other seat's hidden input.
    foreach (var seat in Enum.GetValues<Seat>())
    {
        uint seed = seat == Seat.First ? 0u : 1000u;
        Card[] own = [Card.Lookout, Card.Beacon, Card.Porter, Card.Lookout, Card.Porter, Card.Beacon];
        Card[] hidden = [Card.Beacon, Card.Porter, Card.Beacon, Card.Lookout, Card.Porter, Card.Beacon];
        Card[] changed = [Card.Lookout, Card.Porter, Card.Lookout, Card.Porter, Card.Lookout, Card.Porter];
        FixtureMatch Scenario(Card[] other) => seat == Seat.First ? new(seed, own, other) : new(seed, other, own);
        var original = Scenario(hidden);
        var variation = Scenario(changed);
        // These input indices are both in the opponent's undrawn tail for the chosen seeds.
        var swapped = hidden.ToArray();
        int tailIndex = seat == Seat.First ? 3 : 4;
        (swapped[5], swapped[tailIndex]) = (swapped[tailIndex], swapped[5]);
        var reordered = Scenario(swapped);
        var opposite = seat == Seat.First ? Seat.Second : Seat.First;
        Require(!original.Observe(opposite).Hand.SequenceEqual(variation.Observe(opposite).Hand), "Hidden hand differs");
        Require(!hidden.SequenceEqual(swapped) && original.Observe(opposite).Hand.SequenceEqual(reordered.Observe(opposite).Hand),
            "Deck-order fixture must preserve the initial opponent hand");

        var old = await ReadPerspective(original, seat);
        Require(old == await ReadPerspective(variation, seat), "Wire response leaks a hidden hand");
        Require(old == await ReadPerspective(reordered, seat), "Wire response leaks a hidden deck order");
        var a = Wire.Read<Response>(old).View!;
        var b = Wire.Read<Response>(await ReadPerspective(variation, seat)).View!;
        var choice = FixtureBot.Choose(a, 91);
        Require(a.Seat == seat && a.Turn == seat && choice is not null &&
            choice == FixtureBot.Choose(b, 91) && a.LegalActions.Contains(choice), "Bot changed choice or could not act");

        using var json = JsonDocument.Parse(old);
        var wireView = json.RootElement.GetProperty("view");
        Require(wireView.EnumerateObject().Select(property => property.Name).Order().SequenceEqual(
            new[] { "rules", "seat", "turn", "revision", "round", "outcome", "hand", "own", "opponent", "rounds", "legalActions" }.Order()),
            "Unexpected wire projection fields");
        Require(wireView.GetProperty("opponent").EnumerateObject().Select(property => property.Name).Order().SequenceEqual(
            new[] { "rows", "discard", "handCount", "deckCount", "passed", "leaderAvailable", "wins" }.Order()),
            "Unexpected opponent fields");
    }
}

static async Task<string> ReadPerspective(FixtureMatch match, Seat seat)
{
    using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(30));
    using var server = new LocalServer(match, IPAddress.Loopback, 0);
    var task = server.ServeAsync(deadline.Token);
    try
    {
        using var first = await Connect(server.Endpoint, deadline.Token);
        Require((await first.ExchangeAsync(new("view"), deadline.Token)).Status == "waiting", "Wait for opponent");
        using var second = await Connect(server.Endpoint, deadline.Token);
        // Connecting can finish before the server assigns the second seat.
        var joined = await second.ExchangeAsync(new("view"), deadline.Token);
        Require(joined is { Status: "ok", View.Seat: Seat.Second }, "Second seat was not ready");
        var client = seat == Seat.First ? first : second;
        return await client.ExchangeRawAsync("""{"op":"view"}""", deadline.Token);
    }
    finally
    {
        await deadline.CancelAsync();
        await task;
    }
}

static async Task TcpMatch()
{
    using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(30));
    var token = deadline.Token;
    using var server = new LocalServer(FixtureMatch.CreateFixture(42), IPAddress.Loopback, 0);
    var task = server.ServeAsync(token);
    try
    {
        using var first = await Connect(server.Endpoint, token);
        Require((await first.ExchangeAsync(new("view"), token)).Status == "waiting", "Wait for opponent");
        using var second = await Connect(server.Endpoint, token);
        Require(await second.ExchangeAsync(new("view"), token) is { Status: "ok", View.Seat: Seat.Second },
            "Second seat was not ready");
        using var third = await Connect(server.Endpoint, token);
        var spectator = await third.ReceiveAsync(token);
        Require(spectator is { Status: "rejected", Error: "table_full", View: null }, "Third connection gets a view");
        Require(Wire.Read<Response>(await first.ExchangeRawAsync("""{"op":"view","seat":"second"}""", token))
            is { Error: "bad_json", View: null }, "A client supplied a seat");
        Require((await second.ExchangeAsync(new("spectate"), token)) is { Error: "unknown_request", View: null },
            "Spectator request returned a view");

        for (var step = 0; step < 32; step++)
        {
            var a = (await first.ExchangeAsync(new("view"), token)).View!;
            var b = (await second.ExchangeAsync(new("view"), token)).View!;
            Require(a.Seat == Seat.First && b.Seat == Seat.Second && a.Revision == b.Revision && a.Outcome == b.Outcome,
                "Inconsistent seat views");
            if (a.Outcome != Outcome.InProgress)
            {
                var journal = await server.Completed.WaitAsync(token);
                var replay = FixtureMatch.Replay(journal);
                Require(Wire.Write(a) == Wire.Write(replay.Observe(Seat.First)) &&
                    Wire.Write(b) == Wire.Write(replay.Observe(Seat.Second)), "TCP projections diverge from replay");
                Require((await first.ExchangeAsync(new("journal"), token)).View is null, "Wire exposes journal");
                Console.WriteLine($"TCP result {a.Outcome}, revision {a.Revision}, rounds {a.Rounds.Length}");
                return;
            }

            var player = a.Turn == Seat.First ? first : second;
            var view = a.Turn == Seat.First ? a : b;
            var command = new Request("act", new(view.Revision, FixtureBot.Choose(view, (uint)view.Seat + 1)));
            Require((await player.ExchangeAsync(command, token)).Status == "ok", "Bot submitted invalid action");
            Require((await player.ExchangeAsync(command, token)).Error == "stale_revision", "Wire accepted duplicate");
        }
        throw new InvalidOperationException("TCP game did not finish");
    }
    finally
    {
        await deadline.CancelAsync();
        await task;
    }
}
