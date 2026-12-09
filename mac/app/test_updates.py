import hashlib
import io
import json
import os
import stat
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import updates


def sha(data):
    return hashlib.sha256(data).hexdigest()


def asset_release(tag, paths):
    assets = []
    for path in paths:
        assets.append({"name": path.name, "digest": "sha256:" + updates.prototype.digest(path),
                       "size": path.stat().st_size,
                       "browser_download_url": f"{updates.WEB}/releases/download/{tag}/{path.name}"})
    return {"draft": False, "immutable": True, "tag_name": tag,
            "html_url": f"{updates.WEB}/releases/tag/{tag}", "assets": assets}


def make_runtime(folder, data):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / updates.RUNTIME_NAME).write_bytes(data)
    (folder / (updates.RUNTIME_NAME + ".sha256")).write_text(sha(data) + "\n")


class UpdatesTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.profile = self.root / "gwent-ai/.runtime/server-data/gwent.db"
        self.profile.parent.mkdir(parents=True)
        self.profile.write_bytes(b"profiles, collections and decks")
        self.history = self.root / "gwent-ai/data/human-games/match.json"
        self.history.parent.mkdir(parents=True)
        self.history.write_bytes(b"history")
        self.settings = self.root / "settings.json"
        self.settings.write_bytes(b"settings")
        self.app = self.root / "installed" / updates.APP_NAME
        self.app.mkdir(parents=True)
        (self.app / "marker").write_text("0.1.0")
        self.source = self.root / "release"
        self.source.mkdir()
        for name in (updates.MANIFEST, updates.APP_ASSET, updates.RUNTIME_ASSET):
            (self.source / name).write_bytes(b"metadata payload")

    def assert_user_data(self):
        self.assertEqual(self.profile.read_bytes(), b"profiles, collections and decks")
        self.assertEqual(self.history.read_bytes(), b"history")
        self.assertEqual(self.settings.read_bytes(), b"settings")

    def test_windows_higher_version_is_ignored(self):
        files = list(self.source.iterdir())
        records = [asset_release("v99.0.0", files), asset_release("mac-v0.1.1", files)]
        with patch.object(updates, "api", return_value=records), patch.object(updates, "verified_build", return_value=True) as build:
            self.assertEqual(updates.find_release("mac-v0.1.0")[0], "mac-v0.1.1")
            build.assert_called_once_with("mac-v0.1.1")
        with patch.object(updates, "api", return_value=records[:1]), patch.object(updates, "verified_build") as build:
            self.assertIsNone(updates.find_release("mac-v0.1.0"))
            build.assert_not_called()

    def test_reject_mutable_and_foreign_origin(self):
        release = asset_release("mac-v0.1.1", list(self.source.iterdir()))
        self.assertIsNotNone(updates.release_assets(release))
        self.assertIsNone(updates.release_assets(release | {"immutable": False}))
        release["assets"][0]["browser_download_url"] = "https://example.com/archive"
        self.assertIsNone(updates.release_assets(release))

    def test_digest_and_zip_path_checks(self):
        with patch.object(updates, "open_https", return_value=io.BytesIO(b"wrong")):
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                updates.download(("https://github.com/x", sha(b"right"), 5), self.root / "bad")
        package = self.root / "escape.zip"
        with zipfile.ZipFile(package, "w") as archive:
            archive.writestr(updates.APP_NAME + "/../escape", b"no")
        with self.assertRaises(ValueError):
            updates.extract_zip(package, self.root / "extract", {updates.APP_NAME})
        self.assertFalse((self.root / "escape").exists())

    def test_extract_bundle_links_through_parent_alias(self):
        real = self.root / "private"
        real.mkdir()
        alias = self.root / "alias"
        alias.symlink_to(real, target_is_directory=True)
        package = self.root / "signed-layout.zip"
        link = zipfile.ZipInfo(updates.APP_NAME + "/python3")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        with zipfile.ZipFile(package, "w") as archive:
            archive.writestr(updates.APP_NAME + "/python3.12", b"interpreter")
            archive.writestr(link, "python3.12")
        updates.extract_zip(package, alias, {updates.APP_NAME})
        self.assertEqual((real / updates.APP_NAME / "python3").read_bytes(), b"interpreter")

    def stage_release(self, runtime_data, platform=updates.PLATFORM):
        app = self.source / updates.APP_ASSET
        runtime = self.source / updates.RUNTIME_ASSET
        with zipfile.ZipFile(app, "w") as archive:
            archive.writestr(updates.APP_NAME + "/marker", b"0.1.1")
        with zipfile.ZipFile(runtime, "w") as archive:
            archive.writestr(updates.RUNTIME_NAME, runtime_data)
            archive.writestr(updates.RUNTIME_NAME + ".sha256", sha(runtime_data))
        data = {"schema": 1, "tag": "mac-v0.1.1", "platform": platform, "min_macos": "15.0",
                "client_sha256": updates.prototype.ARCHIVE,
                "launcher_sha256": updates.prototype.digest(app),
                "runtime_asset_sha256": updates.prototype.digest(runtime),
                "runtime_sha256": sha(runtime_data)}
        (self.source / updates.MANIFEST).write_text(json.dumps(data))
        return asset_release("mac-v0.1.1", list(self.source.iterdir()))

    def install_fixture(self, release):
        files = list(self.source.iterdir())
        fetched = []

        def open_asset(url):
            name = url.rsplit("/", 1)[-1]
            fetched.append(name)
            return next(path for path in files if path.name == name).open("rb")

        with patch.object(updates, "find_release", return_value=("mac-v0.1.1", updates.release_assets(release))), \
                patch.object(updates, "open_https", side_effect=open_asset), patch.object(updates, "check_app"):
            updates.install(self.root, self.app, "mac-v0.1.0", "mac-v0.1.1")
        return fetched

    def test_versions_preserve_data_and_skip_unchanged_runtime(self):
        make_runtime(updates.active_support(self.root), b"same")
        fetched = self.install_fixture(self.stage_release(b"same"))
        self.assertEqual(fetched, [updates.MANIFEST, updates.APP_ASSET])
        self.assertEqual((self.app / "marker").read_text(), "0.1.1")
        self.assert_user_data()
        updates.Transaction(self.root).undo()
        self.assertEqual((self.app / "marker").read_text(), "0.1.0")
        self.assert_user_data()

    def test_changed_runtime_updates_and_rolls_back(self):
        make_runtime(updates.active_support(self.root), b"old")
        fetched = self.install_fixture(self.stage_release(b"new"))
        self.assertIn(updates.RUNTIME_ASSET, fetched)
        self.assertEqual(updates.runtime_hash(updates.active_support(self.root)), sha(b"new"))
        updates.Transaction(self.root).undo()
        self.assertEqual(updates.runtime_hash(updates.active_support(self.root)), sha(b"old"))
        self.assert_user_data()

    def test_wrong_platform_manifest_rejected_before_switch(self):
        with self.assertRaises(ValueError):
            self.install_fixture(self.stage_release(b"new", "windows-x64"))
        self.assertEqual((self.app / "marker").read_text(), "0.1.0")
        self.assert_user_data()

    def test_failed_runtime_check_recovers_previous_files(self):
        old = updates.active_support(self.root)
        staged = self.root / "staged"
        make_runtime(old, b"old")
        make_runtime(staged, b"new")
        app = self.root / "candidate"
        app.mkdir()
        tx = updates.Transaction(self.root)
        tx.add(old, staged, self.root / "old-runtime")
        tx.add(self.app, app, self.root / "old-app", exchange=True)

        def fail():
            raise ValueError("smoke failed")

        with self.assertRaisesRegex(ValueError, "smoke failed"):
            tx.apply(fail)
        self.assertEqual(updates.runtime_hash(old), sha(b"old"))
        self.assertEqual((self.app / "marker").read_text(), "0.1.0")
        self.assertFalse(tx.pending.exists())
        self.assert_user_data()


