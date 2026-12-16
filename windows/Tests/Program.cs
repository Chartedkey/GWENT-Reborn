using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.IO.Compression;
using Reborn;

if (args is ["--verify-unified-routing", var fixtureRoot, var package])
{
    var store = new PortableStorage(fixtureRoot);
    store.Initialize();
    var offline = new OfflineRuntime(fixtureRoot, store);
    var lan = new OfflineRuntime(fixtureRoot, store, lanProfile: true);
    var ready = store.PathFor("Integrity/Prepared/Windows.json");
    var session = store.PathFor("Runtime/Windows/ai/.runtime/windows.json");
    foreach (var path in new[] { ready, session })
    {
        if (File.Exists(path)) throw new IOException("Expected an isolated fixture.");
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        File.WriteAllText(path, "{}");
    }
    using var deadline = new CancellationTokenSource(TimeSpan.FromMinutes(2));
    var token = deadline.Token;
    if ((await offline.ProfilesAsync(package, null, token)).ActiveId != 101)
        throw new InvalidDataException("Offline fixture did not select its original profile.");
    try
    {
        await lan.ProfilesAsync(package, null, token);
        throw new Exception("Connection bypassed consent for the legacy LAN store.");
    }
    catch (InvalidDataException error) when (error.Message.Contains("before connecting"))
    {
        // The user can keep playing Offline until consenting to migration.
    }
    await offline.UnifiedProfilesAsync(package, ["migrate", "lan", "202", "--secondary", "offline",
        "--old-id", "101", "--decks"], token);
    var offlineCatalog = await offline.ProfilesAsync(package, null, token);
    var lanCatalog = await lan.ProfilesAsync(package, null, token);
    if (offlineCatalog.ActiveId != 202 || lanCatalog.ActiveId != 202 ||
        !offlineCatalog.Profiles.SequenceEqual(lanCatalog.Profiles))
        throw new InvalidDataException("Offline and LAN use different canonical profiles.");
    Console.WriteLine("PASS: packaged profile catalog confirms voluntary migration and one Offline/LAN identity.");
    return;
}

if (args is ["--m42-casual-update", var priorCasual, var nextCasual])
{
    await MelonIntegrityTests.VerifyUpdate(priorCasual, nextCasual, "0.3.3-test.31", "0.3.3-test.32",
        runtimeChanges: true, aiChanges: false, runtimeComponentChanges: false);
    return;
}

if (args is ["--unified-profile-update", var accepted, var candidate])
{
    await MelonIntegrityTests.VerifyUpdate(accepted, candidate, "0.3.3-test.27", "0.3.3-test.28");
    return;
}

if (args is ["--voice-pilot-update", var installedTest25, var voiceCandidate])
{
    await MelonIntegrityTests.VerifyUpdate(installedTest25, voiceCandidate, "0.3.3-test.25", "0.3.3-test.26");
    return;
}

if (args is ["--friend-finalization-update", var installedTest24, var finalizationCandidate])
{
    await MelonIntegrityTests.VerifyUpdate(installedTest24, finalizationCandidate, "0.3.3-test.24", "0.3.3-test.25");
    return;
}

if (args is ["--lan-diagnostics-update", var installedTest22, var diagnosticsCandidate])
{
    await MelonIntegrityTests.VerifyUpdate(installedTest22, diagnosticsCandidate, "0.3.3-test.22", "0.3.3-test.23");
    return;
}

if (args is ["--lan-gameplay-update", var installedTest21, var gameplayCandidate])
{
    await MelonIntegrityTests.VerifyUpdate(installedTest21, gameplayCandidate, "0.3.3-test.21", "0.3.3-test.22");
    return;
}

if (args is ["--lan-casual-update", var installedTest20, var casualCandidate])
{
    await MelonIntegrityTests.VerifyUpdate(installedTest20, casualCandidate, "0.3.3-test.20", "0.3.3-test.21",
        runtimeChanges: true, runtimeComponentChanges: false);
    return;
}

if (args is ["--lan-b2-update", var installedTest19, var lanCandidate])
{
    await MelonIntegrityTests.VerifyUpdate(installedTest19, lanCandidate, "0.3.3-test.19", "0.3.3-test.20");
    return;
}

if (args is ["--reborn-ui-static-art-update", var installedTest16, var staticArtworkCandidate])
{
    await MelonIntegrityTests.VerifyUpdate(installedTest16, staticArtworkCandidate, "0.3.3-test.16", "0.3.3-test.17");
    return;
}

if (args is ["--reborn-ui-starter-art-update", var installedTest15, var artworkCandidate])
{
    await MelonIntegrityTests.VerifyUpdate(installedTest15, artworkCandidate, "0.3.3-test.15", "0.3.3-test.16");
    return;
}

if (args is ["--reborn-ui-visual-update", var installedTest14, var visualCandidate])
{
    await MelonIntegrityTests.VerifyUpdate(installedTest14, visualCandidate, "0.3.3-test.14", "0.3.3-test.15");
    return;
}

