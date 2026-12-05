using System.Net;
using System.Net.Sockets;
using System.Security.Cryptography;
using Reborn.Local;
using Reborn.Match;
using FixtureMatch = Reborn.Match.Match;

namespace Reborn.Client;

internal sealed class MatchSession : IAsyncDisposable
{
    private readonly CancellationTokenSource lifetime = new();
    private LocalServer? server;
    private LocalClient? player;
    private Task serverTask = Task.CompletedTask;
    private Task botTask = Task.CompletedTask;

    public int LocalPort => server?.Endpoint.Port ?? throw new InvalidOperationException("No local host.");

    public async Task OpenAsync(int port, bool host, bool withBot)
    {
        if (host)
        {
            server = new(FixtureMatch.CreateFixture(NewSeed()), IPAddress.Loopback, withBot ? 0 : port);
            serverTask = server.ServeAsync(lifetime.Token);
            port = server.Endpoint.Port;
        }

        player = await ConnectAsync(port, lifetime.Token);
        if (withBot)
        {
            // Reserve the first seat before the bot connects.
            await ViewAsync();
            var bot = await ConnectAsync(port, lifetime.Token);
            botTask = PlayBotAsync(bot, NewSeed(), lifetime.Token);
        }
    }

    public Task<Response> ViewAsync() => SendAsync(new("view"));

    public Task<Response> ActAsync(int revision, ActionChoice action) =>
        SendAsync(new("act", new(revision, action)));

    private async Task<Response> SendAsync(Request request)
    {
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(lifetime.Token);
        timeout.CancelAfter(TimeSpan.FromSeconds(4));
        return await player!.ExchangeAsync(request, timeout.Token);
    }

    private static async Task<LocalClient> ConnectAsync(int port, CancellationToken token)
    {
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(token);
        timeout.CancelAfter(TimeSpan.FromSeconds(4));
        var connection = new TcpClient(AddressFamily.InterNetwork);
        try
        {
            await connection.ConnectAsync(IPAddress.Loopback, port, timeout.Token);
            return new(connection);
        }
        catch
        {
            connection.Dispose();
            throw;
        }
    }

    private static async Task PlayBotAsync(LocalClient bot, uint seed, CancellationToken token)
    {
        using (bot)
        {
            try
            {
                while (!token.IsCancellationRequested)
                {
                    var response = await bot.ExchangeAsync(new("view"), token);
                    var view = response.View;
                    if (response.Status == "rejected" || view is { Outcome: not Outcome.InProgress })
                        return;
                    if (view is not null && FixtureBot.Choose(view, seed) is { } choice)
                        await bot.ExchangeAsync(new("act", new(view.Revision, choice)), token);
                    await Task.Delay(180, token);
                }
            }
            catch (Exception error) when (error is IOException or SocketException ||
                error is OperationCanceledException && token.IsCancellationRequested)
            {
                // The player connection will report a failed exchange if the host stops.
            }
        }
    }

    private static uint NewSeed() => BitConverter.ToUInt32(RandomNumberGenerator.GetBytes(sizeof(uint)));

    public async ValueTask DisposeAsync()
    {
        lifetime.Cancel();
        player?.Dispose();
        try
        {
            await Task.WhenAll(serverTask, botTask);
        }
        finally
        {
            server?.Dispose();
            lifetime.Dispose();
        }
    }
}
