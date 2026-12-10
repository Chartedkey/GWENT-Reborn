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
    private const string PortableAsset = "GWENT-Reborn-Storage-Windows-x64.zip";
    private const string PortableManifest = "REBORN-STORAGE-UPDATE.json";
    private const string Manifest = "REBORN-UPDATE.json";
    private const long MaxExpanded = 2L * 1024 * 1024 * 1024;

    internal sealed record AssetInfo(string Digest, long Size, Uri Download);
    public sealed class Release
    {
        public ReleaseVersion Version { get; }
        public string Tag => "v" + Version;
        public string Notes { get; }
        public long Size => Assets[FullAsset].Size;
        public bool Portable { get; }
        internal string FullAsset => Portable ? PortableAsset : Asset;
        internal string ComponentManifest => Portable ? PortableManifest : Manifest;
        public DateTimeOffset? Published { get; }
        internal IReadOnlyDictionary<string, AssetInfo> Assets { get; }
        internal Release(ReleaseVersion version, string notes, DateTimeOffset? published,
            IReadOnlyDictionary<string, AssetInfo> assets, bool portable) =>
            (Version, Notes, Published, Assets, Portable) = (version, notes, published, assets, portable);
    }
    public sealed record Progress(string Stage, long Received, long Total);

    private static HttpClient NewClient()
    {
        var client = new HttpClient(new HttpClientHandler { AllowAutoRedirect = false, UseCookies = false });
        client.DefaultRequestHeaders.UserAgent.ParseAdd("GWENT-Reborn-Launcher/1");
        return client;
    }

    public static async Task<Release?> CheckAsync(ReleaseVersion installed, bool allowTests, CancellationToken token,
        bool portable = false)
    {
        using var client = NewClient();
        var candidates = new List<Release>();
        const int pageSize = 30;
        for (var page = 1; page <= 10; page++)
        {
            using var response = await client.GetAsync(
                $"https://api.github.com/repos{Repository}/releases?per_page={pageSize}&page={page}",
                HttpCompletionOption.ResponseHeadersRead, token).ConfigureAwait(false);
            if (response.StatusCode == HttpStatusCode.NotFound) return null;
            response.EnsureSuccessStatusCode();
            await using var stream = await response.Content.ReadAsStreamAsync(token).ConfigureAwait(false);
            using var data = new MemoryStream();
            await CopyLimited(stream, data, 2 * 1024 * 1024, token).ConfigureAwait(false);
            using var parsed = JsonDocument.Parse(data.ToArray());
            foreach (var item in parsed.RootElement.EnumerateArray())
            {
                try
                {
                    var release = Parse(JsonSerializer.SerializeToUtf8Bytes(item), installed, allowTests, portable);
                    if (release is not null) candidates.Add(release);
                }
                catch (InvalidDataException) { }
            }
            if (parsed.RootElement.GetArrayLength() < pageSize) break;
        }
        foreach (var candidate in candidates.OrderByDescending(item => item.Version))
            if (await HasSuccessfulBuild(client, candidate, token).ConfigureAwait(false))
                return candidate;
        return null;
    }

    private static async Task<bool> HasSuccessfulBuild(HttpClient client, Release release, CancellationToken token)
    {
        var prefix = "https://api.github.com/repos" + Repository;
        using var reference = JsonDocument.Parse(await client.GetByteArrayAsync(prefix + "/commits/" + release.Tag,
            token).ConfigureAwait(false));
        var sha = reference.RootElement.GetProperty("sha").GetString();
        if (sha is null || sha.Length != 40 || !sha.All(Uri.IsHexDigit)) return false;
        using var actions = JsonDocument.Parse(await client.GetByteArrayAsync(prefix +
            "/actions/workflows/" + (release.Portable ? "reborn-windows-storage-b2.yml" : "reborn-windows.yml") +
            "/runs?status=success&per_page=1&head_sha=" + sha,
            token).ConfigureAwait(false));
        return actions.RootElement.GetProperty("workflow_runs").EnumerateArray().Any(run =>
            run.GetProperty("head_sha").GetString() == sha && run.GetProperty("conclusion").GetString() == "success");
    }

    internal static Release? Parse(byte[] document, ReleaseVersion installed, bool allowTests = false, bool portable = false)
    {
        using var parsed = JsonDocument.Parse(document);
        var release = parsed.RootElement;
        if (release.GetProperty("draft").GetBoolean()) return null;
        var prerelease = release.GetProperty("prerelease").GetBoolean();
        var tag = release.GetProperty("tag_name").GetString();
        if (tag?.StartsWith("mac-v", StringComparison.Ordinal) == true) return null;
        if (tag is null || !tag.StartsWith('v') || !ReleaseVersion.TryParse(tag[1..], out var version) ||
            version.IsTest != prerelease || (version.IsTest && !allowTests) || version.CompareTo(installed) <= 0)
            return null;
        if (!release.TryGetProperty("immutable", out var immutable) || immutable.ValueKind != JsonValueKind.True ||
            release.GetProperty("html_url").GetString() != $"https://github.com{Repository}/releases/tag/{tag}")
            throw new InvalidDataException("The update requires an immutable release from the official GitHub repository.");

        var assets = new Dictionary<string, AssetInfo>(StringComparer.Ordinal);
        foreach (var item in release.GetProperty("assets").EnumerateArray())
        {
            var name = item.GetProperty("name").GetString();
            if (name is null || !IsAssetName(name) ||
                (portable ? name is Asset or Manifest : name is PortableAsset or PortableManifest)) continue;
            var expectedUrl = $"https://github.com{Repository}/releases/download/{tag}/{name}";
            if (item.GetProperty("browser_download_url").GetString() != expectedUrl ||
                !item.TryGetProperty("digest", out var hash) || hash.GetString() is not string digest ||
                digest.Length != 71 || !digest.StartsWith("sha256:", StringComparison.Ordinal) ||
                !digest[7..].All(Uri.IsHexDigit) ||
                !item.TryGetProperty("size", out var sizeField) || !sizeField.TryGetInt64(out var size) ||
                size is <= 0 or > MaxDownload || !assets.TryAdd(name, new(digest[7..], size, new(expectedUrl))))
                throw new InvalidDataException($"Invalid authenticated release asset: {name}");
        }
        if (!assets.ContainsKey(portable ? PortableAsset : Asset)) throw new InvalidDataException("Windows x64 release asset not found.");
        var notes = release.GetProperty("body").GetString() ?? "";
        DateTimeOffset? published = release.TryGetProperty("published_at", out var date) && date.TryGetDateTimeOffset(out var value)
            ? value : null;
        return new(version, notes.Length > 7000 ? notes[..7000] + "…" : notes, published, assets, portable);
    }

    private static bool IsAssetName(string name) => name is Asset or Manifest or PortableAsset or PortableManifest || name.Length < 64 &&
        name.StartsWith("component-", StringComparison.Ordinal) && name.EndsWith(".zip", StringComparison.Ordinal) &&
        name[..^4].All(c => char.IsAsciiLetterOrDigit(c) || c == '-');

    public static async Task<string> DownloadAsync(Release release, string versions, CancellationToken token,
        string? existing = null, IProgress<Progress>? progress = null, string? packages = null)
    {
        Directory.CreateDirectory(versions);
        RejectReparsePoint(Path.GetDirectoryName(Path.GetFullPath(versions))!);
        RejectReparsePoint(versions);
        var destination = Path.Combine(versions, release.Tag);
        var stage = Path.Combine(versions, ".download-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(stage);
        try
        {
            var receipt = Path.Combine(versions, ".release-" + release.Version);
            if (Directory.Exists(destination))
            {
                var recorded = File.Exists(receipt) ? File.ReadAllText(receipt) : "";
                var identity = release.Assets[release.FullAsset].Digest + " " + UnityPatch.Digest(Path.Combine(destination,"SHA256SUMS"));
                if (recorded == identity)
                {
                    PackageIntegrity.Verify(destination);
                    VerifyVersion(destination, release.Version);
                    return destination;
                }
                destination = Path.Combine(versions, release.Tag + "-" + Guid.NewGuid().ToString("N"));
            }
            var contents = Path.Combine(stage, "package");
            using var client = NewClient();
            if (existing is not null && release.Assets.TryGetValue(release.ComponentManifest, out var manifest))
            {
                try
                {
                    if (manifest.Size > 4 * 1024 * 1024) throw new InvalidDataException("Component manifest too large.");
                    var path = await Fetch(release.ComponentManifest, manifest).ConfigureAwait(false);
                    var plan = ParseComponents(await File.ReadAllBytesAsync(path, token).ConfigureAwait(false));
                    if (plan.Version != release.Version.ToString()) throw new InvalidDataException("Release and component versions disagree.");
                    await AssembleComponents(plan, existing, contents, async name =>
                    {
                        if (!release.Assets.TryGetValue(name, out var file))
                            throw new InvalidDataException($"Release component missing: {name}");
                        return await Fetch(name, file).ConfigureAwait(false);
                    }, token).ConfigureAwait(false);
                    return Commit();
                }
                catch (Exception failure) when (failure is IOException or InvalidDataException or HttpRequestException or JsonException)
                {
                    if (Directory.Exists(contents)) Directory.Delete(contents, recursive: true);
                }
            }
            var full = release.Assets[release.FullAsset];
            var zip = await Fetch(release.FullAsset, full).ConfigureAwait(false);
            progress?.Report(new("install",0,0));
            await ExtractAsync(zip, contents, full.Digest, token).ConfigureAwait(false);
            return Commit();

            async Task<string> Fetch(string name, AssetInfo asset)
            {
                var temporary = Path.Combine(stage, name);
                if (packages is null)
                {
                    await DownloadAsset(client, asset, temporary, token, progress).ConfigureAwait(false);
                    return temporary;
                }

                RejectReparsePoint(packages);
                var saved = ClientStore.SafePath(packages, asset.Digest.ToLowerInvariant() + "-" + name);
                if (File.Exists(saved))
                {
                    RejectReparsePoint(saved);
                    if (new FileInfo(saved).Length == asset.Size &&
                        UnityPatch.Digest(saved).Equals(asset.Digest, StringComparison.OrdinalIgnoreCase))
                        return saved;
                }
                await DownloadAsset(client, asset, temporary, token, progress).ConfigureAwait(false);
                File.Move(temporary, saved, overwrite: true);
                return saved;
            }

            string Commit()
            {
                VerifyVersion(contents, release.Version);
                Directory.Move(contents,destination);
                if (Path.GetFileName(destination) == release.Tag)
                    File.WriteAllText(receipt, release.Assets[release.FullAsset].Digest + " " +
                        UnityPatch.Digest(Path.Combine(destination,"SHA256SUMS")));
                return destination;
            }
        }
        finally { Directory.Delete(stage, recursive: true); }
    }

    public static void VerifyVersion(string folder, ReleaseVersion expected)
    {
        var identity = Path.Combine(folder, "REBORN-VERSION");
        if ((expected.IsTest || File.Exists(identity)) &&
            (!File.Exists(identity) || File.ReadAllText(identity).Trim() != expected.ToString()))
            throw new InvalidDataException("The update package version disagrees with the release tag.");
    }

    private static async Task DownloadAsset(HttpClient client, AssetInfo asset, string path, CancellationToken token,
        IProgress<Progress>? progress)
    {
        using var first = await client.GetAsync(asset.Download, HttpCompletionOption.ResponseHeadersRead, token)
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

        async Task Save(HttpResponseMessage response)
        {
            response.EnsureSuccessStatusCode();
            await using var source = await response.Content.ReadAsStreamAsync(token).ConfigureAwait(false);
            await using (var output = new FileStream(path, FileMode.CreateNew))
            {
                await CopyLimited(source, output, asset.Size, token,
                    received => progress?.Report(new("download", received, asset.Size))).ConfigureAwait(false);
                if (output.Length != asset.Size) throw new InvalidDataException("Unexpected release asset size.");
            }
            if (!string.Equals(UnityPatch.Digest(path), asset.Digest, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("GitHub release asset SHA-256 mismatch.");
        }
    }

    internal sealed record ComponentFile(string Path, string Sha256);
    internal sealed record ComponentPlan(int Schema, string Version, string Sums, Dictionary<string, ComponentFile[]> Components);

    internal static ComponentPlan ParseComponents(byte[] metadata)
    {
        if (metadata.Length > 4 * 1024 * 1024) throw new InvalidDataException("Component manifest too large.");
        var plan = JsonSerializer.Deserialize<ComponentPlan>(metadata, new JsonSerializerOptions
            { PropertyNameCaseInsensitive = true });
        if (plan is null || plan.Schema != 1 || plan.Components.Count is < 1 or > 32)
            throw new InvalidDataException("Invalid update component manifest.");
        var entries = new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
        foreach (var (asset, files) in plan.Components)
        {
            if (!asset.StartsWith("component-", StringComparison.Ordinal) || !IsAssetName(asset))
                throw new InvalidDataException("Invalid component asset name.");
            foreach (var file in files)
                if (file.Sha256.Length != 64 || !file.Sha256.All(Uri.IsHexDigit) ||
                    !entries.TryAdd(file.Path, file.Sha256))
                    throw new InvalidDataException("Invalid or duplicate component digest.");
        }
        var canonical = plan.Sums.Split('\n', StringSplitOptions.RemoveEmptyEntries)
            .Select(line => line.TrimEnd('\r')).ToHashSet(StringComparer.Ordinal);
        if (canonical.Count != entries.Count || entries.Any(pair => !canonical.Contains(pair.Value + "  " + pair.Key)))
            throw new InvalidDataException("Component and package manifests disagree.");
        return plan;
    }

    internal static async Task AssembleComponents(ComponentPlan plan, string current, string target,
        Func<string, Task<string>> fetch, CancellationToken token)
    {
        Directory.CreateDirectory(target);
        var local = ClientStore.Enumerate(current).ToHashSet(StringComparer.OrdinalIgnoreCase);
        long total = 0;
        foreach (var (asset, files) in plan.Components)
        {
            var missing = new Dictionary<string, ComponentFile>(StringComparer.Ordinal);
            foreach (var file in files)
            {
                token.ThrowIfCancellationRequested();
                var source = ClientStore.SafePath(current, file.Path);
                if (!local.Contains(source) || UnityPatch.Digest(source) != file.Sha256)
                {
                    missing.Add(file.Path,file);
                    continue;
                }
                var path = ClientStore.SafePath(target,file.Path);
                Directory.CreateDirectory(Path.GetDirectoryName(path)!);
                File.Copy(source,path);
                total += new FileInfo(path).Length;
                if (total > MaxExpanded) throw new InvalidDataException("Expanded package is too large.");
            }
            if (missing.Count == 0) continue;
            using var zip = ZipFile.OpenRead(await fetch(asset).ConfigureAwait(false));
            var complete = files.Select(file => file.Path).ToHashSet(StringComparer.Ordinal);
            foreach (var entry in zip.Entries)
            {
                if (!complete.Remove(entry.FullName) || ((entry.ExternalAttributes >> 16) & 0xF000) == 0xA000 ||
                    (entry.ExternalAttributes & (int)FileAttributes.ReparsePoint) != 0)
                    throw new InvalidDataException("Unsafe component archive entry.");
                if (!missing.Remove(entry.FullName,out var file)) continue;
                var path = ClientStore.SafePath(target,file.Path);
                Directory.CreateDirectory(Path.GetDirectoryName(path)!);
                if (entry.Length > MaxExpanded-total) throw new InvalidDataException("Expanded package is too large.");
                await using (var input = entry.Open())
                await using (var output = new FileStream(path,FileMode.CreateNew))
                    await CopyLimited(input,output,entry.Length,token).ConfigureAwait(false);
                if (UnityPatch.Digest(path) != file.Sha256) throw new InvalidDataException("Component file SHA-256 mismatch.");
                total += entry.Length;
            }
            if (complete.Count != 0 || missing.Count != 0) throw new InvalidDataException("Component archive incomplete.");
        }
        File.WriteAllText(Path.Combine(target,"SHA256SUMS"),plan.Sums);
        PackageIntegrity.Verify(target);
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

    private static async Task CopyLimited(Stream source, Stream destination, long limit, CancellationToken token, Action<long>? progress = null)
    {
        var buffer = new byte[128 * 1024];
        int count;
        var initial = limit;
        while ((count = await source.ReadAsync(buffer, token).ConfigureAwait(false)) != 0)
        {
            limit -= count;
            if (limit < 0) throw new InvalidDataException("Update data exceeds the size limit.");
            await destination.WriteAsync(buffer.AsMemory(0, count), token).ConfigureAwait(false);
            progress?.Invoke(initial - limit);
        }
    }

    private static void RejectReparsePoint(string path)
    {
        if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
            throw new InvalidDataException("Update directory points elsewhere.");
    }
}
