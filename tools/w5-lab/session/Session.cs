    private static (ulong Total, ulong Idle) SystemTicks()
    {
        if (!GetSystemTimes(out var idle, out var kernel, out var user)) return (0,0);
        return (kernel + user, idle);
    }

    [System.Runtime.InteropServices.DllImport("kernel32.dll")]
    private static extern bool GetSystemTimes(out ulong idle, out ulong kernel, out ulong user);

    private async Task RecordBotSession(string package, long started, int difficulty, int count,
        (ulong Total, ulong Idle) before, bool failed, bool text, bool voice)
    {
        if (storage == null) return;
        try
        {
            var now = SystemTicks();
            var info = new ProcessStartInfo(Path.Combine(package,"runtime","python","python.exe"))
            {
                UseShellExecute=false, CreateNoWindow=true, WorkingDirectory=package
            };
            var data = new {
                started_ms = started, workers = count, tier = Tiers[difficulty],
                cpu_busy_pct = before.Total > 0 && now.Total > before.Total ?
                    Math.Round(100.0 * (1.0 - (double)(now.Idle - before.Idle)/(now.Total-before.Total)),1) : -1,
                launch_failed = failed ? 1 : 0, profile_sync = lanProfile ? 1 : 0,
                ru_text = text ? 1 : 0, ru_voice = voice ? 1 : 0
            };
            foreach (var arg in new[] {"-I","-B",Path.Combine(package,"tools","diagnostic_export.py"),
                "--root",storage.Root,"--platform","Windows","--version","0.3.3-test.54",
                "--capture", JsonSerializer.Serialize(data)}) info.ArgumentList.Add(arg);
            using var proc = Process.Start(info);
            if (proc == null) return;
            using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(8));
            try { await proc.WaitForExitAsync(timeout.Token); }
            finally { if (!proc.HasExited) proc.Kill(entireProcessTree:true); }
        }
        catch (Exception) { Debug.WriteLine("Diagnostic snapshot unavailable"); }
    }

