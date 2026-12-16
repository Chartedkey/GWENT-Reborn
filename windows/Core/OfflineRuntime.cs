using System.Diagnostics;
using System.Text.Json;
using System.Text;

namespace Reborn;

public sealed class OfflineRuntime(string userRoot, PortableStorage? storage = null, bool lanProfile = false)
{
    private static readonly string[] Tiers = ["easy", "normal", "hard", "impossible"];
    private static readonly string[] Deals = ["roster", "mirror", "surprise"];
    private string Runtime => storage?.PathFor("Runtime/Windows") ?? Path.Combine(userRoot, "runtime");
    private string Client => storage?.PathFor("Game/Client") ?? Path.Combine(userRoot, "client");
    private string Matches => storage?.PathFor("Profiles/History") ?? Path.Combine(Path.GetDirectoryName(userRoot)!, "userdata", "human-games");
    private string Ready => storage?.PathFor("Integrity/Prepared/Windows.json") ?? Path.Combine(userRoot, "prepared.json");
    private string AiState => Path.Combine(Runtime, "ai", ".runtime");
    private string SessionState => Path.Combine(AiState, "windows.json");
    private string ProfileRoot => storage?.PathFor("Profiles") ?? AiState;
    private CardLocalization Localization => new(
        storage?.PathFor("Backups/Transactions") ?? userRoot, CardLocalization.OriginalDigest, Client);
    private static readonly string[] ProfileFiles = ["profile.json", "profiles.json"];

    public sealed record LocalProfile(long Id, string Username)
    {
        public override string ToString() => Username;
    }

    public sealed record ProfileCatalog(LocalProfile[] Profiles, long? ActiveId);

    public string? LaunchBlocker()
    {
        if (!File.Exists(Ready) || !File.Exists(SessionState))
            return "preparation";
        return null;
    }

    public int VerifyCardLocalization()
    {
        using var operation = Lock();
        Localization.Recover();
        return CardLocalization.Verify(Path.Combine(Client, CardLocalization.RelativePath));
    }

    public async Task ExportLocalizationAsync(string package, string imported, string output, CancellationToken token)
    {
        using var operation = Lock();
        PackageIntegrity.Verify(package);
        var runtime = Path.Combine(package, "runtime");
        var audit = Path.Combine(package, "tools", "AuditLocalization.py");
        var info = StartInfo(runtime, audit, ["--replace", imported, output], 0, 0, Matches);
        using var process = Process.Start(info) ?? throw new IOException("Unable to start the localization audit.");
        var stdout = process.StandardOutput.ReadToEndAsync();
        var stderr = process.StandardError.ReadToEndAsync();
        try { await process.WaitForExitAsync(token); }
        finally
        {
            if (!process.HasExited)
            {
                process.Kill(entireProcessTree: true);
                await process.WaitForExitAsync(CancellationToken.None);
            }
        }
        await stdout;
        if (process.ExitCode != 0)
            throw new InvalidDataException("Localization export failed. " + await stderr);
    }

    public async Task ImportVoicePilotAsync(string package, string archive, CancellationToken token)
    {
        using var operation = Lock();
        PackageIntegrity.Verify(package);
        await VoicePilotSession.Run(package, storage ?? throw new InvalidOperationException("Voice C.1 needs portable storage."),
            "import", token, archive);
    }

