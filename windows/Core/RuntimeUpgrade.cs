using System.Text.Json;

namespace Reborn;

internal static class RuntimeUpgrade
{
    private static readonly HashSet<string> CompatibleFiles = new(StringComparer.OrdinalIgnoreCase)
    {
        "runtime/ProbeRuntime.py",
        "runtime/ai/platform/windows/session_net.c",
        "runtime/ai/dist/session_net.dll",
        "runtime/ai/scripts/windows_session.py",
        "runtime/ai/dist/GwentAI.dll",
        "runtime/ai/dist/host/GwentAI.dll",
        "runtime/ai/dist/host-core/GwentAI.dll",
        "client/Mods/GwentAI.dll",
    };

    private static readonly string[] CrashReporters = ["client/BsSndRpt.exe", "client/BsUnityCrashHandler.exe"];
    private const string Pending = ".upgrade-pending";
    private const string Previous = ".upgrade-previous";

    internal static void DisableReporters(string root, PortableStorage? storage = null)
    {
        foreach (var name in CrashReporters)
        {
            var reporter = storage?.SessionFile(name) ?? ClientStore.SafePath(root, name);
            if (!File.Exists(reporter)) continue;
            var saved = storage?.PathFor("Backups/DisabledReporters/" + Path.GetFileName(reporter)) ??
                ClientStore.SafePath(root, "disabled-reporters/" + Path.GetFileName(reporter));
            Directory.CreateDirectory(Path.GetDirectoryName(saved)!);
            if (storage is not null && File.Exists(saved))
            {
                if (UnityPatch.Digest(reporter) != UnityPatch.Digest(saved))
                    throw new InvalidDataException("The saved crash reporter does not match the working copy.");
                File.Delete(reporter);
                continue;
            }
            File.Move(reporter, saved);
        }
    }

    internal static bool CheckPortableCompatibility(string previousManifest, string candidateManifest)
    {
        var before = RuntimeDigests(previousManifest);
        var after = RuntimeDigests(candidateManifest);
        if (!before.Keys.ToHashSet(StringComparer.OrdinalIgnoreCase).SetEquals(after.Keys))
            throw new InvalidDataException("This update changes the prepared runtime inventory.");
        var changes = after.Where(file => before[file.Key] != file.Value).Select(file => file.Key).ToArray();
        if (changes.Any(name => !CompatibleFiles.Contains(name)))
            throw new InvalidDataException("This update requires a different prepared runtime.");
        return changes.Length == 0;

        static Dictionary<string, string> RuntimeDigests(string manifest) => File.ReadLines(manifest)
            .Where(line => line[66..].StartsWith("runtime/", StringComparison.Ordinal))
            .ToDictionary(line => line[66..], line => line[..64], StringComparer.OrdinalIgnoreCase);
    }

