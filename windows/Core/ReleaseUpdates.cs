using System.IO.Compression;
using System.Net;
using System.Security.Cryptography;
using System.Text.Json;

namespace Reborn;

public sealed class ReleaseUpdates
{
    private const string Repository = "/Chartedkey/GWENT-Reborn";
    private const string Asset = "GWENT-Reborn-Windows-x64.zip";
    private const long MaxDownload = 512L * 1024 * 1024;
    private const long MaxExpanded = 2L * 1024 * 1024 * 1024;

    public sealed class Release
    {
        public Version Version { get; }
        public string Notes { get; }
        internal string Digest { get; }
        internal long Size { get; }
        internal Uri Download { get; }

        internal Release(Version version, string notes, string digest, long size, Uri download) =>
            (Version, Notes, Digest, Size, Download) = (version, notes, digest, size, download);
    }

    private static HttpClient NewClient()
    {
        var client = new HttpClient(new HttpClientHandler { AllowAutoRedirect = false, UseCookies = false });
        client.DefaultRequestHeaders.UserAgent.ParseAdd("GWENT-Reborn-Launcher/1");
        return client;
    }

    public static async Task<Release?> CheckAsync(Version installed, CancellationToken token)
    {
        using var client = NewClient();
        using var response = await client.GetAsync("https://api.github.com/repos" + Repository + "/releases/latest",
            HttpCompletionOption.ResponseHeadersRead, token).ConfigureAwait(false);
        if (response.StatusCode == HttpStatusCode.NotFound) return null;
        response.EnsureSuccessStatusCode();
        await using var stream = await response.Content.ReadAsStreamAsync(token).ConfigureAwait(false);
        using var data = new MemoryStream();
        await CopyLimited(stream, data, 2 * 1024 * 1024, token).ConfigureAwait(false);
        return Parse(data.ToArray(), installed);
    }

    internal static Release? Parse(byte[] document, Version installed)
    {
        using var parsed = JsonDocument.Parse(document);
        var release = parsed.RootElement;
        if (release.GetProperty("draft").GetBoolean() || release.GetProperty("prerelease").GetBoolean())
            return null;
        var tag = release.GetProperty("tag_name").GetString();
        if (tag is null || !tag.StartsWith('v') || !Version.TryParse(tag[1..], out var version) ||
            version.Build < 0 || version.Revision >= 0 || "v" + version != tag)
            throw new InvalidDataException("Expected a release tag in vMAJOR.MINOR.PATCH format.");
        if (version <= installed) return null;
        if (!release.TryGetProperty("immutable", out var immutable) || immutable.ValueKind != JsonValueKind.True ||
            release.GetProperty("html_url").GetString() != $"https://github.com{Repository}/releases/tag/{tag}")
            throw new InvalidDataException("The update requires an immutable release from the official GitHub repository.");

        var asset = release.GetProperty("assets").EnumerateArray()
            .SingleOrDefault(item => item.GetProperty("name").GetString() == Asset);
        var expectedUrl = $"https://github.com{Repository}/releases/download/{tag}/{Asset}";
        if (asset.ValueKind == JsonValueKind.Undefined ||
            asset.GetProperty("browser_download_url").GetString() != expectedUrl ||
            !asset.TryGetProperty("digest", out var hash) || hash.GetString() is not string digest ||
            digest.Length != 71 || !digest.StartsWith("sha256:", StringComparison.Ordinal) ||
            !digest[7..].All(Uri.IsHexDigit) ||
            !asset.TryGetProperty("size", out var rawSize) || !rawSize.TryGetInt64(out var size) ||
            size is <= 0 or > MaxDownload)
            throw new InvalidDataException("The release lacks valid GitHub metadata for the Windows x64 package.");

        var notes = release.GetProperty("body").GetString() ?? "";
        return new(version, notes.Length > 7000 ? notes[..7000] + "…" : notes, digest[7..], size, new(expectedUrl));
    }

