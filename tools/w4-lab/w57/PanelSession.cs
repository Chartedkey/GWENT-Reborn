using System.Security.Cryptography;
using System.Text.Json;

namespace Reborn;
internal sealed class PanelSession(string target, string owner) : IDisposable
{
    internal string Owner => owner;
    private const string Expected = "__HASH__";
    private static bool Same(string path) => File.Exists(path) &&
        (File.GetAttributes(path) & FileAttributes.ReparsePoint) == 0 &&
        new FileInfo(path).Length < 512 * 1024 &&
        Convert.ToHexStringLower(SHA256.HashData(File.ReadAllBytes(path))) == Expected;
    internal static async Task<PanelSession?> Attach(string package, PortableStorage storage,
        Func<Task<string>> status, CancellationToken token)
    {
        try {
            using var doc = JsonDocument.Parse(await status());
            var uid = doc.RootElement.GetProperty("panel").GetString();
            if (!long.TryParse(uid,out var id) || id <= 0) return null;
            const string name = "RebornOffline.dll";
            string source = ClientStore.SafePath(package,"tools/" + name);
            string file = storage.PathFor("Game/Client/Mods/" + name);
            if (!Same(source)) return null;
            if (!File.Exists(file)) {
                string tmp=file+"."+Guid.NewGuid().ToString("N")+".tmp";
                try {
                    File.Copy(source,tmp);
                    if (!Same(tmp)) return null;
                    File.Move(tmp,file);
                } finally { File.Delete(tmp); }
            }
            return Same(file) ? new PanelSession(file,uid!) : null;
        } catch (Exception) when (!token.IsCancellationRequested) { return null; }
    }
    public void Dispose()
    {
        try { if (Same(target)) File.Delete(target); } catch (Exception) {}
    }
}
