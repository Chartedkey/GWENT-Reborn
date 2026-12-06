using System.Net;
using System.Net.Security;
using System.Net.Sockets;
using System.Security.Authentication;
using System.Security.Cryptography;

namespace Reborn.Local;

public sealed class RoomClient : IDisposable
{
    private readonly TcpClient socket;
    private readonly SslStream tls;
    private readonly RoomChannel channel;

    private RoomClient(TcpClient socket, SslStream tls)
    {
        this.socket = socket;
        this.tls = tls;
        channel = new(tls);
    }

    public static string CreateResumeSecret() => RoomProof.Generate();

    public static async Task<RoomClient> ConnectAsync(IPAddress address, int port, string fingerprint,
        CancellationToken token)
    {
        if (!RoomAddress.IsLocal(address) || !RoomProof.IsHex(fingerprint, 32))
            throw new ArgumentException("Expected a loopback or private IPv4 room and a certificate fingerprint.");

        var expected = Convert.FromHexString(fingerprint);
        var socket = new TcpClient(AddressFamily.InterNetwork) { NoDelay = true };
        SslStream? tls = null;
        try
        {
            await socket.ConnectAsync(address, port, token);
            tls = new SslStream(socket.GetStream(), leaveInnerStreamOpen: false,
                (_, certificate, _, _) => certificate is not null &&
                    CryptographicOperations.FixedTimeEquals(expected, certificate.GetCertHash(HashAlgorithmName.SHA256)));
            await tls.AuthenticateAsClientAsync(new SslClientAuthenticationOptions
            {
                TargetHost = "reborn-room",
                EnabledSslProtocols = SslProtocols.Tls12 | SslProtocols.Tls13
            }, token);
            return new RoomClient(socket, tls);
        }
        catch
        {
            tls?.Dispose();
            socket.Dispose();
            throw;
        }
    }

    public async Task<RoomResponse> ExchangeAsync(RoomRequest request, CancellationToken token)
    {
        await channel.WriteAsync(request, token);
        return Wire.Read<RoomResponse>(await channel.ReadAsync(token) ?? throw new EndOfStreamException());
    }

    public void Dispose()
    {
        tls.Dispose();
        socket.Dispose();
    }
}
