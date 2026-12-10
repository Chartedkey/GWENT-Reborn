import contextlib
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
    return {"draft": False, "prerelease": "-test." in tag, "immutable": True, "tag_name": tag,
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

    def test_test_build_order_and_filtering(self):
        files = list(self.source.iterdir())
        records = [asset_release(tag, files) for tag in
                   ("mac-v0.1.8-test.2", "mac-v0.1.8-test.10", "mac-v0.1.8-test.01", "v99.0.0-test.2")]
        records += [asset_release("mac-v9.0.0-test.1", files) | {"prerelease": False},
                    asset_release("mac-v9.0.0", files) | {"prerelease": True},
                    asset_release("mac-v9.0.0-test.1", files) | {"immutable": False}]
        def feed(path):
            return records[0] if path.startswith("/releases/tags/") else records
        with patch.object(updates, "api", side_effect=feed), patch.object(updates, "verified_build", return_value=True):
            self.assertIsNone(updates.find_release("mac-v0.1.8-test.1"))
            self.assertEqual(updates.find_release("mac-v0.1.8-test.1", allow_tests=True)[0], "mac-v0.1.8-test.10")
            self.assertIsNone(updates.find_release("mac-v0.1.8", allow_tests=True))
            self.assertIsNone(updates.find_release("mac-v0.1.8-test.1", "mac-v0.1.8-test.2"))
            records.append(asset_release("mac-v0.1.8", files))
            self.assertEqual(updates.find_release("mac-v0.1.8-test.10")[0], "mac-v0.1.8")
            self.assertEqual(updates.find_release("mac-v0.1.8-test.10", allow_tests=True)[0], "mac-v0.1.8")

    def test_update_check_respects_exclusive_game_lock(self):
        @contextlib.contextmanager
        def occupied(_):
            raise ValueError("A game session holds this workspace")
            yield
        argv = ["updates", "--root", str(self.root), "--app", str(self.app), "--tag", "mac-v0.1.0", "check"]
        with patch.object(sys, "argv", argv), patch.object(updates.prototype, "exclusive", occupied), \
                patch.object(updates, "find_release") as check, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as failure:
                updates.main()
            self.assertEqual(failure.exception.code, 1)
            check.assert_not_called()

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
            start = temp / "mac-test-update-base"
            updates.extract_zip(start / updates.APP_ASSET, root, {updates.APP_NAME})
            current = root / updates.APP_NAME
            updates.active_support(root).mkdir()
            updates.extract_zip(start / updates.RUNTIME_ASSET, updates.active_support(root),
                                {updates.RUNTIME_NAME, updates.RUNTIME_NAME + ".sha256"})
            data = {
                "gwent-ai/.runtime/profile.json": b"active profile",
                "gwent-ai/.runtime/profiles.json": b"known profiles",
                "gwent-ai/.runtime/server-data/gwent.db": b"profiles, collections, decks",
                "gwent-ai/data/human-games/profiles/42/match.json": b"match history",
                "gwent-ai/.local/wine-dxmt-0.81/before": b"existing Wine runtime",
                "gwent-ai/.runtime/wine/user.reg": b"DXVK Unity Screenmanager preferences",
                "gwent-ai/.runtime/wine-dxmt/user.reg": b"DXMT Unity Screenmanager preferences",
                "client/Gwent_Data/resources.assets": b"existing client assets",
            }
            for name, value in data.items():
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(value)

            def assert_tag(tag):
                self.assertEqual(updates.read_bundle(current)["RebornReleaseTag"], tag)
                executable = current / "Contents/MacOS/GWENT Reborn"
                self.assertEqual(subprocess.check_output([executable, "--reborn-ci-version"],
                                                         text=True).strip(), "macOS · " + tag[5:])
                for name, value in data.items():
                    self.assertEqual((root / name).read_bytes(), value)

            def install_fixture(before, tag, directory, allow_tests):
                paths = [directory / name for name in (updates.MANIFEST, updates.APP_ASSET, updates.RUNTIME_ASSET)]
                release = asset_release(tag, paths)

                def github_api(path):
                    if path == f"/releases/tags/{tag}":
                        return release
                    raise AssertionError("Unexpected GitHub endpoint: " + path)

                def open_asset(url):
                    return (directory / url.rsplit("/", 1)[-1]).open("rb")

                with patch.object(updates, "api", side_effect=github_api), \
                        patch.object(updates, "verified_build", return_value=True), \
                        patch.object(updates, "open_https", side_effect=open_asset) as fetch:
                    updates.install(root, current, before, tag, allow_tests)
                    self.assertEqual(fetch.call_count, 2)
                assert_tag(tag)

            first, second, final = "mac-v0.1.8-test.2", "mac-v0.1.8-test.3", "mac-v0.1.8"
            assert_tag(first)
            install_fixture(first, second, temp / "mac-0a-3-next", True)
            updates.Transaction(root).undo()
            assert_tag(first)
            install_fixture(first, second, temp / "mac-0a-3-next", True)
            install_fixture(second, final, temp / "mac-final-update", False)
            updates.Transaction(root).undo()
            assert_tag(second)

    def test_single_install_directory(self):
        package = Path(os.environ["REBORN_TEST_BUILT_APPS"]) / "mac-0a-3-next/GWENT-Reborn-macOS-0.1.8-test.3.zip"
        with tempfile.TemporaryDirectory(prefix="Установка из Finder ") as work:
            root = Path(work)
            updates.extract_zip(package, root, {"GWENT Reborn"})
            self.assertEqual([directory.name for directory in root.iterdir()], ["GWENT Reborn"])
            install = root / "GWENT Reborn"
            self.assertEqual({entry.name for entry in install.iterdir()},
                             {updates.APP_NAME, updates.APP_ASSET, updates.RUNTIME_ASSET, updates.MANIFEST, "SHA256SUMS"})
            app = install / updates.APP_NAME
            info = updates.read_bundle(app)
            self.assertEqual(info["CFBundleShortVersionString"], "0.1.8")
            self.assertEqual(info["RebornReleaseTag"], "mac-v0.1.8-test.3")
            executable = app / "Contents/MacOS/GWENT Reborn"
            subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", app], check=True)
            self.assertEqual(subprocess.check_output([executable, "--reborn-ci-version"],
                                                     text=True).strip(), "macOS · 0.1.8-test.3")
            subprocess.run(["/usr/bin/shasum", "-a", "256", "-c", "SHA256SUMS"],
                           cwd=install, check=True)


if __name__ == "__main__":
    unittest.main()
