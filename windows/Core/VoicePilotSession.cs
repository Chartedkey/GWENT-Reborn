using System.Diagnostics;

namespace Reborn;

public enum VoicePilotMode { Disabled, EnWem, RuPcm }

internal static class VoicePilotSession
{
    internal static bool NeedsCleanup(PortableStorage storage) =>
        File.Exists(storage.PathFor("Game/Client/Plugins/RebornVoice.dll")) ||
        Directory.Exists(storage.PathFor("Game/Client/Plugins/RebornVoice.C1"));

    internal static async Task Run(string package, PortableStorage storage, string command,
        CancellationToken token, params string[] arguments)
    {
        var manifest = File.ReadAllLines(ClientStore.SafePath(package, "SHA256SUMS"));
        foreach (var name in new[] { "tools/voice_pilot.py", "tools/RebornVoice.dll" })
        {
            var entries = manifest.Where(line => line.Length > 66 && line[64..66] == "  " && line[66..] == name).ToArray();
            if (entries.Length != 1 || !entries[0][..64].All(Uri.IsHexDigit) ||
                !string.Equals(UnityPatch.Digest(ClientStore.SafePath(package, name)), entries[0][..64], StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("Voice C.1 component checksum mismatch.");
        }
        var info = new ProcessStartInfo(Path.Combine(package, "runtime", "python", "python.exe"))
        {
            UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = package,
            RedirectStandardOutput = true, RedirectStandardError = true
        };
        foreach (var argument in new[] { "-I", "-B", Path.Combine(package, "tools", "voice_pilot.py"),
                     "--root", storage.Root, command }.Concat(arguments))
            info.ArgumentList.Add(argument);
        using var process = Process.Start(info) ?? throw new IOException("Unable to start Voice C.1.");
        var error = process.StandardError.ReadToEndAsync();
        var output = process.StandardOutput.ReadToEndAsync();
        using var deadline = CancellationTokenSource.CreateLinkedTokenSource(token);
        deadline.CancelAfter(TimeSpan.FromSeconds(20));
        try { await process.WaitForExitAsync(deadline.Token); }
        finally
        {
            if (!process.HasExited)
            {
                process.Kill(entireProcessTree: true);
                await process.WaitForExitAsync(CancellationToken.None);
            }
        }
        await output;
        if (process.ExitCode != 0)
            throw new InvalidDataException("Voice C.1: " + (await error).Trim());
    }

    internal static string Name(VoicePilotMode mode) => mode switch
    {
        VoicePilotMode.EnWem => "en-wem",
        VoicePilotMode.RuPcm => "ru-pcm",
        _ => "disabled"
    };
}
