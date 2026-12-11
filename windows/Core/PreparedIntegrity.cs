using System.Text.Json;

namespace Reborn;

internal static class PreparedIntegrity
{
    // MelonLoader 0.5.7 prunes unrelated game layers and the IL2CPP
    // support module when the Windows GWENT Mono client first starts.
    private static readonly HashSet<string> PrunedMelonModules = new(StringComparer.OrdinalIgnoreCase)
    {
        "client/MelonLoader/Dependencies/CompatibilityLayers/Demeo.dll",
        "client/MelonLoader/Dependencies/CompatibilityLayers/Muse_Dash_Mono.dll",
        "client/MelonLoader/Dependencies/CompatibilityLayers/Stress_Level_Zero_Il2Cpp.dll",
        "client/MelonLoader/Dependencies/SupportModules/Il2Cpp.dll"
    };

    internal static void Record(string root, string receipt, string packageManifest, PortableStorage? storage = null)
    {
        var hashes = Files(root, storage).ToDictionary(file => file, file => UnityPatch.Digest(Located(root, file, storage)),
            StringComparer.OrdinalIgnoreCase);
        Write(receipt, new Receipt(UnityPatch.Digest(packageManifest), hashes, "0.3.1"));
    }

    internal static void Write(string receipt, Receipt value)
    {
        var pending = receipt + ".tmp";
        File.WriteAllText(pending, JsonSerializer.Serialize(value));
        File.Move(pending, receipt, overwrite: true);
    }

    internal static Receipt Read(string receipt) =>
        JsonSerializer.Deserialize<Receipt>(File.ReadAllText(receipt))
        ?? throw new InvalidDataException("Prepared-session manifest is invalid.");

    internal static void Verify(string root, string receipt, string packageManifest, PortableStorage? storage = null)
    {
        var expected = Read(receipt);
        if (expected.Package != UnityPatch.Digest(packageManifest))
            throw new InvalidDataException("Prepared environment belongs to a different package.");
        VerifyFiles(root, expected, storage);
    }

    internal static void VerifyFiles(string root, Receipt expected, PortableStorage? storage = null)
    {
        foreach (var (name, hash) in expected.Files)
        {
            if (IsMutable(name)) continue;
            var path = Located(root, name, storage);
            if (storage is not null && PrunedMelonModules.Contains(name) && IsAbsent(path))
                continue;
            if (!File.Exists(path) || UnityPatch.Digest(path) != hash)
                throw new InvalidDataException($"Prepared file changed: {name}");
        }
    }

    private static bool IsAbsent(string path)
    {
        try { _ = File.GetAttributes(path); return false; }
        catch (FileNotFoundException) { return true; }
    }

    private static bool IsMutable(string name) =>
        name.EndsWith(".log", StringComparison.OrdinalIgnoreCase) ||
        name.Contains("/__pycache__/", StringComparison.OrdinalIgnoreCase) ||
        name.Contains("/server-data/", StringComparison.OrdinalIgnoreCase);

    private static string Located(string root, string name, PortableStorage? storage) =>
        storage?.SessionFile(name) ?? ClientStore.SafePath(root, name);

    private static IEnumerable<string> Files(string root, PortableStorage? storage) =>
        (storage is null ? RelativeFiles(root, "") :
            RelativeFiles(storage.PathFor("Game/Client"), "client/")
                .Concat(RelativeFiles(storage.PathFor("Runtime/Windows"), "runtime/")))
        .Where(path => path.StartsWith("client/", StringComparison.OrdinalIgnoreCase)
            ? IsClientFile(path)
            : path.StartsWith("runtime/", StringComparison.OrdinalIgnoreCase) &&
              (!path.StartsWith("runtime/ai/.runtime/", StringComparison.OrdinalIgnoreCase) ||
               path.StartsWith("runtime/ai/.runtime/certs/", StringComparison.OrdinalIgnoreCase) ||
               path.Equals("runtime/ai/.runtime/windows.json", StringComparison.OrdinalIgnoreCase)));

    private static IEnumerable<string> RelativeFiles(string directory, string prefix) =>
        ClientStore.Enumerate(directory)
            .Select(path => prefix + Path.GetRelativePath(directory, path).Replace('\\', '/'));

    private static bool IsClientFile(string name) =>
        !name.Equals("client/" + RebornUiSession.ClientFile, StringComparison.OrdinalIgnoreCase) &&
        !name.EndsWith(".log", StringComparison.OrdinalIgnoreCase) &&
        (!name.StartsWith("client/UserData/", StringComparison.OrdinalIgnoreCase) ||
         name.StartsWith("client/UserData/GwentAI/cards/", StringComparison.OrdinalIgnoreCase));

    internal sealed record Receipt(string Package, Dictionary<string, string> Files, string? EnvironmentVersion = null);
}
