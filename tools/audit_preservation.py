"""Audit registry SHA-256 and size against the three immutable dependency releases."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import urllib.request

from dependency_archive import HTTPSOnly, registry

API = "https://api.github.com/repos/Chartedkey/GWENT-Reborn/releases/tags/"
RELEASES = ("deps-common-v1", "deps-windows-v1", "deps-macos-v1")
HEADERS = {"User-Agent": "GWENT-Reborn-Storage", "Accept": "application/vnd.github+json"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("registry", type=Path)
    parser.add_argument("--redownload", action="store_true", help="Stream all 51 files through SHA-256")
    args = parser.parse_args()
    records = registry(args.registry)
    client = urllib.request.build_opener(HTTPSOnly())
    assets = {}
    for tag in RELEASES:
        with client.open(urllib.request.Request(API + tag, headers=HEADERS), timeout=30) as stream:
            release = json.load(stream)
        if not release["immutable"] or release["draft"] or release["prerelease"]:
            raise ValueError(f"{tag} is not a published immutable dependency release")
        assets.update({asset["browser_download_url"]: asset for asset in release["assets"]})
    total = Counter()
    for entry in records:
        url = entry.get("target_url")
        if not url or entry["status"] != "published_verified":
            continue
        asset = assets.pop(url)
        size, digest = entry["size_bytes"], entry["sha256"]
        if asset["size"] != size or asset["digest"] != f"sha256:{digest}":
            raise ValueError(f"GitHub metadata mismatch: {url}")
        if args.redownload:
            count, check = 0, hashlib.sha256()
            with client.open(urllib.request.Request(url, headers=HEADERS), timeout=60) as stream:
                while data := stream.read(1024 * 1024):
                    count += len(data)
                    if count > size:
                        raise ValueError(f"Unexpected size: {url}")
                    check.update(data)
            if count != size or check.hexdigest() != digest:
                raise ValueError(f"Downloaded bytes mismatch: {url}")
        total["bytes"] += size
        total["files"] += 1
        print(f"{entry['id']}  {size}  {digest}", flush=True)
    if any(asset["name"] not in ("REBORN-DEPENDENCIES.json", "SHA256SUMS") for asset in assets.values()):
        raise ValueError("A published dependency is absent from the source registry")
    print(dict(total), flush=True)


if __name__ == "__main__":
    main()
