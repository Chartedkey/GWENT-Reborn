using System.Net;
using System.Net.Sockets;
using System.Security.Authentication;
using System.Security.Cryptography;
using Reborn.Local;
using Reborn.Match;
using FixtureMatch = Reborn.Match.Match;

namespace Reborn.Client;

internal sealed class MatchSession : IAsyncDisposable
{
    private readonly CancellationTokenSource lifetime = new();
    private RoomServer? server;
    private Link? player;
    private Task serverTask = Task.CompletedTask;
    private Task botTask = Task.CompletedTask;

    public IPEndPoint LocalEndpoint => server?.Endpoint ?? throw new InvalidOperationException("No local host.");
    public RoomInvitation? GuestInvitation { get; private set; }

    public Task OpenAsync(int port, bool host, bool withBot, IPAddress? address = null,
        RoomInvitation? invitation = null) =>
        OpenAsync(port, host, withBot, address, invitation, original: false);

    public Task OpenSmokeHostAsync(bool withBot, IPAddress address, bool original) =>
        OpenAsync(0, host: true, withBot, address, invitation: null, original);

    private async Task OpenAsync(int port, bool host, bool withBot, IPAddress? address,
        RoomInvitation? invitation, bool original)
    {
        address ??= IPAddress.Loopback;
        if (host)
        {
            var match = original ? FixtureMatch.CreateOriginal(NewSeed()) : FixtureMatch.CreateFixture(NewSeed());
            server = new(match, address, withBot ? 0 : port);
            serverTask = server.ServeAsync(lifetime.Token);
            port = server.Endpoint.Port;
            invitation = server.Invitation(Seat.First);
            GuestInvitation = server.Invitation(Seat.Second);
        }

        player = new(address, port, invitation ?? throw new ArgumentException("Expected a room invitation."), lifetime.Token);
        await player.OpenAsync();
        if (withBot)
        {
            var bot = new Link(address, port, GuestInvitation!, lifetime.Token);
            botTask = PlayBotAsync(bot, NewSeed(), lifetime.Token);
            GuestInvitation = null;
        }
    }

    public Task<RoomResponse> ViewAsync() => player!.ViewAsync();

    public Task<RoomResponse> ActAsync(int revision, ActionChoice action) => player!.ActAsync(revision, action);

    public static bool IsConnectionError(Exception error) =>
        error is IOException or SocketException or AuthenticationException or OperationCanceledException or ObjectDisposedException;

    private static async Task PlayBotAsync(Link bot, uint seed, CancellationToken token)
    {
        using (bot)
        {
            try
            {
                await bot.OpenAsync();
                while (!token.IsCancellationRequested)
                {
                    var response = await bot.ViewAsync();
                    var view = response.View?.State;
                    if (response.Status == "rejected" || view is { Outcome: not Outcome.InProgress })
                        return;
                    if (view is not null && FixtureBot.Choose(view, seed) is { } choice)
                        await bot.ActAsync(view.Revision, choice);
                    await Task.Delay(180, token);
                }
            }
            catch (Exception error) when (IsConnectionError(error))
            {
                // A disconnected bot has the same seat protections as any other player.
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

    private sealed class Link(IPAddress address, int port, RoomInvitation invitation, CancellationToken lifetime)
        : IDisposable
    {
        private readonly string resumeSecret = RoomClient.CreateResumeSecret();
        private RoomClient? client;
        private RoomView? lastView;
        private string? code = invitation.Code;
        private readonly string fingerprint = invitation.Fingerprint;

        public async Task OpenAsync()
        {
            try
            {
                using var deadline = Deadline();
                var result = await ConnectAsync(new("join", code, resumeSecret), deadline.Token);
                if (result.Status != "joined")
                    throw new AuthenticationException("The room rejected the invitation.");
            }
            catch (Exception error) when (CanReconnect(error))
            {
                // The server may already have redeemed the invitation before its reply was lost.
                await ReconnectAsync();
            }
            code = null;
        }

        public Task<RoomResponse> ViewAsync() => ExchangeAsync(new("view"));

        public Task<RoomResponse> ActAsync(int revision, ActionChoice choice)
        {
            var action = lastView?.State.Revision == revision
                ? lastView.Actions.SingleOrDefault(action => action.Choice == choice) : null;
            return action is null
                ? Task.FromResult(new RoomResponse("rejected", lastView, "stale_revision"))
                : ExchangeAsync(new("act", Revision: revision, ActionId: action.Id));
        }

        private async Task<RoomResponse> ExchangeAsync(RoomRequest request)
        {
            if (client is null)
                await ReconnectAsync();
            try
            {
                using var deadline = Deadline();
                return Remember(await client!.ExchangeAsync(request, deadline.Token));
            }
            catch (Exception error) when (CanReconnect(error))
            {
                await ReconnectAsync();
                using var deadline = Deadline();
                var snapshot = Remember(await client!.ExchangeAsync(new("view"), deadline.Token));
                return request.Op == "act" ? snapshot with { Error = "action_unconfirmed" } : snapshot;
            }
        }

        private RoomResponse Remember(RoomResponse response)
        {
            if (response.View is { } view)
            {
                if (view.Protocol != 2)
                    throw new IOException("Unsupported room protocol.");
                lastView = view;
            }
            return response;
        }

        private async Task ReconnectAsync()
        {
            using var timeout = Deadline();
            while (true)
            {
                var response = await ConnectAsync(new("resume", resumeSecret), timeout.Token);
                if (response.Status == "joined")
                    return;
                if (response.Error != "seat_active")
                    throw new AuthenticationException("The room rejected reconnection.");
                await Task.Delay(150, timeout.Token);
            }
        }

        private async Task<RoomResponse> ConnectAsync(RoomRequest request, CancellationToken token)
        {
            client?.Dispose();
            client = null;
            var connection = await RoomClient.ConnectAsync(address, port, fingerprint, token);
            try
            {
                var response = await connection.ExchangeAsync(request, token);
                if (response.Status == "joined")
                    client = connection;
                return response;
            }
            finally
            {
                if (client is null)
                    connection.Dispose();
            }
        }

        private bool CanReconnect(Exception error) => !lifetime.IsCancellationRequested &&
            error is IOException or SocketException or OperationCanceledException;

        private CancellationTokenSource Deadline()
        {
            var source = CancellationTokenSource.CreateLinkedTokenSource(lifetime);
            source.CancelAfter(TimeSpan.FromSeconds(4));
            return source;
        }

        public void Dispose() => client?.Dispose();
    }
}
