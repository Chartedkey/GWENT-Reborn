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
        await Probe(trusted, unexpected, cancellationToken, expectRejection: true);
    }

    private static X509Certificate2 Certificate()
    {
        using var rsa = RSA.Create(2048);
        var request = new CertificateRequest("CN=localhost", rsa, HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1);
        var names = new SubjectAlternativeNameBuilder();
        names.AddDnsName("localhost");
        request.CertificateExtensions.Add(names.Build());
        var certificate = request.CreateSelfSigned(DateTimeOffset.UtcNow.AddMinutes(-1), DateTimeOffset.UtcNow.AddMinutes(10));
        if (!OperatingSystem.IsWindows())
            return certificate;
        // Schannel needs a usable key container. Loading the PFX without
        // PersistKeySet lets Windows clean up the temporary user key on disposal.
        using (certificate)
        {
            var pfx = certificate.Export(X509ContentType.Pfx);
            try { return X509CertificateLoader.LoadPkcs12(pfx, null, X509KeyStorageFlags.UserKeySet); }
            finally { CryptographicOperations.ZeroMemory(pfx); }
        }
    }

    private static async Task Probe(X509Certificate2 expected, X509Certificate2 presented, CancellationToken token,
        bool expectRejection = false)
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
                var sawUnexpected = false;
                using var connection = new SslStream(socket.GetStream(), false, (_, cert, _, errors) =>
                {
                    if (cert is null || (errors & ~SslPolicyErrors.RemoteCertificateChainErrors) != SslPolicyErrors.None)
                        return false;
                    sawUnexpected = !CryptographicOperations.FixedTimeEquals(cert.GetCertHash(HashAlgorithmName.SHA256),
                        expected.GetCertHash(HashAlgorithmName.SHA256));
                    return !sawUnexpected;
                });
                try
                {
                    await connection.AuthenticateAsClientAsync(new SslClientAuthenticationOptions
                    {
                        TargetHost = "localhost",
                        EnabledSslProtocols = SslProtocols.Tls12 | SslProtocols.Tls13
                    }, token);
                }
                catch (Exception error) when (expectRejection && sawUnexpected &&
                    error is AuthenticationException or IOException)
                {
                    return;
                }
                if (expectRejection)
                    throw new InvalidDataException("Unexpected local server certificate was accepted.");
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