@unittest.skipUnless(os.environ.get("REBORN_TEST_BUILT_APPS"), "requires signed CI bundles")
class BuiltAppTests(unittest.TestCase):
    def test_real_bundles_update_and_rollback(self):
        temp = Path(os.environ["REBORN_TEST_BUILT_APPS"])
        with tempfile.TemporaryDirectory(prefix="Проверка обновления ") as work:
            root = Path(work).resolve()
            start, next_dir = temp / "mac-0a-3", temp / "mac-0a-3-next"
            updates.extract_zip(start / updates.APP_ASSET, root, {updates.APP_NAME})
            current = root / updates.APP_NAME
            updates.active_support(root).mkdir()
            updates.extract_zip(start / updates.RUNTIME_ASSET, updates.active_support(root),
                                {updates.RUNTIME_NAME, updates.RUNTIME_NAME + ".sha256"})
            data = root / "player-records"
            data.mkdir()
            for name in ("gwent.db", "match.json", "settings.plist"):
                (data / name).write_text(name)
            profile_state = root / "gwent-ai/.runtime"
            (profile_state / "server-data").mkdir(parents=True)
            profile_files = ["profile.json", "profiles.json", "server-data/gwent.db"]
            for name in profile_files:
                (profile_state / name).write_bytes(name.encode())
            installed_wine = root / "gwent-ai/.local/wine-dxmt-0.81"
            installed_wine.mkdir(parents=True)
            server = installed_wine / "wineserver-before-update"
            server.write_bytes(b"existing Wine runtime")
            old_module = current / "Contents/Resources/mac/app/updates.py"
            # Load the updater shipped in the actual 0.1.7 bundle before
            # executing the production digest, install and rollback paths.
            subprocess.run([sys.executable, "-B", "-c", """
from pathlib import Path
import json
import sys
from unittest.mock import patch
old_module, root, current, release_path = map(Path, sys.argv[1:])
sys.path.insert(0, str(old_module.parent))
import updates
tag = "mac-v0.1.8"
release = json.loads(release_path.read_text())
assets = updates.release_assets(release)
assert assets is not None
def open_asset(url):
    return (release_path.parent / url.rsplit("/", 1)[-1]).open("rb")
def github_api(path):
    if path == "/releases?per_page=100":
        return [release]
    if path == "/releases/tags/" + tag:
        return release
    raise AssertionError("Unexpected GitHub endpoint: " + path)
with patch.object(updates, "api", side_effect=github_api), \
     patch.object(updates, "verified_build", return_value=True), \
     patch.object(updates, "open_https", side_effect=open_asset) as fetch:
    assert updates.find_release("mac-v0.1.7")[0] == tag
    updates.install(root, current, "mac-v0.1.7", tag)
    assert fetch.call_count == 2  # unchanged runtime was not downloaded
""", str(old_module), str(root), str(current), str(self.metadata(next_dir))], check=True)
            executable = current / "Contents/MacOS/GWENT Reborn"
            self.assertEqual(subprocess.check_output([executable, "--reborn-ci-version"],
                                                     text=True).strip(), "macOS · 0.1.8")
            self.assertEqual(server.read_bytes(), b"existing Wine runtime")
            for name in profile_files:
                self.assertEqual((profile_state / name).read_bytes(), name.encode())
            updates.Transaction(root).undo()
            for name in profile_files:
                self.assertEqual((profile_state / name).read_bytes(), name.encode())
            self.assertEqual(updates.read_bundle(current)["CFBundleShortVersionString"], "0.1.7")
            self.assertEqual(server.read_bytes(), b"existing Wine runtime")
            for name in ("gwent.db", "match.json", "settings.plist"):
                self.assertEqual((data / name).read_text(), name)

    def metadata(self, directory):
        paths = [directory / name for name in (updates.MANIFEST, updates.APP_ASSET, updates.RUNTIME_ASSET)]
        path = directory / "fixture-release.json"
        path.write_text(json.dumps(asset_release("mac-v0.1.8", paths)))
        return path

    def test_single_install_directory(self):
        package = Path(os.environ["REBORN_TEST_BUILT_APPS"]) / "mac-0a-3-next/GWENT-Reborn-macOS-0.1.8.zip"
        with tempfile.TemporaryDirectory(prefix="Установка из Finder ") as work:
            root = Path(work)
            updates.extract_zip(package, root, {"GWENT Reborn"})
            self.assertEqual([directory.name for directory in root.iterdir()], ["GWENT Reborn"])
            install = root / "GWENT Reborn"
            self.assertEqual({entry.name for entry in install.iterdir()},
                             {updates.APP_NAME, updates.APP_ASSET, updates.RUNTIME_ASSET, updates.MANIFEST, "SHA256SUMS"})
            app = install / updates.APP_NAME
            self.assertEqual(updates.read_bundle(app)["CFBundleShortVersionString"], "0.1.8")
            executable = app / "Contents/MacOS/GWENT Reborn"
            subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", app], check=True)
            self.assertEqual(subprocess.check_output([executable, "--reborn-ci-version"],
                                                     text=True).strip(), "macOS · 0.1.8")
            subprocess.run(["/usr/bin/shasum", "-a", "256", "-c", "SHA256SUMS"],
                           cwd=install, check=True)


if __name__ == "__main__":
    unittest.main()
