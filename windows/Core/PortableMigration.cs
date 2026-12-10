using System.Diagnostics;
using System.Text.Json;

namespace Reborn;

public sealed class PortableMigration(PortableStorage storage, string legacyRoot)
{
    internal const string Journal = "Updates/State/legacy-import.json";
    private const string Declined = "Settings/LegacyImportDeclined";
    private string Session => Legacy("offline-session");
    private sealed record FileRecord(string Path, string Hash);
    private sealed record Import(Guid Id, FileRecord[] Files, bool Complete);

    public static string DefaultRoot => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "GWENT-Reborn");

    public bool CanOffer => File.Exists(storage.PathFor(Journal)) ? !Read().Complete :
        !File.Exists(storage.PathFor(Declined)) && Directory.Exists(Session);

    public void ContinueClean()
    {
        using var session = storage.Lock("session");
        if (File.Exists(storage.PathFor(Journal)))
        {
            using var legacy = AcquireLegacy();
            var state = Read();
            if (state.Complete || Directory.Exists(Backup(state.Id)) || !Directory.Exists(Session))
                throw new InvalidOperationException("Resume the pending import before using this installation.");
            File.Move(storage.PathFor(Journal), storage.PathFor($"Backups/Imports/{state.Id:N}/cancelled.json"));
        }
        storage.WriteAtomic(Declined, "declined\n");
    }

    internal IDisposable? AcquireAuthority()
    {
        if (!File.Exists(storage.PathFor(Journal))) return null;
        var state = Read();
        if (!state.Complete)
            throw new InvalidOperationException("Resume the pending legacy profile import before starting the game.");
        var gate = AcquireLegacy();
        try { VerifyGuard(state); return gate; }
        catch { gate.Dispose(); throw; }
    }

    public async Task ImportAsync(string package, CancellationToken token)
    {
        using var session = storage.Lock("session");
        using var legacy = AcquireLegacy();
        Import state;
        if (File.Exists(storage.PathFor(Journal)))
        {
            state = Read();
            if (state.Complete) { VerifyGuard(state); return; }
        }
        else
        {
            var id = Guid.NewGuid();
            var stage = Stage(id);
            if (Directory.Exists(storage.PathFor("Game/Client")) ||
                ClientStore.Enumerate(storage.PathFor("Profiles")).Any() ||
                Directory.Exists(storage.PathFor("Backups/ClientUserData")))
                throw new InvalidOperationException("For an import, open a fresh portable installation before preparing the client or creating profiles.");
            var files = Snapshot().ToArray();
            if (!files.Any(file => file.Item2 == "Profiles/ServerData/gwent.db"))
                throw new InvalidDataException("No live legacy SQLite profile database was found. Older backups require a separate recovery.");
            if (files.Select(file => file.Item2).Distinct(StringComparer.OrdinalIgnoreCase).Count() != files.Length)
                throw new InvalidDataException("More than one legacy file maps to the same destination.");
            storage.RequireSpace(checked(files.Sum(file => new FileInfo(file.Item1).Length) * 2));
            Directory.CreateDirectory(stage);
            var records = new List<FileRecord>();
            foreach (var (source, relative) in files)
            {
                token.ThrowIfCancellationRequested();
                var target = ClientStore.SafePath(stage, relative);
                Directory.CreateDirectory(Path.GetDirectoryName(target)!);
                File.Copy(source, target);
                var hash = UnityPatch.Digest(target);
                if (UnityPatch.Digest(source) != hash)
                    throw new InvalidDataException($"Legacy data changed during snapshot: {relative}");
                records.Add(new(relative, hash));
            }
            // Validate on a disposable working copy so SQLite can replay WAL without touching the snapshot.
            await ValidateDatabase(package, stage, token).ConfigureAwait(false);
            state = new(id, records.ToArray(), false);
            token.ThrowIfCancellationRequested();
            Write(state);
        }

        // All normal legacy game/prepare/delete paths use offline-session.lock.
        // A crash before this point has no authority change. A crash afterward
        // leaves this installation blocked until this exact transaction resumes.
        var backup = Backup(state.Id);
        if (!Directory.Exists(backup))
        {
            if (!Directory.Exists(Session)) throw new IOException("The legacy session directory disappeared.");
            foreach (var (source, relative) in Snapshot())
            {
                var record = state.Files.SingleOrDefault(item =>
                    item.Path.Equals(relative, StringComparison.OrdinalIgnoreCase));
                if (record is null || UnityPatch.Digest(source) != record.Hash)
                    throw new InvalidDataException($"Legacy data changed before switchover: {relative}");
            }
            var count = Snapshot().Count();
            if (count != state.Files.Length)
                throw new InvalidDataException("The legacy snapshot changed before switchover.");
            Directory.Move(Session, backup);
        }
        if (!File.Exists(Session))
        {
            var pending = Legacy($".storage-import-{state.Id:N}.tmp");
            using (var stream = new FileStream(pending, FileMode.Create, FileAccess.Write, FileShare.None))
            {
                stream.Write(System.Text.Encoding.ASCII.GetBytes(Guard(state.Id)));
                stream.Flush(flushToDisk: true);
            }
            File.Move(pending, Session);
        }
        VerifyGuard(state);

        var snapshot = Stage(state.Id);
        foreach (var record in state.Files)
        {
            var source = ClientStore.SafePath(snapshot, record.Path);
            var target = storage.PathFor(record.Path);
            if (UnityPatch.Digest(source) != record.Hash)
                throw new InvalidDataException($"Imported snapshot changed: {record.Path}");
            if (File.Exists(target))
            {
                if (UnityPatch.Digest(target) == record.Hash) continue;
                if (record.Path != "Settings/Launcher.json")
                    throw new InvalidDataException($"Existing portable data conflicts with the import: {record.Path}");
                var prior = storage.PathFor($"Backups/Imports/{state.Id:N}/launcher-before-import.json");
                if (!File.Exists(prior)) File.Copy(target, prior);
            }
            Directory.CreateDirectory(Path.GetDirectoryName(target)!);
            var stagedFile = storage.PathFor(record.Path + ".storage-import.tmp");
            File.Copy(source, stagedFile, overwrite: true);
            File.Move(stagedFile, target, overwrite: true);
        }
        Write(state with { Complete = true });
    }

    private IEnumerable<(string, string)> Snapshot()
    {
        foreach (var (source, dest) in new[]
        {
            ("offline-session/runtime/ai/.runtime/server-data", "Profiles/ServerData"),
            ("offline-session/client/UserData", "Backups/ClientUserData"),
            ("userdata/human-games/profiles", "Profiles/History/ByProfile")
        })
        {
            var directory = Legacy(source);
            if (!Directory.Exists(directory)) continue;
            foreach (var file in ClientStore.Enumerate(directory))
            {
                var name = Path.GetRelativePath(directory, file).Replace('\\', '/');
                if (dest == "Backups/ClientUserData" &&
                    name.StartsWith("GwentAI/cards/", StringComparison.OrdinalIgnoreCase)) continue;
                yield return (file, dest + "/" + name);
            }
        }
        foreach (var name in new[] { "profile.json", "profiles.json" })
        {
            var path = Legacy("offline-session/runtime/ai/.runtime/" + name);
            if (File.Exists(path)) yield return (path, "Profiles/" + name);
        }
        foreach (var (from, to) in new[]
        {
            ("preferences.json", "Settings/Launcher.json"),
            ("offline-session/runtime/ai/.runtime/settings/env", "Settings/AI/Windows/env")
        })
        {
            var path = Legacy(from);
            if (File.Exists(path)) yield return (path, to);
        }
        var history = Legacy("userdata/human-games");
        if (Directory.Exists(history))
            foreach (var file in Directory.EnumerateFiles(history, "*.json"))
                yield return (Legacy("userdata/human-games/" + Path.GetFileName(file)),
                    "Profiles/History/Legacy/" + Path.GetFileName(file));
    }

    private async Task ValidateDatabase(string package, string stage, CancellationToken token)
    {
        var runtime = Path.Combine(package, "runtime");
        var info = OfflineRuntime.StartInfo(runtime, Path.Combine(package, "tools", "VerifyMigration.py"),
            [stage], 0, 0, storage.PathFor("Profiles/History"));
        info.Environment["TEMP"] = storage.PathFor("Cache/Staging");
        info.Environment["TMP"] = info.Environment["TEMP"];
        using var process = Process.Start(info) ?? throw new IOException("Unable to validate the SQLite snapshot.");
        var stderr = process.StandardError.ReadToEndAsync();
        try { await process.WaitForExitAsync(token).ConfigureAwait(false); }
        finally
        {
            if (!process.HasExited)
            {
                process.Kill(entireProcessTree: true);
                await process.WaitForExitAsync().ConfigureAwait(false);
            }
        }
        if (process.ExitCode != 0) throw new InvalidDataException("Legacy SQLite validation failed. " + await stderr);
    }

    private FileStream AcquireLegacy()
    {
        if (!Directory.Exists(legacyRoot)) throw new IOException("The legacy profile source is unavailable.");
        return new FileStream(Legacy("offline-session.lock"), FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
    }

    private void VerifyGuard(Import state)
    {
        if (!Directory.Exists(Backup(state.Id)) || !File.Exists(Session) ||
            new FileInfo(Session).Length > 80 || File.ReadAllText(Session) != Guard(state.Id))
            throw new InvalidDataException("The legacy installation is not blocked. Portable access to imported profiles is suspended.");
    }

    private string Legacy(string relative) => new PortableStorage(legacyRoot).PathFor(relative);
    private string Backup(Guid id) => Legacy($".storage-import-{id:N}");
    private string Stage(Guid id) => storage.PathFor($"Backups/Imports/{id:N}/snapshot");
    private static string Guard(Guid id) => $"GWENT Reborn profile import {id:N}\n";

    private Import Read()
    {
        var path = storage.PathFor(Journal);
        if (new FileInfo(path).Length > 16 * 1024 * 1024)
            throw new InvalidDataException("Invalid legacy profile import journal.");
        var state = JsonSerializer.Deserialize<Import>(File.ReadAllText(path));
        if (state is null || state.Id == Guid.Empty || state.Files is null ||
            !state.Files.Any(item => item.Path == "Profiles/ServerData/gwent.db") ||
            state.Files.Any(item => item.Hash.Length != 64 || !item.Hash.All(Uri.IsHexDigit) ||
                !(item.Path is "Profiles/profile.json" or "Profiles/profiles.json" or "Settings/Launcher.json"
                    or "Settings/AI/Windows/env" ||
                  item.Path.StartsWith("Profiles/ServerData/", StringComparison.Ordinal) ||
                  item.Path.StartsWith("Profiles/History/", StringComparison.Ordinal) ||
                  item.Path.StartsWith("Backups/ClientUserData/", StringComparison.Ordinal))) ||
            state.Files.Select(item => item.Path).Distinct(StringComparer.OrdinalIgnoreCase).Count() != state.Files.Length)
            throw new InvalidDataException("Invalid legacy profile import journal.");
        return state;
    }

    private void Write(Import state) => storage.WriteAtomic(Journal, JsonSerializer.Serialize(state));
}
