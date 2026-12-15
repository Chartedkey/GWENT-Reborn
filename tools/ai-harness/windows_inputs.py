"""Windows proof preflight. Never distribute or execute unverified game files."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
from urllib.request import urlopen
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from proof import LOCK, REFERENCE, verify
from run import digest, prior_checksum


def mirror(entry, work):
    url = entry["target_url"]
    if not url.startswith("https://github.com/Chartedkey/GWENT-Reborn/releases/download/"):
        raise ValueError("Only the project mirror is allowed")
    target = work / entry["file"]
    subprocess.run(["curl.exe", "-fsSL", "--proto", "=https", "--proto-redir", "=https",
                    "--max-time", "120", url, "-o", str(target)], check=True)
    if target.stat().st_size != entry["size_bytes"] or digest(target) != entry["sha256"]:
        raise ValueError(f"Checksum mismatch for {entry['id']}")
    return target


def collect(package, root, sources, label):
    # Extract only pinned payloads. The roster is pinned as a sorted set.
    names = {Path(key).name.lower() for key in LOCK}
    with ZipFile(package) as archive:
        for item in archive.infolist():
            path = PurePosixPath(item.filename.replace("\\", "/"))
            if item.is_dir() or item.file_size > 32 * 1024**2:
                continue
            roster = (path.parent.name == "roster" and path.suffix == ".json"
                      and all(c.isascii() and (c.isalnum() or c in "-_.") for c in path.name))
            if path.name.lower() not in names and not roster:
                continue
            data = archive.read(item)
            calculated = hashlib.sha256(data).hexdigest()
            targets = [key for key, expected in LOCK.items() if calculated == expected]
            if roster:
                targets.append("prior/roster/" + path.name)
            for key in targets:
                out = root / key
                if out.exists():
                    if digest(out) != calculated:
                        raise ValueError("Conflicting sources")
                    continue
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(data)
                sources[key] = label


def main():
    private = os.environ.pop("REBORN_AI_HARNESS_INPUTS_URL", "")
    work = Path(os.environ["RUNNER_TEMP"]) / "proof-work"
    root = work / "inputs"
    root.mkdir(parents=True)
    registry = json.loads((HERE.parents[1] / "dependencies/registry.json").read_bytes())
    components = {c["id"]: c for c in registry["components"]}
    verified, sources = {}, {}
    for key, item in components.items():
        if key in {"dotnet-runtime-win", "melonloader", "gwent-ai"} or key.startswith("nuget-"):
            package = mirror(item, work)
            verified[key] = item["sha256"]
            if key == "dotnet-runtime-win":
                with ZipFile(package) as archive:
                    archive.extractall(work / "runtime")
            else:
                collect(package, root, sources, key)

    # Optional existing project-private, read-only HTTPS input. No third-party
    # fallback, no upload, no URL in child processes, output or error messages.
    if private:
        if not private.startswith("https://"):
            raise ValueError("HTTPS required for project storage")
        archive = work / "private.zip"
        try:
            with urlopen(private, timeout=90) as response, archive.open("xb") as dest:
                if not response.url.startswith("https://"):
                    raise ValueError()
                shutil.copyfileobj(response, dest)
            collect(archive, root, sources, "private")
        except Exception:
            raise RuntimeError("Private project input unavailable or invalid") from None

    missing = {key: expected for key, expected in LOCK.items() if not (root / key).is_file()}
    if not (root / "prior/layers.json").exists() or not list((root / "prior/roster").glob("*.json")):
        missing["prior/roster/*.json + layers.json"] = REFERENCE["engine"]["prior_sha256"]
    elif prior_checksum(root / "prior") != REFERENCE["engine"]["prior_sha256"]:
        raise ValueError("Roster digest mismatch")
    sdk = subprocess.check_output(["dotnet", "--version"], text=True, cwd=HERE).strip()
    if sdk != REFERENCE["dotnet_sdk"]:
        missing[".NET SDK 10.0.404 x64"] = components["dotnet-sdk-windows"]["sha256"]
    if not missing:
        verify(root)
    status = "blocked" if missing else "ready"
    result = dict(status=status, sdk=sdk, platform="windows-2025", verified_packages=verified,
                  staged_files=len(sources), missing=missing,
                  private_source_configured=bool(private),
                  original_client_policy=components["original-client"]["status"])
    target = Path("evidence")
    target.mkdir()
    (target / "preflight.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print(f"status={status}", file=out)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
        print("## Windows AI vs AI · " + status, file=out)
        print(f"{len(verified)} verified project packages. {len(missing)} missing inputs.", file=out)
        if missing:
            print("No matches started. See preflight.json for required SHA-256 values.", file=out)
            print("::warning::Real matches blocked by missing private inputs. No simulated results.")


if __name__ == "__main__":
    main()
