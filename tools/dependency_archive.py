"""Preserve original bytes. This tool neither extracts nor runs dependencies."""
import argparse
import ctypes
import errno
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

CHUNK = 1024 * 1024
DIGEST = re.compile(r"[0-9a-f]{64}")
LABELS = {"windows": "Windows", "macos": "macOS", "common": "Common"}
FOLDERS = {"runtime": "Dependencies", "build": "BuildTools",
           "source": "Sources", "installer": "Installers"}
MANUAL = {"mac-template", "original-client", "localization-audio"}
SWITCH = "https://github.com/Chartedkey/GWENT-Reborn/releases/download/deps-"


def safe_name(name):
    if (not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.+ -]*", name)
            or name.endswith((".", " ")) or name.split(".")[0].upper() in
            {"CON", "NUL", "PRN", "AUX", *(f"{p}{n}" for p in ("COM", "LPT") for n in range(10))}):
        raise ValueError(f"Invalid registry filename: {name}")
    return name


def ordinary(path):
    for part in reversed((path, *path.parents)):
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError(f"Symbolic link or reparse point: {part}")
        if part != path and not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"Parent is not a directory: {part}")
    return path


def local_path(path):
    return ordinary(Path(os.path.abspath(os.path.expanduser(path))))


def verified(path, size, digest):
    try:
        ordinary(path)
        if not path.is_file() or path.stat().st_size != size:
            return False
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest() == digest
    except FileNotFoundError:
        return False


def save(stream, target, size, digest):
    """Publish without replacing an existing name, including on FAT/exFAT."""
    ordinary(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".reborn-", dir=target.parent) as temp:
        stage = Path(temp) / "download.part"
        check, count = hashlib.sha256(), 0
        with stage.open("xb") as output:
            while chunk := stream.read(CHUNK):
                count += len(chunk)
                if count > size:
                    raise ValueError(f"Unexpected size: {target.name}")
                check.update(chunk)
                output.write(chunk)
            if count != size or check.hexdigest() != digest:
                raise ValueError(f"Size or SHA-256 mismatch: {target.name}")
            output.flush()
            os.fsync(output.fileno())
        try:
            publish(stage, target)
        except FileExistsError:
            if not verified(target, size, digest):
                raise ValueError(f"Different file already exists: {target}")


def publish(source, target):
    if os.name == "nt":
        source.rename(target)  # MoveFileEx without REPLACE_EXISTING.
        return
    libc = ctypes.CDLL(None, use_errno=True)
    before, after = os.fsencode(source), os.fsencode(target)
    if sys.platform == "darwin":
        result = libc.renamex_np(before, after, 0x4)  # RENAME_EXCL
    elif sys.platform == "linux":
        result = libc.renameat2(-100, before, -100, after, 1)  # RENAME_NOREPLACE
    else:
        os.link(source, target)
        return
    if result:
        error = ctypes.get_errno()
        if error in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP):
            publish_with_lock(source, target)
        else:
            raise OSError(error, os.strerror(error), target)


def publish_with_lock(source, target):
    # Some removable volumes implement rename but lack exclusive rename flags
    # or hard links. All fallback writers cooperate with this OS-owned lock.
    # An interrupted process releases it automatically.
    import fcntl
    lock_path = ordinary(target.parent / ".reborn-archive.lock")
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, "rb") as lock:
        if not stat.S_ISREG(os.fstat(lock.fileno()).st_mode):
            raise ValueError(f"Invalid archive lock: {lock_path}")
        fcntl.flock(lock, fcntl.LOCK_EX)
        ordinary(target)
        if target.exists():
            raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), target)
        source.rename(target)


class HTTPSOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme != "https":
            raise ValueError("Non-HTTPS redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def urls(item):
    if item["id"] in MANUAL:
        return
    mirror = item.get("target_url")
    if item["status"] == "published_verified" and mirror and mirror.startswith(SWITCH):
        yield mirror
    source = item.get("source_url")
    if source and urllib.parse.urlsplit(source).scheme == "https" and source != mirror:
        yield source


def fetch(item, target, open_url):
    failures = []
    for url in urls(item):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "GWENT-Reborn-Storage"})
            with open_url(request, timeout=30) as stream:
                save(stream, target, item["size_bytes"], item["sha256"])
            return
        except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException, ValueError) as error:
            failures.append(str(error))
    raise ValueError(f"{item['file']}: {' | '.join(failures) or 'local import required'}")