if (args is ["--reborn-ui-viewport-update", var installedTest13, var viewportCandidate])
{
    await MelonIntegrityTests.VerifyUpdate(installedTest13, viewportCandidate, "0.3.3-test.13", "0.3.3-test.14");
    return;
}
if (args is ["--reborn-ui-shop-update", var installedTest12, var shopCandidate])
{
    await MelonIntegrityTests.VerifyUpdate(installedTest12, shopCandidate, "0.3.3-test.12", "0.3.3-test.13");
    return;
}
if (args is ["--reborn-ui-update", var installedTest11, var candidateUi])
{
    await MelonIntegrityTests.VerifyUpdate(installedTest11, candidateUi, "0.3.3-test.11", "0.3.3-test.12");
    return;
}
if (args is ["--profile-definition-update", var installedTest10, var candidateRegistration])
{
    await MelonIntegrityTests.VerifyUpdate(installedTest10, candidateRegistration, "0.3.3-test.10", "0.3.3-test.11",
        runtimeChanges: true, aiChanges: false);
    return;
}
if (args is ["--profile-recovery-update", var installedTest9, var candidateRecovery])
{
    await MelonIntegrityTests.VerifyUpdate(installedTest9, candidateRecovery, "0.3.3-test.9", "0.3.3-test.10",
        runtimeChanges: true);
    return;
}
if (args is ["--storage-e-update", var installedTest6, var candidateStorageE])
{
    await MelonIntegrityTests.VerifyUpdate(installedTest6, candidateStorageE, "0.3.3-test.6", "0.3.3-test.7");
    return;
}
if (args is ["--storage-d-update", var installedTest5, var candidateStorageD])
{
    await MelonIntegrityTests.VerifyUpdate(installedTest5, candidateStorageD, "0.3.3-test.5", "0.3.3-test.6");
    return;
}
if (args is ["--melon-integrity-update", var installedTest4, var candidateUpdate])
{
    await MelonIntegrityTests.VerifyUpdate(installedTest4, candidateUpdate);
    return;
}

if (args is ["--storage-b2", var portableRoot, var update, var componentSha, var packageSha, .. var move])
{
    await StorageB2Tests.Run(portableRoot, update, componentSha, packageSha, move.SingleOrDefault());
    return;
}

if (args is ["--project-original-text", var source, var localizedTarget])
{
    Console.WriteLine($"Verified original localization keys: {CardLocalization.Verify(source)}.");
    CardLocalization.Build(source, localizedTarget, new CardTextOptions());
    return;
}

if (args is ["--portable-unity-import", var unityArchive, var registryFile])
{
    var fixture = Directory.CreateTempSubdirectory("reborn-storage-b1-");
    try
    {
        var storage = new PortableStorage(Path.Combine(fixture.FullName, "Гвинт"));
        storage.Initialize();
        var importer = new DependencyArchives(storage, registryFile);
        Require(importer.Import(unityArchive, CancellationToken.None) == 1, "verified official Unity import");
        var saved = importer.UnityPlayer() ?? throw new InvalidDataException("Missing imported Unity player.");
        var copy = Path.Combine(fixture.FullName, Path.GetFileName(unityArchive));
        File.Copy(unityArchive, copy);
        using (var stream = File.Open(copy, FileMode.Open))
        {
            var firstByte = stream.ReadByte();
            stream.Position = 0;
            stream.WriteByte((byte)(firstByte ^ 1));
        }
        Expect<InvalidDataException>(() => importer.Import(copy, CancellationToken.None));
        Require(Digest(saved) == UnityPatch.Patched, "wrong SHA-256 cannot replace the verified Unity player");
        Console.WriteLine("PASS: original Unity patch imported through the portable registry; tampered copy rejected.");
    }
    finally { fixture.Delete(recursive: true); }
    return;
}

if (args is ["--nginx-fixtures", var destination])
{
    Directory.CreateDirectory(destination);
    foreach (var name in new[] { "local", "unexpected" })
    {
        using var key = RSA.Create(2048);
        var request = new CertificateRequest("CN=localhost", key, HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1);
        var names = new SubjectAlternativeNameBuilder();
        names.AddDnsName("localhost");
        request.CertificateExtensions.Add(names.Build());
        request.CertificateExtensions.Add(new X509BasicConstraintsExtension(false, false, 0, true));
        using var cert = request.CreateSelfSigned(DateTimeOffset.UtcNow.AddMinutes(-1), DateTimeOffset.UtcNow.AddMinutes(10));
        File.WriteAllText(Path.Combine(destination, name + ".crt"), cert.ExportCertificatePem());
        File.WriteAllText(Path.Combine(destination, name + ".key"), key.ExportPkcs8PrivateKeyPem());
    }
    return;
}