    public static async Task<string> DownloadAsync(Release release, string versions, CancellationToken token)
    {
        Directory.CreateDirectory(versions);
        RejectReparsePoint(Path.GetDirectoryName(Path.GetFullPath(versions))!);
        RejectReparsePoint(versions);
        var destination = Path.Combine(versions, "v" + release.Version);
        var stage = Path.Combine(versions, ".download-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(stage);
        try
        {
            using var client = NewClient();
            using var first = await client.GetAsync(release.Download, HttpCompletionOption.ResponseHeadersRead, token)
                .ConfigureAwait(false);
            if (first.StatusCode is HttpStatusCode.Found or HttpStatusCode.TemporaryRedirect or HttpStatusCode.SeeOther)
            {
                if (first.Headers.Location is not Uri uri || !AllowedAssetLocation(uri))
                    throw new InvalidDataException("Unexpected GitHub download redirect.");
                using var redirected = await client.GetAsync(uri, HttpCompletionOption.ResponseHeadersRead, token)
                    .ConfigureAwait(false);
                await Save(redirected).ConfigureAwait(false);
            }
            else await Save(first).ConfigureAwait(false);
            var contents = Path.Combine(stage, "package");
            await ExtractAsync(Path.Combine(stage, Asset), contents, release.Digest, token).ConfigureAwait(false);
            if (Directory.Exists(destination))
                throw new IOException("This version is already present. The existing copy was kept.");
            Directory.Move(contents, destination);
            return destination;
        }
        finally { Directory.Delete(stage, recursive: true); }

        async Task Save(HttpResponseMessage response)
        {
            response.EnsureSuccessStatusCode();
            await using var source = await response.Content.ReadAsStreamAsync(token).ConfigureAwait(false);
            await using var output = File.Create(Path.Combine(stage, Asset));
            await CopyLimited(source, output, release.Size, token).ConfigureAwait(false);
            if (output.Length != release.Size) throw new InvalidDataException("Unexpected update download size.");
        }
    }

    internal static bool AllowedAssetLocation(Uri uri) => uri.IsAbsoluteUri && uri.Scheme == "https" &&
        uri.IsDefaultPort && uri.UserInfo.Length == 0 &&
        uri.Host is "release-assets.githubusercontent.com" or "objects.githubusercontent.com";

    internal static async Task ExtractAsync(string zip, string destination, string digest, CancellationToken token)
    {
        await using var source = File.OpenRead(zip);
        var actual = await SHA256.HashDataAsync(source, token).ConfigureAwait(false);
        if (!CryptographicOperations.FixedTimeEquals(actual, Convert.FromHexString(digest)))
            throw new InvalidDataException("GitHub update SHA-256 mismatch.");
        source.Position = 0;
        using var package = new ZipArchive(source);
        if (package.Entries.Count > 20000) throw new InvalidDataException("Update has too many ZIP entries.");
        Directory.CreateDirectory(destination);
        long total = 0;
        var paths = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var entry in package.Entries)
        {
            token.ThrowIfCancellationRequested();
            var name = entry.FullName;
            if (((entry.ExternalAttributes >> 16) & 0xF000) == 0xA000 ||
                (entry.ExternalAttributes & (int)FileAttributes.ReparsePoint) != 0 ||
                !paths.Add(name.TrimEnd('/')))
                throw new InvalidDataException("Update contains an unsafe or duplicate ZIP entry.");
            var path = ClientStore.SafePath(destination, name.TrimEnd('/'));
            if (name.EndsWith('/'))
            {
                Directory.CreateDirectory(path);
                continue;
            }

            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            await using var input = entry.Open();
            await using var output = new FileStream(path, FileMode.CreateNew);
            var remaining = MaxExpanded - total;
            if (entry.Length > remaining) throw new InvalidDataException("Expanded update exceeds the size limit.");
            await CopyLimited(input, output, entry.Length, token).ConfigureAwait(false);
            if (output.Length != entry.Length) throw new InvalidDataException("Invalid update entry size.");
            total += output.Length;
        }
        PackageIntegrity.Verify(destination);
    }

    private static async Task CopyLimited(Stream source, Stream destination, long limit, CancellationToken token)
    {
        var buffer = new byte[128 * 1024];
        int count;
        while ((count = await source.ReadAsync(buffer, token).ConfigureAwait(false)) != 0)
        {
            limit -= count;
            if (limit < 0) throw new InvalidDataException("Update data exceeds the size limit.");
            await destination.WriteAsync(buffer.AsMemory(0, count), token).ConfigureAwait(false);
        }
    }

    private static void RejectReparsePoint(string path)
    {
        if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
            throw new InvalidDataException("Update directory points elsewhere.");
    }
}
