using System.Diagnostics;
using System.IO.Compression;
using Reborn;

internal static class MelonIntegrityTests
{
    private static readonly string[] Pruned =
    [
        "Dependencies/CompatibilityLayers/Demeo.dll",
        "Dependencies/CompatibilityLayers/Muse_Dash_Mono.dll",
        "Dependencies/CompatibilityLayers/Stress_Level_Zero_Il2Cpp.dll",
        "Dependencies/SupportModules/Il2Cpp.dll"
    ];

    private static readonly string[] Retained =
    [
        "Dependencies/CompatibilityLayers/Il2CppUnityTls.dll",
        "Dependencies/CompatibilityLayers/IPA.dll",
        "Dependencies/SupportModules/Mono.dll",
        "Dependencies/SupportModules/Preload.dll",
        "Dependencies/Il2CppAssemblyGenerator/Il2CppAssemblyGenerator.dll",
        "MelonLoader.dll",
        "0Harmony.dll"
    ];

    internal static void VerifyPreparedFiles(PortableStorage storage, string manifest, string? loaderZip = null)
    {
        storage.Initialize();
        var client = storage.PathFor("Game/Client");
        Directory.CreateDirectory(client);
        Directory.CreateDirectory(storage.PathFor("Runtime/Windows"));
        if (loaderZip is not null)
        {
            const string digest = "147d79e2d61ffd4d1da2811162478d3e22764bc2c5c93fa2c7f0e47dc792b4d0";
            Require(UnityPatch.Digest(loaderZip) == digest, "Pinned MelonLoader archive SHA-256");
            ZipFile.ExtractToDirectory(loaderZip, client);
        }
        else
        {
            foreach (var name in Pruned.Concat(Retained))
            {
                var file = Module(storage, name);
                Directory.CreateDirectory(Path.GetDirectoryName(file)!);
                File.WriteAllText(file, name);
            }
        }

        var log = Module(storage, "Latest.log");
        var userData = storage.PathFor("Game/Client/UserData");
        Directory.CreateDirectory(userData);
        var preferences = Path.Combine(userData, "MelonPreferences.cfg");
        File.WriteAllText(log, "initial log");
        File.WriteAllText(preferences, "initial preferences");
        var receipt = storage.PathFor("Integrity/Prepared/Windows.json");
        PreparedIntegrity.Record(storage.Root, receipt, manifest, storage);
        PreparedIntegrity.Verify(storage.Root, receipt, manifest, storage);

        foreach (var entry in Pruned)
        {
            var path = Module(storage, entry);
            var original = File.ReadAllBytes(path);
            File.Delete(path);
            PreparedIntegrity.Verify(storage.Root, receipt, manifest, storage);
            Directory.CreateDirectory(path);
            Reject(path);
            Directory.Delete(path);
            File.WriteAllText(path, "substituted module");
            Reject(path);
            File.WriteAllBytes(path, original);
            PreparedIntegrity.Verify(storage.Root, receipt, manifest, storage);
            File.Delete(path);
        }
        foreach (var entry in Retained)
        {
            var path = Module(storage, entry);
            var original = File.ReadAllBytes(path);
            File.Delete(path);
            Reject(path);
            File.WriteAllText(path, "substituted module");
            Reject(path);
            File.WriteAllBytes(path, original);
        }
        for (var session = 1; session <= 2; session++)
        {
            File.WriteAllText(log, $"log after session {session}");
            File.WriteAllText(preferences, $"preferences after session {session}");
            PreparedIntegrity.Verify(storage.Root, receipt, manifest, storage);
        }
        Require(Pruned.All(name => PreparedIntegrity.Read(receipt).Files.ContainsKey("client/MelonLoader/" + name)),
            "Receipt retains the SHA-256 of every absent stock module");
        Console.WriteLine("PASS: initial preparation, four expected removals, repeated integrity checks and rejection of missing or changed protected files.");

        void Reject(string expected)
        {
            try { PreparedIntegrity.Verify(storage.Root, receipt, manifest, storage); }
            catch (InvalidDataException error) when (error.Message.EndsWith(
                Path.GetRelativePath(storage.PathFor("Game/Client"), expected).Replace('\\', '/'), StringComparison.Ordinal))
            { return; }
            throw new Exception($"Integrity check accepted {Path.GetFileName(expected)} in an invalid state.");
        }
    }

