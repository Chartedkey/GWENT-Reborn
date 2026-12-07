using System.Diagnostics;

namespace Reborn;

internal static class NetworkBoundary
{
    internal static bool AccountPolicyPresent(string package)
    {
        if (!OperatingSystem.IsWindows()) return false;
        try
        {
            using var process = Process.Start(new ProcessStartInfo(Path.Combine(package, "RebornNetwork.exe"), "verify")
            {
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardError = true
            });
            if (process is null) return false;
            if (!process.WaitForExit(1500))
            {
                try { process.Kill(); } catch (InvalidOperationException) when (process.HasExited) { }
                return false;
            }
            return process.ExitCode == 0;
        }
        catch (Exception error) when (error is IOException or System.ComponentModel.Win32Exception or UnauthorizedAccessException)
        {
            return false;
        }
    }
}
