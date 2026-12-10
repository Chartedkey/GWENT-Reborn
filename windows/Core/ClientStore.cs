using System.IO.Compression;
using System.Security.Cryptography;
using System.Text.Json;

namespace Reborn;

public sealed class ClientStore(string root, PortableStorage? storage = null)
{
    public const string ArchiveHash = "145cb314466fae0c8db0347875d2468f20d8281c3cee0fcdbe32758aee1235ff";
    public const string GameHash = "bacc0d9774640213f698ae0400023041f8df5aba753ea595fa3b449206198231";
    public string Current => storage?.PathFor("Original/Client") ?? Path.Combine(root, "client");
    private string Backup => storage?.PathFor("Backups/Imports/Client") ?? Path.Combine(root, "client-backup");
    private string Retired => storage?.PathFor("Backups/Imports/Retired") ?? Path.Combine(root, "client-retired");
    private string Staging => storage?.PathFor("Cache/Staging") ?? root;
    private const string Receipt = ".reborn-import.json";

    public void Import(string archivePath, IProgress<PreparationProgress>? progress = null,
        CancellationToken token = default)
    {
        if (storage is not null)
        {
            progress?.Report(new(PreparationStage.Archive));
            var entry = new DependencyArchives.Entry("client", "GWENT-0.9.24.3.432.zip", 2428834206, ArchiveHash);
            var target = storage.PathFor("Original/Archives/" + entry.File);
            using (storage.Lock("original-archive"))
            using (var source = DependencyArchives.OpenSource(archivePath))
            {
                if (source.Length != entry.Size) throw new InvalidDataException("Unexpected original archive size.");
                if (File.Exists(target) && UnityPatch.Digest(target) == ArchiveHash)
                    DependencyArchives.CopyVerified(source, Stream.Null, ArchiveHash, token);
                else
                {
                    storage.RequireSpace(entry.Size);
                    var staged = storage.PathFor($"Cache/Staging/original-{Guid.NewGuid():N}.part");
                    try
                    {
                        using (var output = new FileStream(staged, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                        {
                            DependencyArchives.CopyVerified(source, output, ArchiveHash, token);
                            output.Flush(flushToDisk: true);
                        }
                        if (UnityPatch.Digest(staged) != ArchiveHash)
                            throw new InvalidDataException("Staged original archive changed.");
                        File.Move(staged, target, overwrite: true);
                    }
                    finally { File.Delete(staged); }
                }
            }
            archivePath = target;
        }
        Import(archivePath, ArchiveHash, GameHash, progress, token);
    }

    internal static string Hash(Stream stream) => Convert.ToHexStringLower(SHA256.HashData(stream));

    internal void Import(string archivePath, string archiveHash, string gameHash,
        IProgress<PreparationProgress>? progress = null, CancellationToken token = default)
    {
        Directory.CreateDirectory(root);
        using var operation = Lock();
        Recover();
        using var archiveFile = new FileStream(archivePath, FileMode.Open, FileAccess.Read, FileShare.Read);
        progress?.Report(new(PreparationStage.Archive));
        if (!string.Equals(Hash(archiveFile), archiveHash, StringComparison.Ordinal))
            throw new InvalidDataException("Archive SHA-256 mismatch.");
        archiveFile.Position = 0;
        using var archive = new ZipArchive(archiveFile);
        var stage = Path.Combine(Staging, "stage-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(stage);
        var manifest = new SortedDictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        try
        {
            progress?.Report(new(PreparationStage.Import, 0));
            var total = archive.Entries.Sum(entry => entry.Length);
            storage?.RequireSpace(total);
            long copied = 0;
            var last = 0;
            var buffer = new byte[1024 * 1024];
            foreach (var entry in archive.Entries)
            {
                token.ThrowIfCancellationRequested();
                var name = entry.FullName.TrimEnd('/');
                var path = SafePath(stage, name);
                if (name.Equals(Receipt, StringComparison.OrdinalIgnoreCase) ||
                    ((entry.ExternalAttributes >> 16) & 0xF000) == 0xA000)
                    throw new InvalidDataException("Unsafe archive entry.");
                if (entry.FullName.EndsWith('/'))
                    continue;
                Directory.CreateDirectory(Path.GetDirectoryName(path)!);
                using (var output = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                using (var input = entry.Open())
                {
                    int read;
                    while ((read = input.Read(buffer)) != 0)
                    {
                        token.ThrowIfCancellationRequested();
                        output.Write(buffer, 0, read);
                        copied += read;
                        var percent = total == 0 ? 100 : (int)(copied * 100 / total);
                        if (percent == last) continue;
                        last = percent;
                        progress?.Report(new(PreparationStage.Import, percent));
                    }
                }
                using var extracted = File.OpenRead(path);
                manifest.Add(name, Hash(extracted));
            }
            if (!manifest.TryGetValue("Gwent.exe", out var executableHash) || executableHash != gameHash)
                throw new InvalidDataException("Gwent.exe SHA-256 mismatch.");
            File.WriteAllText(Path.Combine(stage, Receipt), JsonSerializer.Serialize(manifest));
            if (Directory.Exists(Backup))
            {
                _ = Enumerate(Backup).Count();
                Directory.Move(Backup, Retired);
            }
            if (Directory.Exists(Current))
                Directory.Move(Current, Backup);
            Directory.Move(stage, Current);
        }
        finally
        {
            if (Directory.Exists(stage))
                Directory.Delete(stage, true);
            Recover();
        }
    }

    public int Verify()
    {
        using var operation = Lock();
        Recover();
        CheckDirectory(Current);
        var receipt = Path.Combine(Current, Receipt);
        if ((File.GetAttributes(receipt) & FileAttributes.ReparsePoint) != 0)
            throw new InvalidDataException("Invalid import receipt.");
        var manifest = JsonSerializer.Deserialize<Dictionary<string, string>>(File.ReadAllText(receipt))
            ?? throw new InvalidDataException("Missing import manifest.");
        var contents = Enumerate(Current).Select(path => Path.GetRelativePath(Current, path).Replace('\\', '/'))
            .Where(name => name != Receipt).ToHashSet(StringComparer.OrdinalIgnoreCase);
        if (!contents.SetEquals(manifest.Keys))
            throw new InvalidDataException("Client file list changed.");
        foreach (var (name, expected) in manifest)
        {
            using var file = File.OpenRead(SafePath(Current, name));
            if (!string.Equals(Hash(file), expected, StringComparison.Ordinal))
                throw new InvalidDataException($"Client file changed: {name}");
        }
        return manifest.Count;
    }

    public void Restore()
    {
        using var operation = Lock();
        Recover();
        CheckDirectory(Backup);
        var replaced = Path.Combine(Staging, "stage-" + Guid.NewGuid().ToString("N"));
        Directory.Move(Current, replaced);
        try { Directory.Move(Backup, Current); }
        catch { Directory.Move(replaced, Current); throw; }
        Directory.Delete(replaced, true);
    }

    public void RemoveClient()
    {
        using var operation = Lock();
        foreach (var path in new[] { Current, Backup, Retired })
        {
            if (!Directory.Exists(path))
                continue;
            CheckDirectory(path);
            _ = Enumerate(path).Count();
            Directory.Delete(path, true);
        }
        foreach (var stage in Directory.EnumerateDirectories(Staging, "stage-*"))
        {
            _ = Enumerate(stage).Count();
            Directory.Delete(stage, true);
        }
    }

    private FileStream Lock()
    {
        if (storage is not null) return storage.Lock("client-import");
        Directory.CreateDirectory(root);
        CheckDirectory(root);
        return new FileStream(Path.Combine(root, ".import.lock"), FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
    }

    private void Recover()
    {
        if (!Directory.Exists(Current) && Directory.Exists(Backup))
        {
            CheckDirectory(Backup);
            Directory.Move(Backup, Current);
        }
        if (!Directory.Exists(Retired)) return;
        _ = Enumerate(Retired).Count();
        if (!Directory.Exists(Backup)) Directory.Move(Retired, Backup);
        else Directory.Delete(Retired, recursive: true);
    }

    private static void CheckDirectory(string path)
    {
        if (!Directory.Exists(path) || (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
            throw new IOException($"Directory missing or redirected: {path}");
    }

    internal static IEnumerable<string> Enumerate(string directory)
    {
        CheckDirectory(directory);
        foreach (var path in Directory.EnumerateFileSystemEntries(directory))
        {
            var attributes = File.GetAttributes(path);
            if ((attributes & FileAttributes.ReparsePoint) != 0)
                throw new InvalidDataException("Redirected file or folder in client.");
            if ((attributes & FileAttributes.Directory) != 0)
            {
                foreach (var file in Enumerate(path))
                    yield return file;
            }
            else
                yield return path;
        }
    }

    internal static string SafePath(string directory, string relative)
    {
        foreach (var segment in relative.Split('/'))
        {
            var stem = segment.Split('.')[0].ToUpperInvariant();
            if (segment.Length == 0 || segment.EndsWith('.') || segment.EndsWith(' ') ||
                segment.Any(c => c < 32 || "<>:\"\\|?*".Contains(c)) ||
                stem is "CON" or "PRN" or "AUX" or "NUL" ||
                (stem.Length == 4 && (stem.StartsWith("COM") || stem.StartsWith("LPT")) &&
                    "123456789¹²³".Contains(stem[3])))
                throw new InvalidDataException("Invalid Windows path in archive.");
        }
        var path = Path.GetFullPath(Path.Combine(directory, relative));
        if (!path.StartsWith(Path.TrimEndingDirectorySeparator(Path.GetFullPath(directory)) + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("Path outside staging folder.");
        return path;
    }
}
