using System.Diagnostics;
using System.Globalization;

namespace Reborn;

public sealed class LanConnection
{
    private readonly string token;
    private readonly string port;

    public LanConnection(int port, string token)
    {
        if (port is < 1 or > 65535 || token.Length != 64 || !token.All(Uri.IsHexDigit))
            throw new InvalidDataException("Invalid local LAN adapter.");
        this.port = port.ToString(CultureInfo.InvariantCulture);
        this.token = token;
    }

    internal void Configure(ProcessStartInfo info)
    {
        info.Environment["REBORN_LAN_HTTP"] = port;
        info.Environment["REBORN_LAN_LOCAL_TOKEN"] = token;
    }

    internal static IDisposable? Attach(string package, PortableStorage? storage, LanConnection? connection)
    {
        if (storage is null) return null;
        const string relative = "tools/lan/RebornLan.dll";
        var source = ClientStore.SafePath(package, relative);
        if (!File.Exists(source) && connection is null) return null;
        var target = storage.PathFor("Game/Client/Mods/RebornLan.dll");
        var entry = File.ReadLines(Path.Combine(package, "SHA256SUMS"))
            .SingleOrDefault(line => line.Length > 66 && line[64..66] == "  " && line[66..] == relative);
        if (entry is null || UnityPatch.Digest(source) != entry[..64].ToLowerInvariant())
            throw new InvalidDataException("LAN client adapter failed package SHA-256 verification.");
        var copy = new VerifiedCopy(target, entry[..64].ToLowerInvariant());
        // Remove a leftover copy only when it matches the distributed adapter.
        copy.Dispose();
        if (connection is null) return null;
        var staging = storage.PathFor($"Game/Client/Mods/.reborn-lan-{Guid.NewGuid():N}.tmp");
        try
        {
            File.Copy(source, staging, overwrite: false);
            if (UnityPatch.Digest(staging) != entry[..64].ToLowerInvariant())
                throw new InvalidDataException("LAN client adapter changed during staging.");
            File.Move(staging, target);
            return copy;
        }
        finally { File.Delete(staging); }
    }

    private sealed class VerifiedCopy(string path, string digest) : IDisposable
    {
        public void Dispose()
        {
            if (!File.Exists(path)) return;
            if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0 || UnityPatch.Digest(path) != digest)
                throw new InvalidDataException("A different RebornLan.dll is present in Mods. It was left untouched.");
            File.Delete(path);
        }
    }
}