    internal static void Apply(string root, string receipt, string package, bool verifyPackage = true, bool repairDamaged = true,
        PortableStorage? storage = null)
    {
        Recover(root, receipt, storage);
        var old = PreparedIntegrity.Read(receipt);
        var manifest = Path.Combine(package, "SHA256SUMS");
        var packageHash = UnityPatch.Digest(manifest);
        if (old.Package == packageHash) return;
        if (verifyPackage) PackageIntegrity.Verify(package);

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
        if (changes.TryGetValue("runtime/ai/dist/GwentAI.dll", out var ai))
        {
            const string clientAi = "client/Mods/GwentAI.dll";
            if (!old.Files.ContainsKey(clientAi))
                throw new InvalidDataException("Prepared Gwent AI mod is missing from the receipt.");
            changes.Add(clientAi, ai);
            hashes[clientAi] = UnityPatch.Digest(ai!);
        }
        foreach (var name in CrashReporters)
            if (hashes.Remove(name)) changes.Add(name, null);

        var pending = Transaction(root, Pending, storage);
        var staging = Transaction(root, ".upgrade-" + Guid.NewGuid().ToString("N"), storage);
        Directory.CreateDirectory(staging);
        try
        {
            var backedUp = new List<string>();
            foreach (var name in changes.Keys)
            {
                var current = storage?.SessionFile(name) ?? ClientStore.SafePath(root, name);
                if (!File.Exists(current) || UnityPatch.Digest(current) != old.Files[name])
                {
                    if (!repairDamaged) throw new InvalidDataException($"Cannot migrate a missing or modified component: {name}");
                    continue;
                }
                Copy(current, ClientStore.SafePath(staging, name));
                backedUp.Add(name);
            }
            PreparedIntegrity.Write(Path.Combine(staging, "receipt.json"), old);
            File.WriteAllText(Path.Combine(staging, "paths.json"), JsonSerializer.Serialize(backedUp));
            Directory.Move(staging, pending);
            foreach (var (name, source) in changes)
            {
                var destination = storage?.SessionFile(name) ?? ClientStore.SafePath(root, name);
                if (source is null) File.Delete(destination);
                else Copy(source, destination);
            }
            PreparedIntegrity.Write(receipt, new(packageHash, hashes, "0.3.1"));
            var previous = Transaction(root, Previous, storage);
            if (Directory.Exists(previous)) Directory.Delete(previous, recursive: true);
            if (backedUp.Count == changes.Count) Directory.Move(pending, previous);
            else Directory.Delete(pending, recursive: true);
        }
        catch
        {
            Recover(root, receipt, storage);
            throw;
        }
        finally
        {
            if (Directory.Exists(staging)) Directory.Delete(staging, recursive: true);
        }
    }

    internal static void Repair(string root, string receipt, string package, string imported, PortableStorage? storage = null)
    {
        PackageIntegrity.Verify(package);
        var existing = PreparedIntegrity.Read(receipt);
        var files = new Dictionary<string, string>(existing.Files, StringComparer.OrdinalIgnoreCase);
        foreach (var line in File.ReadLines(Path.Combine(package, "SHA256SUMS")))
        {
            var name = line[66..];
            if (!name.StartsWith("runtime/", StringComparison.OrdinalIgnoreCase)) continue;
            RestoreFile(name, ClientStore.SafePath(package, name), line[..64]);
        }
        foreach (var (name, source) in new Dictionary<string, string>
        {
            ["client/Mods/GwentAI.dll"] = "runtime/ai/dist/GwentAI.dll",
            ["client/Mods/GwentBetaRestorationMod.dll"] = "runtime/ai/dist/GwentBetaRestorationMod.dll",
            ["client/Plugins/GwentSessionNet.dll"] = "runtime/ai/dist/GwentSessionNet.dll"
        })
        {
            var part = ClientStore.SafePath(package, source);
            RestoreFile(name, part, UnityPatch.Digest(part));
        }
        foreach (var (name, digest) in files.ToArray())
        {
            if (!name.StartsWith("client/", StringComparison.OrdinalIgnoreCase)) continue;
            var target = storage?.SessionFile(name) ?? ClientStore.SafePath(root, name);
            if (File.Exists(target) && UnityPatch.Digest(target) == digest) continue;
            var original = ClientStore.SafePath(imported, name["client/".Length..]);
            if (File.Exists(original) && UnityPatch.Digest(original) == digest)
                RestoreFile(name, original, digest);
        }
        PreparedIntegrity.Write(receipt, existing with { Files = files });
        PreparedIntegrity.VerifyFiles(root, existing with { Files = files }, storage);

        void RestoreFile(string name, string source, string digest)
        {
            var destination = storage?.SessionFile(name) ?? ClientStore.SafePath(root, name);
            if (!File.Exists(destination) || UnityPatch.Digest(destination) != digest)
                Copy(source, destination);
            files[name] = digest;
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

    internal static void Recover(string root, string receipt, PortableStorage? storage = null)
    {
        var pending = Transaction(root, Pending, storage);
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
            Copy(ClientStore.SafePath(pending, name), storage?.SessionFile(name) ?? ClientStore.SafePath(root, name));
        PreparedIntegrity.Write(receipt, previous);
        Directory.Delete(pending, recursive: true);
    }

    private static string Transaction(string root, string name, PortableStorage? storage) =>
        storage?.PathFor("Backups/Transactions/" + name) ?? Path.Combine(root, name);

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