var root = Path.Combine(Path.GetTempPath(), "reborn-tests-" + Guid.NewGuid().ToString("N"));
Directory.CreateDirectory(root);
try
{
    RebornUiTests.Verify(root);
    ShopPlacementTests.Verify();
    var melon = new PortableStorage(Path.Combine(root, "melon-integrity"));
    var fixtureManifest = Path.Combine(root, "melon-package-manifest");
    File.WriteAllText(fixtureManifest, "test.4 package manifest");
    MelonIntegrityTests.VerifyPreparedFiles(melon, fixtureManifest);

    var languageSession = Path.Combine(root, "language");
    var definitions = Path.Combine(languageSession, "client", CardLocalization.RelativePath);
    Directory.CreateDirectory(Path.GetDirectoryName(definitions)!);
    using (var zip = ZipFile.Open(definitions, ZipArchiveMode.Create))
    {
        WriteEntry(zip, "Templates.xml", "<Templates />");
        WriteEntry(zip, "Localization/en_us.csv", """
            "source file";"Key";"en_us"
            "cards";"100_name";"Fixture"
            "cards";"100_fluff";"English flavor"
            "tooltips";"100_tooltip";"Deal {Damage}; then \nmove."
            "tooltips";"101_tooltip";"Fallback description."
            "categories";"card_category_1";"Test"
            """);
        WriteEntry(zip, "Localization/ru_ru.csv", """"
            "source file";"Key";"ru_ru"
            "cards";"100_name";"Проверка ""А"""
            "cards";"100_fluff";"Художественный текст"
            "tooltips";"100_tooltip";"Нанесите {Damage} ед.; затем \nпереместите."
            "tooltips";"101_tooltip";""
            "categories";"card_category_1";"Категория"
            """");
    }
    var mechanicalDigest = Convert.ToHexStringLower(SHA256.HashData(System.Text.Encoding.UTF8.GetBytes("<Templates />")));
    var mechanics = new Dictionary<string,string> { ["Templates.xml"] = mechanicalDigest };
    CardLocalization.VerifyMechanics(definitions, mechanics);
    var originalDefinitions = Digest(definitions);
    var localization = new CardLocalization(languageSession, originalDefinitions);
    localization.Apply(new CardTextOptions(Names: false));
    using (var zip = ZipFile.OpenRead(definitions))
    {
        var localized = ReadEntry(zip, "Localization/en_us.csv");
        Require(localized.Contains("Нанесите {Damage} ед.; затем \\nпереместите.") &&
            localized.Contains("Fallback description.") && localized.Contains("English flavor") &&
            localized.Contains("Fixture") && !localized.Contains("Проверка") && localized.Contains("Категория"),
            "localized values preserve parameters and escapes with group-specific switches and English fallback");
        Require(ReadEntry(zip, "Templates.xml") == "<Templates />", "game definitions remain byte-identical");
    }
    CardLocalization.VerifyMechanics(definitions, mechanics);
    Expect<InvalidDataException>(() => CardLocalization.VerifyMechanics(definitions,
        new Dictionary<string,string> { ["Templates.xml"] = new string('0',64) }));
    localization.Recover();
    Require(Digest(definitions) == originalDefinitions, "text session recovery restores the original container");
    localization.Apply(CardTextOptions.English);
    Require(Digest(definitions) == originalDefinitions, "English launch requires no overlay");
    localization.Apply(new());
    using (var zip = ZipFile.OpenRead(definitions))
        Require(ReadEntry(zip, "Localization/en_us.csv").Contains("Проверка \"\"А\"\""), "quoted name preserves UTF-8 and quoting");
    File.WriteAllText(Path.Combine(languageSession, ".card-text.original"), "tampered recovery copy");
    Expect<InvalidDataException>(() => localization.Recover());

    var userFile = Path.Combine(root, "match.json");
    File.WriteAllText(userFile, "{}");
    var store = new ClientStore(Path.Combine(root, "managed"));
    var first = Archive("one.zip", "original");
    var second = Archive("two.zip", "replacement");
    var traversal = Archive("unsafe.zip", "unsafe", "../unexpected");
    var absolute = Archive("absolute.zip", "unsafe", "/unexpected");
    var device = Archive("device.zip", "unsafe", "NUL.txt");

    Expect<InvalidDataException>(() => store.Import(first.Path, "wrong", first.Game));
    Expect<InvalidDataException>(() => store.Import(first.Path, first.Hash, "wrong"));
    foreach (var bad in new[] { traversal, absolute, device })
        Expect<InvalidDataException>(() => Add(bad));
    var portableLayout = new PortableStorage(Path.Combine(root, "Гвинт test", "GWENT Reborn"));
    portableLayout.Initialize();
    var identity = portableLayout.PathFor("Integrity/Installation.json");
    var identityHash = Digest(identity);
    portableLayout.Initialize();
    Require(Digest(identity) == identityHash && Directory.Exists(portableLayout.PathFor("Profiles/ServerData")) &&
        Directory.Exists(portableLayout.PathFor("Game")), "portableLayout layout and stable identity");
    var portableLayoutClient = new ClientStore(portableLayout.PathFor("Original"), portableLayout);
    portableLayoutClient.Import(first.Path, first.Hash, first.Game);
    Require(portableLayoutClient.Verify() == 2 && Digest(first.Path) == first.Hash &&
        portableLayoutClient.Current == portableLayout.PathFor("Original/Client"), "verified client copied within the portableLayout tree");
    using (var portableCancellation = new CancellationTokenSource())
    {
        portableCancellation.Cancel();
        Expect<OperationCanceledException>(() => portableLayoutClient.Import(second.Path, second.Hash, second.Game,
            token: portableCancellation.Token));
        Require(File.ReadAllText(Path.Combine(portableLayoutClient.Current, "Gwent.exe")) == "original",
            "portableCancellation import leaves the existing copy usable");
    }
    Expect<IOException>(() => portableLayout.RequireSpace(long.MaxValue));

    var dependency = Path.Combine(root, "test.whl");
    File.WriteAllText(dependency, "original");
    var entry = new DependencyArchives.Entry("fixture", "test.whl", new FileInfo(dependency).Length, Digest(dependency));
    var registry = Path.Combine(root, "registry.json");
    File.WriteAllText(registry, System.Text.Json.JsonSerializer.Serialize(new
    {
        schema = 1,
        components = new[] { new { id = entry.Id, file = entry.File, size_bytes = entry.Size,
            sha256 = entry.Digest, group = "windows" } }
    }));
    var archives = new DependencyArchives(portableLayout, registry);
    Require(archives.Import(dependency, CancellationToken.None) == 1, "local dependency file import");
    var dependencyFolder = Path.Combine(root, "offline-dependencies");
    Directory.CreateDirectory(dependencyFolder);
    File.Copy(dependency, Path.Combine(dependencyFolder, entry.File));
    Require(archives.Import(dependencyFolder, CancellationToken.None) == 1, "local dependency folder import");
    File.WriteAllText(dependency, "modified");
    Expect<InvalidDataException>(() => archives.Import(dependency, CancellationToken.None));
    Require(Digest(archives.Destination(entry)) == entry.Digest, "bad input cannot replace the verified copy");
    File.WriteAllText(dependency, "wrong size");
    Expect<InvalidDataException>(() => archives.Import(dependency, CancellationToken.None));
    Require(!Directory.EnumerateFiles(portableLayout.PathFor("Cache/Staging")).Any(),
        "failed import leaves no staged file");

    var portableLayoutRuntime = new OfflineRuntime(portableLayout.Root, portableLayout);
    var runtimeCode = portableLayout.PathFor("Runtime/Windows/ai/dist/GwentAI.dll");
    Directory.CreateDirectory(Path.GetDirectoryName(runtimeCode)!);
    File.WriteAllText(runtimeCode, "runtime");
    var working = portableLayout.PathFor("Game/Client/UserData");
    Directory.CreateDirectory(working);
    File.WriteAllText(Path.Combine(working, "settings.txt"), "settings");
    var database = portableLayout.PathFor("Profiles/ServerData/gwent.db");
    File.WriteAllText(database, "profile data fixture");
    var receiptPath = portableLayout.PathFor("Integrity/Prepared/Windows.json");
    PreparedIntegrity.Record(portableLayout.Root, receiptPath, registry, portableLayout);
    PreparedIntegrity.Verify(portableLayout.Root, receiptPath, registry, portableLayout);
    File.WriteAllText(runtimeCode, "damaged");
    Expect<InvalidDataException>(() => PreparedIntegrity.Verify(portableLayout.Root, receiptPath, registry, portableLayout));
    portableLayoutRuntime.Remove();
    Require(File.ReadAllText(database) == "profile data fixture" &&
        File.ReadAllText(portableLayout.PathFor("Backups/ClientUserData/settings.txt")) == "settings" &&
        !Directory.Exists(portableLayout.PathFor("Game/Client")) && portableLayoutClient.Verify() == 2,
        "work removal preserves original, base and client user data");

    var progress = new ProgressRecorder();
    store.Import(first.Path, first.Hash, first.Game, progress);
    Require(progress.Updates[0].Stage == PreparationStage.Archive &&
        progress.Updates[^1] == new PreparationProgress(PreparationStage.Import, 100),
        "import publishes archive check and completed extraction progress");
    Require(store.Verify() == 2, "valid archive import");
    Require(Digest(first.Path) == first.Hash, "source archive preserved");
    File.WriteAllText(Path.Combine(store.Current, "Gwent.exe"), "changed");
    Expect<InvalidDataException>(() => store.Verify());
    File.WriteAllText(Path.Combine(store.Current, "Gwent.exe"), "original");
    File.Delete(Path.Combine(store.Current, "Gwent_Data", "settings"));
    Expect<InvalidDataException>(() => store.Verify());
    File.WriteAllText(Path.Combine(store.Current, "Gwent_Data", "settings"), "data");
    File.WriteAllText(Path.Combine(store.Current, "extra.dll"), "extra");
    Expect<InvalidDataException>(() => store.Verify());
    File.Delete(Path.Combine(store.Current, "extra.dll"));

    Add(second);
    Add(first);
    Require(File.ReadAllText(Path.Combine(store.Current, "Gwent.exe")) == "original", "existing backup never blocks a verified import");
    store.Restore();
    Require(File.ReadAllText(Path.Combine(store.Current, "Gwent.exe")) == "replacement", "restore nearest previous import");
    Directory.Move(store.Current, Path.Combine(root, "managed", "client-backup"));
    Require(store.Verify() == 2, "recovery after interrupted directory swap");
    store.RemoveClient();
    Require(!Directory.Exists(store.Current) && File.Exists(userFile) && File.Exists(first.Path), "remove preserves data and ZIP");
    var dummyDll = Path.Combine(root, "UnityPlayer.dll");
    await File.WriteAllTextAsync(dummyDll, "original unity");
    var originalHash = Digest(dummyDll);
    var repaired = System.Text.Encoding.UTF8.GetBytes("patched unity");
    var patchedHash = Convert.ToHexStringLower(SHA256.HashData(repaired));
    try
    {
        await UnityPatch.ApplyAsync(dummyDll, new MemoryStream(repaired), originalHash, originalHash, CancellationToken.None);
        throw new Exception("Expected incorrect patch bytes to fail.");
    }
    catch (InvalidDataException) { }
    Require(Digest(dummyDll) == originalHash, "bad patch preserves input");
    await UnityPatch.ApplyAsync(dummyDll, new MemoryStream(repaired), originalHash, patchedHash, CancellationToken.None);
    Require(Digest(dummyDll) == patchedHash, "verified patch replaced the staging file");

    var launch = OfflineRuntime.StartInfo(root, "windows_play.py", ["run", "--smoke", "--workers", "1"],
        2, 1, Path.Combine(root, "matches"));
    Require(launch.Environment["GWENT_AI_TIER"] == "hard", "Hard maps to upstream tier");
    Require(launch.Environment["GWENT_AI_CASUAL"] == "1", "game sessions enable Local Casual");
    Require(launch.Environment["GWENT_AI_DEAL"] == "mirror", "Mirror maps to upstream deal");
    Require(launch.ArgumentList.Contains("--smoke") && Path.IsPathFullyQualified(launch.FileName), "offline process arguments");
    Require(!launch.Environment.ContainsKey(SearchClock.OverrideVariable), "Stock clears any inherited clock override");
    const string mulliganVariable = "REBORN_MULLIGAN";
    const string childMulliganVariable = "GWENT_REBORN_MULLIGAN";
    var previousMulligan = Environment.GetEnvironmentVariable(mulliganVariable);
    var previousChild = Environment.GetEnvironmentVariable(childMulliganVariable);
    try
    {
        Environment.SetEnvironmentVariable(childMulliganVariable, "phase-stop");
        Environment.SetEnvironmentVariable(mulliganVariable, "invalid");
        var stockMulligan = OfflineRuntime.StartInfo(root, "windows_play.py", ["run"], 2, 0, "matches");
        Require(!stockMulligan.Environment.ContainsKey(childMulliganVariable), "Mulligan is stock by default and rejects overrides");
        Environment.SetEnvironmentVariable(mulliganVariable, "phase");
        var fixedMulligan = OfflineRuntime.StartInfo(root, "windows_play.py", ["run"], 2, 0, "matches");
        Require(fixedMulligan.Environment[childMulliganVariable] == "phase" &&
            !fixedMulligan.Environment.ContainsKey(mulliganVariable), "Mulligan experiment is explicit and validated");
    }
    finally
    {
        Environment.SetEnvironmentVariable(mulliganVariable, previousMulligan);
        Environment.SetEnvironmentVariable(childMulliganVariable, previousChild);
    }
    const string turnVariable = "REBORN_FULL_TURN";
    const string childTurnVariable = "GWENT_REBORN_FULL_TURN";
    var previousTurn = Environment.GetEnvironmentVariable(turnVariable);
    var previousChildTurn = Environment.GetEnvironmentVariable(childTurnVariable);
    try
    {
        Environment.SetEnvironmentVariable(childTurnVariable, "shared");
        Environment.SetEnvironmentVariable(turnVariable, "invalid");
        var stockTurn = OfflineRuntime.StartInfo(root, "windows_play.py", ["run"], 2, 0, "matches");
        Require(!stockTurn.Environment.ContainsKey(childTurnVariable), "Full-turn optimization requires explicit opt-in");
        Environment.SetEnvironmentVariable(turnVariable, "shared");
        var sharedTurn = OfflineRuntime.StartInfo(root, "windows_play.py", ["run"], 2, 0, "matches");
        Require(sharedTurn.Environment[childTurnVariable] == "shared" &&
            !sharedTurn.Environment.ContainsKey(turnVariable), "Full-turn experiment is validated and scoped to the child");
    }
    finally
    {
        Environment.SetEnvironmentVariable(turnVariable, previousTurn);
        Environment.SetEnvironmentVariable(childTurnVariable, previousChildTurn);
    }
    const string childPace = "GWENT_REBORN_PRACTICE_PACE";
    var previousChildPace = Environment.GetEnvironmentVariable(childPace);
    try
    {
        Environment.SetEnvironmentVariable(childPace, "fast");
        string[] tiers = ["easy", "normal", "hard", "impossible"];
        foreach (var (speed, expected) in new[]
        {
            (SearchSpeed.Stock, (string?)null), (SearchSpeed.Lightning, "666"), (SearchSpeed.Fast, "2000"),
            (SearchSpeed.Balanced, "3333"), (SearchSpeed.Deliberate, "6666"), (SearchSpeed.Maximum, "20000")
        })
        for (int tier = 0; tier < tiers.Length; tier++)
        {
            var original = OfflineRuntime.StartInfo(root, "windows_play.py", ["run"], tier, 0, "matches", speed);
            var fast = OfflineRuntime.StartInfo(root, "windows_play.py", ["run"], tier, 0, "matches", speed, PracticePace.Fast);
            original.Environment.TryGetValue(SearchClock.OverrideVariable, out var clock);
            Require(original.Environment["GWENT_AI_TIER"] == tiers[tier] &&
                clock == expected && !original.Environment.ContainsKey(childPace), "stock pacing and search clock are independent of tier");
            Require(fast.Environment[childPace] == "fast" &&
                fast.Environment.Count == original.Environment.Count + 1 &&
                original.Environment.All(item => fast.Environment.TryGetValue(item.Key, out var value) && value == item.Value),
                "fast Practice pace changes only the pacing override");
        }
    }
    finally
    {
        Environment.SetEnvironmentVariable(childPace, previousChildPace);
    }

    var play = OfflineRuntime.SessionArguments(windowed: true);
    Require(play.SequenceEqual(new[] { "run", "--workers", "1", "--windowed" }), "play starts a worker and a windowed game");
    const ulong gib = 1024UL * 1024 * 1024;
    foreach (var count in new[] { 1, 2, 4, 6 })
    {
        Require(SearchWorkers.Resolve(count, 1, gib) == count, "manual worker count overrides automatic resource selection");
        Require(OfflineRuntime.SessionArguments(false, count).SequenceEqual(["run", "--workers", count.ToString()]),
            "play passes the selected worker count");
        Require(OfflineRuntime.SessionArguments(false, count, smoke: true)
            .SequenceEqual(["run", "--workers", count.ToString(), "--smoke"]), "preparation verifies all selected workers");
    }
    Require(SearchWorkers.Resolve(3, 32, 32 * gib) == 1, "invalid saved worker preference falls back to baseline");
    Require(SearchWorkers.Resolve(SearchWorkers.Automatic, 2, 32 * gib) == 1, "auto reserves one logical CPU");
    Require(SearchWorkers.Resolve(SearchWorkers.Automatic, 8, 0) == 1, "auto handles unavailable memory telemetry");
    Require(SearchWorkers.Resolve(SearchWorkers.Automatic, 8, 4 * gib) == 2, "auto is limited by available memory");
    Require(SearchWorkers.Resolve(SearchWorkers.Automatic, 6, 32 * gib) == 4, "auto rounds down to a supported count");
    Require(SearchWorkers.Resolve(SearchWorkers.Automatic, 8, 8 * gib) == 6, "auto uses six workers with sufficient resources");

    var prepared = Path.Combine(root, "prepared");
    var client = Path.Combine(prepared, "client");
    Directory.CreateDirectory(client);
    File.WriteAllText(Path.Combine(client, "version.dll"), "plugin");
    var packageManifest = Path.Combine(root, "package-manifest");
    File.WriteAllText(packageManifest, "package");
    var receipt = Path.Combine(prepared, "prepared.json");
    PreparedIntegrity.Record(prepared, receipt, packageManifest);
    PreparedIntegrity.Verify(prepared, receipt, packageManifest);
    File.WriteAllText(Path.Combine(client, "new.dll"), "unexpected");
    PreparedIntegrity.Verify(prepared, receipt, packageManifest);
    File.Delete(Path.Combine(client, "new.dll"));
    File.WriteAllText(Path.Combine(client, "version.dll"), "changed");
    Expect<InvalidDataException>(() => PreparedIntegrity.Verify(prepared, receipt, packageManifest));
    File.WriteAllText(Path.Combine(client, "version.dll"), "plugin");
    File.WriteAllText(packageManifest, "updated package");
    Expect<InvalidDataException>(() => PreparedIntegrity.Verify(prepared, receipt, packageManifest));

    var profileState = Path.Combine(prepared, "runtime", "ai", ".runtime");
    Directory.CreateDirectory(Path.Combine(profileState, "server-data"));
    var profileFiles = new[] { "profile.json", "profiles.json", "server-data/gwent.db", "server-data/gwent.db-wal" };
    foreach (var name in profileFiles) File.WriteAllText(Path.Combine(profileState, name), "fixture " + name);

    var versionPackage = Path.Combine(root, "promotion");
    var relativeRuntime = "runtime/ai/dist/session_net.dll";
    var before = ClientStore.SafePath(prepared, relativeRuntime);
    var after = ClientStore.SafePath(versionPackage, relativeRuntime);
    Directory.CreateDirectory(Path.GetDirectoryName(before)!);
    Directory.CreateDirectory(Path.GetDirectoryName(after)!);
    File.WriteAllText(before, "previous networking");
    File.WriteAllText(after, "loopback networking");
    const string relativeProbe = "runtime/ProbeRuntime.py";
    var beforeProbe = ClientStore.SafePath(prepared, relativeProbe);
    var afterProbe = ClientStore.SafePath(versionPackage, relativeProbe);
    File.WriteAllText(beforeProbe, "previous runtime probe");
    File.WriteAllText(afterProbe, "multi-worker runtime probe");
    var reporter = Path.Combine(client, "BsSndRpt.exe");
    File.WriteAllText(reporter, "test crash reporter");
    PreparedIntegrity.Record(prepared, receipt, packageManifest);
    var nextManifest = Path.Combine(versionPackage, "SHA256SUMS");
    File.WriteAllText(nextManifest, $"{Digest(after)}  {relativeRuntime}\n{Digest(afterProbe)}  {relativeProbe}\n");
    RuntimeUpgrade.Apply(prepared, receipt, versionPackage, verifyPackage: false);
    PreparedIntegrity.Verify(prepared, receipt, nextManifest);
    Require(File.ReadAllText(before) == "loopback networking" && File.ReadAllText(beforeProbe) == "multi-worker runtime probe" &&
        !File.Exists(reporter) &&
        File.ReadAllText(Path.Combine(client, "version.dll")) == "plugin" && File.Exists(userFile),
        "migration replaces only compatible runtime components and removes the working crash reporter");
    RuntimeUpgrade.Apply(prepared, receipt, versionPackage, verifyPackage: false);
    Require(RuntimeUpgrade.RestorePrevious(prepared, receipt), "previous components are available");
    PreparedIntegrity.Verify(prepared, receipt, packageManifest);
    Require(File.ReadAllText(before) == "previous networking" && File.ReadAllText(beforeProbe) == "previous runtime probe" &&
        File.Exists(reporter) && File.Exists(userFile),
        "runtime rollback restores original receipt and retains user data");
    File.AppendAllText(nextManifest, $"{Digest(after)}  runtime/unexpected.dll\n");
    Expect<InvalidDataException>(() => RuntimeUpgrade.Apply(prepared, receipt, versionPackage, verifyPackage: false));
    PreparedIntegrity.Verify(prepared, receipt, packageManifest);

    Require(profileFiles.All(name => File.ReadAllText(Path.Combine(profileState, name)) == "fixture " + name),
        "component update and rollback retain the database, WAL and selectors");
    var profileRuntime = new OfflineRuntime(prepared);
    profileRuntime.Remove();
    Directory.CreateDirectory(profileState);
    profileRuntime.RestoreUserState(CancellationToken.None);
    Require(profileFiles.All(name => File.ReadAllText(Path.Combine(profileState, name)) == "fixture " + name),
        "removal and re-preparation preserve all local player data");

    var sha = new string('a', 64);
    byte[] Metadata(bool immutable = true, string owner = "Chartedkey", string? digest = null,
        string tag = "v0.2.0", bool prerelease = false, bool draft = false,
        string asset = "GWENT-Reborn-Windows-x64.zip") =>
        System.Text.Json.JsonSerializer.SerializeToUtf8Bytes(new
        {
            draft, prerelease, immutable, tag_name = tag, body = "Test release notes",
            html_url = $"https://github.com/{owner}/GWENT-Reborn/releases/tag/{tag}",
            assets = new[] { new {
                name = asset, digest = digest ?? ("sha256:" + sha), size = 100L,
                browser_download_url = $"https://github.com/Chartedkey/GWENT-Reborn/releases/download/{tag}/{asset}"
            } }
        });
    var release = ReleaseUpdates.Parse(Metadata(), ReleaseVersion.Parse("0.1.0"));
    Require(release?.Version == ReleaseVersion.Parse("0.2.0") && release.Notes == "Test release notes",
        "trusted GitHub metadata supplies version and changelog");
    Require(ReleaseUpdates.Parse(Metadata(), ReleaseVersion.Parse("0.2.0")) is null, "same version is not offered");
    Require(ReleaseUpdates.Parse(Metadata(tag: "mac-v99.0.0"), ReleaseVersion.Parse("0.1.0")) is null,
        "macOS releases are excluded even when their version is higher");
    Require(ReleaseUpdates.Parse(Metadata(prerelease: true), ReleaseVersion.Parse("0.1.0")) is null &&
        ReleaseUpdates.Parse(Metadata(draft: true), ReleaseVersion.Parse("0.1.0")) is null,
        "Windows updates offer ordinary published releases only");
    Expect<InvalidDataException>(() => ReleaseUpdates.Parse(Metadata(immutable: false), ReleaseVersion.Parse("0.1.0")));
    Expect<InvalidDataException>(() => ReleaseUpdates.Parse(Metadata(owner: "other"), ReleaseVersion.Parse("0.1.0")));
    Expect<InvalidDataException>(() => ReleaseUpdates.Parse(Metadata(digest: "sha256:missing"), ReleaseVersion.Parse("0.1.0")));
    var runningTest = ReleaseVersion.Parse("0.3.3-test.1");
    var nextTest = Metadata(tag: "v0.3.3-test.2", prerelease: true);
    Require(ReleaseUpdates.Parse(nextTest, runningTest) is null, "test builds are hidden by default");
    Require(ReleaseUpdates.Parse(nextTest, runningTest, true)?.Version.TestBuild == 2,
        "an opted-in launcher can advance to the next test build");
    Require(ReleaseUpdates.Parse(Metadata(tag: "v0.3.3-test.10", prerelease: true),
        ReleaseVersion.Parse("0.3.3-test.2"), true)?.Version.TestBuild == 10, "test number compares numerically");
    Require(ReleaseUpdates.Parse(Metadata(tag: "v0.3.3"), runningTest)?.Version == ReleaseVersion.Parse("0.3.3"),
        "final release supersedes tests of its base even with test builds disabled");
    Require(ReleaseUpdates.Parse(nextTest, ReleaseVersion.Parse("0.3.3"), true) is null &&
        ReleaseUpdates.Parse(nextTest, ReleaseVersion.Parse("0.3.4-test.1"), true) is null,
        "no same-base regression or base-version downgrade");
    Require(ReleaseUpdates.Parse(Metadata(tag: "v0.3.3-test.2"), runningTest, true) is null &&
        ReleaseUpdates.Parse(Metadata(tag: "v0.3.3", prerelease: true), runningTest, true) is null &&
        ReleaseUpdates.Parse(Metadata(tag: "v0.3.3-test.02", prerelease: true), runningTest, true) is null &&
        ReleaseUpdates.Parse(Metadata(tag: "mac-v99.0.0-test.2", prerelease: true), runningTest, true) is null,
        "reject incorrect prerelease metadata, suffixes and platform");
    Expect<InvalidDataException>(() => ReleaseUpdates.Parse(
        Metadata(immutable: false, tag: "v0.3.3-test.2", prerelease: true), runningTest, true));
    const string portableAsset = "GWENT-Reborn-Storage-Windows-x64.zip";
    var portableTest = Metadata(tag: "v0.3.3-test.4", prerelease: true, asset: portableAsset);
    var portableRunning = ReleaseVersion.Parse("0.3.3-test.3");
    Require(ReleaseUpdates.Parse(portableTest, portableRunning, true, portable: true)?.Portable == true &&
        ReleaseUpdates.Parse(portableTest, portableRunning, portable: true) is null,
        "portable test updates require opting in");
    Expect<InvalidDataException>(() => ReleaseUpdates.Parse(portableTest, portableRunning, true));
    Expect<InvalidDataException>(() => ReleaseUpdates.Parse(nextTest, runningTest, true, portable: true));
    Require(ReleaseUpdates.Parse(Metadata(tag: "v0.3.3", asset: portableAsset), portableRunning,
        portable: true)?.Version == ReleaseVersion.Parse("0.3.3") &&
        ReleaseUpdates.Parse(Metadata(tag: "mac-v99.0.0", asset: portableAsset), portableRunning,
        portable: true) is null, "portable release filters platform and can supersede a test build");
    Require(ReleaseUpdates.AllowedAssetLocation(new("https://release-assets.githubusercontent.com/package")) &&
        !ReleaseUpdates.AllowedAssetLocation(new("http://release-assets.githubusercontent.com/package")) &&
        !ReleaseUpdates.AllowedAssetLocation(new("https://release-assets.githubusercontent.com.example/package")),
        "only HTTPS GitHub asset redirects accepted");

    var portable = Path.Combine(root, "update.zip");
    using (var zip = ZipFile.Open(portable, ZipArchiveMode.Create))
    {
        var manifest = new System.Text.StringBuilder();
        var bytes = System.Text.Encoding.UTF8.GetBytes("update fixture");
        foreach (var name in new[] { "GWENT-Reborn.exe", "GWENT-Reborn.dll", "Core.dll" })
        {
            using var output = zip.CreateEntry(name).Open();
            output.Write(bytes);
            manifest.AppendLine($"{Convert.ToHexStringLower(SHA256.HashData(bytes))}  {name}");
        }
        using var sums = new StreamWriter(zip.CreateEntry("SHA256SUMS").Open());
        sums.Write(manifest);
    }
    var target = Path.Combine(root, "downloaded");
    Expect<InvalidDataException>(() => ReleaseUpdates.ExtractAsync(portable, target, sha, CancellationToken.None).GetAwaiter().GetResult());
    Require(!Directory.Exists(target), "unverified update is not extracted");
    await ReleaseUpdates.ExtractAsync(portable, target, Digest(portable), CancellationToken.None);
    Require(PackageIntegrity.Verify(target) == 3 && File.Exists(userFile), "verified update is extracted independently");
    ReleaseUpdates.VerifyVersion(target, ReleaseVersion.Parse("0.3.3"));
    Expect<InvalidDataException>(() => ReleaseUpdates.VerifyVersion(target, runningTest));
    File.WriteAllText(Path.Combine(target, "REBORN-VERSION"), "0.3.3-test.2");
    ReleaseUpdates.VerifyVersion(target, ReleaseVersion.Parse("0.3.3-test.2"));
    Expect<InvalidDataException>(() => ReleaseUpdates.VerifyVersion(target, runningTest));
    Expect<InvalidDataException>(() => ReleaseUpdates.ExtractAsync(traversal.Path, Path.Combine(root, "unsafe-update"),
        traversal.Hash, CancellationToken.None).GetAwaiter().GetResult());

    var kept = Path.Combine(root,"existing-components");
    Directory.CreateDirectory(kept);
    var app = new[] { "GWENT-Reborn.exe", "GWENT-Reborn.dll", "Core.dll" };
    var appContents = "future app";
    var unchangedContents = "unchanged runtime";
    File.WriteAllText(Path.Combine(kept,"runtime.txt"),unchangedContents);
    var assetZip = Path.Combine(root,"component-launcher.zip");
    using (var zip = ZipFile.Open(assetZip,ZipArchiveMode.Create))
        foreach (var name in app) WriteEntry(zip,name,appContents);
    var newComponents = new Dictionary<string,ReleaseUpdates.ComponentFile[]>
    {
        ["component-launcher.zip"] = app.Select(name => new ReleaseUpdates.ComponentFile(name,TextDigest(appContents))).ToArray(),
        ["component-runtime.zip"] = [new("runtime.txt",TextDigest(unchangedContents))]
    };
    var expectedSums = string.Join("\n",newComponents.Values.SelectMany(files => files)
        .Select(file => $"{file.Sha256}  {file.Path}")) + "\n";
    var plan = new ReleaseUpdates.ComponentPlan(1,"0.3.1",expectedSums,newComponents);
    var rebuilt = Path.Combine(root,"component-target");
    var fetched = new List<string>();
    Task<string> Fetch(string name) { fetched.Add(name); return Task.FromResult(assetZip); }
    await ReleaseUpdates.AssembleComponents(plan,kept,rebuilt,Fetch,CancellationToken.None);
    Require(fetched.SequenceEqual(["component-launcher.zip"]) && PackageIntegrity.Verify(rebuilt)==4,
        "component updates reuse identical local files and verify verified ZIP outputs");
    using var cancelled = new CancellationTokenSource();
    cancelled.Cancel();
    try
    {
        await ReleaseUpdates.AssembleComponents(plan,kept,Path.Combine(root,"cancelled"),Fetch,cancelled.Token);
        throw new Exception("Expected interrupted update to fail.");
    }
    catch (OperationCanceledException) { }
    Require(File.ReadAllText(Path.Combine(kept,"runtime.txt"))==unchangedContents && File.Exists(userFile),
        "interrupted update leaves current files and local state alone");
    Require(OfflineRuntime.DiagnoseRuntime("Search worker 0 did not start").Contains("ИИ"),
        "worker startup failure has a specific diagnosis");
    Require(OfflineRuntime.DiagnoseRuntime("port is in use").StartsWith("Занят"),
        "occupied port has a specific diagnosis");

    using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(15));
    await LoopbackDiagnostic.CheckAsync(timeout.Token);
    Console.WriteLine("PASS: archive validation, missing/extra/tampered files, recovery, card text projection, runtime migration, updates, removal and loopback TLS.");
}
finally
{
    Directory.Delete(root, true);
}

void Add((string Path, string Hash, string Game) archive) =>
    new ClientStore(Path.Combine(root, "managed")).Import(archive.Path, archive.Hash, archive.Game);

(string Path, string Hash, string Game) Archive(string filename, string content, string? maliciousName = null)
{
    var path = Path.Combine(root, filename);
    var gameFile = Path.Combine(root, "test-input");
    File.WriteAllText(gameFile, content);
    using (var zip = ZipFile.Open(path, ZipArchiveMode.Create))
    {
        zip.CreateEntryFromFile(gameFile, "Gwent.exe");
        var entry = zip.CreateEntry(maliciousName ?? "Gwent_Data/settings");
        using var writer = new StreamWriter(entry.Open());
        writer.Write("data");
    }
    return (path, Digest(path), Digest(gameFile));
}

static string TextDigest(string value) =>
    Convert.ToHexStringLower(SHA256.HashData(System.Text.Encoding.UTF8.GetBytes(value)));

static void WriteEntry(ZipArchive zip, string name, string value)
{
    using var writer = new StreamWriter(zip.CreateEntry(name).Open());
    writer.Write(value);
}

static string ReadEntry(ZipArchive zip, string name)
{
    using var reader = new StreamReader(zip.GetEntry(name)!.Open());
    return reader.ReadToEnd();
}

static string Digest(string path)
{
    using var file = File.OpenRead(path);
    return ClientStore.Hash(file);
}

static void Require(bool condition, string test)
{
    if (!condition) throw new Exception($"Failed: {test}");
}

static void Expect<T>(Action action) where T : Exception
{
    try { action(); }
    catch (T) { return; }
    throw new Exception($"Expected {typeof(T).Name}");
}


sealed class ProgressRecorder : IProgress<PreparationProgress>
{
    public List<PreparationProgress> Updates { get; } = [];
    public void Report(PreparationProgress update) => Updates.Add(update);
}
