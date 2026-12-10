"""macOS Release updater. Keeps application binaries and profile data separate."""
import argparse
import contextlib
import ctypes
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
import unicodedata
import zipfile

MAC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MAC))
import card_text
import launch_options
import prototype
import support

REPOSITORY = "Chartedkey/GWENT-Reborn"
API = f"https://api.github.com/repos/{REPOSITORY}"
WEB = f"https://github.com/{REPOSITORY}"
APP_NAME = "GWENT Reborn.app"
BUNDLE_ID = "com.chartedkey.gwent-reborn"
PLATFORM = "macos-arm64"
MANIFEST = "GWENT-Reborn-macOS-update.json"
APP_ASSET = "GWENT-Reborn-macOS-arm64-app.zip"
RUNTIME_ASSET = "GWENT-Reborn-macOS-runtime-arm64.zip"
WORKFLOW = "reborn-mac-0a-3.yml"
MAX_ASSET = 512 * 1024**2
TAG = re.compile(r"mac-v(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})(?:-test\.([1-9][0-9]{0,8}))?")
SHA = re.compile("[0-9a-f]{64}")
RUNTIME_NAME = "runtime.tar.xz"


def version(tag):
    match = TAG.fullmatch(tag) if isinstance(tag, str) else None
    if match is None:
        return None
    major, minor, patch, test = match.groups()
    return int(major), int(minor), int(patch), test is None, int(test or 0)


class ReleaseRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlsplit(newurl)
        if (parsed.scheme != "https" or parsed.netloc not in
                ("release-assets.githubusercontent.com", "objects.githubusercontent.com",
                 "github-releases.githubusercontent.com")):
            raise ValueError("Недопустимый адрес перенаправления GitHub.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


HTTP = urllib.request.build_opener(ReleaseRedirects())
HEADERS = {"User-Agent": "GWENT-Reborn-macOS", "Accept": "application/vnd.github+json"}


def open_https(url):
    return HTTP.open(urllib.request.Request(url, headers=HEADERS), timeout=12)


def api(suffix):
    with open_https(API + suffix) as stream:
        return json.loads(stream.read(4 * 1024**2))


def release_assets(release, allow_tests=False):
    tag = release.get("tag_name")
    target = version(tag)
    if (target is None or release.get("draft") is not False or
            release.get("prerelease") is not (not target[3]) or (not target[3] and not allow_tests) or
            release.get("immutable") is not True or release.get("html_url") != f"{WEB}/releases/tag/{tag}"):
        return None
    files = {}
    for entry in release.get("assets", []):
        name = entry.get("name")
        if name not in (MANIFEST, APP_ASSET, RUNTIME_ASSET):
            continue
        url = f"{WEB}/releases/download/{tag}/{name}"
        digest, size = entry.get("digest"), entry.get("size")
        if (name in files or entry.get("browser_download_url") != url or
                not isinstance(digest, str) or not re.fullmatch("sha256:[0-9a-f]{64}", digest) or
                type(size) is not int or not 0 < size <= (65536 if name == MANIFEST else MAX_ASSET)):
            return None
        files[name] = (url, digest[7:], size)
    return files if set(files) == {MANIFEST, APP_ASSET, RUNTIME_ASSET} else None


def verified_build(tag):
    commit = api("/commits/" + tag).get("sha")
    if not isinstance(commit, str) or not re.fullmatch("[0-9a-f]{40}", commit):
        return False
    runs = api(f"/actions/workflows/{WORKFLOW}/runs?status=success&per_page=5&head_sha={commit}")
    return any(run.get("head_sha") == commit and run.get("conclusion") == "success"
               for run in runs.get("workflow_runs", []))


def find_release(current, requested=None, allow_tests=False):
    installed = version(current)
    if installed is None:
        raise ValueError("Неизвестная версия установленного приложения.")
    if requested is not None and version(requested) is None:
        raise ValueError("Неверный тег macOS.")
    if requested:
        items = [api("/releases/tags/" + requested)]
    else:
        items = []
        for page in range(1, 11):
            batch = api(f"/releases?per_page=30&page={page}")
            items.extend(batch)
            if len(batch) < 30:
                break
    candidates = []
    for item in items:
        tag = item.get("tag_name")
        target = version(tag)
        assets = release_assets(item, allow_tests) if target is not None and target > installed else None
        if assets and (requested is None or tag == requested):
            candidates.append((target, tag, assets))
    for _, tag, assets in sorted(candidates, key=lambda row: row[0], reverse=True):
        if verified_build(tag):
            return tag, assets
    return None


def download(asset, target):
    url, digest, size = asset
    written = 0
    check = hashlib.sha256()
    with open_https(url) as stream, target.open("xb") as output:
        for chunk in iter(lambda: stream.read(1024**2), b""):
            written += len(chunk)
            if written > size:
                raise ValueError("Размер пакета обновления отличается от манифеста GitHub.")
            check.update(chunk)
            output.write(chunk)
    if written != size or check.hexdigest() != digest:
        raise ValueError("Пакет обновления не прошёл проверку SHA-256.")


def manifest(value, tag, assets):
    if (value.get("schema") != 1 or value.get("platform") != PLATFORM or
            value.get("tag") != tag or value.get("min_macos") != "15.0" or
            value.get("client_sha256") != prototype.ARCHIVE or
            value.get("launcher_sha256") != assets[APP_ASSET][1] or
            value.get("runtime_asset_sha256") != assets[RUNTIME_ASSET][1] or
            not isinstance(value.get("runtime_sha256"), str) or not SHA.fullmatch(value["runtime_sha256"])):
        raise ValueError("Манифест не подходит для этой платформы или версии клиента.")
    return value["runtime_sha256"]


def runtime_hash(path):
    archive = path / RUNTIME_NAME
    if not archive.is_file():
        return None
    digest = prototype.digest(archive)
    if (path / (RUNTIME_NAME + ".sha256")).read_text().split()[0] != digest:
        raise ValueError("Локальный пакет окружения повреждён.")
    return digest


def read_bundle(app):
    return plistlib.loads((app / "Contents/Info.plist").read_bytes())


def check_app(app, current, tag):
    info, old = read_bundle(app), read_bundle(current)
    if (app.name != APP_NAME or info.get("CFBundleIdentifier") != BUNDLE_ID or
            info.get("CFBundleExecutable") != "GWENT Reborn" or
            info.get("LSMinimumSystemVersion") != "15.0" or
            info.get("CFBundleShortVersionString") != tag[5:].split("-test.", 1)[0] or
            info.get("RebornReleaseTag", "mac-v" + str(info.get("CFBundleShortVersionString"))) != tag or
            old.get("CFBundleIdentifier") != BUNDLE_ID):
        raise ValueError("Обновление содержит приложение для другой платформы.")
    binary = app / "Contents/MacOS/GWENT Reborn"
    cpu, minimum = support.macho_target(binary)
    if cpu != 0x0100000C or minimum > (15, 0, 0):
        raise ValueError("Для обновления требуется пакет ARM64 с поддержкой macOS 15.0.")
    subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(app)], check=True)
    identity = re.compile(r"^TeamIdentifier=(.*)$", re.M)
    teams = []
    for bundle in (current, app):
        metadata = subprocess.run(["/usr/bin/codesign", "-dv", "--verbose=4", str(bundle)],
                                  check=True, capture_output=True, text=True)
        team = identity.search(metadata.stderr)
        teams.append(team.group(1).strip() if team else None)
    if teams[0] != teams[1]:
        raise ValueError("Подпись пакета отличается от подписи установленного приложения.")


