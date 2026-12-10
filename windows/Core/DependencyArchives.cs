using System.Security.Cryptography;
using System.Text.Json;

namespace Reborn;

public sealed class DependencyArchives(PortableStorage storage, string registry)
{
    internal const string UnityId = "unity-fixed-player";
    private static readonly HashSet<string> SharedIds = new(StringComparer.Ordinal)
    {
        "gwent-ai", "melonloader", "nuget-mono.cecil", UnityId, "unity-patcher-cli"
    };

    internal sealed record Entry(string Id, string File, long Size, string Digest);

    public int Import(string source, CancellationToken token)
    {
        var entries = Read();
        if (Directory.Exists(source) && (File.GetAttributes(source) & FileAttributes.ReparsePoint) != 0)
            throw new InvalidDataException("Select an ordinary local folder.");
        var paths = Directory.Exists(source)
            ? entries.Values.Select(entry => Path.Combine(source, entry.File)).Where(File.Exists).ToArray()
            : [source];
        if (paths.Length == 0) throw new InvalidDataException("No recognized Windows dependencies were found.");
        using var operation = storage.Lock("dependency-import");
        foreach (var path in paths)
        {
            if (!entries.TryGetValue(Path.GetFileName(path), out var entry))
                throw new InvalidDataException("Select a Windows dependency with its registry filename.");
            Import(path, entry, token);
        }
        return paths.Length;
    }

    internal string? UnityPlayer()
    {
        var entry = Read().Values.Single(item => item.Id == UnityId);
        if (entry.Digest != UnityPatch.Patched)
            throw new InvalidDataException("The Unity registry entry disagrees with the security pin.");
        var installed = Destination(entry);
        return File.Exists(installed) ? installed : null;
    }

    internal void Import(string path, Entry entry, CancellationToken token) =>
        SaveVerified(storage, path, Destination(entry), entry.Size, entry.Digest, token);

    internal static void SaveVerified(PortableStorage storage, string path, string target,
        long size, string digest, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        using var source = OpenSource(path);
        if (source.Length != size) throw new InvalidDataException($"Unexpected length: {Path.GetFileName(path)}");
        if (File.Exists(target) && UnityPatch.Digest(target) == digest)
        {
            // Validate the selected source even when the known-good copy is already stored.
            CopyVerified(source, Stream.Null, digest, token);
            return;
        }
        storage.RequireSpace(size);
        var stage = storage.PathFor($"Cache/Staging/archive-{Guid.NewGuid():N}.part");
        try
        {
            using (var output = new FileStream(stage, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                CopyVerified(source, output, digest, token);
                output.Flush(flushToDisk: true);
            }
            if (new FileInfo(stage).Length != size || UnityPatch.Digest(stage) != digest)
                throw new InvalidDataException("Staged archive bytes changed.");
            Directory.CreateDirectory(Path.GetDirectoryName(target)!);
            File.Move(stage, target, overwrite: true);
        }
        finally { File.Delete(stage); }
    }

    internal static FileStream OpenSource(string path)
    {
        if ((File.GetAttributes(path) & (FileAttributes.Directory | FileAttributes.ReparsePoint)) != 0)
            throw new InvalidDataException("Select an ordinary local file.");
        return new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read);
    }

    internal static void CopyVerified(Stream source, Stream output, string digest, CancellationToken token)
    {
        using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        var buffer = new byte[1024 * 1024];
        int read;
        while ((read = source.Read(buffer)) != 0)
        {
            token.ThrowIfCancellationRequested();
            hash.AppendData(buffer, 0, read);
            output.Write(buffer, 0, read);
        }
        token.ThrowIfCancellationRequested();
        if (Convert.ToHexStringLower(hash.GetHashAndReset()) != digest)
            throw new InvalidDataException("SHA-256 mismatch.");
    }

    internal string Destination(Entry entry) =>
        storage.PathFor($"Dependencies/Archives/{entry.Id}/{entry.Digest}/{entry.File}");

    private Dictionary<string, Entry> Read()
    {
        using var document = JsonDocument.Parse(File.ReadAllBytes(registry));
        if (document.RootElement.GetProperty("schema").GetInt32() != 1)
            throw new InvalidDataException("Unsupported dependency registry.");
        return document.RootElement.GetProperty("components").EnumerateArray()
            .Where(item => item.GetProperty("group").GetString() == "windows" ||
                SharedIds.Contains(item.GetProperty("id").GetString()!))
            .Where(item => item.GetProperty("size_bytes").ValueKind == JsonValueKind.Number &&
                item.GetProperty("sha256").GetString() is { Length: 64 } sha && sha.All(Uri.IsHexDigit))
            .Select(item => new Entry(item.GetProperty("id").GetString()!, item.GetProperty("file").GetString()!,
                item.GetProperty("size_bytes").GetInt64(), item.GetProperty("sha256").GetString()!.ToLowerInvariant()))
            .ToDictionary(item => item.File, StringComparer.OrdinalIgnoreCase);
    }
}