def registry(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if data["schema"] != 1:
        raise ValueError("Unsupported registry schema")
    seen = set()
    for item in data["components"]:
        safe_name(item["id"])
        if item["id"] in seen:
            raise ValueError("Duplicate dependency ID")
        seen.add(item["id"])
        if item.get("sha256"):
            safe_name(item["file"])
            if not DIGEST.fullmatch(item["sha256"]) or type(item["size_bytes"]) is not int or item["size_bytes"] < 1:
                raise ValueError("Invalid archive pin")
    return data["components"]


def local_file(root, item):
    return ordinary(root / "Dependencies" / "Archives" / item["id"] / item["sha256"] / item["file"])


def archive_file(root, item):
    base = root / ("Original" if item["purpose"] == "original" else Path(LABELS[item["group"]]) / FOLDERS[item["purpose"]])
    return ordinary(base / item["id"] / item["sha256"] / item["file"])


def selected(records, platform, full):
    return [item for item in records if item.get("sha256") and item["group"] in ("common", platform)
            and item.get("purpose") in (FOLDERS if full else {"runtime"})]


def cached_file(root, item):
    cache = ordinary(root / "Cache/Downloads" / item["file"])
    return cache if cache.is_file() and verified(cache, item["size_bytes"], item["sha256"]) else None


def copy(source, target, item):
    if not verified(source, item["size_bytes"], item["sha256"]):
        raise ValueError(f"Source SHA-256 or size mismatch: {source.name}")
    with source.open("rb") as stream:
        save(stream, target, item["size_bytes"], item["sha256"])


def process(args, report=print, open_url=None):
    records = registry(args.registry)
    items = selected(records, args.platform, args.full or args.command == "import")
    root = local_path(args.root)
    location = local_path(args.path) if args.path else None
    if open_url is None:
        open_url = urllib.request.build_opener(HTTPSOnly()).open
    if args.command in {"export", "collect", "collect-local", "export-original"} and location is None:
        raise ValueError("Select the personal archive folder")
    if args.command in {"export", "collect", "collect-local", "export-original"}:
        if location == root or root in location.parents or location in root.parents:
            raise ValueError("Keep the personal archive separate from the installation")
        for label in (*LABELS.values(), "Original", "Registry"):
            ordinary(location / label).mkdir(parents=True, exist_ok=True)
        for label in ("Windows", "macOS", "Common"):
            for name in FOLDERS.values():
                ordinary(location / label / name).mkdir(parents=True, exist_ok=True)
        data = args.registry.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        save(io.BytesIO(data), ordinary(location / "Registry" / f"registry-{digest}.json"), len(data), digest)
    if args.command == "export-original":
        item = next(item for item in records if item["id"] == "original-client")
        if not args.original:
            raise ValueError("Select an original ZIP explicitly")
        copy(local_path(args.original), archive_file(location, item), item)
        report("OK " + item["file"])
        return 0
    failures = 0
    imported = 0
    for index, item in enumerate(items, 1):
        try:
            local = local_file(root, item)
            size, digest = item["size_bytes"], item["sha256"]
            prefix = f"{index}/{len(items)} {item['file']}"
            report(f"{prefix} …")
            if args.command in {"export", "collect", "collect-local"}:
                target = archive_file(location, item)
                if not verified(target, size, digest):
                    if target.exists():
                        raise ValueError(f"Different file already exists: {target}")
                    supplied = local if local.exists() else cached_file(root, item)
                    if supplied:
                        copy(supplied, target, item)
                    elif args.command == "collect":
                        fetch(item, target, open_url)
                    else:
                        raise ValueError("missing")
            elif args.command == "import":
                if location is None:
                    raise ValueError("Select an archive or folder")
                if location.is_file():
                    if location.name.casefold() != item["file"].casefold():
                        continue
                    source = location
                else:
                    source = next((p for p in (archive_file(location, item), ordinary(location / item["file"])) if p.is_file()), None)
                    if source is None:
                        continue
                copy(source, local, item)
                imported += 1
            elif not verified(local, size, digest):
                if args.command == "check":
                    raise ValueError("corrupt" if local.exists() else "missing")
                if local.exists():
                    raise ValueError(f"Different file already exists: {local}")
                candidate = archive_file(location, item) if location else None
                if candidate and candidate.exists():
                    copy(candidate, local, item)
                elif cached := cached_file(root, item):
                    copy(cached, local, item)
                else:
                    fetch(item, local, open_url)
            report(f"{prefix} OK")
        except (ValueError, OSError) as error:
            failures += 1
            report(f"{prefix} — {error} | {item.get('source_url') or 'local only'} | {item['size_bytes']} B | SHA-256 {item['sha256']}")
    if args.command == "import" and not imported:
        report("No dependency archived")
        failures += 1
    return int(bool(failures))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--platform", choices=("macos", "windows"), required=True)
    parser.add_argument("--root", required=True, help="Storage installation folder")
    parser.add_argument("--log", type=Path, help="Local operation report")
    parser.add_argument("--full", action="store_true", help="Include development inputs")
    parser.add_argument("command", choices=("check", "download", "import", "export", "collect", "collect-local", "export-original"))
    parser.add_argument("path", nargs="?", help="Local archive or incoming file/folder")
    parser.add_argument("--original", help="Original ZIP for explicit private export")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    def execute(report):
        try:
            return process(args, report=report)
        except (ValueError, OSError) as error:
            report(str(error))
            return 1

    if args.log is None:
        return execute(print)
    with ordinary(local_path(args.log)).open("w", encoding="utf-8") as log:
        def report(line):
            print(line)
            print(line, file=log, flush=True)
        return execute(report)


if __name__ == "__main__":
    raise SystemExit(main())