def extract_zip(package, directory, allowed):
    # The application package may contain relative Python symlinks. Validate
    # lexical containment before creating any link, and create links last.
    directory = directory.resolve()
    links = []
    folded = {}
    with zipfile.ZipFile(package) as archive:
        if sum(item.file_size for item in archive.infolist()) > 2 * 1024**3:
            raise ValueError("Превышен допустимый размер распакованного обновления.")
        for item in archive.infolist():
            name = item.orig_filename.rstrip("/")
            parts = name.split("/")
            if (parts[0] not in allowed or any(
                    part in ("", ".", "..") or "\\" in part or ":" in part or "\x00" in part
                    for part in parts)):
                raise ValueError("Обновление содержит недопустимый путь.")
            key = unicodedata.normalize("NFC", name).casefold()
            if key in folded:
                raise ValueError("Обновление содержит повторяющиеся пути.")
            folded[key] = name
            destination = directory.joinpath(*parts)
            mode = (item.external_attr >> 16) & 0xffff
            if item.is_dir():
                destination.mkdir(parents=True, exist_ok=True)
            elif stat.S_ISLNK(mode):
                target = archive.read(item).decode("utf-8")
                if not target or target.startswith("/") or not (destination.parent / target).resolve().is_relative_to(directory / parts[0]):
                    raise ValueError(f"Обновление содержит внешнюю символьную ссылку. {name}")
                links.append((destination, target, directory / parts[0]))
            elif stat.S_IFMT(mode) in (0, stat.S_IFREG):
                destination.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as source, destination.open("xb") as output:
                    shutil.copyfileobj(source, output)
                destination.chmod(0o755 if mode & 0o111 else 0o644)
            else:
                raise ValueError("Обновление содержит специальный файл.")
    link_names = {destination for destination, _, _ in links}
    for destination, _, _ in links:
        if any(parent in link_names for parent in destination.parents):
            raise ValueError(f"Символьная ссылка находится внутри другой ссылки. {destination.name}")
    for destination, target, _ in links:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.symlink_to(target)
    for destination, _, root in links:
        if not destination.resolve().is_relative_to(root):
            raise ValueError(f"Цепочка ссылок выходит за пределы пакета. {destination.name}")


