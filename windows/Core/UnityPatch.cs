using System.Net;
using System.Security.Cryptography;

namespace Reborn;

public static class UnityPatch
{
    internal const string Original = "c3be8f2223a10315cc110f13a3c3899f251ab9cd9c82c98c0d3e4881e1af14c6";
    internal const string Patched = "9af1cd57294d0435213661096aab7c50b6ff19ea64a95cec24045e731d9cb817";
    private const string Source = "https://security-patches.unity.com/bc0977e0-21a9-4f6e-9414-4f44b242110a/winplayers/9a4698ca96b3035c16bd3f2ec27880782d21d0bd/UnityPlayerP.dll";
    private const int MaximumSize = 64 * 1024 * 1024;

    public static async Task PatchOnlineAsync(string client, CancellationToken token, string? localPatch = null)
    {
        var path = Path.Combine(client, "UnityPlayer.dll");
        if (Digest(path) == Patched)
            return;
        if (Digest(path) != Original)
            throw new InvalidDataException("This Unity player is not the exact supported original.");
        if (localPatch is not null)
        {
            await using var local = DependencyArchives.OpenSource(localPatch);
            await ApplyAsync(path, local, Original, Patched, token);
            return;
        }
        using var handler = new HttpClientHandler
        {
            AllowAutoRedirect = false,
            AutomaticDecompression = DecompressionMethods.None
        };
        using var http = new HttpClient(handler) { Timeout = TimeSpan.FromMinutes(2) };
        using var response = await http.GetAsync(Source, HttpCompletionOption.ResponseHeadersRead, token);
        response.EnsureSuccessStatusCode();
        if (response.Content.Headers.ContentLength > MaximumSize)
            throw new InvalidDataException("Unity patch exceeds the size limit.");
        await using var server = await response.Content.ReadAsStreamAsync(token);
        await ApplyAsync(path, server, Original, Patched, token);
    }

    internal static async Task ApplyAsync(string path, Stream source, string original, string patched, CancellationToken token)
    {
        if (Digest(path) != original)
            throw new InvalidDataException("Unity original SHA-256 mismatch.");
        var temp = path + ".reborn-" + Guid.NewGuid().ToString("N");
        try
        {
            await using (var output = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                var buffer = new byte[64 * 1024];
                int read;
                while ((read = await source.ReadAsync(buffer, token)) != 0)
                {
                    if (output.Length + read > MaximumSize)
                        throw new InvalidDataException("Unity patch exceeds the size limit.");
                    await output.WriteAsync(buffer.AsMemory(0, read), token);
                }
            }
            if (Digest(temp) != patched)
                throw new InvalidDataException("Unity patch SHA-256 mismatch.");
            File.Move(temp, path, overwrite: true);
        }
        finally { File.Delete(temp); }
    }

    internal static string Digest(string path)
    {
        using var stream = File.OpenRead(path);
        return Convert.ToHexStringLower(SHA256.HashData(stream));
    }
}
