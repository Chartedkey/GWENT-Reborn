using System.Diagnostics;
using System.Text.Json;
using Reborn;

internal static class StorageB2Tests
{
    internal static async Task Run(string root, string update, string manifestDigest, string fullPackageDigest, string? relocated)
    {
        var storage = new PortableStorage(root);
        var versions = new PortableVersions(storage);
        var a = ReleaseVersion.Parse("0.3.3-test.3");
        var b = ReleaseVersion.Parse("0.3.3-test.4");
        var core = storage.PathFor($"Core/Windows/{a}");
        await Probe(storage, 0, "--verify-release-version", a.ToString());
        await Probe(storage, 0, "--gui-self-test");
        var originalEntry = UnityPatch.Digest(storage.PathFor("GWENT Reborn.exe"));
        var manifest = Path.Combine(update, "REBORN-STORAGE-UPDATE.json");
        var full = Path.Combine(update, "GWENT-Reborn-Storage-Windows-x64.zip");
        var pins = new[] { "Original/Archives/input", "Dependencies/Archives/dependency", "Settings/Launcher.json",
            "Profiles/ServerData/progress" };
        foreach (var path in pins) File.WriteAllText(storage.PathFor(path), path == "Settings/Launcher.json" ? "{}" : path);
        var expected = pins.Select(path => UnityPatch.Digest(storage.PathFor(path))).ToArray();

        using (var held = storage.Lock("session"))
            await Reject<IOException>(() => versions.InstallLocalAsync(manifest, manifestDigest, a, default));
        await Reject<InvalidDataException>(() => versions.InstallLocalAsync(manifest, new string('0',64), a, default));
        await Reject<OperationCanceledException>(() => versions.InstallLocalAsync(manifest, manifestDigest, a,
            new CancellationToken(canceled: true)));
        // Simulate exit after staging and during pointer construction before the atomic commit.
        Directory.CreateDirectory(storage.PathFor("Updates/Staging/local-uncommitted"));
        File.WriteAllText(storage.PathFor("Core/active-version.tmp"), "incomplete");
        await Probe(storage, 0, "--verify-release-version", a.ToString());

        // Supply only the changed component. Requesting any unchanged runtime zip now fails.
        var delta = storage.PathFor("Updates/Packages/delta-test");
        Directory.CreateDirectory(delta);
        foreach (var source in new[] { manifest, Path.Combine(update, "component-launcher.zip") })
            File.Copy(source, Path.Combine(delta, Path.GetFileName(source)));
        await versions.InstallLocalAsync(Path.Combine(delta, Path.GetFileName(manifest)), manifestDigest, a, default);
        await Probe(storage, 0, "--verify-release-version", b.ToString());
        await Probe(storage, 0, "--gui-self-test");
        versions.Rollback(b);
        await Probe(storage, 0, "--verify-release-version", a.ToString());
        await versions.InstallLocalAsync(full, fullPackageDigest, a, default);
        await Probe(storage, 0, "--verify-release-version", b.ToString());

        var selected = storage.PathFor("Core/active-version");
        var validPointer = File.ReadAllText(selected);
        var validDigest = versions.Read().Active.Digest;
        File.WriteAllText(selected, "../outside\n" + new string('0',64) + "\n");
        await Probe(storage, 2, "--verify-release-version", b.ToString());
        File.WriteAllText(selected, validPointer.Replace(validDigest, new string('0',64)));
        await Probe(storage, 1, "--verify-release-version", b.ToString());
        await Probe(storage, 0, "--storage-recover");
        await Probe(storage, 0, "--verify-release-version", a.ToString());

        if (UnityPatch.Digest(storage.PathFor("GWENT Reborn.exe")) != originalEntry ||
            !expected.SequenceEqual(pins.Select(path => UnityPatch.Digest(storage.PathFor(path)))))
            throw new Exception("Update or rollback altered the bootstrap or protected state.");
        Console.WriteLine("PASS: verified bootstrap, full and differential update, interrupted switch, rollback, protected paths.");

        await Migration(storage, core);
        if (relocated is not null)
        {
            var moved = new PortableStorage(relocated);
            Directory.CreateDirectory(moved.Root);
            foreach (var original in ClientStore.Enumerate(storage.Root))
            {
                var target = moved.PathFor(Path.GetRelativePath(storage.Root, original).Replace('\\', '/'));
                Directory.CreateDirectory(Path.GetDirectoryName(target)!);
                File.Copy(original, target);
            }
            // Retire the source before opening the relocated copy.
            Directory.Move(storage.Root, storage.Root + ".retired");
            await Probe(moved, 0, "--verify-release-version", a.ToString());
            await Probe(moved, 0, "--gui-self-test");
            if (!expected.SequenceEqual(pins.Select(path => UnityPatch.Digest(moved.PathFor(path)))))
                throw new Exception("Moving the portable root changed user data.");
            Console.WriteLine($"PASS: portable bootstrap and data relocated from {Path.GetPathRoot(root)} to {Path.GetPathRoot(relocated)}.");
        }
    }

