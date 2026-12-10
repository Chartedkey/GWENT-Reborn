using System.Diagnostics;
using System.Text.Json;
using Reborn;

internal static class LauncherActivation
{
    internal static string Root => Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "GWENT-Reborn");
    private static string ActiveFile => Path.Combine(Root, "active-launcher.json");
    internal sealed record Installation(string Folder, string Version, DateTimeOffset Activated);
    internal sealed record History(Installation Active, Installation[] Previous, string? Entrypoint = null);

    internal static History? Read()
    {
        try { return JsonSerializer.Deserialize<History>(File.ReadAllText(ActiveFile)); }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or JsonException) { return null; }
    }

    private static bool Same(string left, string right) =>
        string.Equals(Path.TrimEndingDirectorySeparator(left), Path.TrimEndingDirectorySeparator(right),
            StringComparison.OrdinalIgnoreCase);

    internal static bool Redirect()
    {
        var state = Read();
        if (state is null || Same(state.Active.Folder, AppContext.BaseDirectory) ||
            !(state.Entrypoint is not null && Same(state.Entrypoint, AppContext.BaseDirectory)) &&
            !state.Previous.Any(item => Same(item.Folder, AppContext.BaseDirectory)))
            return false;
        try
        {
            Start(state.Active.Folder);
            return true;
        }
        catch (Exception error) when (error is IOException or System.ComponentModel.Win32Exception) { return false; }
    }

    internal static async Task InstallAsync(string folder, ReleaseVersion version, ReleaseVersion installed, CancellationToken token)
    {
        var executable = Path.Combine(folder, "GWENT-Reborn.exe");
        ReleaseUpdates.VerifyVersion(folder, version);
        var checks = new List<string[]> { new[] { "--verify-package" }, new[] { "--gui-self-test" } };
        if (File.Exists(Path.Combine(folder, "REBORN-VERSION")))
            checks.Insert(0, ["--verify-release-version", version.ToString()]);
        foreach (var arguments in checks)
        {
            var start = new ProcessStartInfo(executable) { UseShellExecute = false, WorkingDirectory = folder };
            foreach (var argument in arguments) start.ArgumentList.Add(argument);
            using var probe = Process.Start(start) ?? throw new IOException("Unable to start update validation.");
            try { await probe.WaitForExitAsync(token); }
            finally
            {
                if (!probe.HasExited) { probe.Kill(entireProcessTree: true); await probe.WaitForExitAsync(); }
            }
            if (probe.ExitCode != 0) throw new InvalidDataException($"The update failed its executable check: {arguments[0]}.");
        }
        Activate(new(folder,version.ToString(),DateTimeOffset.UtcNow), installed);
    }

    internal static void Rollback(ReleaseVersion installed)
    {
        var previous = Read()?.Previous.FirstOrDefault(item =>
            !Same(item.Folder, AppContext.BaseDirectory) && File.Exists(Path.Combine(item.Folder,"GWENT-Reborn.exe")));
        if (previous is null) throw new InvalidOperationException("No previous launcher executable is available.");
        PackageIntegrity.Verify(previous.Folder);
        Activate(previous with { Activated = DateTimeOffset.UtcNow }, installed);
    }

    private static void Activate(Installation target, ReleaseVersion installed)
    {
        var previous = Read();
        var current = previous?.Active is { } known && Same(known.Folder,AppContext.BaseDirectory)
            ? known : new Installation(AppContext.BaseDirectory, installed.ToString(), DateTimeOffset.UtcNow);
        var history = new[] {current}.Concat(previous?.Previous ?? [])
            .Where(item => !Same(item.Folder,target.Folder))
            .DistinctBy(item => Path.TrimEndingDirectorySeparator(item.Folder),StringComparer.OrdinalIgnoreCase)
            .Take(10).ToArray();
        Write(new(target,history,previous?.Entrypoint ?? AppContext.BaseDirectory));
        try { Start(target.Folder); }
        catch
        {
            if (previous is null) File.Delete(ActiveFile);
            else Write(previous);
            throw;
        }
    }

    private static void Start(string folder)
    {
        var start = new ProcessStartInfo(Path.Combine(folder,"GWENT-Reborn.exe"))
            { UseShellExecute = false, WorkingDirectory = folder };
        using var process = Process.Start(start) ?? throw new IOException("Unable to start the selected launcher.");
    }

    private static void Write(History history)
    {
        Directory.CreateDirectory(Root);
        var temp = ActiveFile + "." + Guid.NewGuid().ToString("N");
        try
        {
            File.WriteAllText(temp,JsonSerializer.Serialize(history));
            File.Move(temp,ActiveFile,true);
        }
        finally { File.Delete(temp); }
    }

    internal static void VerifyOnFirstRun(string folder)
    {
        var manifest = Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData(File.ReadAllBytes(Path.Combine(folder,"SHA256SUMS"))));
        var location = Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData(
            System.Text.Encoding.UTF8.GetBytes(Path.GetFullPath(folder).ToUpperInvariant())));
        var records = Path.Combine(Root,"verified-packages");
        var record = Path.Combine(records,location);
        if (File.Exists(record) && File.ReadAllText(record) == manifest)
        {
            foreach (var name in new[] {"GWENT-Reborn.exe","GWENT-Reborn.dll","Core.dll","runtime/python/python.exe"})
                if (!File.Exists(Path.Combine(folder,name))) throw new FileNotFoundException(name);
            return;
        }
        PackageIntegrity.Verify(folder);
        Directory.CreateDirectory(records);
        File.WriteAllText(record,manifest);
    }
}
