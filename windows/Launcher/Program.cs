using System.Security.Principal;
using Reborn;

internal static class Program
{
    [STAThread]
    private static int Main(string[] args)
    {
        if (args is ["--verify-release-version", var expected])
            return LauncherForm.Installed.ToString() == expected ? 0 : 1;

        var interactive = args.Length == 0;
        try
        {
            PackageIntegrity.Verify(AppContext.BaseDirectory);
            if (args is ["--verify-package"]) return 0;
            var storage = PortableStorage.FromPackage(AppContext.BaseDirectory);
            var legacy = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "GWENT-Reborn");
            var relative = Path.GetRelativePath(legacy, storage.Root);
            if (!Path.IsPathRooted(relative) && relative != ".." &&
                !relative.StartsWith(".." + Path.DirectorySeparatorChar, StringComparison.Ordinal))
                throw new InvalidDataException("Extract this test build outside the previous GWENT-Reborn folder.");
            storage.Initialize(Path.Combine(AppContext.BaseDirectory, PortableStorage.RegistryName));

            if (args is ["--tls-self-test"] or ["--standard-user-self-test"])
            {
                if (args[0] == "--standard-user-self-test")
                {
                    using var identity = WindowsIdentity.GetCurrent();
                    if (new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator))
                        return 3;
                }
                using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(15));
                LoopbackDiagnostic.CheckAsync(timeout.Token).GetAwaiter().GetResult();
                return 0;
            }

            using var launcher = storage.AcquireLauncher();
            ApplicationConfiguration.Initialize();
            if (args is ["--settings-self-test", var screenshot])
            {
                LauncherForm.VerifySettings(screenshot);
                return 0;
            }
            if (!interactive && args is not ["--gui-self-test"]) return 2;
            using var form = new LauncherForm(storage, Directory.Exists(legacy));
            if (!interactive) form.Shown += (_, _) => form.BeginInvoke(form.Close);
            Application.Run(form);
            return 0;
        }
        catch (Exception error)
        {
            if (interactive) MessageBox.Show(error.Message, "GWENT Reborn", MessageBoxButtons.OK, MessageBoxIcon.Error);
            else Console.Error.WriteLine(error);
            return 1;
        }
    }
}
