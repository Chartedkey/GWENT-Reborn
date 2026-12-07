using System.Text.Json;

namespace Reborn;

internal static class PreparedIntegrity
{
    internal static void Record(string root, string receipt, string packageManifest)
    {
        var hashes = Files(root).ToDictionary(file => file, file => UnityPatch.Digest(ClientStore.SafePath(root, file)),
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

    internal static void Verify(string root, string receipt, string packageManifest)
    {
        var expected = Read(receipt);
        if (expected.Package != UnityPatch.Digest(packageManifest))
            throw new InvalidDataException("Prepared environment belongs to a different package.");
        VerifyFiles(root, expected);
    }

    internal static void VerifyFiles(string root, Receipt expected)
    {
        foreach (var (name, hash) in expected.Files)
        {
            if (IsMutable(name)) continue;
            var path = ClientStore.SafePath(root, name);
            if (!File.Exists(path) || UnityPatch.Digest(path) != hash)
                throw new InvalidDataException($"Prepared file changed: {name}");
        }
    }

    private static bool IsMutable(string name) =>
        name.EndsWith(".log", StringComparison.OrdinalIgnoreCase) ||
        name.Contains("/__pycache__/", StringComparison.OrdinalIgnoreCase) ||
        name.Contains("/server-data/", StringComparison.OrdinalIgnoreCase);

    private static IEnumerable<string> Files(string root) => ClientStore.Enumerate(root)
        .Select(path => Path.GetRelativePath(root, path).Replace('\\', '/'))
        .Where(path => path.StartsWith("client/", StringComparison.OrdinalIgnoreCase)
            ? IsClientFile(path)
            : path.StartsWith("runtime/", StringComparison.OrdinalIgnoreCase) &&
              (!path.StartsWith("runtime/ai/.runtime/", StringComparison.OrdinalIgnoreCase) ||
               path.StartsWith("runtime/ai/.runtime/certs/", StringComparison.OrdinalIgnoreCase) ||
               path.Equals("runtime/ai/.runtime/windows.json", StringComparison.OrdinalIgnoreCase)));

    private static bool IsClientFile(string name) =>
        !name.EndsWith(".log", StringComparison.OrdinalIgnoreCase) &&
        (!name.StartsWith("client/UserData/", StringComparison.OrdinalIgnoreCase) ||
         name.StartsWith("client/UserData/GwentAI/cards/", StringComparison.OrdinalIgnoreCase));

    internal sealed record Receipt(string Package, Dictionary<string, string> Files, string? EnvironmentVersion = null);
}
