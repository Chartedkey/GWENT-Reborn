"""Generate component ZIPs and a complete manifest from the already-tested portable files."""
import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

def component(name):
    for prefix, group in (
        ("runtime/python/", "python"), ("runtime/dotnet/", "dotnet"),
        ("runtime/ai/dist/", "ai-engine"), ("runtime/ai/.local/downloads/", "ai-dependencies"),
        ("runtime/", "runtime"),
    ):
        if name.startswith(prefix):
            return group
    return "launcher"

def build(directory, output, version):
    output.mkdir(parents=True, exist_ok=True)
    sums = (directory/"SHA256SUMS").read_bytes()
    groups = defaultdict(list)
    for line in sums.decode("ascii").splitlines():
        digest, name = line.split("  ", 1)
        path = directory/name
        if not path.is_relative_to(directory) or sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Unverified package file {name}")
        groups[component(name)].append({"path": name, "sha256": digest})
    manifest = {"schema": 1, "version": version, "sums": sums.decode("ascii"), "components": {}}
    for group, files in sorted(groups.items()):
        asset = f"component-{group}.zip"
        with ZipFile(output/asset, "w", ZIP_DEFLATED) as archive:
            for file in files:
                archive.write(directory/file["path"], file["path"])
        manifest["components"][asset] = files
    (output/"REBORN-UPDATE.json").write_text(json.dumps(manifest),encoding="utf-8")

if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--version",required=True)
    args=parser.parse_args()
    build(args.package.resolve(),args.output,args.version)
