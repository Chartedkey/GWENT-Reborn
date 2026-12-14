"""Preserve private Open Beta voice files from local, authorized inputs."""
import argparse
import csv
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from dependency_archive import local_path, ordinary, publish, safe_name, save, verified

VERSION = "0.9.24.3.432"
PREFIX = "Gwent_Data/StreamingAssets/AssetBundles/audio/highend/vo/"
NATIVE = {
    "card": ("en-us", 904, 33404946, "a7723811365431d371dea9141e2997bdb322ce628fd1099b141d1ae781e26fa9", "b1b811941120b97aac13d7137a05a3f7b6397a2a3fff94b4a2ffef4dcfd0794a"),
    "announcers": ("announcers/en-us", 467, 17063827, "1ad7d1e313755cff0dca5082e03e3ef97c47d3f0bc6c59e558f9f2d1448204ab", "2fc829abbfcd94174758ebbb93317d4bce626d970b0d6c790757b69739cef3fe"),
    "shop": ("shop/en-us", 78, 3601739, "c6f3f339ba9a7066d102fda39db1489d9c5fad7b367fda7ece17c5373d3bd18f", "d32952cce1cf14eef27deca436fa514c91cdd20467da350d045e3def62cd0a3f"),
    "tutorial": ("tutorial/en-us", 57, 3115208, "9a87d315055d937df16ae70657482606f2796f7df965b95fab1fdf0f541062e2", "08fdf190bf8bbe4a904c048a0cd1cf33198697c8ed9dd8e712c8357b43935eb2"),
}
SHA256 = re.compile(r"[0-9a-f]{64}")
MAX_MP3 = 16 * 1024 * 1024
MAX_INDEX = 8 * 1024 * 1024
IMPORT_FIELDS = ("language", "category", "key", "member", "bytes", "sha256", "source")


def digest(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def content_info(path):
    with ordinary(path).open("rb") as stream:
        return path.stat().st_size, digest(stream)


def encoded_csv(rows, fields):
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode("utf-8")


def preserve(target, data):
    save(io.BytesIO(data), target, len(data), hashlib.sha256(data).hexdigest())


def member_name(name):
    parts = PurePosixPath(name).parts
    if not parts or name != "/".join(parts):
        raise ValueError(f"Invalid archive member: {name}")
    for part in parts:
        safe_name(part)
    return name


def mp3_identity(language, category, key):
    if (language not in {"ru", "en"} or category not in NATIVE
            or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.]{0,119}", key)
            or key.endswith(".")):
        raise ValueError(f"Invalid MP3 identity: {language}/{category}/{key}")
    return language, category, key


def zip_entry(archive, name, maximum):
    info = archive.getinfo(name)
    mode = stat.S_IFMT(info.external_attr >> 16)
    if mode not in (0, stat.S_IFREG) or info.is_dir() or info.file_size > maximum:
        raise ValueError(f"Invalid or oversized ZIP member: {name}")
    return info


def unique_zip(archive):
    names = archive.namelist()
    if len(set(names)) != len(names):
        raise ValueError("Duplicate archive member names")


def seed_client(root, client):
    rows = []
    with ZipFile(local_path(client)) as archive:
        unique_zip(archive)
        for category, (name, count, size, bundle_hash, manifest_hash) in NATIVE.items():
            package = PREFIX + name
            manifest = archive.read(zip_entry(archive, package + ".manifest", MAX_INDEX))
            if hashlib.sha256(manifest).hexdigest() != manifest_hash:
                raise ValueError(f"Unexpected client manifest: {category}")
            entries = re.findall(r"^- (Assets/.*\.bytes)\s*$", manifest.decode("utf-8"), re.M)
            keys = {PurePosixPath(entry).stem for entry in entries}
            if len(keys) != count or len(entries) != count:
                raise ValueError(f"Unexpected key count: {category}")
            target = root / "Native" / package
            info = zip_entry(archive, package, size)
            if info.file_size != size:
                raise ValueError(f"Unexpected bundle size: {category}")
            if not verified(target, size, bundle_hash):
                with archive.open(info) as payload:
                    save(payload, target, size, bundle_hash)
            preserve(target.with_name(target.name + ".manifest"), manifest)
            rows.extend(dict(version=VERSION, language="en", category=category, key=PurePosixPath(entry).stem,
                             client_asset=entry, bundle=target.relative_to(root).as_posix(), bundle_sha256=bundle_hash)
                        for entry in sorted(entries))
    if len({r["key"] for r in rows}) != 1506:
        raise ValueError("Unexpected client key total")
    preserve(root / "Registry/original-client.csv", encoded_csv(rows, tuple(rows[0])))
    print("Verified 4 native bundle/manifest pairs and indexed 1506 keys.")