def atomic_json(path, value):
    pending = path.with_suffix(".tmp")
    with pending.open("w") as stream:
        json.dump(value, stream)
        stream.flush()
        os.fsync(stream.fileno())
    pending.replace(path)


def remove(path):
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


class Transaction:
    def __init__(self, root):
        self.pending = root / "update.pending.json"
        self.rollback = root / "update.rollback.json"
        self.entries = []

    def add(self, destination, source, backup, exchange=False):
        entry = {"target": str(destination), "source": str(source),
                 "backup": str(backup), "exists": destination.exists()}
        if exchange:
            identity = destination.stat()
            entry["original"] = [identity.st_dev, identity.st_ino]
        self.entries.append(entry)

    @staticmethod
    def exchange(first, second):
        libc = ctypes.CDLL(None, use_errno=True)
        if sys.platform == "darwin":
            error = libc.renamex_np(os.fsencode(first), os.fsencode(second), ctypes.c_uint(2))
        else:
            error = libc.renameat2(-100, os.fsencode(first), -100, os.fsencode(second), ctypes.c_uint(2))
        if error:
            code = ctypes.get_errno()
            raise OSError(code, os.strerror(code), str(first))

    @staticmethod
    def is_original(path, entry):
        identity = path.stat()
        return [identity.st_dev, identity.st_ino] == entry["original"]

    @staticmethod
    def restore(entries):
        for entry in reversed(entries):
            target, source, backup = map(Path, (entry["target"], entry["source"], entry["backup"]))
            if "original" in entry:
                if backup.exists() and not Transaction.is_original(target, entry):
                    Transaction.exchange(target, backup)
                if backup.exists():
                    remove(backup)
            elif backup.exists():
                remove(target)
                backup.replace(target)
            elif not entry["exists"] and not source.exists():
                remove(target)

    def recover(self):
        if self.pending.exists():
            self.restore(json.loads(self.pending.read_text()))
            self.pending.unlink()

    def undo(self):
        if not self.rollback.is_file():
            raise ValueError("Предыдущая версия приложения отсутствует.")
        atomic_json(self.pending, json.loads(self.rollback.read_text()))
        self.rollback.unlink()
        self.recover()

    def apply(self, before_app_swap=None):
        old = json.loads(self.rollback.read_text()) if self.rollback.exists() else []
        atomic_json(self.pending, self.entries)
        try:
            for index, entry in enumerate(self.entries):
                if before_app_swap and index == len(self.entries) - 1:
                    before_app_swap()
                target, source, backup = map(Path, (entry["target"], entry["source"], entry["backup"]))
                if "original" in entry:
                    source.replace(backup)
                    self.exchange(target, backup)
                else:
                    if entry["exists"]:
                        target.replace(backup)
                    source.replace(target)
            self.pending.replace(self.rollback)
        except BaseException:
            self.recover()
            raise
        for entry in old:
            with contextlib.suppress(OSError):
                remove(Path(entry["backup"]))


def active_support(root):
    return root / "launcher-runtime"


def mutations(root, staged, tx, stage):
    active = active_support(root)
    tx.add(active, staged, stage / "old-runtime")
    ready = root / "ready.json"
    if not ready.exists():
        return None
    card_text.recover(root)
    prototype.require_ready(root, ready)
    candidate = stage / "candidate"
    candidate.mkdir()
    (candidate / "dist").mkdir()
    support.install(staged / RUNTIME_NAME, candidate, stage / "unpacked")
    for path in (".local/mono-x86_64", ".local/nginx", "dist/session_net.dylib"):
        tx.add(root / "gwent-ai" / path, candidate / path, stage / ("old-" + Path(path).name))
    candidate_ready = stage / "ready.json"
    shutil.copyfile(ready, candidate_ready)
    tx.add(ready, candidate_ready, stage / "old-ready.json")

    def verify():
        prototype.session(root, True, 1, "update-check")
        atomic_json(ready, prototype.component_manifest(root))

    return verify


