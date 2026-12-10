using System.IO.Compression;
using System.Text;
using Microsoft.VisualBasic.FileIO;

namespace Reborn;

public sealed record CardTextOptions(bool Names = true, bool Descriptions = true, bool Terms = true)
{
    public static CardTextOptions English { get; } = new(false, false, false);
    internal bool Enabled => Names || Descriptions || Terms;
}

internal sealed class CardLocalization(string session, string expectedDigest, string? client = null)
{
    internal const string RelativePath = "Gwent_Data/StreamingAssets/data_definitions";
    internal const string OriginalDigest = "52a7a46a7bb076a420008be9b2b95647d59e40239059c56e4549654f13f83e1e";
    private const string English = "Localization/en_us.csv";
    private const string Russian = "Localization/ru_ru.csv";
    private string Original => Path.Combine(session, ".card-text.original");
    private string RecoveryDigest => Original + ".sha256";
    private string Staged => Path.Combine(session, ".card-text.stage");
    private string Definitions => ClientStore.SafePath(client ?? Path.Combine(session, "client"), RelativePath);

    internal void Recover()
    {
        if (File.Exists(Original))
        {
            var digest = File.Exists(RecoveryDigest) ? File.ReadAllText(RecoveryDigest) : expectedDigest;
            VerifyOriginal(Original, digest);
            if (expectedDigest == OriginalDigest) VerifyMechanics(Original);
            if (File.Exists(Definitions) && UnityPatch.Digest(Definitions) == digest)
                File.Delete(Original);
            else
                File.Move(Original, Definitions, overwrite: true);
        }
        File.Delete(Staged);
        File.Delete(Original + ".tmp");
        File.Delete(RecoveryDigest);
        File.Delete(RecoveryDigest + ".tmp");
    }

    internal void Apply(CardTextOptions options)
    {
        if (!options.Enabled) return;
        if (expectedDigest == OriginalDigest) VerifyMechanics(Definitions);
        else VerifyOriginal(Definitions, expectedDigest);
        var sourceDigest = UnityPatch.Digest(Definitions);
        try
        {
            Build(Definitions, Staged, options);
            // Commit the recovery copy before replacing the working archive.
            var pending = Original + ".tmp";
            try
            {
                File.Copy(Definitions, pending, overwrite: false);
                VerifyOriginal(pending, sourceDigest);
                File.WriteAllText(RecoveryDigest + ".tmp",sourceDigest);
                File.Move(RecoveryDigest + ".tmp", RecoveryDigest);
                File.Move(pending, Original);
            }
            finally { File.Delete(pending); }
            File.Move(Staged, Definitions, overwrite: true);
        }
        catch
        {
            Recover();
            throw;
        }
    }