def read_csv(stream):
    return list(csv.DictReader(io.StringIO(stream.read().decode("utf-8-sig"), newline="")))


def mp3_bytes(stream, size, expected, ffmpeg):
    payload = stream.read(size + 1)
    if len(payload) != size or hashlib.sha256(payload).hexdigest() != expected:
        raise ValueError("MP3 size or SHA-256 mismatch")
    cmd = [ffmpeg, "-nostdin", "-v", "error", "-xerror", "-f", "mp3", "-i", "pipe:0",
           "-map", "0:a:0", "-f", "null", "-"]
    result = subprocess.run(cmd, input=payload, capture_output=True, timeout=30, check=False)
    if result.returncode or result.stderr:
        raise ValueError("MP3 decode failed")
    return payload


def import_rows(root, rows, open_media, ffmpeg):
    failures = 0
    for row in rows:
        try:
            language, category, key = mp3_identity(*(row[field] for field in IMPORT_FIELDS[:3]))
            member = member_name(row["member"])
            size, expected = int(row["bytes"]), row["sha256"]
            source = row["source"]
            if not SHA256.fullmatch(expected) or not 0 < size <= MAX_MP3:
                raise ValueError("Invalid expected checksum or MP3 size")
            if not source or len(source) > 2048 or any(ord(c) < 32 for c in source):
                raise ValueError("Invalid source label")
            target = root / "MP3" / "objects" / (expected + ".mp3")
            index = root / "Registry" / "imports" / language / category / (key + ".json")
            record = dict(language=language, category=category, key=key, bytes=size, sha256=expected,
                          source=source, source_name=member, object=target.relative_to(root).as_posix())
            if ordinary(index).exists():
                previous = json.loads(index.read_bytes())
                if (previous["sha256"], previous["bytes"]) != (expected, size):
                    raise ValueError("A different recording for this key is already archived")
                if verified(target, size, expected):
                    print(f"Already verified: {language}/{category}/{key}")
                    continue
                record = previous
            with open_media(member, size) as stream:
                payload = mp3_bytes(stream, size, expected, ffmpeg)
            preserve(target, payload)
            preserve(index, (json.dumps(record, sort_keys=True) + "\n").encode())
            print(f"Verified: {language}/{category}/{key}")
        except (KeyError, OSError, ValueError, subprocess.TimeoutExpired) as error:
            print(f"Import failed for {row.get('key', '?')!r}: {error}", file=sys.stderr)
            failures += 1
    return failures


def import_mp3(root, source, ffmpeg):
    source = local_path(source)
    if source.is_dir():
        def open_media(member, size):
            return ordinary(source / member).open("rb")

        with ordinary(source / "IMPORT.csv").open("rb") as stream:
            return import_rows(root, read_csv(stream), open_media, ffmpeg)
    with ZipFile(source) as archive:
        unique_zip(archive)

        def open_media(member, size):
            info = zip_entry(archive, member, size)
            return archive.open(info)

        with archive.open(zip_entry(archive, "IMPORT.csv", MAX_INDEX)) as stream:
            return import_rows(root, read_csv(stream), open_media, ffmpeg)


def inventory(root):
    imported = {}
    for path in sorted((root / "Registry/imports").glob("*/*/*.json")):
        record = json.loads(ordinary(path).read_bytes())
        identity = mp3_identity(*(record[key] for key in IMPORT_FIELDS[:3]))
        expected = record["sha256"]
        if not SHA256.fullmatch(expected):
            raise ValueError(f"Invalid object checksum: {path.name}")
        obj = root / "MP3/objects" / (expected + ".mp3")
        if record["object"] != obj.relative_to(root).as_posix() or not verified(obj, record["bytes"], expected):
            raise ValueError(f"Missing or damaged archived MP3: {path.name}")
        imported[identity] = record
    return imported


