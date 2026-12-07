using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.IO.Compression;
using Reborn;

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

if (args is ["--connected-network-test"])
{
    Require(OperatingSystem.IsWindows() && System.Net.NetworkInformation.NetworkInterface.GetIsNetworkAvailable(),
        "runner is connected");
    var interfaces = OfflineNetwork.ReadInterfaces();
    Require(interfaces.Any(row => row is (24, 1, 1)), "native interface table has an operational loopback");
    Require(interfaces.Any(row => row.Type != 24 && row.Admin == 1 && row.Oper == 1),
        "native interface table has active outbound capability");
    Require(!OfflineNetwork.OnlyLoopback(interfaces), "native network gate rejected the connected Windows runner");
    Console.WriteLine("PASS: native Windows adapter check blocks a connected runner.");
    return;
}

var root = Path.Combine(Path.GetTempPath(), "reborn-tests-" + Guid.NewGuid().ToString("N"));
Directory.CreateDirectory(root);
try
{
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
    Expect<IOException>(() => Add(first));
    Require(File.ReadAllText(Path.Combine(store.Current, "Gwent.exe")) == "replacement", "failed reimport preserves client");
    store.Restore();
    Require(File.ReadAllText(Path.Combine(store.Current, "Gwent.exe")) == "original", "restore previous client");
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
    Require(launch.Environment["GWENT_AI_DEAL"] == "mirror", "Mirror maps to upstream deal");
    Require(launch.ArgumentList.Contains("--smoke") && Path.IsPathFullyQualified(launch.FileName), "offline process arguments");

    Require(OfflineNetwork.OnlyLoopback([(24, 1, 1), (6, 2, 2)]), "disabled Ethernet is permitted");
    Require(!OfflineNetwork.OnlyLoopback([(24, 1, 1), (6, 1, 2)]), "unplugged cable alone is blocked");
    Require(!OfflineNetwork.OnlyLoopback([(24, 1, 1), (6, 2, 1)]), "changing interfaces are blocked");
    Require(!OfflineNetwork.OnlyLoopback([(6, 2, 2)]), "missing loopback is blocked");
    var play = OfflineRuntime.SessionArguments(windowed: true);
    Require(play.SequenceEqual(new[] { "run", "--workers", "1", "--windowed" }), "play starts a worker and a windowed game");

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
    Expect<InvalidDataException>(() => PreparedIntegrity.Verify(prepared, receipt, packageManifest));
    File.Delete(Path.Combine(client, "new.dll"));
    File.WriteAllText(Path.Combine(client, "version.dll"), "changed");
    Expect<InvalidDataException>(() => PreparedIntegrity.Verify(prepared, receipt, packageManifest));
    File.WriteAllText(Path.Combine(client, "version.dll"), "plugin");
    File.WriteAllText(packageManifest, "updated package");
    Expect<InvalidDataException>(() => PreparedIntegrity.Verify(prepared, receipt, packageManifest));

    using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(15));
    await LoopbackDiagnostic.CheckAsync(timeout.Token);
    Console.WriteLine("PASS: archive validation, missing/extra/tampered files, recovery, removal and loopback TLS.");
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
