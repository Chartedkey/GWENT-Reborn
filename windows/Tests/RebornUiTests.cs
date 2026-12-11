using Reborn;

internal static class RebornUiTests
{
    internal static void Verify(string root)
    {
        var package = Path.Combine(root, "ui-core");
        var target = Path.Combine(root, "client", RebornUiSession.ClientFile);
        var source = Path.Combine(package, RebornUiSession.PackageFile);
        Directory.CreateDirectory(Path.GetDirectoryName(source)!);
        Directory.CreateDirectory(Path.GetDirectoryName(target)!);
        File.WriteAllText(source, "fixture DLL");
        File.WriteAllText(Path.Combine(package, "SHA256SUMS"),
            UnityPatch.Digest(source) + "  " + RebornUiSession.PackageFile + "\n");
        Require(RebornUiSession.Attach(package, target, RebornUiMode.Off) is null && !File.Exists(target));
        using (RebornUiSession.Attach(package, target, RebornUiMode.Enabled))
            Require(File.ReadAllText(target) == "fixture DLL");
        Require(!File.Exists(target));
        _ = RebornUiSession.Attach(package, target, RebornUiMode.Locked);
        Require(File.Exists(target));
        Require(RebornUiSession.Attach(package, target, RebornUiMode.Off) is null && !File.Exists(target));
        File.WriteAllText(target, "foreign DLL");
        Reject(() => RebornUiSession.Attach(package, target, RebornUiMode.Enabled));
        Require(File.ReadAllText(target) == "foreign DLL");
        File.Delete(target);
        File.WriteAllText(source, "tampered package");
        Reject(() => RebornUiSession.Attach(package, target, RebornUiMode.Enabled));
        Require(!File.Exists(target));
        Console.WriteLine("PASS: optional RebornUI stages from verified package; disable, session cleanup, stale copy and tamper checks.");

        static void Require(bool ok)
        {
            if (!ok) throw new Exception("RebornUI session invariant failed.");
        }

        static void Reject(Action action)
        {
            try { action(); }
            catch (InvalidDataException) { return; }
            throw new Exception("The RebornUI package or destination was accepted after tampering.");
        }
    }
}
