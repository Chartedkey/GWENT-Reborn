namespace Reborn;

public enum RebornUiMode { Off, Enabled, Locked }

internal sealed class RebornUiSession : IDisposable
{
    internal const string PackageFile = "tools/RebornUI.dll";
    internal const string ClientFile = "Mods/RebornUI.dll";
    internal const string ModeVariable = "REBORN_UI_MODE";
    internal const string LogVariable = "REBORN_UI_LOG";
    private readonly string target;
    private readonly string digest;

    private RebornUiSession(string target, string digest)
    {
        this.target = target;
        this.digest = digest;
    }

    internal static RebornUiSession? Attach(string package, string target, RebornUiMode mode)
    {
        var source = ClientStore.SafePath(package, PackageFile);
        var lines = File.ReadLines(Path.Combine(package, "SHA256SUMS"))
            .Where(line => line.Length > 66 && line[64..66] == "  " && line[66..] == PackageFile).ToArray();
        if (lines.Length != 1 || !lines[0][..64].All(Uri.IsHexDigit))
            throw new InvalidDataException("RebornUI is missing from the package manifest.");
        var digest = lines[0][..64].ToLowerInvariant();
        if (UnityPatch.Digest(source) != digest)
            throw new InvalidDataException("RebornUI failed package SHA-256 verification.");

        var session = new RebornUiSession(target, digest);
        // A killed launcher may leave a copy. Remove only the published bytes.
        session.Dispose();
        if (mode == RebornUiMode.Off) return null;
        var pending = Path.Combine(Path.GetDirectoryName(target)!, ".RebornUI-" + Guid.NewGuid().ToString("N") + ".tmp");
        try
        {
            File.Copy(source, pending, overwrite: false);
            if (UnityPatch.Digest(pending) != digest)
                throw new InvalidDataException("RebornUI changed while staging the game session.");
            File.Move(pending, target);
            return session;
        }
        finally { File.Delete(pending); }
    }

    public void Dispose()
    {
        if (!File.Exists(target)) return;
        if ((File.GetAttributes(target) & FileAttributes.ReparsePoint) != 0 || UnityPatch.Digest(target) != digest)
            throw new InvalidDataException("A different RebornUI.dll is present in Mods. The launcher left it untouched.");
        File.Delete(target);
    }
}
