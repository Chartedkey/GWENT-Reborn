using System.Text.Json;
using Reborn;

static byte[] Metadata(string tag, string asset) => JsonSerializer.SerializeToUtf8Bytes(new
{
    draft = false, prerelease = false, immutable = true, tag_name = tag, body = "",
    html_url = $"https://github.com/Chartedkey/GWENT-Reborn/releases/tag/{tag}",
    assets = new[] { new {
        name = asset, digest = "sha256:" + new string('a', 64), size = 100L,
        browser_download_url = $"https://github.com/Chartedkey/GWENT-Reborn/releases/download/{tag}/{asset}"
    } }
});

var installed = new Version(0, 3, 1);
const string WindowsAsset = "GWENT-Reborn-Windows-x64.zip";
const string MacAsset = "GWENT-Reborn-macOS-arm64-app.zip";
if (ReleaseUpdates.Parse(Metadata("v0.3.2", WindowsAsset), installed)?.Version != new Version(0, 3, 2))
    throw new Exception("Windows 0.3.1 rejected an eligible Windows update.");

foreach (var (tag, asset) in new[] { ("mac-v99.0.0", MacAsset), ("mac-v99.0.0", WindowsAsset), ("v99.0.0", MacAsset) })
{
    try
    {
        if (ReleaseUpdates.Parse(Metadata(tag, asset), installed) is null)
            continue;
    }
    catch (InvalidDataException)
    {
        continue;
    }
    throw new Exception($"Windows 0.3.1 accepted the incompatible update {tag}/{asset}.");
}

Console.WriteLine("PASS: Windows 0.3.1 parser accepts Windows only, including against newer macOS tags.");
