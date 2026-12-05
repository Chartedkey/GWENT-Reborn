using System.Net;
using System.Net.Sockets;
using Reborn.Local;
using Reborn.Match;
using FixtureMatch = Reborn.Match.Match;

using var stop = new CancellationTokenSource();
Console.CancelKeyPress += (_, args) =>
{
    args.Cancel = true;
    stop.Cancel();
};

try
{
    switch (args)
    {
        case ["demo", var demoSeed]:
            var match = FixtureMatch.CreateFixture(uint.Parse(demoSeed));
            var seat = match.Observe(Seat.First).Turn;
            var view = match.Observe(seat);
            while (view.Outcome == Outcome.InProgress)
            {
                var action = FixtureBot.Choose(view, (uint)view.Seat + 1);
                var result = match.Apply(view.Seat, new(view.Revision, action));
                if (!result.Accepted)
                    throw new InvalidOperationException(result.Error);
                view = match.Observe(match.Observe(seat).Turn);
            }
            PrintResult(view);
            var replay = FixtureMatch.Replay(Wire.Read<MatchJournal>(Wire.Write(match.GetJournal())));
            if (Wire.Write(view) != Wire.Write(replay.Observe(view.Seat)))
                throw new InvalidOperationException("Replay diverged.");
            Console.WriteLine("Replay verified.");
            break;

        case ["host", var port, var seed, .. var options]:
            bool lan = options.Contains("--lan");
            var arguments = options.Where(option => option != "--lan").ToArray();
            if (arguments.Length != 0 && arguments is not ["--journal", _])
                throw new ArgumentException("Expected --lan and/or --journal <path>.");
            using (var server = new LocalServer(FixtureMatch.CreateFixture(uint.Parse(seed)),
                lan ? IPAddress.Any : IPAddress.Loopback, int.Parse(port)))
            {
                Console.WriteLine($"Listening on {server.Endpoint}.");
                var serving = server.ServeAsync(stop.Token);
                if (await Task.WhenAny(serving, server.Completed) == server.Completed)
                {
                    var journal = await server.Completed;
                    PrintResult(FixtureMatch.Replay(journal).Observe(Seat.First));
                    if (arguments is ["--journal", var path])
                        await File.WriteAllTextAsync(path, Wire.Write(journal), stop.Token);
                }
                await serving;
            }
            break;

        case ["client", var host, var clientPort, .. var mode]:
            uint? botSeed = mode switch
            {
                [] => null,
                ["--bot", var value] => uint.Parse(value),
                _ => throw new ArgumentException("Expected --bot <seed>.")
            };
            using (var tcp = new TcpClient())
            {
                await tcp.ConnectAsync(host, int.Parse(clientPort), stop.Token);
                using var client = new LocalClient(tcp);
                await PlayClient(client, botSeed, stop.Token);
            }
            break;

        case ["replay", var file]:
            var loaded = Wire.Read<MatchJournal>(await File.ReadAllTextAsync(file, stop.Token));
            PrintResult(FixtureMatch.Replay(loaded).Observe(Seat.First));
            break;

        default:
            Console.Error.WriteLine("Usage: demo <seed> | host <port> <seed> [--lan] [--journal <path>] | client <host> <port> [--bot <seed>] | replay <path>");
            return 2;
    }
}
catch (OperationCanceledException) when (stop.IsCancellationRequested)
{
}
catch (Exception error) when (error is IOException or SocketException or ArgumentException or FormatException
    or OverflowException or System.Text.Json.JsonException)
{
    Console.Error.WriteLine(error.Message);
    return 1;
}

return 0;

static void PrintResult(PlayerView view)
{
    var rounds = string.Join(", ", view.Rounds.Select(round => $"{round.FirstScore}:{round.SecondScore}"));
    Console.WriteLine($"{view.Outcome}, revision {view.Revision}, rounds [{rounds}].");
}

static async Task PlayClient(LocalClient client, uint? botSeed, CancellationToken token)
{
    int lastRevision = -1;
    while (true)
    {
        var response = await client.ExchangeAsync(new("view"), token);
        if (response.Status == "rejected")
            throw new IOException(response.Error);
        if (response.View is not { } view)
        {
            await Task.Delay(150, token);
            continue;
        }
        if (lastRevision != view.Revision)
        {
            if (botSeed is null)
                Console.WriteLine(Wire.Write(view));
            lastRevision = view.Revision;
        }
        if (view.Outcome != Outcome.InProgress)
        {
            PrintResult(view);
            return;
        }
        if (view.LegalActions.Length == 0)
        {
            await Task.Delay(100, token);
            continue;
        }

        ActionChoice? action;
        if (botSeed is { } seed)
            action = FixtureBot.Choose(view, seed);
        else
        {
            for (var index = 0; index < view.LegalActions.Length; index++)
                Console.WriteLine($"{index}: {view.LegalActions[index]}");
            Console.Write("Action number: ");
            var input = Console.ReadLine();
            if (input is null)
                return;
            if (!int.TryParse(input, out int indexChoice) || indexChoice < 0 || indexChoice >= view.LegalActions.Length)
                continue;
            action = view.LegalActions[indexChoice];
        }

        var played = await client.ExchangeAsync(new("act", new(view.Revision, action)), token);
        if (played.Status != "ok")
            Console.WriteLine($"Rejected: {played.Error}");
    }
}