    internal static async Task VerifyUpdate(string root, string update,
        string installedVersion = "0.3.3-test.4", string candidateVersion = "0.3.3-test.5", bool runtimeChanges = false, bool aiChanges = true)
    {
        var storage = new PortableStorage(root);
        var versions = new PortableVersions(storage);
        var previous = ReleaseVersion.Parse(installedVersion);
        var updated = ReleaseVersion.Parse(candidateVersion);
        var oldCore = storage.PathFor($"Core/Windows/{previous}");
        var runtime = new OfflineRuntime(root, storage);
        await VerifyBootstrap(previous);
        var installer = Path.Combine(oldCore, "runtime", "ai", ".local", "downloads", "MelonLoader.x64.zip");
        var test3Manifest = installedVersion == "0.3.3-test.4"
            ? storage.PathFor("Core/Windows/0.3.3-test.3/SHA256SUMS") : Path.Combine(oldCore, "SHA256SUMS");
        if (runtimeChanges)
        {
            foreach (var file in Directory.EnumerateFiles(Path.Combine(oldCore, "runtime"), "*", SearchOption.AllDirectories))
                Copy(file, storage.SessionFile(Path.GetRelativePath(oldCore, file).Replace('\\', '/')));
            Copy(Path.Combine(oldCore, "runtime/ai/dist/GwentAI.dll"), storage.PathFor("Game/Client/Mods/GwentAI.dll"));
        }
        VerifyPreparedFiles(storage, test3Manifest, installer);
        var preserved = new Dictionary<string, string>
        {
            ["Original/Archives/client.zip"] = "original archive fixture",
            ["Dependencies/Archives/dependency.zip"] = "dependency archive fixture",
            ["Profiles/ServerData/gwent.db"] = "SQLite profile, decks and resources fixture",
            ["Profiles/profile.json"] = "{\"id\":7}",
            ["Profiles/History/Legacy/match.json"] = "{}",
            ["Settings/Launcher.json"] = "{\"ReceiveTestBuilds\":true}"
        };
        foreach (var (file, value) in preserved)
            File.WriteAllText(storage.PathFor(file), value);
        var manifest = Path.Combine(update, "REBORN-STORAGE-UPDATE.json");
        var delta = storage.PathFor("Updates/Packages/test-delta");
        Directory.CreateDirectory(delta);
        string[] changedPackages = runtimeChanges
            ? aiChanges ? ["REBORN-STORAGE-UPDATE.json", "component-launcher.zip", "component-runtime.zip", "component-ai-engine.zip"]
                        : ["REBORN-STORAGE-UPDATE.json", "component-launcher.zip", "component-runtime.zip"]
            : ["REBORN-STORAGE-UPDATE.json", "component-launcher.zip"];
        foreach (var name in changedPackages)
            File.Copy(Path.Combine(update, name), Path.Combine(delta, name));
        await versions.InstallLocalAsync(Path.Combine(delta, Path.GetFileName(manifest)), UnityPatch.Digest(manifest),
            previous, CancellationToken.None);
        await VerifyBootstrap(updated);

        var newCore = storage.PathFor($"Core/Windows/{updated}");
        var receipt = storage.PathFor("Integrity/Prepared/Windows.json");
        var initial = PreparedIntegrity.Read(receipt);
        Require(initial.Package == UnityPatch.Digest(test3Manifest), "The receipt still points to test.3 after the test.4 failure");
        var expectedPackage = UnityPatch.Digest(Path.Combine(newCore, "SHA256SUMS"));
        foreach (var manifestBeforeUpdate in new[] { test3Manifest, Path.Combine(oldCore, "SHA256SUMS") }.Distinct())
        {
            PreparedIntegrity.Write(receipt, initial with { Package = UnityPatch.Digest(manifestBeforeUpdate) });
            runtime.CheckPreparedPackage(newCore);
            runtime.CheckPreparedPackage(newCore);
            Require(PreparedIntegrity.Read(receipt).Package == expectedPackage,
                "Preflight binds the prepared test.3 or test.4 receipt to test.5");
        }
        Require(Pruned.All(name => !File.Exists(Module(storage, name))), "No deleted module was restored");
        Require(preserved.All(entry => File.ReadAllText(storage.PathFor(entry.Key)) == entry.Value),
            "Local data and original archives remain unchanged");
        if (installedVersion != "0.3.3-test.4")
        {
            versions.Rollback(updated);
            await VerifyBootstrap(previous);
            if (runtimeChanges)
            {
                runtime.CheckPreparedPackage(oldCore);
                Require(UnityPatch.Digest(storage.PathFor("Game/Client/Mods/GwentAI.dll")) ==
                    UnityPatch.Digest(Path.Combine(oldCore, "runtime/ai/dist/GwentAI.dll")), "Rollback restores the old prepared mod");
            }
            await versions.InstallLocalAsync(Path.Combine(delta, Path.GetFileName(manifest)), UnityPatch.Digest(manifest),
                previous, CancellationToken.None);
            await VerifyBootstrap(updated);
            if (runtimeChanges)
            {
                runtime.CheckPreparedPackage(newCore);
                Require(UnityPatch.Digest(storage.PathFor("Game/Client/Mods/GwentAI.dll")) ==
                    UnityPatch.Digest(Path.Combine(newCore, "runtime/ai/dist/GwentAI.dll")), "Reapplying the update restores the new prepared mod");
            }
            Require(preserved.All(entry => File.ReadAllText(storage.PathFor(entry.Key)) == entry.Value),
                "Rollback and repeated update leave local data unchanged");
        }
        Console.WriteLine($"PASS: {previous} → {updated} preserves the prepared client, archives, profiles and settings.");

        static void Copy(string source, string destination)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(destination)!);
            File.Copy(source, destination);
        }

        async Task VerifyBootstrap(ReleaseVersion expected)
        {
            var info = new ProcessStartInfo(storage.PathFor("GWENT Reborn.exe")) { UseShellExecute = false };
            info.ArgumentList.Add("--verify-release-version");
            info.ArgumentList.Add(expected.ToString());
            using var process = Process.Start(info) ?? throw new IOException("Unable to start the portable bootstrap.");
            using var timeout = new CancellationTokenSource(TimeSpan.FromMinutes(2));
            try { await process.WaitForExitAsync(timeout.Token); }
            finally { if (!process.HasExited) process.Kill(entireProcessTree: true); }
            Require(process.ExitCode == 0, $"The portable bootstrap selects {expected}");
        }
    }

    private static string Module(PortableStorage storage, string name) =>
        storage.PathFor($"Game/Client/MelonLoader/{name}");

    private static void Require(bool condition, string message)
    {
        if (!condition) throw new Exception(message);
    }
}
