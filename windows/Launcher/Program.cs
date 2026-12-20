using System.Security.Principal;
using Reborn;

internal static class Program
{
    [STAThread]
    private static int Main(string[] args)
    {
        var interactive = args.Length == 0;
        try
        {
            var package = AppContext.BaseDirectory;
            if (args is ["--verify-storage-candidate", var expectedCandidate])
            {
                PackageIntegrity.Verify(package);
                return LauncherForm.Installed.ToString() == expectedCandidate &&
                    File.ReadAllText(Path.Combine(package, "REBORN-STORAGE-LAYOUT")).Trim() == "2" ? 0 : 1;
            }
            if (args is ["--verify-package"])
            {
                PackageIntegrity.Verify(package);
                return 0;
            }
            var storage = PortableStorage.FromPackage(AppContext.BaseDirectory);
            var legacy = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "GWENT-Reborn");
            var relative = Path.GetRelativePath(legacy, storage.Root);
            if (!Path.IsPathRooted(relative) && relative != ".." &&
                !relative.StartsWith(".." + Path.DirectorySeparatorChar, StringComparison.Ordinal))
                throw new InvalidDataException("Extract this test build outside the previous GWENT-Reborn folder.");
            var b2 = File.Exists(Path.Combine(package, "REBORN-STORAGE-LAYOUT"));
            var versions = new PortableVersions(storage);
            using var launcher = storage.AcquireLauncher();
            if (b2 && args is ["--storage-recover"])
            {
                versions.Recover(LauncherForm.Installed);
                return 0;
            }
            if (b2) versions.VerifyActive(package, LauncherForm.Installed);
            else PackageIntegrity.Verify(package);
            if (args is ["--verify-release-version", var expected])
                return LauncherForm.Installed.ToString() == expected ? 0 : 1;
            storage.Initialize(Path.Combine(AppContext.BaseDirectory, PortableStorage.RegistryName), preserveRegistry: b2);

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

            if (interactive && File.Exists(storage.PathFor(LauncherForm.PendingRestore)))
                LauncherForm.RunStorageMaintenance(storage, new OfflineRuntime(storage.Root, storage), "recover");
            if (args is ["--tavern-smoke"])
                Application.SetUnhandledExceptionMode(UnhandledExceptionMode.ThrowException);
            ApplicationConfiguration.Initialize();
            if (args is ["--tavern-smoke"])
            {
                Console.WriteLine("Tavern: creating packaged launcher");
                using var test = new LauncherForm(storage, storageB2: true);
                test.VerifyHome();
                return 0;
            }
            if (args is ["--settings-self-test", var screenshot])
            {
                LauncherForm.VerifySettings(screenshot);
                return 0;
            }
            if (b2 && args is ["--lan-stability-self-test", var role, var address, .. var trust])
            {
                using var probe = new LauncherForm(storage);
                return probe.VerifyLanStability(role, address, trust.SingleOrDefault());
            }
            if (!interactive && args is not (["--gui-self-test"] or ["--profile-cancel-self-test"])) return 2;
            using var form = new LauncherForm(storage, Directory.Exists(legacy), b2 && interactive);
            if (args is ["--profile-cancel-self-test"])
                return form.VerifyFirstProfileCancel() && !File.Exists(storage.PathFor("Profiles/ServerData/gwent.db"))
                    ? 0 : 1;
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
