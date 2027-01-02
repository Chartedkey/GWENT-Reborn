using System.Security.Cryptography;
using System.Text.Json;

namespace Reborn;

// Never block a normal session on an optional visual. No persistence across launches.
internal sealed class GoldSession(string file, string owner) : IDisposable
{
    internal string Owner => owner;
    private const string Expected = "__GOLD_HASH__";
    private static bool Same(string path) =>
        File.Exists(path) && (File.GetAttributes(path) & FileAttributes.ReparsePoint) == 0 &&
        new FileInfo(path).Length < 256 * 1024 &&
        Convert.ToHexStringLower(SHA256.HashData(File.ReadAllBytes(path))) == Expected;

    internal static async Task<GoldSession?> TryAttach(string package, PortableStorage storage,
        Func<Task<string>> list, CancellationToken token)
    {
        try {
            using var doc = JsonDocument.Parse(await list());
            var root = doc.RootElement;
            long active = root.GetProperty("active").GetInt64();
            if (active <= 0) return null;
            var row = root.GetProperty("profiles").EnumerateArray().Single(p => p.GetProperty("id").GetInt64() == active);
            if (!row.GetProperty("kegTest").GetBoolean() || !row.GetProperty("kegVisual").GetBoolean()
                || row.GetProperty("linked").GetBoolean() || row.GetProperty("waiting").GetBoolean()) return null;
            const string name = "RebornKegGold.dll";
            string source = ClientStore.SafePath(package, "tools/" + name);
            string target = storage.PathFor("Game/Client/Mods/" + name);
            if (!Same(source)) return null;
            if (!File.Exists(target)) {
                string tmp = target + "." + Guid.NewGuid().ToString("N") + ".tmp";
                try {
                    File.Copy(source,tmp);
                    if (!Same(tmp)) return null;
                    File.Move(tmp,target);
                } finally { File.Delete(tmp); }
            }
            return Same(target) ? new GoldSession(target,active.ToString(System.Globalization.CultureInfo.InvariantCulture)) : null;
        } catch (Exception) when (!token.IsCancellationRequested) { return null; }
    }

    public void Dispose()
    {
        try { if (Same(file)) File.Delete(file); }
        catch (Exception) { /* Stale verified plugin stays inert without the launch gate. */ }
    }
}
