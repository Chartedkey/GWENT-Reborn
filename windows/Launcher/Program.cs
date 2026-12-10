using System.Security.Principal;
using System.Runtime.InteropServices;
using Reborn;

internal static class Program
{
    [STAThread]
    private static int Main(string[] args)
    {
        if (args is ["--verify-release-version", var expected])
            return LauncherForm.Installed.ToString() == expected ? 0 : 1;
        if (args is ["--verify-package"])
        {
            try { PackageIntegrity.Verify(AppContext.BaseDirectory); return 0; }
            catch { return 1; }
        }
        if (args is ["--tls-self-test"] or ["--standard-user-self-test"])
        {
            if (args[0] == "--standard-user-self-test")
            {
                using var identity = WindowsIdentity.GetCurrent();
                if (new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator))
                    return 3;
                try { PackageIntegrity.Verify(AppContext.BaseDirectory); }
                catch { return 4; }
            }
            using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(15));
            try { LoopbackDiagnostic.CheckAsync(timeout.Token).GetAwaiter().GetResult(); return 0; }
            catch { return 1; }
        }

        if (args.Length == 0 && LauncherActivation.Redirect()) return 0;
        ApplicationConfiguration.Initialize();
        if (args is ["--settings-self-test", var screenshot])
        {
            try { LauncherForm.VerifySettings(screenshot); return 0; }
            catch (Exception error) { Console.Error.WriteLine(error); return 1; }
        }
        using var form = new LauncherForm();
        if (args is ["--gui-self-test"])
        {
            form.Shown += (_, _) => form.BeginInvoke(form.Close);
        }
        else if (args.Length != 0 && args is not ["--activated"])
        {
            return 2;
        }
        Application.Run(form);
        return 0;
    }
}

internal static class Shortcut
{
    private static string PathToShortcut => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.Programs), "GWENT-Reborn.lnk");
    private static string Marker => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "GWENT-Reborn", "shortcut-owner");

    public static void Create()
    {
        var path = PathToShortcut;
        if (File.Exists(path)) return;
        var shellType = Type.GetTypeFromProgID("WScript.Shell") ?? throw new InvalidOperationException("Windows shell unavailable.");
        dynamic shell = Activator.CreateInstance(shellType)!;
        try
        {
            dynamic link = shell.CreateShortcut(path);
            try
            {
                link.TargetPath = Environment.ProcessPath!;
                link.WorkingDirectory = AppContext.BaseDirectory;
                link.Save();
                File.WriteAllText(Marker, Environment.ProcessPath!);
            }
            finally { Marshal.ReleaseComObject(link); }
        }
        finally { Marshal.ReleaseComObject(shell); }
    }

    public static void Remove()
    {
        if (!File.Exists(Marker) || !File.Exists(PathToShortcut) ||
            File.ReadAllText(Marker) != Environment.ProcessPath)
            return;
        File.Delete(PathToShortcut);
        File.Delete(Marker);
    }
}
