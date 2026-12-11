"""Save tracked source and version metadata to a personal archive, including gitlinks."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tempfile

from dependency_archive import LABELS, local_path, ordinary, save


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args])


def collect(repo, reference, output):
    commit = git(repo, "rev-parse", "--verify", f"{reference}^{{commit}}").decode().strip()
    if not reference.startswith("refs/") and not (len(reference) == 40 and all(c in "0123456789abcdef" for c in reference)):
        raise ValueError("Use a full ref, such as refs/tags/v0.3.3-test.5")
    submodules = []
    for line in git(repo, "ls-tree", "-r", "-z", commit).split(b"\0"):
        if not line.startswith(b"160000 commit "):
            continue
        entry, subpath = line.split(b"\t", 1)
        pinned = entry.split()[2].decode("ascii")
        parts = Path(subpath.decode("utf-8"))
        subrepo = ordinary(repo / parts)
        root = Path(git(subrepo, "rev-parse", "--show-toplevel").decode().strip()).resolve()
        if root != subrepo or git(subrepo, "rev-parse", "HEAD").decode().strip() != pinned:
            raise ValueError(f"Initialize {parts} at pinned commit {pinned} before archiving")
        submodules.append({"path": parts.as_posix(), "commit": pinned, "archive": collect(
            subrepo, pinned, output / "submodules" / parts)
        })
    output.mkdir(parents=True, exist_ok=True)
    name = f"source-{commit}.tar.gz"
    with tempfile.TemporaryDirectory() as working:
        pending = Path(working) / name
        git(repo, "archive", "--format=tar.gz", "--output", str(pending), commit)
        with pending.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        with pending.open("rb") as stream:
            save(stream, ordinary(output / name), pending.stat().st_size, digest)
    manifest = json.dumps({"commit": commit, "ref": reference, "source": name, "sha256": digest,
                           "submodules": submodules}, indent=2).encode() + b"\n"
    save(io.BytesIO(manifest), ordinary(output / f"source-{commit}.json"), len(manifest),
         hashlib.sha256(manifest).hexdigest())
    return name


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--ref", required=True, help="Full ref of the version to archive")
    parser.add_argument("--platform", required=True, choices=("windows", "macos"))
    parser.add_argument("archive")
    args = parser.parse_args()
    repo = local_path(args.repo)
    output = local_path(args.archive) / LABELS[args.platform] / "Sources"
    if repo == output or repo in output.parents:
        parser.error("Choose an archive outside the checkout")
    print(collect(repo, args.ref, output))


if __name__ == "__main__":
    main()
