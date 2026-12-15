using System.Diagnostics;
using System.Globalization;

namespace Reborn;

public sealed class LanConnection
{
    private readonly string token;
    private readonly string port;

    internal long? Player { get; }

    public LanConnection(int port, string token, long? player = null)
    {
        if (port is < 1 or > 65535 || token.Length != 64 || !token.All(Uri.IsHexDigit))
            throw new InvalidDataException("Invalid local LAN adapter.");
        this.port = port.ToString(CultureInfo.InvariantCulture);
        this.token = token;
        Player = player;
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
        // Also recognize the adapter left by an interrupted session of the
        // previously published build. Other files retain the normal checks.
        copy.Remove(allowPrevious: true);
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
        public void Dispose() => Remove(allowPrevious: false);

        internal void Remove(bool allowPrevious)
        {
            if (!File.Exists(path)) return;
            if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
                throw new InvalidDataException("A linked RebornLan.dll is present in Mods. It was left untouched.");
            var actual = UnityPatch.Digest(path);
            const string previous = "aa13b5fe72d6302a6d9c5734c09783b1c30ce782b372161b42e0fdfe633cd04e";
            const string test28 = "2e49e1c793bcd766ed4dd2852e02fef6fe486c91bdf90592e98cb0b3df465090";
            const string test29 = "271bd4101f594acc4b95ccd5a5567825594edec8ac8d15ed6e1deaf555c4167a";
            if (actual != digest && (!allowPrevious || (actual != previous && actual != test28 && actual != test29)))
                throw new InvalidDataException("A different RebornLan.dll is present in Mods. It was left untouched.");
            File.Delete(path);
        }
    }
}
