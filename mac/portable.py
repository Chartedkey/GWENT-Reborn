"""Storage C.1 paths and verified local archive imports for the macOS launcher."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import uuid
import zipfile


DIRECTORIES = (
    "Core/macOS", "Original/Archives", "Game", "Runtime/macOS",
    "Runtime/macOS/Renderers/DXVK", "Runtime/macOS/Renderers/DXMT",
    "Runtime/macOS/Prefixes/DXVK", "Runtime/macOS/Prefixes/DXMT",
    "Runtime/macOS/Certificates", "Runtime/macOS/Home", "Dependencies/Archives",
    "Dependencies/Registry", "Profiles/ServerData", "Profiles/History/Legacy",
    "Profiles/History/ByProfile", "Settings/AI/macOS", "Updates/Packages",
    "Updates/Staging", "Updates/State", "Backups/Transactions", "Integrity/Locks",
    "Integrity/Prepared", "Logs/macOS/Sessions", "Cache/Staging", "Cache/Sessions",
    "Cache/Downloads", "Cache/uv",
)
REGISTRY = Path(__file__).with_name("dependency-registry.json")
LAYOUT = {"layout": 1, "platform": "macos-arm64"}
ARCHIVE_NAME = "GWENT-0.9.24.3.432.zip"


class Storage:
    def __init__(self, path):
        if not path.is_absolute() or path != path.resolve(strict=True):
            raise ValueError("Choose the physical GWENT Reborn installation folder.")
        self.root = path

    def path(self, relative):
        parts = Path(relative).parts
        if not parts or Path(relative).is_absolute() or ".." in parts:
            raise ValueError(f"Invalid installation path: {relative}")
        path = self.root
        for part in parts:
            path /= part
            if path.is_symlink():
                raise ValueError(f"Redirected installation path: {relative}")
        return path

    @property
    def work(self):
        return self.path("Runtime/macOS")

    @property
    def client(self):
        return self.path("Game/Client")

    @property
    def ai(self):
        return self.path("Runtime/macOS/gwent-ai")

    @property
    def ready(self):
        return self.path("Integrity/Prepared/macOS.json")

    @property
    def transactions(self):
        return self.path("Backups/Transactions")

    def initialize(self):
        marker = self.path("Core/macOS/layout.json")
        if json.loads(marker.read_text()) != LAYOUT:
            raise ValueError("Open GWENT Reborn.app inside the extracted Storage C.1 folder.")
        for name in DIRECTORIES:
            self.path(name).mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.exclusive():
            identity = self.path("Integrity/Installation.json")
            if not identity.exists():
                self.write_json(identity, LAYOUT | {"id": str(uuid.uuid4())})
            reference = self.path("Dependencies/Registry/registry.json")
            if reference.exists() and reference.read_bytes() != REGISTRY.read_bytes():
                raise ValueError("The installed dependency registry changed.")
            if not reference.exists():
                self.write_json(reference, json.loads(REGISTRY.read_text()), original=REGISTRY.read_bytes())

    @contextmanager
    def exclusive(self):
        file = self.path("Integrity/Locks/session.lock")
        fd = os.open(file, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "r+") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("Закройте другой сеанс GWENT Reborn и повторите попытку.") from exc
            yield

    @staticmethod
    def write_json(path, value, original=None):
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as pending:
            temporary = Path(pending.name)
            try:
                pending.write(original if original is not None else (json.dumps(value, indent=2) + "\n").encode())
                pending.flush()
                os.fsync(pending.fileno())
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)

    def bind(self, create=False):
        # Compatibility names consumed by the fixed upstream release. Every
        # link has one prescribed destination and stays within the installation.
        mappings = {
            "Runtime/macOS/client": "Game/Client",
            "Runtime/macOS/gwent-ai/.local/downloads": "Cache/Downloads",
            "Runtime/macOS/gwent-ai/.local/uv-cache": "Cache/uv",
            "Runtime/macOS/gwent-ai/.local/wine-macos": "Runtime/macOS/Renderers/DXVK/wine-macos",
            "Runtime/macOS/gwent-ai/.local/dxvk-macos": "Runtime/macOS/Renderers/DXVK/dxvk-macos",
            "Runtime/macOS/gwent-ai/.runtime/wine": "Runtime/macOS/Prefixes/DXVK",
            "Runtime/macOS/gwent-ai/.runtime/wine-dxmt": "Runtime/macOS/Prefixes/DXMT",
            "Runtime/macOS/gwent-ai/.runtime/home": "Runtime/macOS/Home",
            "Runtime/macOS/gwent-ai/.runtime/certs": "Runtime/macOS/Certificates",
            "Runtime/macOS/gwent-ai/.runtime/server-data": "Profiles/ServerData",
            "Runtime/macOS/gwent-ai/.runtime/playtest": "Settings/AI/macOS",
            "Runtime/macOS/gwent-ai/data/human-games": "Profiles/History/Legacy",
        }
        for alias, destination in mappings.items():
            parent = self.path(str(Path(alias).parent))
            target = self.path(destination)
            link = parent / Path(alias).name
            relative = os.path.relpath(target, parent)
            if create and not link.is_symlink() and not link.exists():
                parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                link.symlink_to(relative)
            if not link.is_symlink() or os.readlink(link) != relative:
                raise ValueError(f"Invalid internal installation link: {alias}")

    def rebind_python(self):
        import re

        venv = self.path("Runtime/macOS/gwent-ai/.venv")
        config = self.path("Runtime/macOS/gwent-ai/.venv/pyvenv.cfg")
        python_home = self.path("GWENT Reborn.app/Contents/Resources/python/bin")
        installed = self.path("Runtime/macOS/gwent-ai/.venv/bin")
        if not venv.exists():
            return
        text = config.read_text()
        match = re.search(r"^home = (.+)$", text, re.M)
        if not match:
            raise ValueError("Python venv has no home.")
        old_home = Path(match.group(1))
        if old_home == python_home:
            return
        if old_home.parts[-5:] != python_home.parts[-5:]:
            raise ValueError("Python venv was prepared with another interpreter.")
        for name in ("python", "python3", "python3.12"):
            link = installed / name
            if not link.is_symlink():
                raise ValueError("Prepared Python executable must be a symbolic link.")
            target = Path(os.readlink(link))
            if not target.is_absolute():
                if target.parts not in ((name,), ("python",), ("python3",), ("python3.12",)):
                    if link.resolve().parent != python_home:
                        raise ValueError("Unexpected portable Python link.")
                continue
            if target.parent not in (old_home, python_home) or target.name not in ("python", "python3", "python3.12"):
                raise ValueError("Unexpected Python venv interpreter.")
            destination = python_home / target.name
            if not destination.is_file() or not destination.resolve().is_relative_to(python_home.parent):
                raise ValueError("The bundled Python executable is unavailable.")
            pending = installed / (".reborn-" + name)
            pending.unlink(missing_ok=True)
            pending.symlink_to(os.path.relpath(destination, installed))
            pending.replace(link)
        if old_home != python_home:
            text = text.replace(f"home = {old_home}\n", f"home = {python_home}\n", 1)
            self.write_json(config, None, original=text.encode())

    def persist(self, source, target, digest, size):
        if target.exists():
            self.verify(target, digest, size)
            if source != target:
                self.verify(source, digest, size)
            return
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.path("Cache/Staging"), prefix="import-") as directory:
            pending = Path(directory) / "archive"
            fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as reader, pending.open("xb") as writer:
                info = os.fstat(reader.fileno())
                if not stat.S_ISREG(info.st_mode) or (size is not None and info.st_size != size):
                    raise ValueError(f"Недопустимый размер или тип файла: {source.name}")
                sha = hashlib.sha256()
                count = 0
                while data := reader.read(1024 * 1024):
                    count += len(data)
                    if count > info.st_size:
                        raise ValueError(f"File grew during import: {source.name}")
                    sha.update(data)
                    writer.write(data)
                if count != info.st_size or sha.hexdigest() != digest:
                    raise ValueError(f"SHA-256 mismatch: {source.name}")
                writer.flush()
                os.fsync(writer.fileno())
            pending.replace(target)

    @staticmethod
    def verify(path, digest, size):
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or (size is not None and info.st_size != size) or
                    hashlib.file_digest(stream, "sha256").hexdigest() != digest):
                raise ValueError(f"SHA-256 or size mismatch: {path.name}")

    @staticmethod
    def dependencies():
        return {entry["file"]: entry for entry in json.loads(REGISTRY.read_text())["components"]}

    def archive_for(self, entry):
        return self.path(f'Dependencies/Archives/{entry["id"]}/{entry["sha256"]}/{entry["file"]}')

    def import_dependencies(self, source):
        registry = self.dependencies()
        if source.is_symlink():
            raise ValueError("Выберите архив или папку без символической ссылки.")
        paths = sorted(source.iterdir()) if source.is_dir() else [source]
        count = 0
        for file in paths:
            entry = registry.get(file.name)
            if not entry:
                continue
            self.persist(file, self.archive_for(entry), entry["sha256"], entry["size_bytes"])
            count += 1
        if not count:
            raise ValueError("В выбранном расположении нет поддерживаемых архивов macOS.")
        return count

    def seed_downloads(self, fetch, env):
        registry = self.dependencies()
        for name in ("MelonLoader.x64.zip", "wine-stable-11.0_1-macos-x64.tar.xz",
                     "dxvk-macOS-async-v1.10.3-20230507-repack.tar.gz", "uv-aarch64-apple-darwin.tar.gz"):
            entry = registry[name]
            archive = self.archive_for(entry)
            staging = self.path(f"Cache/Downloads/{name}")
            mirror = self.mirror(entry)
            if not archive.exists() and mirror:
                archive.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
                try:
                    fetch(mirror, entry["sha256"], archive, env)
                except (ValueError, subprocess.SubprocessError):
                    # The stock installer attempts the original pinned URL.
                    pass
            if archive.is_file():
                self.verify(archive, entry["sha256"], entry["size_bytes"])
                self.persist(archive, staging, entry["sha256"], entry["size_bytes"])

    @staticmethod
    def mirror(entry):
        registry = REGISTRY.with_name("preservation-registry.json")
        if not registry.is_file():
            registry = REGISTRY.parent.parent / "dependencies" / "registry.json"
        if registry.is_file():
            for record in json.loads(registry.read_text())["components"]:
                if (record["id"] == entry["id"] and record["sha256"] == entry["sha256"]
                        and record["size_bytes"] == entry["size_bytes"] and record["status"] == "published_verified"):
                    url = record.get("target_url")
                    if url and url.startswith("https://github.com/Chartedkey/GWENT-Reborn/releases/download/deps-"):
                        return url
        return None

    def fetch(self, fallback, url, expected, target, env):
        entry = self.dependencies().get(target.name)
        if entry is None:
            fallback(url, expected, target, env)
            return
        if expected != entry["sha256"]:
            raise ValueError(f"Inconsistent dependency pin: {target.name}")
        archive = self.archive_for(entry)
        archive.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not archive.exists():
            if entry["id"] == "mac-template":
                raise ValueError(f"Импортируйте локальный архив {entry['file']} (SHA-256 {expected}).")
            mirror = self.mirror(entry)
            if mirror:
                try:
                    fallback(mirror, expected, archive, env)
                except (ValueError, subprocess.SubprocessError):
                    fallback(url, expected, archive, env)
            else:
                fallback(url, expected, archive, env)
        self.verify(archive, expected, entry["size_bytes"])
        if target != archive:
            self.persist(archive, target, expected, entry["size_bytes"])

    def diagnostic(self, output):
        root = self.path("Logs/macOS")
        paths = [root / name for name in ("launcher.log", "prepare.log")]
        for session in sorted(self.path("Logs/macOS/Sessions").iterdir())[-8:]:
            if not session.is_symlink() and session.is_dir():
                paths.extend(sorted(session.glob("*.log"))[:30])
        with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in paths:
                if path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root):
                    with path.open("rb") as stream:
                        stream.seek(max(0, path.stat().st_size - 2 * 1024**2))
                        data = stream.read(2 * 1024**2).replace(os.fsencode(self.root), b"<installation>")
                        archive.writestr(path.relative_to(root).as_posix(), data)
