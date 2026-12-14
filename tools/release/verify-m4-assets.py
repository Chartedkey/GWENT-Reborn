"""Verify the frozen M4.1.B release files against their manifests."""
import hashlib
import json
from pathlib import Path, PurePosixPath
import sys
from zipfile import ZipFile


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checksums(path):
    return {name: digest for digest, name in
            (line.split("  ", 1) for line in path.read_text("ascii").splitlines())}


def signed_windows_package(root, tag):
    manifest_name = "REBORN-STORAGE-UPDATE.json"
    full_name = "GWENT-Reborn-Storage-Windows-x64.zip"
    manifest = json.loads((root / manifest_name).read_bytes())
    sums = {name: digest for digest, name in
            (line.split("  ", 1) for line in manifest["sums"].splitlines())}
    assert manifest["version"] == tag.removeprefix("v")
    assert manifest["schema"] == 1
    assert set(root.iterdir()) == {root / name for name in
                                   {*manifest["components"], manifest_name, full_name, "UPDATE-SHA256SUMS"}}
    covered = set()
    with ZipFile(root / full_name) as full:
        assert len(full.namelist()) == len(sums) + 1 and set(full.namelist()) == sums.keys() | {"SHA256SUMS"}
        assert full.read("SHA256SUMS") == manifest["sums"].encode("ascii")
        for asset, files in manifest["components"].items():
            assert PurePosixPath(asset).name == asset and asset.startswith("component-") and asset.endswith(".zip")
            with ZipFile(root / asset) as component:
                assert len(component.namelist()) == len(files)
                assert set(component.namelist()) == {file["path"] for file in files}
                for file in files:
                    name = file["path"]
                    assert name not in covered
                    for archive in (component, full):
                        with archive.open(name) as stream:
                            assert hashlib.file_digest(stream, "sha256").hexdigest() == sums[name] == file["sha256"]
                    covered.add(name)
    assert covered == sums.keys()
    print(f"Verified {len(covered)} Windows files in {len(manifest['components'])} components.")


def mac_package(root, tag, published):
    names = {
        "component_sha256": "GWENT-Reborn-macOS-Storage-arm64-app.zip",
        "full_sha256": "GWENT-Reborn-macOS-Storage-arm64.zip",
    }
    manifest_name = "GWENT-Reborn-macOS-Storage-update.json"
    manifest = json.loads((root / manifest_name).read_bytes())
    assert (manifest["tag"], manifest["schema"], manifest["layout"], manifest["platform"]) == (tag, 1, 1, "macos-arm64")
    assert set(published) == {*names.values(), manifest_name}
    for key, name in names.items():
        assert manifest[key] == published[name]
        with ZipFile(root / name) as archive:
            assert archive.testzip() is None
            expected_root = "GWENT Reborn" if key == "full_sha256" else "GWENT Reborn.app"
            assert {PurePosixPath(path).parts[0] for path in archive.namelist()} == {expected_root}
    print("Verified both macOS ZIPs and their update manifest.")


root, tag = Path(sys.argv[1]), sys.argv[2]
is_mac = tag.startswith("mac-v")
sum_name = "SHA256SUMS" if is_mac else "UPDATE-SHA256SUMS"
published = checksums(root / sum_name)
assert {p.name for p in root.iterdir()} == {*published, sum_name}
for name, digest in published.items():
    assert PurePosixPath(name).name == name
    assert sha(root / name) == digest
if is_mac:
    mac_package(root, tag, published)
else:
    signed_windows_package(root, tag)
