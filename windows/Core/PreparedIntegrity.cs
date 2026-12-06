using System.Text.Json;

namespace Reborn;

internal static class PreparedIntegrity
{
    internal static void Record(string root, string receipt, string packageManifest)
    {
        var hashes = Files(root).ToDictionary(file => file, file => UnityPatch.Digest(ClientStore.SafePath(root, file)),
            StringComparer.OrdinalIgnoreCase);
        var text = JsonSerializer.Serialize(new Receipt(UnityPatch.Digest(packageManifest), hashes));
        var pending = receipt + ".tmp";
        File.WriteAllText(pending, text);
        File.Move(pending, receipt, overwrite: true);
    }

    internal static void Verify(string root, string receipt, string packageManifest)
    {
        var expected = JsonSerializer.Deserialize<Receipt>(File.ReadAllText(receipt))
            ?? throw new InvalidDataException("Prepared-session manifest is invalid.");
        if (expected.Package != UnityPatch.Digest(packageManifest) ||
            !Files(root).ToHashSet(StringComparer.OrdinalIgnoreCase).SetEquals(expected.Files.Keys))
            throw new InvalidDataException("Prepared environment changed. Prepare it again.");
        foreach (var (name, hash) in expected.Files)
            if (UnityPatch.Digest(ClientStore.SafePath(root, name)) != hash)
                throw new InvalidDataException($"Prepared file changed: {name}");
    }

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

    private sealed record Receipt(string Package, Dictionary<string, string> Files);
}
