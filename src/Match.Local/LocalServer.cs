using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using Reborn.Match;
using FixtureMatch = Reborn.Match.Match;

namespace Reborn.Local;

public sealed record Request(string? Op, Command? Command = null);
public sealed record Response(string Status, PlayerView? View = null, string? Error = null);

public static class Wire
{
    private static readonly JsonSerializerOptions Options = new(JsonSerializerDefaults.Web)
    {
        AllowDuplicateProperties = false,
    UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow,
        Converters = { new JsonStringEnumConverter(JsonNamingPolicy.CamelCase, allowIntegerValues: false) }
    };

    public static string Write<T>(T value) => JsonSerializer.Serialize(value, Options);
    public static T Read<T>(string line) => JsonSerializer.Deserialize<T>(line, Options)
        ?? throw new JsonException("Object required.");
}

internal sealed class Connection : IDisposable
{
    private readonly TcpClient client;
    private readonly StreamReader reader;
    private readonly StreamWriter writer;

    public Connection(TcpClient client)
    {
        this.client = client;
        client.NoDelay = true;
        var stream = client.GetStream();
        reader = new(stream, Encoding.UTF8, false, leaveOpen: true);
        writer = new(stream, new UTF8Encoding(false), leaveOpen: true) { AutoFlush = true };
    }

    public Task WriteAsync<T>(T value, CancellationToken token) =>
        writer.WriteLineAsync(Wire.Write(value).AsMemory(), token);

    public ValueTask<string?> ReadAsync(CancellationToken token) => reader.ReadLineAsync(token);

    public void Dispose()
    {
        writer.Dispose();
        reader.Dispose();
        client.Dispose();
    }
}

public sealed class LocalServer : IDisposable
{
    private readonly TcpListener listener;
    private readonly FixtureMatch match;
    private readonly object gate = new();
    private readonly TaskCompletionSource<MatchJournal> completed = new(TaskCreationOptions.RunContinuationsAsynchronously);
    private int seats;

    public LocalServer(FixtureMatch match, IPAddress address, int port)
    {
        if (!IPAddress.IsLoopback(address))
            throw new ArgumentException("The legacy fixture server only supports loopback.", nameof(address));

        this.match = match;
        listener = new TcpListener(address, port);
        listener.Start();
    }

    public IPEndPoint Endpoint => (IPEndPoint)listener.LocalEndpoint;
    public Task<MatchJournal> Completed => completed.Task;

    public async Task ServeAsync(CancellationToken token)
    {
        var players = new List<Task>(2);
        try
        {
            while (!token.IsCancellationRequested)
            {
                var client = await listener.AcceptTcpClientAsync(token);
                Seat? seat;
                lock (gate)
                    seat = seats < 2 ? (Seat)seats++ : null;
                if (seat is { } player)
                    players.Add(HandleAsync(client, player, token));
                else
                    await HandleAsync(client, null, token);
            }
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested)
        {
        }
        finally
        {
            await Task.WhenAll(players);
        }
    }

    private async Task HandleAsync(TcpClient client, Seat? seat, CancellationToken token)
    {
        try
        {
            using var connection = new Connection(client);
            if (seat is null)
            {
                await connection.WriteAsync(new Response("rejected", Error: "table_full"), token);
                return;
            }

            while (await connection.ReadAsync(token) is { } line)
            {
                Response response;
                try
                {
                    var request = Wire.Read<Request>(line);
                    lock (gate)
                        response = Process(seat.Value, request);
                }
                catch (JsonException)
                {
                    response = new("rejected", Error: "bad_json");
                }
                await connection.WriteAsync(response, token);
            }
        }
        catch (Exception exception) when (exception is IOException or SocketException ||
            exception is OperationCanceledException && token.IsCancellationRequested)
        {
            // A disconnected seat remains reserved for the lifetime of this match.
        }
    }

    private Response Process(Seat seat, Request request)
    {
        if (request is { Op: "view", Command: null })
            return seats == 2 ? new("ok", match.Observe(seat)) : new("waiting");
        if (request is not { Op: "act", Command: { } command })
            return new("rejected", Error: "unknown_request");
        if (seats != 2)
            return new("waiting");

        var reply = match.Apply(seat, command);
        var view = match.Observe(seat);
        if (reply.Accepted && view.Outcome != Outcome.InProgress)
            completed.TrySetResult(match.GetJournal());
        return new(reply.Accepted ? "ok" : "rejected", view, reply.Error);
    }

    public void Dispose() => listener.Stop();
}

public sealed class LocalClient(TcpClient client) : IDisposable
{
    private readonly Connection connection = new(client);

    public async Task<string> ExchangeRawAsync(string line, CancellationToken token)
    {
        await client.GetStream().WriteAsync(Encoding.UTF8.GetBytes(line + "\n"), token);
        return await connection.ReadAsync(token) ?? throw new EndOfStreamException();
    }

    public async Task<Response> ExchangeAsync(Request request, CancellationToken token)
    {
        await connection.WriteAsync(request, token);
        return await ReceiveAsync(token);
    }

    public async Task<Response> ReceiveAsync(CancellationToken token) =>
        Wire.Read<Response>(await connection.ReadAsync(token) ?? throw new EndOfStreamException());

    public void Dispose() => connection.Dispose();
}