    public async Task<int> PlayAsync(string package, int difficulty, int deal, bool windowed, CancellationToken token,
        CardTextOptions? cardTexts = null, int searchWorkers = SearchWorkers.Default, SearchSpeed speed = SearchSpeed.Stock,
        PracticePace pace = PracticePace.Original, RebornUiMode uiMode = RebornUiMode.Off, bool uiRussian = false, LanConnection? lan = null,
        VoicePilotMode voicePilot = VoicePilotMode.Disabled, Action<string>? syncStatus = null)
    {
        if (lanProfile != (lan is not null)) throw new InvalidOperationException("Select a matching play mode.");
        var arguments = SessionArguments(windowed, searchWorkers);
        using var operation = Lock();
        await GuardProfilesAsync(package, token);
        if (LaunchBlocker() is not null)
            throw new InvalidOperationException("The game environment must be prepared first.");
        if (lan?.Player is long player && player != await ReadActiveProfileAsync(package, token))
            throw new InvalidOperationException("The selected profile changed. Reconnect to LAN.");
        async Task<string> Exchange(CancellationToken cancel)
        {
            if(syncStatus==null || lan?.Player is not long uid)return "";
            using var limit=CancellationTokenSource.CreateLinkedTokenSource(cancel);
            limit.CancelAfter(TimeSpan.FromSeconds(30));
            var json=await RunUnifiedProfilesAsync(package,[uid.ToString(),"sync"],limit.Token,true);
            using var doc=JsonDocument.Parse(json);
            var code=doc.RootElement.GetProperty("code").GetString()!;
            syncStatus(code);
            return code;
        }
        if(await Exchange(token) is "conflict" or "local-changed" or "diverged" or "wrong-server" or "identity-conflict")
            throw new InvalidDataException(uiRussian?"Проверьте версии в разделе «Синхронизация». Можно играть автономно.":"Check Sync before playing or switch to offline mode.");
        var localization = Localization;
        localization.Recover();
        CheckPreparedPackage(package);
        foreach (var name in new[] {"python/python.exe", "RunRuntime.py", "ai/dist/GwentAI.dll",
            "ai/dist/host-core/GwentHost.Core.dll", "ai/dist/session_net.dll"})
            if (!File.Exists(ClientStore.SafePath(Runtime, name)))
                throw new FileNotFoundException($"Missing runtime component: {name}");
        var ai = UnityPatch.Digest(Path.Combine(Runtime,"ai","dist","GwentAI.dll"));
        if (UnityPatch.Digest(Path.Combine(Client,"Mods","GwentAI.dll")) != ai ||
            UnityPatch.Digest(Path.Combine(Runtime,"ai","dist","host-core","GwentAI.dll")) != ai)
            throw new InvalidDataException("Search worker and game AI components have different versions.");
        if (UnityPatch.Digest(Path.Combine(Client, "UnityPlayer.dll")) != UnityPatch.Patched ||
            UnityPatch.Digest(Path.Combine(Client, "Gwent.exe")) != ClientStore.GameHash)
            throw new InvalidDataException("Game or patched Unity checksum mismatch.");

        using var state = System.Text.Json.JsonDocument.Parse(File.ReadAllText(SessionState));
        var storedClient = state.RootElement.GetProperty("client").GetString();
        if (!(storage is not null && storedClient == "@reborn/client") &&
            !string.Equals(storedClient, Client, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("Prepared game path does not match the session copy.");

        Directory.CreateDirectory(Matches);
        var previous = ProfileMatchReports().ToHashSet(StringComparer.OrdinalIgnoreCase);
        var textOptions = cardTexts ?? new CardTextOptions();
        if (textOptions.Enabled)
        {
            var launchSettings = Path.Combine(Client, "Gwent_Data", "StreamingAssets", "Settings", "Launch.cfg");
            var dataUpdate = File.ReadLines(launchSettings)
                .Select(line => line.Trim())
                .Where(line => line.StartsWith("dataupdate=", StringComparison.OrdinalIgnoreCase));
            if (!dataUpdate.SequenceEqual(["dataupdate=false"], StringComparer.OrdinalIgnoreCase))
                throw new InvalidDataException("Card localization requires the existing offline definitions setting.");
        }
        var definitions = Path.Combine(Client, CardLocalization.RelativePath);
        CardLocalization.VerifyMechanics(definitions);
        localization.Apply(textOptions);
        try
        {
            var mod = storage?.PathFor("Game/Client/" + RebornUiSession.ClientFile)
                ?? ClientStore.SafePath(Client, RebornUiSession.ClientFile);
            using var ui = RebornUiSession.Attach(package, mod, lanProfile ? RebornUiMode.Off : uiMode);
            using var lanMod = LanConnection.Attach(package, storage, lan);
            var artwork = ui is null ? null : await PrepareStarterArtworkAsync(package, token);
            var voiceMode = lanProfile ? "disabled" : VoicePilotSession.Name(voicePilot);
            var voiceModule = Path.Combine(package, "tools", "RebornVoice.dll");
            if (storage is not null && (voiceMode != "disabled" || VoicePilotSession.NeedsCleanup(storage)))
                await VoicePilotSession.Run(package, storage, "attach", token, voiceModule, voiceMode);
            try
            {
                await RunAsync(arguments, difficulty, deal, token, speed, pace, ProfileModule(package),
                    uiMode: ui is null ? RebornUiMode.Off : uiMode, uiRussian: uiRussian, starterArtwork: artwork, lan: lan, voicePilot: voiceMode);
            }
            finally
            {
                if (storage is not null && voiceMode != "disabled")
                    await VoicePilotSession.Run(package, storage, "cleanup", CancellationToken.None, voiceModule);
            }
        }
        finally { localization.Recover(); }
        await Exchange(CancellationToken.None);
        return ProfileMatchReports().Count(path => !previous.Contains(path));
    }

    private async Task<(string Path, string Digest)?> PrepareStarterArtworkAsync(string package, CancellationToken token)
    {
        try
        {
            var cache = storage ?? new PortableStorage(userRoot);
            var image = cache.PathFor("Cache/StarterDeck/starter-deck-v1.png");
            cache.PathFor("Cache/StarterDeck/starter-deck-v1.json");
            var script = ClientStore.SafePath(package, "tools/starter_deck_artwork.py");
            var info = StartInfo(Runtime, script, [Client, image], 0, 0, Matches);
            using var timeout = CancellationTokenSource.CreateLinkedTokenSource(token);
            timeout.CancelAfter(TimeSpan.FromSeconds(20));
            using var process = Process.Start(info) ?? throw new IOException("Unable to start the artwork generator.");
            var stdout = process.StandardOutput.ReadToEndAsync();
            var stderr = process.StandardError.ReadToEndAsync();
            try { await process.WaitForExitAsync(timeout.Token); }
            finally
            {
                if (!process.HasExited)
                {
                    try { process.Kill(entireProcessTree: true); }
                    catch (InvalidOperationException) when (process.HasExited) { }
                    await process.WaitForExitAsync(CancellationToken.None);
                }
            }

            var digest = (await stdout).Trim();
            if (process.ExitCode == 0 && digest.Length == 64 && digest.All(Uri.IsHexDigit))
                return (image, digest);
            LogStarterArtwork((await stderr).Trim());
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested)
        {
            LogStarterArtwork("Generator timed out.");
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or
            System.ComponentModel.Win32Exception or InvalidDataException)
        {
            LogStarterArtwork(error.Message);
        }
        token.ThrowIfCancellationRequested();
        return null;
    }

    private void LogStarterArtwork(string message)
    {
        try
        {
            File.AppendAllText(storage?.PathFor("Logs/Windows/reborn-ui.log")
                ?? Path.Combine(Path.GetDirectoryName(userRoot)!, "reborn-ui.log"),
                $"Starter Deck artwork unavailable. {message}{Environment.NewLine}");
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or InvalidDataException) { }
    }

    private static string ProfileModule(string package) => ClientStore.SafePath(package, "tools/local_profiles.py");

    public string[] ProfileMatchReports()
    {
        var path = ClientStore.SafePath(ProfileRoot, "profile.json");
        if (!File.Exists(path)) return [];
        try
        {
            using var document = JsonDocument.Parse(File.ReadAllText(path));
            if (document.RootElement.ValueKind != JsonValueKind.Object ||
                !document.RootElement.TryGetProperty("id", out var value) || value.ValueKind != JsonValueKind.Number ||
                !value.TryGetInt64(out var id) || id <= 0)
                return [];
            var folder = ClientStore.SafePath(Matches, storage is null ? $"profiles/{id}" : $"ByProfile/{id}");
            return Directory.Exists(folder) ? Directory.GetFiles(folder, "*.json") : [];
        }
        catch (JsonException) { return []; }
    }

    public async Task<string> UnifiedProfilesAsync(string package, string[] arguments, CancellationToken token)
    {
        using var operation = Lock();
        return await RunUnifiedProfilesAsync(package, arguments, token);
    }

    private async Task GuardProfilesAsync(string package, CancellationToken token)
    {
        if (storage is null) return;
        if (lanProfile || File.Exists(storage.PathFor("Backups/Transactions/UnifiedProfiles.json")))
            await RunUnifiedProfilesAsync(package, lanProfile ? ["lan"] : ["recover"], token);
    }

    public async Task<string> TransferAsync(string package,string[] arguments,CancellationToken token)
    {
        using var operation=Lock();
        await GuardProfilesAsync(package,token);
        return await RunUnifiedProfilesAsync(package,arguments,token,true);
    }

    private async Task<string> RunUnifiedProfilesAsync(string package, string[] arguments, CancellationToken token,bool transfer=false)
    {
        if (storage is null) throw new InvalidOperationException("Unified profiles require portable storage.");
        PackageIntegrity.Verify(package);
        var script = ClientStore.SafePath(package, transfer?"tools/profile_sync.py":"tools/unified_profiles.py");
        var info = StartInfo(Path.Combine(package, "runtime"), script,
            transfer?[storage.Root, .. arguments]:["--root", storage.Root, .. arguments], 0, 0, Matches);
        using var process = Process.Start(info) ?? throw new IOException("Unable to start profile maintenance.");
        var stdout = process.StandardOutput.ReadToEndAsync();
        var stderr = process.StandardError.ReadToEndAsync();
        try { await process.WaitForExitAsync(token); }
        finally
        {
            if (!process.HasExited)
            {
                process.Kill(entireProcessTree: true);
                await process.WaitForExitAsync(CancellationToken.None);
            }
        }
        if (process.ExitCode != 0) throw new InvalidDataException((await stderr).Trim());
        return await stdout;
    }

    public async Task<ProfileCatalog> ProfilesAsync(string package, long? select, CancellationToken token)
    {
        using var operation = Lock();
        await GuardProfilesAsync(package, token);
        if (LaunchBlocker() is not null)
            throw new InvalidOperationException("The game environment must be prepared first.");
        return await ReadProfileCatalogAsync(package, select, token);
    }

    private async Task<long?> ReadActiveProfileAsync(string package, CancellationToken token) =>
        (await ReadProfileCatalogAsync(package, null, token)).ActiveId;

    private async Task<ProfileCatalog> ReadProfileCatalogAsync(string package, long? select, CancellationToken token)
    {
        var script = ProfileModule(package);
        string[] args = select is long id
            ? [ProfileRoot, "--select", id.ToString(System.Globalization.CultureInfo.InvariantCulture)] : [ProfileRoot];
        var info = StartInfo(Path.Combine(package, "runtime"), script, args, 0, 0, Matches);
        using var process = Process.Start(info) ?? throw new IOException("Unable to load local profiles.");
        var stdout = process.StandardOutput.ReadToEndAsync();
        var stderr = process.StandardError.ReadToEndAsync();
        try { await process.WaitForExitAsync(token); }
        finally
        {
            if (!process.HasExited)
            {
                process.Kill(entireProcessTree: true);
                await process.WaitForExitAsync(CancellationToken.None);
            }
        }
        if (process.ExitCode != 0) throw new InvalidDataException(await stderr);
        return JsonSerializer.Deserialize<ProfileCatalog>(await stdout,
            new JsonSerializerOptions { PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower })
            ?? throw new InvalidDataException("Local profile catalog is empty.");
    }

    public async Task CreateProfileAsync(string package, string username, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        using var operation = Lock();
        await GuardProfilesAsync(package, token);
        if (LaunchBlocker() is not null)
            throw new InvalidOperationException("The game environment must be prepared first.");
        Localization.Recover();
        CheckPreparedPackage(package);
        const string session = "runtime/ai/scripts/windows_session.py";
        if (!PreparedIntegrity.Read(Ready).Files.TryGetValue(session, out var expected) ||
            UnityPatch.Digest(storage?.SessionFile(session) ?? ClientStore.SafePath(userRoot, session)) != expected)
            throw new InvalidDataException("The prepared profile runtime script has changed.");
        await RunAsync(SessionArguments(windowed: false), 0, 0, token,
            profileModule: ProfileModule(package), createProfile: username);
    }

    internal static string[] SessionArguments(bool windowed, int searchWorkers = SearchWorkers.Default, bool smoke = false)
    {
        if (!SearchWorkers.IsExplicit(searchWorkers))
            throw new ArgumentOutOfRangeException(nameof(searchWorkers));
        string[] arguments = ["run", "--workers", searchWorkers.ToString(System.Globalization.CultureInfo.InvariantCulture)];
        if (smoke) return [.. arguments, "--smoke"];
        return windowed ? [.. arguments, "--windowed"] : arguments;
    }

    public async Task PrepareAsync(string imported, string package, int difficulty, int deal,
        CancellationToken token, IProgress<PreparationProgress>? progress = null,
        int searchWorkers = SearchWorkers.Default, SearchSpeed speed = SearchSpeed.Stock)
    {
        var smokeArguments = SessionArguments(windowed: false, searchWorkers, smoke: true);
        using var operation = Lock();
        if (storage is { } portable)
        {
            await PreparePortableAsync(portable, imported, package, difficulty, deal, smokeArguments,
                token, progress, speed);
            return;
        }
        if (File.Exists(Ready))
        {
            Localization.Recover();
            CheckPreparedPackage(package);
            await RepairUnity(imported,token);
            RuntimeUpgrade.Repair(userRoot, Ready, package, imported);
            progress?.Report(new(PreparationStage.Smoke));
            await RunAsync(smokeArguments, difficulty, deal, token, speed);
            return;
        }
        string? incomplete = null;
        if (Directory.Exists(userRoot) && Directory.EnumerateFileSystemEntries(userRoot).Any())
        {
            _ = ClientStore.Enumerate(userRoot).Count();
            PreserveUserState();
            incomplete = userRoot + ".incomplete";
            if (Directory.Exists(incomplete))
            {
                _ = ClientStore.Enumerate(incomplete).Count();
                Directory.Delete(incomplete,recursive: true);
            }
            Directory.Move(userRoot,incomplete);
        }
        Directory.CreateDirectory(userRoot);
        try
        {
            CopyTree(imported, Client, token, PreparationStage.ClientFiles, progress);
            CopyTree(Path.Combine(package, "runtime"), Runtime, token, PreparationStage.RuntimeFiles, progress);
            progress?.Report(new(PreparationStage.Unity));
            await UnityPatch.PatchOnlineAsync(Client, token);
            Directory.CreateDirectory(Matches);
            progress?.Report(new(PreparationStage.Setup));
            await RunAsync(["setup", "--client", Client], difficulty, deal, token);
            RestoreUserState(token);
            progress?.Report(new(PreparationStage.Smoke));
            await RunAsync(smokeArguments, difficulty, deal, token, speed);
            progress?.Report(new(PreparationStage.Manifest));
            RuntimeUpgrade.DisableReporters(userRoot);
            PreparedIntegrity.Record(userRoot, Ready, Path.Combine(package, "SHA256SUMS"));
        }
        catch
        {
            File.Delete(Ready);
            if (incomplete is not null)
            {
                _ = ClientStore.Enumerate(userRoot).Count();
                Directory.Delete(userRoot,recursive: true);
                Directory.Move(incomplete,userRoot);
            }
            throw;
        }
        if (incomplete is not null) Directory.Delete(incomplete,recursive: true);
    }

    public void VerifyPreparedForMaintenance(string package)
    {
        if (LaunchBlocker() is not null)
            throw new InvalidOperationException("Prepare the current installation first.");
        CheckPreparedPackage(package);
    }

    internal void CheckPreparedPackage(string package)
    {
        if (storage is null)
        {
            RuntimeUpgrade.Apply(userRoot, Ready, package);
            return;
        }
        RuntimeUpgrade.Recover(userRoot, Ready, storage);
        var receipt = PreparedIntegrity.Read(Ready);
        PreparedIntegrity.VerifyFiles(userRoot, receipt, storage);
        var manifest = Path.Combine(package, "SHA256SUMS");
        var digest = UnityPatch.Digest(manifest);
        if (receipt.Package == digest) return;
        PackageIntegrity.Verify(package);
        var previous = Directory.EnumerateDirectories(storage.PathFor("Core/Windows"))
            .Where(folder => ReleaseVersion.TryParse(Path.GetFileName(folder), out _))
            .Select(folder => storage.PathFor($"Core/Windows/{Path.GetFileName(folder)}/SHA256SUMS"))
            .FirstOrDefault(old => File.Exists(old) && UnityPatch.Digest(old) == receipt.Package);
        if (previous is null)
            throw new InvalidDataException("The prepared environment's program manifest is missing.");
        if (RuntimeUpgrade.CheckPortableCompatibility(previous, manifest))
            PreparedIntegrity.Write(Ready, receipt with { Package = digest });
        else
            RuntimeUpgrade.Apply(userRoot, Ready, package, verifyPackage: false, repairDamaged: false, storage);
    }

    private async Task PreparePortableAsync(PortableStorage portable, string imported, string package,
        int difficulty, int deal, string[] smoke, CancellationToken token,
        IProgress<PreparationProgress>? progress, SearchSpeed speed)
    {
        token.ThrowIfCancellationRequested();
        PackageIntegrity.Verify(package);
        Localization.Recover();
        var localPatch = new DependencyArchives(portable, Path.Combine(package, PortableStorage.RegistryName)).UnityPlayer();
        if (File.Exists(Ready))
        {
            RuntimeUpgrade.Recover(userRoot, Ready, portable);
            if (PreparedIntegrity.Read(Ready).Package != UnityPatch.Digest(Path.Combine(package, "SHA256SUMS")))
                CheckPreparedPackage(package);
            await RepairUnity(imported, token, localPatch);
            RuntimeUpgrade.Repair(userRoot, Ready, package, imported, portable);
            progress?.Report(new(PreparationStage.Smoke));
            await RunAsync(smoke, difficulty, deal, token, speed);
            return;
        }
        var packagedRuntime = Path.Combine(package, "runtime");
        var required = ClientStore.Enumerate(imported).Concat(ClientStore.Enumerate(packagedRuntime))
            .Sum(path => new FileInfo(path).Length);
        portable.RequireSpace(required);
        PreservePortableClientData(portable);
        RemovePortableWork();
        try
        {
            CopyTree(imported, Client, token, PreparationStage.ClientFiles, progress);
            CopyTree(packagedRuntime, Runtime, token, PreparationStage.RuntimeFiles, progress);
            progress?.Report(new(PreparationStage.Unity));
            await UnityPatch.PatchOnlineAsync(Client, token, localPatch);
            progress?.Report(new(PreparationStage.Setup));
            await RunAsync(["setup", "--client", Client], difficulty, deal, token);
            var prior = portable.PathFor("Backups/ClientUserData");
            if (Directory.Exists(prior))
                CopyTree(prior, Path.Combine(Client, "UserData"), token, PreparationStage.ClientFiles, null,
                    overwrite: true, excludeCards: true);
            progress?.Report(new(PreparationStage.Smoke));
            await RunAsync(smoke, difficulty, deal, token, speed);
            progress?.Report(new(PreparationStage.Manifest));
            RuntimeUpgrade.DisableReporters(userRoot, portable);
            PreparedIntegrity.Record(userRoot, Ready, Path.Combine(package, "SHA256SUMS"), portable);
        }
        catch
        {
            File.Delete(Ready);
            throw;
        }
    }

    private void RemovePortableWork()
    {
        foreach (var directory in new[] {Client, Runtime})
        {
            if (!Directory.Exists(directory)) continue;
            _ = ClientStore.Enumerate(directory).Count();
            Directory.Delete(directory, recursive: true);
        }
    }

    private void PreservePortableClientData(PortableStorage portable)
    {
        var live = portable.PathFor("Game/Client/UserData");
        var backup = portable.PathFor("Backups/ClientUserData");
        var prior = portable.PathFor("Backups/ClientUserData.previous");
        if (!Directory.Exists(backup) && Directory.Exists(prior)) Directory.Move(prior, backup);
        if (!Directory.Exists(live) || (!File.Exists(Ready) && Directory.Exists(backup))) return;
        var pending = portable.PathFor($"Cache/Staging/user-data-{Guid.NewGuid():N}");
        try
        {
            Directory.CreateDirectory(pending);
            CopyTree(live, pending, CancellationToken.None, PreparationStage.Manifest, null, excludeCards: true);
            if (Directory.Exists(prior))
            {
                _ = ClientStore.Enumerate(prior).Count();
                Directory.Delete(prior, recursive: true);
            }
            if (Directory.Exists(backup)) Directory.Move(backup, prior);
            Directory.Move(pending, backup);
        }
        finally
        {
            if (Directory.Exists(pending)) Directory.Delete(pending, recursive: true);
        }
    }

    private async Task RepairUnity(string imported, CancellationToken token, string? localPatch = null)
    {
        var path = Path.Combine(Client,"UnityPlayer.dll");
        if (File.Exists(path) && UnityPatch.Digest(path) == UnityPatch.Patched) return;
        var name = ".unity-repair-" + Guid.NewGuid().ToString("N");
        var temporary = storage?.PathFor("Cache/Staging/" + name) ?? Path.Combine(userRoot, name);
        Directory.CreateDirectory(temporary);
        try
        {
            var original = ClientStore.SafePath(imported,"UnityPlayer.dll");
            var staging = Path.Combine(temporary,"UnityPlayer.dll");
            File.Copy(original,staging);
            await UnityPatch.PatchOnlineAsync(temporary, token, localPatch);
            File.Move(staging,path,overwrite: true);
        }
        finally { Directory.Delete(temporary,recursive: true); }
    }

    public IDisposable AcquireUpdateLock() => Lock();

    public bool RestorePreviousRuntimeForUpdate() => RestorePreviousRuntimeUnderLock();

    public bool RestorePreviousRuntime()
    {
        using var operation = Lock();
        return RestorePreviousRuntimeUnderLock();
    }

    private bool RestorePreviousRuntimeUnderLock()
    {
        if (!Directory.Exists(userRoot)) return false;
        Localization.Recover();
        return RuntimeUpgrade.RestorePrevious(userRoot, Ready);
    }

    public void Remove()
    {
        using var operation = Lock();
        if (storage is { } portable)
        {
            Localization.Recover();
            PreservePortableClientData(portable);
            File.Delete(Ready);
            RemovePortableWork();
        }
        else RemoveFiles();
    }

    private IDisposable Lock()
    {
        if (storage is not null)
        {
            var session = storage.Lock("session");
            try
            {
                var authority = new PortableMigration(storage, PortableMigration.DefaultRoot).AcquireAuthority();
                return new SessionLock(session, authority);
            }
            catch { session.Dispose(); throw; }
        }
        Directory.CreateDirectory(Path.GetDirectoryName(userRoot)!);
        return new FileStream(userRoot + ".lock", FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
    }

    private sealed class SessionLock(IDisposable session, IDisposable? authority) : IDisposable
    {
        public void Dispose()
        {
            try { authority?.Dispose(); }
            finally { session.Dispose(); }
        }
    }

    private void RemoveFiles()
    {
        if (!Directory.Exists(userRoot))
            return;
        _ = ClientStore.Enumerate(userRoot).Count();
        PreserveUserState();
        Directory.Delete(userRoot, recursive: true);
    }

    private string ProfileBackup => Path.Combine(Path.GetDirectoryName(userRoot)!, "userdata", "previous-offline-state");

    private IEnumerable<(string Live, string Backup)> UserState(string backup)
    {
        yield return (Path.Combine(Runtime,"ai",".runtime","server-data"), Path.Combine(backup,"server-data"));
        yield return (Path.Combine(Client,"UserData"), Path.Combine(backup,"client-userdata"));
        yield return (Path.Combine(Runtime,"ai",".runtime","playtest"), Path.Combine(backup,"playtest"));
    }

    private void PreserveUserState()
    {
        // An interrupted preparation may have a partial working tree. Keep
        // the prior complete snapshot until another database is available.
        if (File.Exists(Path.Combine(ProfileBackup, "server-data", "gwent.db")) &&
            !File.Exists(Path.Combine(AiState, "server-data", "gwent.db"))) return;
        var pending = ProfileBackup + "." + Guid.NewGuid().ToString("N");
        foreach (var (live, backup) in UserState(pending))
            if (Directory.Exists(live)) CopyTree(live,backup,CancellationToken.None,PreparationStage.Manifest,null);
        foreach (var name in ProfileFiles)
        {
            var live = ClientStore.SafePath(AiState, name);
            if (!File.Exists(live)) continue;
            Directory.CreateDirectory(pending);
            File.Copy(live, Path.Combine(pending, name));
        }
        if (!Directory.Exists(pending)) return;
        var previous = ProfileBackup + ".previous";
        if (Directory.Exists(previous)) Directory.Delete(previous, recursive: true);
        if (Directory.Exists(ProfileBackup)) Directory.Move(ProfileBackup,previous);
        try { Directory.Move(pending,ProfileBackup); }
        catch
        {
            if (Directory.Exists(previous)) Directory.Move(previous,ProfileBackup);
            throw;
        }
        if (Directory.Exists(previous)) Directory.Delete(previous, recursive: true);
    }

    internal void RestoreUserState(CancellationToken token)
    {
        foreach (var (live, backup) in UserState(ProfileBackup))
        {
            if (!Directory.Exists(backup)) continue;
            foreach (var source in ClientStore.Enumerate(backup))
            {
                token.ThrowIfCancellationRequested();
                var relative = Path.GetRelativePath(backup,source).Replace('\\','/');
                var target = ClientStore.SafePath(live,relative);
                Directory.CreateDirectory(Path.GetDirectoryName(target)!);
                File.Copy(source,target,overwrite:true);
            }
        }
        foreach (var name in ProfileFiles)
        {
            token.ThrowIfCancellationRequested();
            var backup = ClientStore.SafePath(ProfileBackup, name);
            if (File.Exists(backup)) File.Copy(backup, ClientStore.SafePath(AiState, name), overwrite: true);
        }
    }

    internal static ProcessStartInfo StartInfo(string runtime, string script, IEnumerable<string> arguments,
        int difficulty, int deal, string matches, SearchSpeed speed = SearchSpeed.Stock,
        PracticePace pace = PracticePace.Original)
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
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8,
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
        info.Environment["GWENT_AI_CASUAL"] = "1";
        info.Environment["GWENT_AI_DEAL"] = Deals[deal];
        var clock = SearchClock.BaseMilliseconds(speed);
        if (clock > 0)
            info.Environment[SearchClock.OverrideVariable] = clock.ToString(System.Globalization.CultureInfo.InvariantCulture);
        if (pace == PracticePace.Fast)
            info.Environment["GWENT_REBORN_PRACTICE_PACE"] = "fast";
        const string experimentVariable = "REBORN_MULLIGAN";
        var mulligan = Environment.GetEnvironmentVariable(experimentVariable);
        info.Environment.Remove(experimentVariable);
        if (mulligan is "phase" or "phase-stop" or "stock-shadow")
            info.Environment["GWENT_REBORN_MULLIGAN"] = mulligan;
        const string turnExperiment = "REBORN_FULL_TURN";
        info.Environment.Remove(turnExperiment);
        if (Environment.GetEnvironmentVariable(turnExperiment) == "shared")
            info.Environment["GWENT_REBORN_FULL_TURN"] = "shared";
        info.Environment["REBORN_MATCHES"] = matches;
        info.ArgumentList.Add("-X");
        info.ArgumentList.Add("utf8");
        info.ArgumentList.Add("-B");
        info.ArgumentList.Add(script);
        foreach (var argument in arguments)
            info.ArgumentList.Add(argument);
        return info;
    }

    private async Task RunAsync(string[] arguments, int difficulty, int deal, CancellationToken token,
        SearchSpeed speed = SearchSpeed.Stock, PracticePace pace = PracticePace.Original,
        string? profileModule = null, string? createProfile = null, RebornUiMode uiMode = RebornUiMode.Off,
        bool uiRussian = false, (string Path, string Digest)? starterArtwork = null, LanConnection? lan = null, string voicePilot = "disabled")
    {
        var script = Path.Combine(Runtime, "RunRuntime.py");
        var info = StartInfo(Runtime, script, arguments, difficulty, deal, Matches, speed, pace);
        info.Environment.Remove("REBORN_VOICE_C11_MODE");
        info.Environment.Remove("REBORN_VOICE_C11_PACK");
        if (voicePilot != "disabled") info.Environment["REBORN_VOICE_C11_MODE"] = voicePilot;
        info.Environment.Remove("REBORN_LAN_HTTP");
        info.Environment.Remove("REBORN_LAN_LOCAL_TOKEN");
        info.Environment.Remove("REBORN_LAN_BOOTSTRAP");
        info.Environment.Remove("REBORN_LAN_CLIENT_LOG");
        if (lan is not null)
        {
            lan.Configure(info);
            if (storage is { } lanStorage)
                info.Environment["REBORN_LAN_CLIENT_LOG"] = lanStorage.PathFor("Logs/Windows/lan-client.log");
            info.Environment["REBORN_LAN_BOOTSTRAP"] = ClientStore.SafePath(
                Path.GetDirectoryName(profileModule!)!, "lan/backend.py");
        }
        info.Environment.Remove("REBORN_CREATE_PROFILE");
        info.Environment.Remove(RebornUiSession.ModeVariable);
        info.Environment.Remove("REBORN_UI_LANGUAGE");
        info.Environment.Remove(RebornUiSession.LogVariable);
        info.Environment.Remove("REBORN_UI_STARTER_PNG");
        info.Environment.Remove("REBORN_UI_STARTER_SHA256");
        if (uiMode != RebornUiMode.Off)
        {
            if (starterArtwork is { } artwork)
            {
                info.Environment["REBORN_UI_STARTER_PNG"] = artwork.Path;
                info.Environment["REBORN_UI_STARTER_SHA256"] = artwork.Digest;
            }
            info.Environment["REBORN_UI_LANGUAGE"] = uiRussian ? "ru" : "en";
            info.Environment[RebornUiSession.ModeVariable] = uiMode == RebornUiMode.Locked ? "locked" : "enabled";
            info.Environment[RebornUiSession.LogVariable] = storage?.PathFor("Logs/Windows/reborn-ui.log")
                ?? Path.Combine(Path.GetDirectoryName(userRoot)!, "reborn-ui.log");
        }
        info.Environment.Remove("REBORN_FIRST_LOGIN_FILE");
        info.Environment.Remove("REBORN_FIRST_LOGIN_DIAGNOSTICS");
        info.Environment.Remove("REBORN_FIRST_LOGIN_ROOT");
        info.Environment.Remove("REBORN_PROFILE_MODULE");
        info.Environment.Remove("REBORN_CLIENT_DIR");
        if (storage is { } portable)
        {
            var temp = portable.PathFor("Cache/Sessions");
            info.Environment["TEMP"] = temp;
            info.Environment["TMP"] = temp;
            info.Environment["REBORN_PROFILES"] = ProfileRoot;
            info.Environment["REBORN_LOGS"] = portable.PathFor("Logs/Windows");
            info.Environment["REBORN_CLIENT_DIR"] = Client;
            info.Environment["REBORN_AI_SETTINGS"] = portable.PathFor("Settings/AI/Windows/env");
            info.Environment["REBORN_SESSION_CACHE"] = temp;
        }
        if (profileModule is not null) info.Environment["REBORN_PROFILE_MODULE"] = profileModule;
        if (createProfile is not null) info.Environment["REBORN_CREATE_PROFILE"] = createProfile;
        using var process = Process.Start(info) ?? throw new IOException("Unable to start the local runtime.");
        var stdout = process.StandardOutput.ReadToEndAsync();
        var stderr = process.StandardError.ReadToEndAsync();
        try { await process.WaitForExitAsync(token); }
        finally
        {
            if (!process.HasExited)
            {
                try { process.Kill(entireProcessTree: true); }
                catch (InvalidOperationException) when (process.HasExited) { }
                await process.WaitForExitAsync(CancellationToken.None);
            }
            var log = new StringBuilder().AppendLine(await stdout).AppendLine(await stderr).ToString();
            File.AppendAllText(storage?.PathFor("Logs/runtime.log") ??
                Path.Combine(Path.GetDirectoryName(userRoot)!, "runtime.log"), log);
        }
        if (process.ExitCode != 0)
        {
            if (createProfile is not null)
                throw new IOException(((await stderr).Split('\n', StringSplitOptions.RemoveEmptyEntries)
                    .LastOrDefault()?.Trim() ?? "Local profile creation failed.") + " (server-registration.log)");
            throw new IOException(DiagnoseRuntime(await stdout + "\n" + await stderr));
        }
    }

    internal static string DiagnoseRuntime(string transcript)
    {
        if (transcript.Contains("port",StringComparison.OrdinalIgnoreCase) &&
            (transcript.Contains("in use",StringComparison.OrdinalIgnoreCase) ||
             transcript.Contains("busy",StringComparison.OrdinalIgnoreCase)))
            return "Занят локальный порт. Проверьте runtime.log.";
        if (transcript.Contains("Search worker",StringComparison.OrdinalIgnoreCase) ||
            transcript.Contains("AI card data",StringComparison.OrdinalIgnoreCase))
            return "Сбой поискового процесса ИИ. Проверьте runtime.log и соответствующий worker-N.log.";
        if (transcript.Contains("TLS",StringComparison.OrdinalIgnoreCase) ||
            transcript.Contains("CERTIFICATE_VERIFY",StringComparison.OrdinalIgnoreCase))
            return "Локальный сервер не прошёл проверку TLS. См. runtime.log.";
        if (transcript.Contains("server",StringComparison.OrdinalIgnoreCase))
            return "Локальный сервер завершился с ошибкой. См. runtime.log и журналы сервера.";
        return "Игровое окружение завершилось с ошибкой. Причина сохранена в runtime.log.";
    }

    private static void CopyTree(string source, string target, CancellationToken token,
        PreparationStage stage, IProgress<PreparationProgress>? progress, bool overwrite = false, bool excludeCards = false)
    {
        progress?.Report(new(stage));
        var files = ClientStore.Enumerate(source).ToArray();
        for (var index = 0; index < files.Length; index++)
        {
            token.ThrowIfCancellationRequested();
            var file = files[index];
            var relative = Path.GetRelativePath(source, file).Replace('\\', '/');
            if (excludeCards && relative.StartsWith("GwentAI/cards/", StringComparison.OrdinalIgnoreCase)) continue;
            var destination = ClientStore.SafePath(target, relative);
            Directory.CreateDirectory(Path.GetDirectoryName(destination)!);
            File.Copy(file, destination, overwrite);
            var percent = (index + 1) * 100 / files.Length;
            if (percent != index * 100 / files.Length)
                progress?.Report(new(stage, percent));
        }
    }
}
