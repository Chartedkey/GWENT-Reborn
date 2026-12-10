"""Updates for the portable macOS layout using the existing release verifier."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import uuid

import updates as upstream
import portable

MANIFEST = "GWENT-Reborn-macOS-Storage-update.json"
COMPONENT = "GWENT-Reborn-macOS-Storage-arm64-app.zip"
FULL = "GWENT-Reborn-macOS-Storage-arm64.zip"
WORKFLOW = "reborn-mac-storage-c2.yml"
APP = upstream.APP_NAME
SUPPORT = Path("Contents/Resources/mac/support")
STATE = "Updates/State/macOS.json"


def assets(release, allow_tests):
    names = {MANIFEST: upstream.MANIFEST, COMPONENT: upstream.APP_ASSET, FULL: upstream.RUNTIME_ASSET}
    normalized = []
    tag = release.get("tag_name")
    for item in release.get("assets", []):
        name = item.get("name")
        if name in names:
            url = f"{upstream.WEB}/releases/download/{tag}/{name}"
            if item.get("browser_download_url") != url or item.get("state") != "uploaded":
                return None
            normalized.append(item | {"name": names[name],
                                      "browser_download_url": f"{upstream.WEB}/releases/download/{tag}/{names[name]}"})
    verified = upstream.release_assets(release | {"assets": normalized}, allow_tests)
    if verified is None:
        return None
    return {name: (f"{upstream.WEB}/releases/download/{tag}/{name}", *verified[alias][1:])
            for name, alias in names.items()}


def find_release(installed, allow_tests=False, requested=None):
    current = upstream.version(installed)
    if current is None or (requested is not None and upstream.version(requested) is None):
        raise ValueError("Invalid macOS release version.")
    if requested:
        releases = [upstream.api("/releases/tags/" + requested)]
    else:
        releases = []
        for page in range(1, 11):
            batch = upstream.api(f"/releases?per_page=30&page={page}")
            releases.extend(batch)
            if len(batch) < 30:
                break
    candidates = []
    for item in releases:
        tag = item.get("tag_name")
        target = upstream.version(tag)
        if target and target > current and (requested is None or requested == tag):
            if files := assets(item, allow_tests):
                candidates.append((target, tag, files))
    for _, tag, files in sorted(candidates, reverse=True):
        sha = upstream.api("/commits/" + tag).get("sha")
        if not isinstance(sha, str) or not re.fullmatch("[0-9a-f]{40}", sha):
            continue
        page = upstream.api(f"/actions/workflows/{WORKFLOW}/runs?status=success&per_page=5&head_sha={sha}")
        if any(run.get("head_sha") == sha and run.get("conclusion") == "success"
               for run in page.get("workflow_runs", [])):
            return tag, files
    return None


def verify_app(app, current, tag):
    upstream.check_app(app, current, tag)
    if upstream.read_bundle(app).get("RebornStorageLayout") != 1:
        raise ValueError("Пакет предназначен для другой схемы хранения.")


def identity(app, current):
    tag = upstream.read_bundle(app).get("RebornReleaseTag")
    if upstream.version(tag) is None:
        raise ValueError("Неизвестный тег подписанного приложения.")
    verify_app(app, current, tag)
    details = subprocess.run(["/usr/bin/codesign", "-dv", "--verbose=4", str(app)],
                             capture_output=True, text=True, check=True).stderr
    match = re.search(r"^CDHash=([0-9a-f]{40})$", details, re.M)
    if not match:
        raise ValueError("Подпись приложения не содержит CDHash.")
    return {"tag": tag, "cdhash": match.group(1)}


class Versions:
    def __init__(self, storage):
        self.storage = storage
        self.app = storage.path(APP)
        self.state = storage.path(STATE)

    def slot(self, key):
        if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key):
            raise ValueError("Invalid update backup slot.")
        return self.storage.path(f"Backups/Versions/macOS/{key}/{APP}")

    def read(self):
        if not self.state.exists():
            return {}
        if self.state.stat().st_size > 8192:
            raise ValueError("Invalid update journal.")
        return json.loads(self.state.read_text())

    def recover(self):
        state = self.read()
        transaction = state.get("pending")
        if not transaction:
            return False
        previous = transaction["from"]
        selected = transaction["to"]
        backup = self.slot(transaction["slot"])
        active = identity(self.app, self.app)
        other = identity(backup, self.app)
        if active == previous and other == selected:
            upstream.Transaction.exchange(self.app, backup)
        elif active != selected or other != previous:
            raise ValueError("Подпись или версия в незавершённом обновлении изменилась.")
        self.storage.write_json(self.state, {"previous": {"slot": transaction["slot"], "identity": previous}})
        return True

    def switch(self, key, expected=None):
        backup = self.slot(key)
        active = identity(self.app, self.app)
        candidate = identity(backup, self.app)
        if expected is not None and candidate != expected:
            raise ValueError("Предыдущая копия программы изменилась.")
        if self.app.stat().st_dev != backup.stat().st_dev:
            raise ValueError("Приложение и резерв должны быть на одном томе.")
        self.storage.write_json(self.state, {"pending": {"slot": key, "from": active, "to": candidate}})
        self.recover()

    def rollback(self):
        self.recover()
        previous = self.read().get("previous")
        if not previous:
            raise ValueError("Предыдущая версия приложения отсутствует.")
        self.switch(previous["slot"], previous["identity"])

    def install(self, release, full=False):
        self.recover()
        tag, files = release
        current = identity(self.app, self.app)
        if upstream.version(tag) <= upstream.version(current["tag"]):
            raise ValueError("Для установки требуется более новая версия.")
        with tempfile.TemporaryDirectory(prefix="update-", dir=self.storage.path("Updates/Staging")) as directory:
            stage = Path(directory)
            def fetch(name):
                expected = files[name]
                saved = self.storage.path(f"Updates/Packages/{expected[1]}-{name}")
                if not saved.exists():
                    pending = stage / name
                    upstream.download(expected, pending)
                    pending.replace(saved)
                self.storage.verify(saved, expected[1], expected[2])
                return saved

            manifest = json.loads(fetch(MANIFEST).read_text())
            validate_manifest(manifest, tag, files)
            runtime = upstream.runtime_hash(self.app / SUPPORT)
            if runtime != manifest["runtime_sha256"]:
                raise ValueError("Обновление требует другой версии игрового окружения.")
            if full:
                candidate = extract_full(fetch(FULL), stage)
            else:
                try:
                    unpacked = stage / "component"
                    unpacked.mkdir()
                    upstream.extract_zip(fetch(COMPONENT), unpacked, {APP})
                    candidate = unpacked / APP
                    subprocess.run(["/usr/bin/ditto", str(self.app / SUPPORT), str(candidate / SUPPORT)], check=True)
                    verify_app(candidate, self.app, tag)
                except (OSError, ValueError, subprocess.SubprocessError, upstream.zipfile.BadZipFile):
                    candidate = extract_full(fetch(FULL), stage)
            if upstream.runtime_hash(candidate / SUPPORT) != runtime:
                raise ValueError("Контрольная сумма игрового окружения изменилась.")
            verify_app(candidate, self.app, tag)
            key = uuid.uuid4().hex
            backup = self.slot(key)
            backup.parent.mkdir(mode=0o700, parents=True)
            candidate.rename(backup)
            self.switch(key)


def extract_full(archive, stage):
    root = stage / "full"
    root.mkdir()
    upstream.extract_zip(archive, root, {"GWENT Reborn"})
    installation = root / "GWENT Reborn"
    if {item.name for item in installation.iterdir()} != {APP, "Core"}:
        raise ValueError("Неожиданные файлы в установочном ZIP.")
    if json.loads((installation / "Core/macOS/layout.json").read_text()) != portable.LAYOUT:
        raise ValueError("Несовместимая структура установки.")
    return installation / APP


def validate_manifest(value, tag, files):
    if (value.get("schema") != 1 or value.get("layout") != 1 or value.get("platform") != upstream.PLATFORM
            or value.get("min_macos") != "15.0" or value.get("tag") != tag
            or value.get("client_sha256") != upstream.prototype.ARCHIVE
            or value.get("component_sha256") != files[COMPONENT][1] or value.get("full_sha256") != files[FULL][1]
            or not isinstance(value.get("runtime_sha256"), str) or not upstream.SHA.fullmatch(value["runtime_sha256"])):
        raise ValueError("Манифест обновления несовместим с установленной версией.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--test-builds", action="store_true")
    parser.add_argument("command", choices=["check", "recover", "install", "rollback"])
    parser.add_argument("release", nargs="?")
    args = parser.parse_args()
    storage = portable.Storage(args.root)
    try:
        versions = Versions(storage)
        if args.command == "check":
            current = upstream.read_bundle(versions.app)["RebornReleaseTag"]
            if current != args.tag or versions.read().get("pending"):
                print("REBORN_RESTART")
                return
            result = find_release(current, args.test_builds)
            print("REBORN_UPDATE=" + (result[0] if result else ""))
            return
        with storage.exclusive():
            versions.recover()
            current = upstream.read_bundle(versions.app)["RebornReleaseTag"]
            if current != args.tag:
                print("REBORN_RESTART")
                return
            if args.command == "install":
                release = find_release(current, args.test_builds, args.release)
                if release is None:
                    raise ValueError("Подтверждённое обновление недоступно.")
                versions.install(release)
            elif args.command == "rollback":
                versions.rollback()
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Ошибка. {error}\n")


if __name__ == "__main__":
    main()
