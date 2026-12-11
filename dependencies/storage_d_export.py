"""Preserve the two published Storage D installers and their exact Git snapshots."""
import argparse
import io
import hashlib
from pathlib import Path
import subprocess
import sys
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from archive_source import collect
from dependency_archive import HTTPSOnly, archive_file, fetch, local_path, ordinary, registry, save, verified


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive")
    args = parser.parse_args()
    checkout = Path(__file__).resolve().parents[1]
    archive = local_path(args.archive)
    if checkout == archive or checkout in archive.parents or archive in checkout.parents:
        parser.error("Choose a destination outside the checkout")
    records_path = checkout / "dependencies" / "registry.json"
    records = {record["id"]: record for record in registry(records_path)}
    client = urllib.request.build_opener(HTTPSOnly())
    for item_id, folder in (("windows-storage-d-installer", "Windows"), ("macos-storage-d-installer", "macOS")):
        item = records[item_id]
        ref = f"refs/tags/{item['version']}"
        target_ref = subprocess.check_output(
            ["git", "-C", str(checkout), "rev-parse", "--verify", ref + "^{commit}"],
            text=True,
        ).strip()
        if target_ref != item["source_commit"]:
            raise ValueError(f"Git tag {ref} points to an unexpected commit")
        target = archive_file(archive, item)
        if not verified(target, item["size_bytes"], item["sha256"]):
            if target.exists():
                raise ValueError(f"Conflicting installer: {target}")
            fetch(item, target, client.open)
        snapshot = collect(checkout, ref, ordinary(archive / folder / "Sources"))
        print(f"{item['version']}: {target.name}, {snapshot}", flush=True)

    for filename in ("registry.json", "STORAGE-D-ARCHIVE.md"):
        contents = (checkout / "dependencies" / filename).read_bytes()
        digest = hashlib.sha256(contents).hexdigest()
        target = ordinary(archive / "Registry" / f"{digest}-{filename}")
        save(io.BytesIO(contents), target, len(contents), digest)


if __name__ == "__main__":
    main()
