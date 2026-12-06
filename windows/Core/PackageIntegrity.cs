using System.Security.Cryptography;

namespace Reborn;

public static class PackageIntegrity
{
    public static int Verify(string directory)
    {
        var count = 0;
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var line in File.ReadLines(Path.Combine(directory, "SHA256SUMS")))
        {
            if (line.Length < 67 || line[64..66] != "  " || !line[..64].All(Uri.IsHexDigit))
                throw new InvalidDataException("Invalid package manifest.");
            var name = line[66..];
            if (!seen.Add(name))
                throw new InvalidDataException("Duplicate package file.");
            var path = ClientStore.SafePath(directory, name);
            using var file = File.OpenRead(path);
            if (!CryptographicOperations.FixedTimeEquals(SHA256.HashData(file), Convert.FromHexString(line[..64])))
                throw new InvalidDataException($"Package file changed: {name}");
            count++;
        }
        if (!seen.Contains("GWENT-Reborn.exe") || !seen.Contains("GWENT-Reborn.dll") || !seen.Contains("Core.dll"))
            throw new InvalidDataException("Package manifest is incomplete.");
        var actual = Directory.EnumerateFiles(directory, "*", SearchOption.AllDirectories)
            .Select(path => Path.GetRelativePath(directory, path).Replace('\\', '/'))
            .Where(path => path != "SHA256SUMS");
        if (!seen.SetEquals(actual))
            throw new InvalidDataException("Package file list changed.");
        return count;
    }
}