def install(root, current, installed_tag, requested, allow_tests=False):
    tx = Transaction(root)
    tx.recover()
    release = find_release(installed_tag, requested, allow_tests)
    if release is None:
        raise ValueError("Подтверждённое обновление недоступно.")
    tag, assets = release
    stage = Path(tempfile.mkdtemp(prefix="update-", dir=root))
    if "/AppTranslocation/" in str(current):
        remove(stage)
        raise ValueError("AppTranslocation: переместите приложение через Finder.")
    try:
        # Keep app staging and the previous bundle on the same volume.
        app_stage = Path(tempfile.mkdtemp(prefix=".reborn-update-", dir=current.parent))
    except BaseException:
        remove(stage)
        raise
    try:
        download(assets[MANIFEST], stage / MANIFEST)
        expected = manifest(json.loads((stage / MANIFEST).read_text()), tag, assets)
        check_runtime = None
        if runtime_hash(active_support(root)) != expected:
            print("Загрузка компонентов игрового окружения…", flush=True)
            download(assets[RUNTIME_ASSET], stage / RUNTIME_ASSET)
            runtime = stage / "runtime"
            runtime.mkdir()
            extract_zip(stage / RUNTIME_ASSET, runtime, {RUNTIME_NAME, RUNTIME_NAME + ".sha256"})
            if runtime_hash(runtime) != expected:
                raise ValueError("Контрольная сумма игрового окружения не совпала.")
            check_runtime = mutations(root, runtime, tx, stage)
        print("Загрузка и проверка приложения…", flush=True)
        download(assets[APP_ASSET], app_stage / APP_ASSET)
        extract_zip(app_stage / APP_ASSET, app_stage, {APP_NAME})
        candidate = app_stage / APP_NAME
        check_app(candidate, current, tag)
        tx.add(current, candidate, app_stage / "previous.app", exchange=True)
        print("Установка обновления…", flush=True)
        tx.apply(check_runtime)
    finally:
        # Preserve rollback slots while cleaning downloaded packages.
        for directory in (stage, app_stage):
            for path in directory.iterdir():
                if not path.name.startswith("old-") and path.name != "previous.app":
                    remove(path)
            if not any(directory.iterdir()):
                directory.rmdir()


def seed_support(root, bundle_mac):
    tx = Transaction(root)
    tx.recover()
    target = active_support(root)
    if target.exists():
        return
    bundled = bundle_mac / "support"
    if not runtime_hash(bundled):
        raise ValueError("Для первой установки требуется полный архив GWENT Reborn.")
    with tempfile.TemporaryDirectory(prefix="bootstrap-runtime-", dir=root) as prefix:
        staging = Path(prefix) / "runtime"
        staging.mkdir()
        for file in (RUNTIME_NAME, RUNTIME_NAME + ".sha256"):
            shutil.copyfile(bundled / file, staging / file)
        staging.replace(target)


def diagnostic(root, output):
    paths = [root / "prepare.log", root / "launcher.log"]
    logs = root / "gwent-ai/.runtime/reborn-logs"
    for session in sorted(logs.glob("*"))[-8:]:
        if not session.is_symlink() and session.is_dir():
            paths.extend(session.glob("*.log"))
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in paths:
            if path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root):
                with path.open("rb") as stream:
                    if path.stat().st_size > 2 * 1024**2:
                        stream.seek(-2 * 1024**2, os.SEEK_END)
                    archive.writestr(str(path.relative_to(root)), stream.read(2 * 1024**2))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--test-builds", action="store_true")
    parser.add_argument("command", choices=["init", "check", "install", "rollback", "export"])
    parser.add_argument("value", nargs="?")
    args = parser.parse_args()
    root = args.root.resolve()
    try:
        with prototype.exclusive(root):
            if args.command == "check":
                release = find_release(args.tag, allow_tests=args.test_builds)
                print("REBORN_UPDATE=" + (release[0] if release else ""), flush=True)
                return
            launch_options.recover(root)
            if args.command == "init":
                seed_support(root, MAC)
            elif args.command == "install":
                install(root, args.app.resolve(), args.tag, args.value, args.test_builds)
            elif args.command == "rollback":
                transaction = Transaction(root)
                transaction.recover()
                transaction.undo()
            else:
                diagnostic(root, Path(args.value))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Ошибка. {error}\n")


if __name__ == "__main__":
    main()
