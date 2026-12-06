using System.Net;
using System.Net.Security;
using System.Net.Sockets;
using System.Security.Authentication;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using System.Text.Json;
using Reborn.Match;
using FixtureMatch = Reborn.Match.Match;

namespace Reborn.Local;

public sealed class RoomServer : IDisposable
{
    private static readonly TimeSpan AuthenticationTimeout = TimeSpan.FromSeconds(8);
    private static readonly TimeSpan IdleTimeout = TimeSpan.FromSeconds(30);
    private const int ConnectionLimit = 16;

    private sealed class Place
    {
        public string? Invitation = RoomProof.Generate();
        public byte[]? ResumeProof;
        public bool Connected;
    }

    private readonly FixtureMatch match;
    private readonly RoomProjection projection;
    private readonly TcpListener listener;
    private readonly X509Certificate2 certificate;
    private readonly string fingerprint;
    private readonly Place[] places = [new(), new()];
    private readonly object gate = new();
    private readonly TaskCompletionSource<MatchJournal> completed = new(TaskCreationOptions.RunContinuationsAsynchronously);
    private readonly CancellationTokenSource stopping = new();

    public RoomServer(FixtureMatch match, IPAddress address, int port)
    {
        if (!RoomAddress.IsLocal(address))
            throw new ArgumentException("Expected a loopback or private IPv4 address.", nameof(address));

        this.match = match;
        projection = new(match);
        certificate = CreateRoomCertificate();
        fingerprint = certificate.GetCertHashString(HashAlgorithmName.SHA256);
        listener = new TcpListener(address, port);
        try
        {
            listener.Start(ConnectionLimit);
        }
        catch
        {
            certificate.Dispose();
            stopping.Dispose();
            throw;
        }
    }

    private static X509Certificate2 CreateRoomCertificate()
    {
        using var key = RSA.Create(2048);
        var request = new CertificateRequest("CN=Reborn Room", key, HashAlgorithmName.SHA256,
            RSASignaturePadding.Pkcs1);
        request.CertificateExtensions.Add(new X509KeyUsageExtension(
            X509KeyUsageFlags.DigitalSignature | X509KeyUsageFlags.KeyEncipherment, critical: true));
        request.CertificateExtensions.Add(new X509EnhancedKeyUsageExtension(
            new OidCollection { new("1.3.6.1.5.5.7.3.1") }, critical: false));
        var now = DateTimeOffset.UtcNow;
        using var generated = request.CreateSelfSigned(now.AddMinutes(-5), now.AddDays(1));
        var pkcs12 = generated.Export(X509ContentType.Pkcs12);
        try
        {
            // Schannel needs a key available through the Windows user key store.
            var storage = OperatingSystem.IsWindows() ? X509KeyStorageFlags.UserKeySet : X509KeyStorageFlags.EphemeralKeySet;
            return X509CertificateLoader.LoadPkcs12(pkcs12, password: null, storage);
        }
        finally
        {
            CryptographicOperations.ZeroMemory(pkcs12);
        }
    }

    public IPEndPoint Endpoint => (IPEndPoint)listener.LocalEndpoint;
    public Task<MatchJournal> Completed => completed.Task;

    public RoomInvitation Invitation(Seat seat)
    {
        lock (gate)
            return new(fingerprint, places[(int)seat].Invitation ??
                throw new InvalidOperationException("This seat has already been claimed."));
    }

    public async Task ServeAsync(CancellationToken token)
    {
        using var lifetime = CancellationTokenSource.CreateLinkedTokenSource(token, stopping.Token);
        var handlers = new List<Task>();
        try
        {
            while (!lifetime.IsCancellationRequested)
            {
                var socket = await listener.AcceptTcpClientAsync(lifetime.Token);
                handlers.RemoveAll(task => task.IsCompletedSuccessfully);
                if (handlers.Count >= ConnectionLimit)
                    socket.Dispose();
                else
                    handlers.Add(HandleAsync(socket, lifetime.Token));
            }
        }
        catch (Exception error) when (lifetime.IsCancellationRequested &&
            error is OperationCanceledException or SocketException or ObjectDisposedException)
        {
        }
        finally
        {
            await lifetime.CancelAsync();
            await Task.WhenAll(handlers);
        }
    }

