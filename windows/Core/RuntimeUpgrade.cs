using System.Text.Json;

namespace Reborn;

internal static class RuntimeUpgrade
{
    private static readonly HashSet<string> CompatibleFiles = new(StringComparer.OrdinalIgnoreCase)
    {
        "runtime/ai/platform/windows/session_net.c",
        "runtime/ai/dist/session_net.dll",
        "runtime/ai/scripts/windows_session.py",
    };

    private static readonly string[] CrashReporters = ["client/BsSndRpt.exe", "client/BsUnityCrashHandler.exe"];
    private const string Pending = ".upgrade-pending";
    private const string Previous = ".upgrade-previous";

    internal static void DisableReporters(string root)
    {
        foreach (var name in CrashReporters)
        {
            var reporter = ClientStore.SafePath(root, name);
            if (!File.Exists(reporter)) continue;
            var saved = ClientStore.SafePath(root, "disabled-reporters/" + Path.GetFileName(reporter));
            Directory.CreateDirectory(Path.GetDirectoryName(saved)!);
            File.Move(reporter, saved);
        }
    }

    internal static void Apply(string root, string receipt, string package)
    {
        Recover(root, receipt);
        var old = PreparedIntegrity.Read(receipt);
        PreparedIntegrity.VerifyFiles(root, old);
        var manifest = Path.Combine(package, "SHA256SUMS");
        var packageHash = UnityPatch.Digest(manifest);
        if (old.Package == packageHash) return;

        var changes = new Dictionary<string, string?>(StringComparer.OrdinalIgnoreCase);
        var hashes = new Dictionary<string, string>(old.Files, StringComparer.OrdinalIgnoreCase);
        foreach (var line in File.ReadLines(manifest))
        {
            var name = line[66..];
            if (!name.StartsWith("runtime/", StringComparison.OrdinalIgnoreCase)) continue;
            var digest = line[..64].ToLowerInvariant();
            if (hashes.TryGetValue(name, out var before) && before == digest) continue;
            if (before is null || !CompatibleFiles.Contains(name))
                throw new InvalidDataException($"This release needs environment preparation for {name}.");
            changes.Add(name, ClientStore.SafePath(package, name));
            hashes[name] = digest;
        }
        foreach (var name in CrashReporters)
            if (hashes.Remove(name)) changes.Add(name, null);

        var pending = Path.Combine(root, Pending);
        var staging = Path.Combine(root, ".upgrade-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(staging);
        try
        {
            foreach (var name in changes.Keys)
                Copy(ClientStore.SafePath(root, name), ClientStore.SafePath(staging, name));
            PreparedIntegrity.Write(Path.Combine(staging, "receipt.json"), old);
            File.WriteAllText(Path.Combine(staging, "paths.json"), JsonSerializer.Serialize(changes.Keys));
            Directory.Move(staging, pending);
            foreach (var (name, source) in changes)
            {
                var destination = ClientStore.SafePath(root, name);
                if (source is null) File.Delete(destination);
                else Copy(source, destination);
            }
            PreparedIntegrity.Write(receipt, new(packageHash, hashes));
            var previous = Path.Combine(root, Previous);
            if (Directory.Exists(previous)) Directory.Delete(previous, recursive: true);
            Directory.Move(pending, previous);
        }
        catch
        {
            Recover(root, receipt);
            throw;
        }
        finally
        {
            if (Directory.Exists(staging)) Directory.Delete(staging, recursive: true);
        }
    }

    internal static bool RestorePrevious(string root, string receipt)
    {
        Recover(root, receipt);
        var previous = Path.Combine(root, Previous);
        if (!Directory.Exists(previous)) return false;
        PreparedIntegrity.VerifyFiles(root, PreparedIntegrity.Read(receipt));
        // Rename before restoring so a process exit can resume the same rollback.
        Directory.Move(previous, Path.Combine(root, Pending));
        Recover(root, receipt);
        return true;
    }

    internal static void Recover(string root, string receipt)
    {
        var pending = Path.Combine(root, Pending);
        if (!Directory.Exists(pending)) return;
        _ = ClientStore.Enumerate(pending).Count();
        var previous = PreparedIntegrity.Read(Path.Combine(pending, "receipt.json"));
        var paths = JsonSerializer.Deserialize<string[]>(File.ReadAllText(Path.Combine(pending, "paths.json")))
            ?? throw new InvalidDataException("Runtime recovery manifest is missing.");
        foreach (var name in paths)
        {
            var source = ClientStore.SafePath(pending, name);
            if ((!CompatibleFiles.Contains(name) && !CrashReporters.Contains(name, StringComparer.OrdinalIgnoreCase)) ||
                !previous.Files.TryGetValue(name, out var digest) || digest != UnityPatch.Digest(source))
                throw new InvalidDataException("Runtime recovery files changed.");
        }
        foreach (var name in paths)
            Copy(ClientStore.SafePath(pending, name), ClientStore.SafePath(root, name));
        PreparedIntegrity.Write(receipt, previous);
        Directory.Delete(pending, recursive: true);
    }

    private static void Copy(string source, string destination)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(destination)!);
        var temporary = destination + ".reborn-copy";
        try
        {
            File.Copy(source, temporary, overwrite: true);
            File.Move(temporary, destination, overwrite: true);
        }
        finally { File.Delete(temporary); }
    }
}
