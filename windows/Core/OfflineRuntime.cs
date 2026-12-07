using System.Diagnostics;
using System.Text;

namespace Reborn;

public sealed class OfflineRuntime(string userRoot)
{
    private static readonly string[] Tiers = ["easy", "normal", "hard", "impossible"];
    private static readonly string[] Deals = ["roster", "mirror", "surprise"];
    private string Runtime => Path.Combine(userRoot, "runtime");
    private string Client => Path.Combine(userRoot, "client");
    private string Matches => Path.Combine(Path.GetDirectoryName(userRoot)!, "userdata", "human-games");
    private string Ready => Path.Combine(userRoot, "prepared.json");
    private string SessionState => Path.Combine(Runtime, "ai", ".runtime", "windows.json");

    public string? LaunchBlocker()
    {
        if (!File.Exists(Ready) || !File.Exists(SessionState))
            return "preparation";
        return null;
    }

    public int VerifyCardLocalization()
    {
        using var operation = Lock();
        new CardLocalization(userRoot, CardLocalization.OriginalDigest).Recover();
        return CardLocalization.Verify(Path.Combine(Client, CardLocalization.RelativePath));
    }

    public async Task ExportLocalizationAsync(string package, string imported, string output, CancellationToken token)
    {
        using var operation = Lock();
        PackageIntegrity.Verify(package);
        var runtime = Path.Combine(package, "runtime");
        var audit = Path.Combine(package, "tools", "AuditLocalization.py");
        var info = StartInfo(runtime, audit, ["--replace", imported, output], 0, 0, Matches);
        using var process = Process.Start(info) ?? throw new IOException("Unable to start the localization audit.");
        var stdout = process.StandardOutput.ReadToEndAsync();
        var stderr = process.StandardError.ReadToEndAsync();
        try { await process.WaitForExitAsync(token); }
        finally
        {
            if (!process.HasExited)
            {
                process.Kill(entireProcessTree: true);
                await process.WaitForExitAsync(CancellationToken.None);
            }
        }
        await stdout;
        if (process.ExitCode != 0)
            throw new InvalidDataException("Localization export failed. " + await stderr);
    }