    private async Task HandleAsync(TcpClient socket, CancellationToken token)
    {
        Seat? seat = null;
        try
        {
            using (socket)
            {
                socket.NoDelay = true;
                using var tls = new SslStream(socket.GetStream());
                var channel = new RoomChannel(tls);
                using (var handshake = CancellationTokenSource.CreateLinkedTokenSource(token))
                {
                    handshake.CancelAfter(AuthenticationTimeout);
                    await tls.AuthenticateAsServerAsync(new SslServerAuthenticationOptions
                    {
                        ServerCertificate = certificate,
                        EnabledSslProtocols = SslProtocols.Tls12 | SslProtocols.Tls13
                    }, handshake.Token);

                    var (request, error) = await ReadRequestAsync(channel, handshake.Token);
                    if (request is null)
                    {
                        if (error is not null)
                            await channel.WriteAsync(error, handshake.Token);
                        return;
                    }

                    RoomResponse response;
                    lock (gate)
                        (seat, response) = Authenticate(request);
                    await channel.WriteAsync(response, handshake.Token);
                    if (seat is null)
                        return;
                }

                while (!token.IsCancellationRequested)
                {
                    using var exchange = CancellationTokenSource.CreateLinkedTokenSource(token);
                    exchange.CancelAfter(IdleTimeout);
                    var (request, error) = await ReadRequestAsync(channel, exchange.Token);
                    if (request is null)
                    {
                        if (error is not null)
                            await channel.WriteAsync(error, exchange.Token);
                        if (error?.Error == "bad_json")
                            continue;
                        break;
                    }

                    RoomResponse response;
                    lock (gate)
                        response = Process(seat.Value, request);
                    await channel.WriteAsync(response, exchange.Token);
                }
            }
        }
        catch (Exception error) when (error is IOException or SocketException or AuthenticationException or OperationCanceledException)
        {
            // The seat stays reserved until this room ends.
        }
        finally
        {
            if (seat is { } claimed)
                lock (gate)
                    places[(int)claimed].Connected = false;
        }
    }

    private static async Task<(RoomRequest?, RoomResponse?)> ReadRequestAsync(RoomChannel channel, CancellationToken token)
    {
        try
        {
            var line = await channel.ReadAsync(token);
            return line is null ? (null, null) : (Wire.Read<RoomRequest>(line), null);
        }
        catch (RoomFrameException)
        {
            return (null, Reject("frame_too_large"));
        }
        catch (Exception error) when (error is JsonException or DecoderFallbackException)
        {
            return (null, Reject("bad_json"));
        }
    }

    private (Seat?, RoomResponse) Authenticate(RoomRequest request)
    {
        if (request.Revision is not null || request.ActionId is not null)
            return (null, Reject("invalid_credential"));

        var proof = RoomProof.Digest(request.Proof);
        if (request.Op == "join")
        {
            var resume = RoomProof.Digest(request.ResumeSecret);
            if (resume is null || RoomProof.Matches(proof, resume) ||
                places.Any(place => RoomProof.Matches(place.ResumeProof, resume) ||
                    RoomProof.Matches(RoomProof.Digest(place.Invitation), resume)))
                return (null, Reject("invalid_credential"));

            for (int index = 0; index < places.Length; index++)
            {
                var place = places[index];
                if (!RoomProof.Matches(RoomProof.Digest(place.Invitation), proof))
                    continue;
                place.Invitation = null;
                place.ResumeProof = resume;
                place.Connected = true;
                return ((Seat)index, new("joined"));
            }
        }
        else if (request is { Op: "resume", ResumeSecret: null })
        {
            for (int index = 0; index < places.Length; index++)
            {
                var place = places[index];
                if (!RoomProof.Matches(place.ResumeProof, proof))
                    continue;
                if (place.Connected)
                    return (null, Reject("seat_active"));
                place.Connected = true;
                return ((Seat)index, new("joined"));
            }
        }

        return (null, Reject("invalid_credential"));
    }

    private RoomResponse Process(Seat seat, RoomRequest request)
    {
        if (request.Proof is not null || request.ResumeSecret is not null ||
            request is not ({ Op: "view", Revision: null, ActionId: null } or { Op: "act", Revision: not null, ActionId: not null }))
            return Reject("unknown_request");
        if (places.Any(place => place.ResumeProof is null))
            return new("waiting");
        if (places.Any(place => !place.Connected))
        {
            var snapshot = projection.Observe(seat);
            if (snapshot.State.Outcome == Outcome.InProgress)
                return new("paused", snapshot with { Actions = [], State = snapshot.State with { LegalActions = [] } });
        }
        if (request.Op == "view")
            return new("ok", projection.Observe(seat));

        var result = projection.Apply(seat, request.Revision!.Value, request.ActionId!);
        var view = projection.Observe(seat);
        if (result.Accepted && view.State.Outcome != Outcome.InProgress)
            completed.TrySetResult(match.GetJournal());
        return result.Accepted ? new("ok", view) : new("rejected", view, result.Error);
    }

    private static RoomResponse Reject(string error) => new("rejected", Error: error);

    public void Dispose()
    {
        stopping.Cancel();
        listener.Stop();
        certificate.Dispose();
        stopping.Dispose();
    }
}
