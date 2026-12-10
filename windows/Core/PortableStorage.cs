using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Text.Json;

namespace Reborn;

public sealed class PortableStorage
{
    public const string RegistryName = "dependency-registry.json";
    private static readonly string[] Directories =
    [
        "Core", "Original/Archives", "Game", "Runtime", "Dependencies/Archives", "Dependencies/Registry",
        "Profiles/ServerData", "Profiles/History/Legacy", "Profiles/History/ByProfile", "Settings/AI/Windows",
        "Updates/Packages", "Updates/Staging", "Updates/State", "Backups/Imports", "Backups/Transactions",
        "Integrity/Locks", "Integrity/Prepared", "Logs/Windows", "Cache/Staging", "Cache/Sessions"
    ];

    public PortableStorage(string root)
    {
        Root = Path.TrimEndingDirectorySeparator(Path.GetFullPath(root));
    }

    public string Root { get; }

    public static PortableStorage FromPackage(string directory)
    {
        var version = new DirectoryInfo(directory);
        if (version.Parent is not { Name: "Windows", Parent: { Name: "Core", Parent: { } root } } ||
            !ReleaseVersion.TryParse(version.Name, out _))
            throw new InvalidDataException("Open GWENT Reborn.exe from the extracted portable folder.");
        var storage = new PortableStorage(root.FullName);
        storage.PathFor($"Core/Windows/{version.Name}");
        storage.PathFor("GWENT Reborn.exe");
        if (!File.Exists(storage.PathFor("GWENT Reborn.exe")))
            throw new InvalidDataException("The portable folder is missing GWENT Reborn.exe.");
        return storage;
    }

    public string PathFor(string relative)
    {
        var path = ClientStore.SafePath(Root, relative);
        for (var current = path; current is not null; current = Path.GetDirectoryName(current))
        {
            try
            {
                if ((File.GetAttributes(current) & FileAttributes.ReparsePoint) != 0)
                    throw new InvalidDataException($"Redirected portable path: {current}");
            }
            catch (FileNotFoundException) { }
            catch (DirectoryNotFoundException) { }
        }
        return path;
    }

    public void Initialize(string? packageRegistry = null, bool preserveRegistry = false)
    {
        foreach (var directory in Directories)
            Directory.CreateDirectory(PathFor(directory));
        using var operation = Lock("initialize");
        if (packageRegistry is not null)
        {
            var reference = PathFor("Dependencies/Registry/registry.json");
            if (!File.Exists(reference) || (!preserveRegistry && UnityPatch.Digest(reference) != UnityPatch.Digest(packageRegistry)))
            {
                var copy = PathFor("Dependencies/Registry/registry.json.tmp");
                try
                {
                    File.Copy(packageRegistry, copy, overwrite: true);
                    File.Move(copy, reference, overwrite: true);
                }
                finally { File.Delete(copy); }
            }
        }
        var identity = PathFor("Integrity/Installation.json");
        if (File.Exists(identity)) return;
        var pending = PathFor("Integrity/Installation.json.tmp");
        using (var stream = new FileStream(pending, FileMode.Create, FileAccess.Write, FileShare.None))
        {
            JsonSerializer.Serialize(stream, new { layout = 1, id = Guid.NewGuid() });
            stream.Flush(flushToDisk: true);
        }
        File.Move(pending, identity);
    }

    public IDisposable AcquireLauncher() => Lock("launcher");

    internal FileStream Lock(string name)
    {
        var path = PathFor($"Integrity/Locks/{name}.lock");
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        return new FileStream(path, FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
    }

    internal void WriteAtomic(string relative, string value)
    {
        var target = PathFor(relative);
        var pending = PathFor(relative + ".tmp");
        using (var stream = new FileStream(pending, FileMode.Create, FileAccess.Write, FileShare.None))
        {
            stream.Write(System.Text.Encoding.UTF8.GetBytes(value));
            stream.Flush(flushToDisk: true);
        }
        File.Move(pending, target, overwrite: true);
    }

    internal string SessionFile(string logical)
    {
        if (logical.StartsWith("client/", StringComparison.OrdinalIgnoreCase))
            return PathFor("Game/Client/" + logical["client/".Length..]);
        if (logical.StartsWith("runtime/", StringComparison.OrdinalIgnoreCase))
            return PathFor("Runtime/Windows/" + logical["runtime/".Length..]);
        throw new InvalidDataException($"Invalid session file: {logical}");
    }

    internal void RequireSpace(long bytes)
    {
        ulong free;
        if (OperatingSystem.IsWindows())
        {
            if (!GetDiskFreeSpaceEx(Root, out free, out _, out _))
                throw new IOException("Unable to read free space in the portable folder.",
                    new Win32Exception(Marshal.GetLastWin32Error()));
        }
        else
        {
            var volume = DriveInfo.GetDrives()
                .Where(drive => Root.StartsWith(Path.TrimEndingDirectorySeparator(drive.Name) + "/", StringComparison.Ordinal)
                    || Root == drive.Name || drive.Name == "/")
                .MaxBy(drive => drive.Name.Length)!;
            free = (ulong)volume.AvailableFreeSpace;
        }
        if (free < (ulong)bytes)
            throw new IOException("There is not enough free space in the portable folder.");
    }

    [DllImport("kernel32.dll", EntryPoint = "GetDiskFreeSpaceExW", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern bool GetDiskFreeSpaceEx(string directory, out ulong available,
        out ulong total, out ulong totalFree);
}