def report(root):
    with ordinary(root / "Registry/original-client.csv").open("rb") as stream:
        originals = read_csv(stream)
    site_path = ordinary(root / "Registry/gwent-one.csv")
    site = {}
    if site_path.exists():
        with site_path.open("rb") as stream:
            site = {tuple(row[key] for key in IMPORT_FIELDS[:3]): row for row in read_csv(stream)}
    imported = inventory(root)
    native = {(row["category"], row["key"]) for row in originals}
    expected = {("ru", *key) for key in native} | set(site)
    missing = [{"language": language, "category": category, "key": key,
                "original_client_key": (category, key) in native,
                "site_evidence": site.get((language, category, key), {}).get("evidence", "unverified")}
               for language, category, key in sorted(expected - imported.keys())]
    flags = {
        "client_version": VERSION,
        "en_native_keys": len(native),
        "ru_native_keys_with_mp3": sum(lang == "ru" and (cat, key) in native for lang, cat, key in imported),
        "mp3_references": len(imported),
        "mp3_objects": len({row["sha256"] for row in imported.values()}),
        "missing_mp3": len(missing),
    }
    return flags, encoded_csv(missing, ("language", "category", "key", "original_client_key", "site_evidence"))


def pack(root, output):
    output = local_path(output)
    if output.is_relative_to(root) or output.exists():
        raise ValueError("Choose a new ZIP path outside the private store")
    stats, missing = report(root)
    imported = inventory(root)
    media = {record["object"] for record in imported.values()}
    names = media | {"Registry/original-client.csv"}
    for record_path in (root / "Registry/imports").glob("*/*/*.json"):
        names.add(record_path.relative_to(root).as_posix())
    for name in ("gwent-one.csv", "card-key-map.csv"):
        if (root / "Registry" / name).is_file():
            names.add("Registry/" + name)
    for category, (name, _, size, bundle_hash, manifest_hash) in NATIVE.items():
        relative = "Native/" + PREFIX + name
        bundle, manifest = root / relative, root / (relative + ".manifest")
        if not verified(bundle, size, bundle_hash) or content_info(manifest)[1] != manifest_hash:
            raise ValueError(f"Invalid native bundle or manifest: {category}")
        names.update((relative, relative + ".manifest"))
    support = {"Registry/missing-mp3.csv": missing, "Registry/summary.json": (json.dumps(stats, indent=2) + "\n").encode()}
    with tempfile.TemporaryDirectory(prefix=".voice-", dir=output.parent) as stage:
        pending = Path(stage) / "archive.zip"
        sums = {}
        with ZipFile(pending, "w") as archive:
            for name in sorted(names):
                path = ordinary(root / name)
                sums[name] = content_info(path)[1]
                compressed = ZIP_DEFLATED if name.startswith("Registry/") else ZIP_STORED
                archive.write(path, name, compress_type=compressed)
            for name, data in support.items():
                sums[name] = hashlib.sha256(data).hexdigest()
                archive.writestr(name, data, compress_type=ZIP_DEFLATED)
            archive.writestr("SHA256SUMS", "".join(f"{sha}  {name}\n" for name, sha in sorted(sums.items())))
        verify_zip(pending)
        publish(pending, output)
    print(f"{content_info(output)[1]}  {output.name}")


def verify_zip(path):
    with ZipFile(local_path(path)) as archive:
        unique_zip(archive)
        sums = archive.read(zip_entry(archive, "SHA256SUMS", MAX_INDEX)).decode("utf-8").splitlines()
        seen = {"SHA256SUMS"}
        for row in sums:
            expected, name = row.split("  ", 1)
            if name in seen or not SHA256.fullmatch(expected):
                raise ValueError("Invalid archived checksum index")
            with archive.open(zip_entry(archive, member_name(name), 128 * 1024 * 1024)) as entry:
                if digest(entry) != expected:
                    raise ValueError(f"Checksum mismatch: {name}")
            seen.add(name)
        if seen != set(archive.namelist()):
            raise ValueError("Unexpected files in ZIP")
    print(f"Verified all {len(seen) - 1} archived files.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command, args in (("seed-client", ("root", "client")), ("import-mp3", ("root", "source")),
                          ("report", ("root",)), ("pack", ("root", "output")), ("verify", ("zip",))):
        item = sub.add_parser(command)
        for name in args:
            item.add_argument(name, type=Path)
        if command == "import-mp3":
            item.add_argument("--ffmpeg", default="ffmpeg")
    options = parser.parse_args()
    if options.command == "verify":
        verify_zip(options.zip)
        return 0
    root = local_path(options.root)
    if options.command == "seed-client":
        seed_client(root, options.client)
    elif options.command == "import-mp3":
        return bool(import_mp3(root, options.source, options.ffmpeg))
    elif options.command == "report":
        stats, _ = report(root)
        print(json.dumps(stats, indent=2))
    else:
        pack(root, options.output)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, KeyError, OSError) as exc:
        sys.exit(str(exc))