    private static async Task Migration(PortableStorage host, string package)
    {
        var legacy = host.PathFor("Cache/legacy-fixture");
        var source = Path.Combine(legacy, "offline-session", "runtime", "ai", ".runtime");
        var server = Path.Combine(source, "server-data");
        Directory.CreateDirectory(server);
        var db = Path.Combine(server, "gwent.db");
        var python = Path.Combine(package, "runtime", "python", "python.exe");
        var seed = new ProcessStartInfo(python) { UseShellExecute = false };
        seed.ArgumentList.Add("-c");
        seed.ArgumentList.Add("import sqlite3,sys; db=sqlite3.connect(sys.argv[1]); db.executescript(\"CREATE TABLE users(id INTEGER,username TEXT); INSERT INTO users VALUES(53714,'A'),(53726,'B'); CREATE TABLE state(id INTEGER,cards TEXT,decks TEXT,resources INTEGER); INSERT INTO state VALUES(53714,'cards','decks',13),(53726,'other','other',7);\"); db.close()");
        seed.ArgumentList.Add(db);
        using (var child = Process.Start(seed)!)
        {
            await child.WaitForExitAsync();
            if (child.ExitCode != 0) throw new Exception("SQLite fixture generation failed.");
        }
        var databaseHash = UnityPatch.Digest(db);
        File.WriteAllText(Path.Combine(source, "profile.json"), """{"id":53714,"username":"A"}""");
        File.WriteAllText(Path.Combine(source, "profiles.json"), """[{"id":53714,"username":"A"},{"id":53726,"username":"B"}]""");
        File.WriteAllText(Path.Combine(legacy, "preferences.json"), """{"Russian":false,"Difficulty":2}""");
        Directory.CreateDirectory(Path.Combine(legacy, "userdata", "human-games", "profiles", "53714"));
        File.WriteAllText(Path.Combine(legacy, "userdata", "human-games", "legacy.json"), "{}");
        File.WriteAllText(Path.Combine(legacy, "userdata", "human-games", "profiles", "53714", "report.json"), """{"profile_id":53714}""");

        var clean = new PortableStorage(host.PathFor("Cache/portable-declined"));
        clean.Initialize();
        var decline = new PortableMigration(clean, legacy);
        if (!decline.CanOffer) throw new Exception("Legacy import was not offered.");
        decline.ContinueClean();
        if (decline.CanOffer || UnityPatch.Digest(db) != databaseHash ||
            File.Exists(clean.PathFor("Profiles/ServerData/gwent.db")))
            throw new Exception("Declining changed the legacy data or copied it.");

        var destination = new PortableStorage(host.PathFor("Cache/portable-imported"));
        destination.Initialize();
        var importer = new PortableMigration(destination, legacy);
        using (var writer = File.Open(Path.Combine(legacy, "offline-session.lock"), FileMode.OpenOrCreate,
            FileAccess.ReadWrite, FileShare.None))
            await Reject<IOException>(() => importer.ImportAsync(package, default));
        var activeProfile = Path.Combine(source, "profile.json");
        File.WriteAllText(activeProfile, """{"id":999}""");
        await Reject<InvalidDataException>(() => importer.ImportAsync(package, default));
        if (File.Exists(destination.PathFor(PortableMigration.Journal)) || !Directory.Exists(Path.Combine(legacy, "offline-session")))
            throw new Exception("An invalid profile snapshot retired the source.");
        File.WriteAllText(activeProfile, """{"id":53714,"username":"A"}""");
        await importer.ImportAsync(package, default);
        using (importer.AcquireAuthority())
            await Reject<IOException>(() => Task.Run(() =>
                File.Open(Path.Combine(legacy, "offline-session.lock"), FileMode.OpenOrCreate,
                    FileAccess.ReadWrite, FileShare.None).Dispose()));
        var guard = Path.Combine(legacy, "offline-session");
        await Reject<IOException>(() => Task.Run(() => Directory.CreateDirectory(guard)));
        await Reject<InvalidOperationException>(() => new OfflineRuntime(guard)
            .PlayAsync(package, 0, 0, false, default));
        await Reject<IOException>(() => new OfflineRuntime(guard)
            .PrepareAsync("unused", package, 0, 0, default));
        new OfflineRuntime(guard).Remove();
        if (!File.Exists(guard)) throw new Exception("Legacy removal deleted the guard.");

        var journal = destination.PathFor(PortableMigration.Journal);
        var original = File.ReadAllText(journal);
        File.WriteAllText(journal, original.Replace("\"Complete\":true", "\"Complete\":false"));
        await Reject<InvalidOperationException>(() => Task.Run(() => importer.AcquireAuthority()?.Dispose()));
        File.Delete(destination.PathFor("Profiles/History/Legacy/legacy.json"));
        await importer.ImportAsync(package, default);
        await importer.ImportAsync(package, default);
        var id = JsonDocument.Parse(original).RootElement.GetProperty("Id").GetGuid();
        var backup = Path.Combine(legacy, $".storage-import-{id:N}", "runtime", "ai", ".runtime", "server-data", "gwent.db");
        if (UnityPatch.Digest(backup) != databaseHash ||
            UnityPatch.Digest(destination.PathFor("Profiles/ServerData/gwent.db")) != databaseHash ||
            !File.Exists(destination.PathFor("Profiles/History/Legacy/legacy.json")) ||
            !File.Exists(destination.PathFor("Profiles/History/ByProfile/53714/report.json")) ||
            File.ReadAllText(destination.PathFor("Settings/Launcher.json")) != File.ReadAllText(Path.Combine(legacy, "preferences.json")))
            throw new Exception("Migration did not preserve the authoritative profile contents.");
        File.Move(guard, guard + ".test-removed");
        await Reject<InvalidDataException>(() => Task.Run(() => importer.AcquireAuthority()?.Dispose()));
        File.Move(guard + ".test-removed", guard);
        Console.WriteLine("PASS: verified SQLite snapshot, explicit decline, live lock, legacy launch/prepare/removal guard, interrupted import, history and settings.");
    }

    private static async Task Probe(PortableStorage storage, int expected, params string[] arguments)
    {
        var info = new ProcessStartInfo(storage.PathFor("GWENT Reborn.exe")) { UseShellExecute = false };
        foreach (var argument in arguments) info.ArgumentList.Add(argument);
        using var process = Process.Start(info)!;
        using var timeout = new CancellationTokenSource(TimeSpan.FromMinutes(2));
        try { await process.WaitForExitAsync(timeout.Token); }
        finally { if (!process.HasExited) process.Kill(entireProcessTree: true); }
        if (process.ExitCode != expected)
            throw new Exception($"{string.Join(' ', arguments)} returned {process.ExitCode}, expected {expected}.");
    }

    private static async Task Reject<T>(Func<Task> operation) where T : Exception
    {
        try { await operation(); }
        catch (T) { return; }
        throw new Exception($"Expected {typeof(T).Name}.");
    }
}
