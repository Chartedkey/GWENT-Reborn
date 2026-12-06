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
    private string Ready => Path.Combine(userRoot, "prepared");

    public async Task PrepareAsync(string imported, string package, int difficulty, int deal,
        CancellationToken token)
    {
        Remove();
        Directory.CreateDirectory(userRoot);
        try
        {
            CopyTree(imported, Client, token);
            CopyTree(Path.Combine(package, "runtime"), Runtime, token);
            await UnityPatch.PatchOnlineAsync(Client, token);
            Directory.CreateDirectory(Matches);
            await RunAsync(["setup", "--client", Client], difficulty, deal, token);
            await RunAsync(["run", "--smoke", "--workers", "1"], difficulty, deal, token);
            File.WriteAllText(Ready, "TLS and one search worker passed the local smoke test.");
        }
        catch
        {
            File.Delete(Ready);
            throw;
        }
    }

    public void Remove()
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
        info.ArgumentList.Add(script);
        foreach (var argument in arguments)
            info.ArgumentList.Add(argument);
        return info;
    }

    private async Task RunAsync(string[] arguments, int difficulty, int deal, CancellationToken token)
    {
        var script = Path.Combine(Runtime, "ai", "scripts", "windows_play.py");
        using var process = Process.Start(StartInfo(Runtime, script, arguments, difficulty, deal, Matches))
            ?? throw new IOException("Unable to start the local runtime.");
        var stdout = process.StandardOutput.ReadToEndAsync();
        var stderr = process.StandardError.ReadToEndAsync();
        try { await process.WaitForExitAsync(token); }
        catch (OperationCanceledException)
        {
            if (!process.HasExited)
                process.Kill(entireProcessTree: true);
            await process.WaitForExitAsync(CancellationToken.None);
            throw;
        }
        var log = new StringBuilder().AppendLine(await stdout).AppendLine(await stderr).ToString();
        File.AppendAllText(Path.Combine(Path.GetDirectoryName(userRoot)!, "runtime.log"), log);
        if (process.ExitCode != 0)
            throw new IOException($"Local runtime {arguments[0]} exited with {process.ExitCode}. See runtime.log.");
    }

    private static void CopyTree(string source, string target, CancellationToken token)
    {
        foreach (var file in ClientStore.Enumerate(source))
        {
            token.ThrowIfCancellationRequested();
            var destination = Path.Combine(target, Path.GetRelativePath(source, file));
            Directory.CreateDirectory(Path.GetDirectoryName(destination)!);
            File.Copy(file, destination);
        }
    }
}
