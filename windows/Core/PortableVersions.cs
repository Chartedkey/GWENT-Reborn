using System.Text;

namespace Reborn;

public sealed class PortableVersions(PortableStorage storage)
{
    internal sealed record Entry(ReleaseVersion Version, string Digest);
    internal sealed record Selection(Entry Active, Entry? Previous);

    private string Pointer => storage.PathFor("Core/active-version");

    private string Folder(ReleaseVersion version) => storage.PathFor($"Core/Windows/{version}");
    private static bool IsDigest(string value) => value.Length == 64 && value.All(Uri.IsHexDigit);

    internal Selection Read()
    {
        if (new FileInfo(Pointer).Length > 256)
            throw new InvalidDataException("Invalid portable version pointer.");
        var lines = File.ReadAllLines(Pointer, Encoding.ASCII);
        if (lines.Length is not (2 or 4) || !IsDigest(lines[1]) || (lines.Length == 4 && !IsDigest(lines[3])))
            throw new InvalidDataException("Invalid portable version pointer.");
        var active = new Entry(ReleaseVersion.Parse(lines[0]), lines[1]);
        var previous = lines.Length == 4 ? new Entry(ReleaseVersion.Parse(lines[2]), lines[3]) : null;
        if (active.Version == previous?.Version)
            throw new InvalidDataException("Active and rollback versions must be different.");
        return new(active, previous);
    }

