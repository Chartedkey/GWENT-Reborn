"""Check both signed update packages, including interruption and relocation."""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

source, target = map(lambda value: Path(value).resolve(), sys.argv[1:3])
resources = source / "install/GWENT Reborn/GWENT Reborn.app/Contents/Resources"
sys.path[:0] = [str(resources / "mac"), str(resources / "mac/app")]
import portable
import portable_updates as update
import prototype
import updates as legacy


def main():
    before, after = sys.argv[3:] or ("mac-v0.1.8-test.5", "mac-v0.1.8-test.6")
    assets = []
    for name in (update.MANIFEST, update.COMPONENT, update.FULL):
        asset = target / name
        assets.append({"name": name, "state": "uploaded", "size": asset.stat().st_size,
                       "digest": "sha256:" + prototype.digest(asset),
                       "browser_download_url": f"{legacy.WEB}/releases/download/{after}/{name}"})
    metadata = {"tag_name": after, "prerelease": True, "draft": False, "immutable": True,
                "html_url": f"{legacy.WEB}/releases/tag/{after}", "assets": assets}
    assert legacy.release_assets(metadata, True) is None
    assert update.assets(metadata, False) is None
    assert update.assets(metadata | {"immutable": False}, True) is None
    assert update.assets(metadata | {"tag_name": "v0.1.8-test.6"}, True) is None
    release = (after, update.assets(metadata, True))
    received = []

    def download(asset, destination):
        name = asset[0].rsplit("/", 1)[-1]
        received.append(name)
        shutil.copyfile(target / name, destination)

    with tempfile.TemporaryDirectory(prefix="Обновление C2 ") as scratch:
        root = Path(scratch).resolve() / "GWENT Reborn"
        shutil.copytree(source / "install/GWENT Reborn", root, symlinks=True)
        storage = portable.Storage(root)
        storage.initialize()
        versions = update.Versions(storage)
        prepared = {
            "Game/Client/fixture": b"client", "Integrity/Prepared/macOS.json": b"receipt",
            "Original/Archives/input": b"original", "Dependencies/Archives/dependency": b"dependency",
            "Runtime/macOS/Prefixes/DXVK/user.reg": b"dxvk",
            "Runtime/macOS/Prefixes/DXMT/user.reg": b"dxmt",
            "Profiles/ServerData/progress": b"profile progress", "Settings/Launcher.json": b"{}",
        }
        for file, value in prepared.items():
            dest = storage.path(file)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(value)
        real_exchange = legacy.Transaction.exchange
        with patch.object(legacy, "download", side_effect=download):
            versions.install(release, full=True)
            assert received == [update.MANIFEST, update.FULL], received
            assert update.identity(versions.app, versions.app)["tag"] == after
            versions.rollback()
            assert update.identity(versions.app, versions.app)["tag"] == before
            received.clear()
            versions.install(release)
            assert received == [update.COMPONENT], received
            assert update.identity(versions.app, versions.app)["tag"] == after
            with patch.object(legacy.Transaction, "exchange", side_effect=OSError("interrupted")):
                interrupted(versions.rollback)
        moved = root.with_name("Перенос приложения")
        root.rename(moved)
        storage = portable.Storage(moved)
        versions = update.Versions(storage)
        assert versions.recover()
        assert update.identity(versions.app, versions.app)["tag"] == before

        def exchange_then_interrupt(first, second):
            real_exchange(first, second)
            raise OSError("interrupted after exchange")

        with patch.object(legacy.Transaction, "exchange", side_effect=exchange_then_interrupt):
            interrupted(versions.rollback)
        assert versions.recover()
        assert update.identity(versions.app, versions.app)["tag"] == after
        assert {file: storage.path(file).read_bytes() for file in prepared} == prepared
        subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", versions.app], check=True)
        print("PASS: signed full and component updates, repeated rollback, moved root recovery before and after exchange, preserved user and runtime paths")


def interrupted(action):
    try:
        action()
    except OSError as error:
        assert str(error).startswith("interrupted"), error
    else:
        raise AssertionError("Expected an interrupted exchange")


if __name__ == "__main__":
    main()
