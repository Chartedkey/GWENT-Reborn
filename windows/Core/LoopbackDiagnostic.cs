using System.Net;
using System.Net.Security;
using System.Net.Sockets;
using System.Security.Authentication;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;

namespace Reborn;

public static class LoopbackDiagnostic
{
    public static async Task CheckAsync(CancellationToken cancellationToken)
    {
        using var trusted = Certificate();
        using var unexpected = Certificate();
        await Probe(trusted, trusted, cancellationToken);
        try
        {
            await Probe(trusted, unexpected, cancellationToken);
        }
        catch (AuthenticationException)
        {
            return;
        }
        throw new InvalidDataException("Unexpected local server certificate was accepted.");
    }

    private static X509Certificate2 Certificate()
    {
        using var rsa = RSA.Create(2048);
        var request = new CertificateRequest("CN=localhost", rsa, HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1);
        var names = new SubjectAlternativeNameBuilder();
        names.AddDnsName("localhost");
        request.CertificateExtensions.Add(names.Build());
        return request.CreateSelfSigned(DateTimeOffset.UtcNow.AddMinutes(-1), DateTimeOffset.UtcNow.AddMinutes(10));
    }

    private static async Task Probe(X509Certificate2 expected, X509Certificate2 presented, CancellationToken token)
    {
        var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        try
        {
            var server = Serve(listener, presented, token);
            try
            {
                using var socket = new TcpClient();
                await socket.ConnectAsync(IPAddress.Loopback, ((IPEndPoint)listener.LocalEndpoint).Port, token);
                using var connection = new SslStream(socket.GetStream(), false, (_, cert, _, errors) =>
                    cert is not null &&
                    (errors & ~SslPolicyErrors.RemoteCertificateChainErrors) == SslPolicyErrors.None &&
                    CryptographicOperations.FixedTimeEquals(cert.GetCertHash(HashAlgorithmName.SHA256),
                        expected.GetCertHash(HashAlgorithmName.SHA256)));
                await connection.AuthenticateAsClientAsync(new SslClientAuthenticationOptions
                {
                    TargetHost = "localhost",
                    EnabledSslProtocols = SslProtocols.Tls12 | SslProtocols.Tls13
                }, token);
                var response = new byte[1];
                await connection.ReadExactlyAsync(response, token);
                if (response[0] != 1)
                    throw new InvalidDataException("Invalid loopback response.");
            }
            finally
            {
                try { await server; }
                catch (Exception error) when (error is IOException or AuthenticationException) { }
            }
        }
        finally { listener.Stop(); }
    }

    private static async Task Serve(TcpListener listener, X509Certificate2 certificate, CancellationToken token)
    {
        using var socket = await listener.AcceptTcpClientAsync(token);
        using var connection = new SslStream(socket.GetStream());
        await connection.AuthenticateAsServerAsync(new SslServerAuthenticationOptions
        {
            ServerCertificate = certificate,
            EnabledSslProtocols = SslProtocols.Tls12 | SslProtocols.Tls13
        }, token);
        await connection.WriteAsync(new byte[] { 1 }, token);
    }
}