    private static void VerifyOriginal(string path, string digest)
    {
        if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0 ||
            UnityPatch.Digest(path) != digest)
            throw new InvalidDataException("Original card localization container failed SHA-256 verification.");
    }

    private static readonly Dictionary<string, string> Mechanics = new()
    {
        ["Templates.xml"] = "33c487dc6069c531adef05c8e43144186cd447884dffb6aec1ec667e84be6e68",
        ["Abilities.xml"] = "963f3954f5e12d0785ed69fd5d8cb755aef7d9cc2c4c761d3d83a3dc3136788e",
        ["Categories.xml"] = "f6e9240b592f203a094c69eaf558877ebff856c54f7b1f70caa81a8a82839794",
        ["Personalities.xml"] = "b48f650184f60f364dec99aa25186e6beb7f698c5915f5a919d8b94610b10991",
        ["Summations.xml"] = "a39e54f4fb092698cefc43e9df2ba1524c307d3471e09f30a990997423aaf036",
    };

    internal static void VerifyMechanics(string container) => VerifyMechanics(container, Mechanics);

    internal static void VerifyMechanics(string container, IReadOnlyDictionary<string,string> expected)
    {
        using var archive = ZipFile.OpenRead(container);
        foreach (var (name, digest) in expected)
        {
            var entry = archive.Entries.SingleOrDefault(item => item.FullName == name);
            if (entry is null || entry.Length > 10 * 1024 * 1024)
                throw new InvalidDataException($"Missing or invalid gameplay definition: {name}");
            using var stream = entry.Open();
            if (ClientStore.Hash(stream) != digest)
                throw new InvalidDataException($"Gameplay definitions incompatible with Gwent AI: {name}");
        }
    }

    internal static int Verify(string container)
    {
        if (UnityPatch.Digest(container) != OriginalDigest)
            throw new InvalidDataException("Original card localization container failed SHA-256 verification.");
        using var source = ZipFile.OpenRead(container);
        return ReadPair(source).English.Count;
    }

    internal static void Build(string container, string target, CardTextOptions options)
    {
        using var source = ZipFile.OpenRead(container);
        var (english, russian) = ReadPair(source);
        using var destination = ZipFile.Open(target, ZipArchiveMode.Create);
        foreach (var original in source.Entries)
        {
            var entry = destination.CreateEntry(original.FullName, CompressionLevel.Optimal);
            entry.LastWriteTime = original.LastWriteTime;
            entry.ExternalAttributes = original.ExternalAttributes;
            using var output = entry.Open();
            if (original.FullName != English)
            {
                using var input = original.Open();
                input.CopyTo(output);
                continue;
            }

            using var writer = new StreamWriter(output, new UTF8Encoding(false, true)) { NewLine = "\r\n" };
            WriteRow(writer, "source file", "Key", "en_us");
            foreach (var (key, originalText) in english)
            {
                var translated = russian[key];
                var replace = key.Group switch
                {
                    "cards" => options.Names && key.Id.EndsWith("_name", StringComparison.Ordinal),
                    "tooltips" => options.Descriptions,
                    "categories" or "keyword" => options.Terms,
                    _ => false
                };
                WriteRow(writer, key.Group, key.Id, replace && !string.IsNullOrWhiteSpace(translated) ? translated : originalText);
            }
        }
    }

    private static void WriteRow(TextWriter writer, string group, string key, string value) =>
        writer.WriteLine($"\u0022{Escape(group)}\u0022;\u0022{Escape(key)}\u0022;\u0022{Escape(value)}\u0022");

    private static string Escape(string value) => value.Replace("\"", "\"\"");

    private static (Dictionary<(string Group, string Id), string> English,
        Dictionary<(string Group, string Id), string> Russian) ReadPair(ZipArchive source)
    {
        var english = Read(source, English, "en_us");
        var russian = Read(source, Russian, "ru_ru");
        if (!english.Keys.ToHashSet().SetEquals(russian.Keys))
            throw new InvalidDataException("English and Russian localization key sets differ.");
        return (english, russian);
    }

    private static Dictionary<(string Group, string Id), string> Read(ZipArchive zip, string name, string locale)
    {
        var entry = zip.Entries.SingleOrDefault(value => value.FullName == name);
        if (entry is null || entry.Length is <= 0 or > 1024 * 1024)
            throw new InvalidDataException($"Missing or invalid localization CSV: {name}");
        using var input = entry.Open();
        using var csv = new TextFieldParser(input, new UTF8Encoding(false, true));
        csv.SetDelimiters(";");
        csv.TrimWhiteSpace = false;
        if (csv.ReadFields() is not ["source file", "Key", var header] || header != locale)
            throw new InvalidDataException($"Unexpected localization header: {name}");
        var result = new Dictionary<(string, string), string>();
        var seenKeys = new HashSet<string>(StringComparer.Ordinal);
        while (!csv.EndOfData)
        {
            if (csv.ReadFields() is not [var group, var key, var value] || !seenKeys.Add(key))
                throw new InvalidDataException($"Malformed or duplicate localization key: {name}");
            result.Add((group, key), value);
        }
        return result;
    }
}