    public async Task<int> PlayAsync(string package, int difficulty, int deal, bool windowed, CancellationToken token,
        CardTextOptions? cardTexts = null)
    {
        using var operation = Lock();
        if (LaunchBlocker() is not null)
            throw new InvalidOperationException("The game environment must be prepared first.");
        var localization = new CardLocalization(userRoot, CardLocalization.OriginalDigest);
        localization.Recover();
        RuntimeUpgrade.Apply(userRoot, Ready, package);
        if (UnityPatch.Digest(Path.Combine(Client, "UnityPlayer.dll")) != UnityPatch.Patched ||
            UnityPatch.Digest(Path.Combine(Client, "Gwent.exe")) != ClientStore.GameHash)
            throw new InvalidDataException("Game or patched Unity checksum mismatch.");

        using var state = System.Text.Json.JsonDocument.Parse(File.ReadAllText(SessionState));
        if (!string.Equals(state.RootElement.GetProperty("client").GetString(), Client, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("Prepared game path does not match the session copy.");

        Directory.CreateDirectory(Matches);
        var previous = Directory.EnumerateFiles(Matches, "*.json").ToHashSet(StringComparer.OrdinalIgnoreCase);
        var textOptions = cardTexts ?? new CardTextOptions();
        if (textOptions.Enabled)
        {
            var launchSettings = Path.Combine(Client, "Gwent_Data", "StreamingAssets", "Settings", "Launch.cfg");
            var dataUpdate = File.ReadLines(launchSettings)
                .Select(line => line.Trim())
                .Where(line => line.StartsWith("dataupdate=", StringComparison.OrdinalIgnoreCase));
            if (!dataUpdate.SequenceEqual(["dataupdate=false"], StringComparer.OrdinalIgnoreCase))
                throw new InvalidDataException("Card localization requires the existing offline definitions setting.");
        }
        var definitions = Path.Combine(Client, CardLocalization.RelativePath);
        CardLocalization.VerifyMechanics(definitions);
        localization.Apply(textOptions);
        try { await RunAsync(SessionArguments(windowed), difficulty, deal, token); }
        finally { localization.Recover(); }
        return Directory.EnumerateFiles(Matches, "*.json").Count(path => !previous.Contains(path));
    }

    internal static string[] SessionArguments(bool windowed) =>
        windowed ? ["run", "--workers", "1", "--windowed"] : ["run", "--workers", "1"];

    public async Task PrepareAsync(string imported, string package, int difficulty, int deal,
        CancellationToken token, IProgress<PreparationProgress>? progress = null)
    {
        using var operation = Lock();
        if (File.Exists(Ready))
        {
            new CardLocalization(userRoot, CardLocalization.OriginalDigest).Recover();
            RuntimeUpgrade.Apply(userRoot, Ready, package);
            RuntimeUpgrade.Repair(userRoot, Ready, package, imported);
            return;
        }
        if (Directory.Exists(userRoot) && Directory.EnumerateFileSystemEntries(userRoot).Any())
            throw new IOException("An incomplete environment exists. Preserve it before preparing another copy.");
        Directory.CreateDirectory(userRoot);
        try
        {
            CopyTree(imported, Client, token, PreparationStage.ClientFiles, progress);
            CopyTree(Path.Combine(package, "runtime"), Runtime, token, PreparationStage.RuntimeFiles, progress);
            progress?.Report(new(PreparationStage.Unity));
            await UnityPatch.PatchOnlineAsync(Client, token);
            Directory.CreateDirectory(Matches);
            progress?.Report(new(PreparationStage.Setup));
            await RunAsync(["setup", "--client", Client], difficulty, deal, token);
            progress?.Report(new(PreparationStage.Smoke));
            await RunAsync(["run", "--smoke", "--workers", "1"], difficulty, deal, token);
            progress?.Report(new(PreparationStage.Manifest));
            RuntimeUpgrade.DisableReporters(userRoot);
            PreparedIntegrity.Record(userRoot, Ready, Path.Combine(package, "SHA256SUMS"));
        }
        catch
        {
            File.Delete(Ready);
            throw;
        }
    }

    public bool RestorePreviousRuntime()
    {
        using var operation = Lock();
        if (!Directory.Exists(userRoot)) return false;
        new CardLocalization(userRoot, CardLocalization.OriginalDigest).Recover();
        return RuntimeUpgrade.RestorePrevious(userRoot, Ready);
    }

    public void Remove()
    {
        using var operation = Lock();
        RemoveFiles();
    }

    private FileStream Lock()
    {
        Directory.CreateDirectory(Path.GetDirectoryName(userRoot)!);
        return new FileStream(userRoot + ".lock", FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
    }

    private void RemoveFiles()
    {
        if (!Directory.Exists(userRoot))
            return;
        _ = ClientStore.Enumerate(userRoot).Count();
        Directory.Delete(userRoot, recursive: true);
    }

    internal static ProcessStartInfo StartInfo(string runtime, string script, IEnumerable<string> arguments,
        int difficulty, int deal, string matches)
    {
        var system = Environment.GetFolderPath(Environment.SpecialFolder.System);
        var dotnet = Path.Combine(runtime, "dotnet");
        var info = new ProcessStartInfo
        {
            FileName = Path.Combine(runtime, "python", "python.exe"),
            WorkingDirectory = Path.Combine(runtime, "ai"),
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
        };
        foreach (var key in info.Environment.Keys.ToArray())
        {
            if (key.StartsWith("GWENT_", StringComparison.OrdinalIgnoreCase) ||
                key.StartsWith("DOTNET_", StringComparison.OrdinalIgnoreCase) ||
                key.StartsWith("PYTHON", StringComparison.OrdinalIgnoreCase) ||
                key.StartsWith("COMPLUS_", StringComparison.OrdinalIgnoreCase) ||
                key.EndsWith("_PROXY", StringComparison.OrdinalIgnoreCase))
                info.Environment.Remove(key);
        }
        info.Environment["PATH"] = dotnet + Path.PathSeparator + system;
        info.Environment["DOTNET_ROOT"] = dotnet;
        info.Environment["DOTNET_CLI_TELEMETRY_OPTOUT"] = "1";
        info.Environment["DOTNET_GENERATE_ASPNET_CERTIFICATE"] = "false";
        info.Environment["DOTNET_CLI_HOME"] = Path.Combine(runtime, "ai", ".runtime", "home");
        info.Environment["PYTHONDONTWRITEBYTECODE"] = "1";
        info.Environment["GWENT_AI_TIER"] = Tiers[difficulty];
        info.Environment["GWENT_AI_DEAL"] = Deals[deal];
        info.Environment["REBORN_MATCHES"] = matches;
        info.ArgumentList.Add("-B");
        info.ArgumentList.Add(script);
        foreach (var argument in arguments)
            info.ArgumentList.Add(argument);
        return info;
    }

    private async Task RunAsync(string[] arguments, int difficulty, int deal, CancellationToken token)
    {
        var script = Path.Combine(Runtime, "RunRuntime.py");
        using var process = Process.Start(StartInfo(Runtime, script, arguments, difficulty, deal, Matches))
            ?? throw new IOException("Unable to start the local runtime.");
        var stdout = process.StandardOutput.ReadToEndAsync();
        var stderr = process.StandardError.ReadToEndAsync();
        try { await process.WaitForExitAsync(token); }
        finally
        {
            if (!process.HasExited)
            {
                try { process.Kill(entireProcessTree: true); }
                catch (InvalidOperationException) when (process.HasExited) { }
                await process.WaitForExitAsync(CancellationToken.None);
            }
            var log = new StringBuilder().AppendLine(await stdout).AppendLine(await stderr).ToString();
            File.AppendAllText(Path.Combine(Path.GetDirectoryName(userRoot)!, "runtime.log"), log);
        }
        if (process.ExitCode != 0)
            throw new IOException($"Local runtime {arguments[0]} exited with {process.ExitCode}. See runtime.log.");
    }

    private static void CopyTree(string source, string target, CancellationToken token,
        PreparationStage stage, IProgress<PreparationProgress>? progress)
    {
        progress?.Report(new(stage));
        var files = ClientStore.Enumerate(source).ToArray();
        for (var index = 0; index < files.Length; index++)
        {
            token.ThrowIfCancellationRequested();
            var file = files[index];
            var destination = Path.Combine(target, Path.GetRelativePath(source, file));
            Directory.CreateDirectory(Path.GetDirectoryName(destination)!);
            File.Copy(file, destination);
            var percent = (index + 1) * 100 / files.Length;
            if (percent != index * 100 / files.Length)
                progress?.Report(new(stage, percent));
        }
    }
}
