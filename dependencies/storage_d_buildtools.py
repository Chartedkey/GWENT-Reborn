"""Preserve the 19 missing Storage D.1 archives from the three immutable mirrors."""
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import urllib.request
from zipfile import ZIP_STORED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from dependency_archive import HTTPSOnly, archive_file, registry, save, verified


REGISTRY = ROOT / "dependencies" / "registry.json"
REGISTRY_SHA = "e76df8b0568d96af5c8c684328ba1836aaeb4a82c10e192d2c70f41a98559a43"
BASE = "https://github.com/Chartedkey/GWENT-Reborn/releases/download/"
API = "https://api.github.com/repos/Chartedkey/GWENT-Reborn/releases/tags/"
NAME = "GWENT-Reborn-Storage-D-BuildTools.zip"
IDS = {
    "nuget-microsoft.netcore.app.runtime.win-x64",
    "nuget-microsoft.windowsdesktop.app.runtime.win-x64",
    "nuget-microsoft.windowsdesktop.app.ref",
    "nuget-microsoft.netcore.app.host.win-x64",
    "mono-source", "nginx-source", "openssl-source", "pcre2-source",
    "mac-support-prebuilt", "dotnet-sdk-macos", "dxmt-source",
    "action-checkout-d23441a48e516b6c34aea4fa41551a30e30af803",
    "action-checkout-11d5960a326750d5838078e36cf38b85af677262",
    "action-setup-dotnet-0f4a354dd5547a28c70b7853dbd95d5b67886e73",
    "action-setup-dotnet-26b0ec14cb23fa6904739307f278c14f94c95bf1",
    "action-upload-artifact-b7c566a772e6b6bfb58ed0dc250532a479d7789f",
    "action-upload-artifact-cf430e030ddbb5b0abf93d22962f4752f3646cd9",
    "action-upload-artifact-v4", "action-setup-python-v5",
}
MIRRORS = {group: f"deps-{group}-v1" for group in ("common", "macos", "windows")}
SOURCES = {
    "dependencies/registry.json", "dependencies/STORAGE-D-ARCHIVE.md",
    "dependencies/STORAGE-D-BUILDTOOLS.md", "dependencies/storage_d_export.py",
    "dependencies/storage_d_buildtools.py", "tools/dependency_archive.py",
    "tools/archive_source.py", "tools/audit_preservation.py",
}
HEADERS = {"User-Agent": "GWENT-Reborn-Storage-D.1"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def selection():
    require(digest(REGISTRY) == REGISTRY_SHA, "Registry does not match commit 83d24fe")
    records = [item for item in registry(REGISTRY) if item["id"] in IDS]
    require({item["id"] for item in records} == IDS, "Missing requested component")
    require(Counter(item["group"] for item in records) == {"windows": 4, "macos": 7, "common": 8},
            "Unexpected platform counts")
    require(sum(item["size_bytes"] for item in records) == 782475223, "Unexpected input size")
    return records


def verify_mirrors(records, opener):
    headers = HEADERS | {"Accept": "application/vnd.github+json"}
    if token := os.environ.get("GH_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    for group, tag in MIRRORS.items():
        with opener.open(urllib.request.Request(API + tag, headers=headers), timeout=30) as response:
            release = json.load(response)
        require(release["tag_name"] == tag and release["immutable"] and not release["draft"],
                f"Expected an immutable published release: {tag}")
        assets = {asset["name"]: asset for asset in release["assets"]}
        for item in (entry for entry in records if entry["group"] == group):
            asset = assets[item["file"]]
            url = BASE + tag + "/" + item["file"]
            require(item["purpose"] in {"build", "source"} and item["status"] == "published_verified",
                    f"Unexpected registry classification: {item['file']}")
            require(item["target_url"] == url == asset["browser_download_url"]
                    and asset["size"] == item["size_bytes"] and asset["digest"] == "sha256:" + item["sha256"]
                    and asset["state"] == "uploaded", f"Mirror pin mismatch: {item['file']}")


def package(output):
    records = selection()
    opener = urllib.request.build_opener(HTTPSOnly())
    verify_mirrors(records, opener)
    with tempfile.TemporaryDirectory(dir=output) as temp:
        temp = Path(temp)
        archive = temp / "input" / "GWENT Reborn Archive"
        for item in records:
            dest = archive_file(archive, item)
            request = urllib.request.Request(item["target_url"], headers=HEADERS)
            with opener.open(request, timeout=90) as response:
                save(response, dest, item["size_bytes"], item["sha256"])
        for name in sorted(SOURCES):
            dest = archive / "Registry" / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, dest)
        manifest = archive / "Registry" / "SHA256SUMS"
        paths = {path.relative_to(archive).as_posix(): (path.stat().st_size, digest(path))
                 for path in sorted(archive.rglob("*")) if path.is_file()}
        manifest.write_text("".join(f"{sha}  {name}\n" for name, (_, sha) in paths.items()), encoding="utf-8")
        paths[manifest.relative_to(archive).as_posix()] = (manifest.stat().st_size, digest(manifest))

        bundle = temp / NAME
        prefix = archive.name + "/"
        with ZipFile(bundle, "x", ZIP_STORED) as target:
            for name in sorted(paths):
                target.write(archive / name, prefix + name)
        extracted = temp / "extracted"
        with ZipFile(bundle) as target:
            require(sorted(target.namelist()) == sorted(prefix + name for name in paths),
                    "Unexpected, missing or duplicate ZIP members")
            target.extractall(extracted)
        unpacked = extracted / archive.name
        for name, (size, sha) in paths.items():
            require(verified(unpacked / name, size, sha), f"ZIP verification failed: {name}")
        for item in records:
            path = archive_file(unpacked, item)
            require(verified(path, item["size_bytes"], item["sha256"]), f"Registry pin mismatch after extraction: {path}")
            print(f"PASS {path.relative_to(unpacked)}  {item['size_bytes']}  {item['sha256']}", flush=True)

        print(f"Verified {len(records)} files, {sum(item['size_bytes'] for item in records)} bytes")
        final = output / NAME
        require(not final.exists(), f"Output exists: {final}")
        bundle.rename(final)
        size, sha = final.stat().st_size, digest(final)
        print(f"{NAME} | {size} bytes | SHA-256 {sha}")
        if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
            with Path(summary).open("a", encoding="utf-8") as file:
                file.write(f"`{NAME}` · **{size} bytes** · SHA-256 `{sha}`\n\n")
                file.write("| File | Bytes | SHA-256 | Verified after extraction |\n|---|---:|---|---|\n")
                for item in records:
                    file.write(f"| `{item['file']}` | {item['size_bytes']} | `{item['sha256']}` | PASS |\n")


if __name__ == "__main__":
    package(Path(sys.argv[1]).resolve(strict=True))
