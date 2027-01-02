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

    internal static GoldSession? TryAttach(string package, PortableStorage storage, string status)
    {
        void Trace(string stage)
        {
            try { File.AppendAllText(storage.PathFor("Logs/runtime.log"),
                Environment.NewLine + "[KegVisual] " + stage + Environment.NewLine); }
            catch (Exception) { }
        }
        try {
            using var doc = JsonDocument.Parse(status);
            var root = doc.RootElement;
            if (!root.TryGetProperty("gold",out var field)) return null;
            var owner = field.GetString();
            if (root.GetProperty("mode").GetString() != "other" || root.GetProperty("result").GetString() != "read" ||
                root.GetProperty("panel").GetString() != "" || !long.TryParse(owner,out long id) ||
                id <= 0 || id.ToString(System.Globalization.CultureInfo.InvariantCulture) != owner) {
                Trace("gate_denied"); return null;
            }
            const string name = "RebornKegGold.dll";
            string source = ClientStore.SafePath(package, "tools/" + name);
            string target = storage.PathFor("Game/Client/Mods/" + name);
            if (!Same(source)) { Trace("source_invalid"); return null; }
            if (!File.Exists(target)) {
                string tmp = target + "." + Guid.NewGuid().ToString("N") + ".tmp";
                try {
                    File.Copy(source,tmp);
                    if (!Same(tmp)) { Trace("attach_failed"); return null; }
                    File.Move(tmp,target);
                } finally { File.Delete(tmp); }
            }
            if (!Same(target)) { Trace("target_busy"); return null; }
            Trace("attached");
            return new GoldSession(target,owner!);
        } catch (Exception) { Trace("attach_failed"); return null; }
    }

    public void Dispose()
    {
        try { if (Same(file)) File.Delete(file); }
        catch (Exception) { /* Stale verified plugin stays inert without the launch gate. */ }
    }
}
