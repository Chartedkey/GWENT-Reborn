namespace Reborn;

internal sealed class OpponentSession : IDisposable
{
    private readonly string target;
    private readonly byte[] data;
    private const string Expected = "__OPPONENT_HASH__";

    internal OpponentSession(string package, PortableStorage storage)
    {
        const string file = "RebornOpponents.dll";
        var source = ClientStore.SafePath(package,"tools/" + file);
        target = storage.PathFor("Game/Client/Plugins/" + file);
        data = File.ReadAllBytes(source);
        if (Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData(data)) != Expected)
            throw new InvalidDataException("Unexpected Casual module.");
        if (File.Exists(target))
        {
            if (!Same()) throw new IOException("Another RebornOpponents.dll is already installed.");
            return;
        }
        Directory.CreateDirectory(Path.GetDirectoryName(target)!);
        string temporary = target + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            File.WriteAllBytes(temporary, data);
            File.Move(temporary,target);
        }
        finally { File.Delete(temporary); }
    }

    private bool Same() => new FileInfo(target).Length == data.Length &&
        File.ReadAllBytes(target).AsSpan().SequenceEqual(data);

    public void Dispose()
    {
        if (File.Exists(target) && (File.GetAttributes(target) & FileAttributes.ReparsePoint) == 0 && Same())
            File.Delete(target);
    }
}