    public void VerifyActive(string folder, ReleaseVersion installed)
    {
        var entry = Read().Active;
        if (entry.Version != installed ||
            !Path.TrimEndingDirectorySeparator(folder).Equals(Folder(installed), StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("Start the selected version through GWENT Reborn.exe in the portable folder.");
        Verify(entry);
    }

    public void Recover(ReleaseVersion caller)
    {
        using var session = storage.Lock("session");
        var selection = Read();
        if (selection.Previous is not { } previous || previous.Version != caller)
            throw new InvalidDataException("A verified previous program version is not available.");
        Verify(previous);
        Write(new(previous, selection.Active));
    }

    public bool CanRollback => Read().Previous is not null;

    public void Rollback(ReleaseVersion installed)
    {
        using var session = storage.Lock("session");
        var selection = RequireCurrent(installed);
        var previous = selection.Previous ?? throw new InvalidOperationException("No previous program version is available.");
        Verify(previous);
        Write(new(previous, selection.Active));
    }

    public async Task InstallAsync(ReleaseUpdates.Release release, ReleaseVersion installed,
        CancellationToken token, IProgress<ReleaseUpdates.Progress>? progress = null)
    {
        if (!release.Portable) throw new InvalidDataException("This release uses the legacy layout.");
        using var session = storage.Lock("session");
        var selection = RequireCurrent(installed);
        storage.RequireSpace(release.Size + 2L * 1024 * 1024 * 1024);
        var candidate = await ReleaseUpdates.DownloadAsync(release, storage.PathFor("Updates/Staging"),
            token, Folder(installed), progress, storage.PathFor("Updates/Packages")).ConfigureAwait(false);
        await ActivateAsync(candidate, release.Version, selection, token).ConfigureAwait(false);
    }

    public async Task InstallLocalAsync(string source, string digest, ReleaseVersion installed,
        CancellationToken token)
    {
        if (!IsDigest(digest)) throw new InvalidDataException("Enter the SHA-256 published with the CI artifact.");
        using var session = storage.Lock("session");
        var selection = RequireCurrent(installed);
        var stage = storage.PathFor($"Updates/Staging/local-{Guid.NewGuid():N}");
        storage.RequireSpace(2L * 1024 * 1024 * 1024);
        Directory.CreateDirectory(stage);
        try
        {
            var candidate = Path.Combine(stage, "package");
            if (Path.GetExtension(source).Equals(".json", StringComparison.OrdinalIgnoreCase))
            {
                if (new FileInfo(source).Length > 4 * 1024 * 1024)
                    throw new InvalidDataException("Component manifest too large.");
                var bytes = await File.ReadAllBytesAsync(source, token).ConfigureAwait(false);
                var actual = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(bytes));
                if (!actual.Equals(digest, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("Local update manifest SHA-256 mismatch.");
                var plan = ReleaseUpdates.ParseComponents(bytes);
                await ReleaseUpdates.AssembleComponents(plan, Folder(installed), candidate, name =>
                    Task.FromResult(Path.Combine(Path.GetDirectoryName(Path.GetFullPath(source))!, name)),
                    token).ConfigureAwait(false);
            }
            else
                await ReleaseUpdates.ExtractAsync(source, candidate, digest, token).ConfigureAwait(false);
            var version = ReleaseVersion.Parse(File.ReadAllText(Path.Combine(candidate, "REBORN-VERSION")).Trim());
            await ActivateAsync(candidate, version, selection, token).ConfigureAwait(false);
        }
        finally { Directory.Delete(stage, recursive: true); }
    }

    private Selection RequireCurrent(ReleaseVersion installed)
    {
        var selection = Read();
        if (selection.Active.Version != installed)
            throw new InvalidOperationException("Restart the launcher to use the selected version.");
        return selection;
    }

    private async Task ActivateAsync(string candidate, ReleaseVersion version, Selection selection, CancellationToken token)
    {
        if (version.CompareTo(selection.Active.Version) <= 0)
            throw new InvalidDataException("The update must be newer than the running version.");
        var digest = UnityPatch.Digest(Path.Combine(candidate, "SHA256SUMS"));
        var entry = new Entry(version, digest);
        Verify(entry, candidate);
        var ready = storage.PathFor("Integrity/Prepared/Windows.json");
        if (File.Exists(ready))
        {
            RuntimeUpgrade.Recover(storage.Root, ready, storage);
            RuntimeUpgrade.CheckPortableCompatibility(
                Path.Combine(Folder(selection.Active.Version), "SHA256SUMS"), Path.Combine(candidate, "SHA256SUMS"));
        }
        if (OperatingSystem.IsWindows())
        {
            var start = new System.Diagnostics.ProcessStartInfo(Path.Combine(candidate, "GWENT-Reborn.exe"))
                { UseShellExecute = false, WorkingDirectory = candidate };
            start.ArgumentList.Add("--verify-storage-candidate");
            start.ArgumentList.Add(version.ToString());
            using var time = CancellationTokenSource.CreateLinkedTokenSource(token);
            time.CancelAfter(TimeSpan.FromMinutes(2));
            using var probe = System.Diagnostics.Process.Start(start) ??
                throw new IOException("Unable to start update validation.");
            try { await probe.WaitForExitAsync(time.Token).ConfigureAwait(false); }
            finally
            {
                if (!probe.HasExited)
                {
                    probe.Kill(entireProcessTree: true);
                    await probe.WaitForExitAsync().ConfigureAwait(false);
                }
            }
            if (probe.ExitCode != 0) throw new InvalidDataException("The update executable failed validation.");
        }
        token.ThrowIfCancellationRequested();
        var target = Folder(version);
        if (Directory.Exists(target)) Verify(entry);
        else Directory.Move(candidate, target);
        // Publishing the pointer is the sole commit point. An unused candidate is safe to retry.
        Write(new(entry, selection.Active));
    }

    private void Verify(Entry entry, string? folder = null)
    {
        folder ??= Folder(entry.Version);
        var manifest = ClientStore.SafePath(folder, "SHA256SUMS");
        if (!entry.Digest.Equals(UnityPatch.Digest(manifest), StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("The selected program manifest failed SHA-256 verification.");
        if (!File.Exists(Path.Combine(folder, "REBORN-VERSION")))
            throw new InvalidDataException("The portable version identity is missing.");
        if (File.ReadAllText(Path.Combine(folder, "REBORN-STORAGE-LAYOUT")).Trim() != "2")
            throw new InvalidDataException("This update does not support the portable layout.");
        ReleaseUpdates.VerifyVersion(folder, entry.Version);
        PackageIntegrity.Verify(folder);
    }

    private void Write(Selection selection)
    {
        var text = $"{selection.Active.Version}\n{selection.Active.Digest}\n";
        if (selection.Previous is { } previous) text += $"{previous.Version}\n{previous.Digest}\n";
        storage.WriteAtomic("Core/active-version", text);
    }
}
