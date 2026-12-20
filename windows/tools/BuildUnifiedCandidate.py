"""Repackage the accepted Windows core while preserving every runtime component."""
from hashlib import sha256
from pathlib import Path
import sys
from zipfile import ZipFile, ZIP_DEFLATED

from BuildUpdate import build

package, binaries, assets = map(Path, sys.argv[1:4])
version = "0.3.3-test.28"
manifest = package / "SHA256SUMS"
sums = dict(line.split("  ", 1)[::-1] for line in manifest.read_text("ascii").splitlines())
runtime_before = {name: digest for name, digest in sums.items() if name.startswith("runtime/")}
tools = Path(__file__).resolve().parents[2] / "tools"
changes = {
    "GWENT-Reborn.dll": (binaries / "GWENT-Reborn.dll").read_bytes(),
    "Core.dll": (binaries / "Core.dll").read_bytes(),
    "tools/storage_maintenance.py": (tools / "storage_maintenance.py").read_bytes(),
    "tools/unified_profiles.py": (tools / "unified_profiles.py").read_bytes(),
    "REBORN-VERSION": (version + "\r\n").encode("ascii"),
}
if sys.argv[4:] == ["--presence"]:
    version = "0.3.3-test.36"
    changes["GWENT-Reborn.exe"] = (binaries / "GWENT-Reborn.exe").read_bytes()
    for filename in ("tavern.py", "tavern.json", "tavern-notices.txt"):
        changes["tools/" + filename] = (tools / filename).read_bytes()
    for file in ("profile_sync.py","profile_contract.py"):
        changes["tools/"+file] = (tools/file).read_bytes()
    changes["REBORN-VERSION"] = (version + "\r\n").encode("ascii")
    changes["tools/diagnostic_export.py"] = (tools / "diagnostic_export.py").read_bytes()
    for filename in ("linked.py", "launcher_service.py", "core.py", "wire.py"):
        changes["tools/lan/" + filename] = (tools / "lan-core" / filename).read_bytes()
    lan = tools / "lan-core/client"
    data = (lan / "RebornLan.dll").read_bytes()
    if sha256(data).hexdigest() != (lan / "RebornLan.sha256").read_text().strip():
        raise ValueError("LAN client hash mismatch")
    changes["tools/lan/RebornLan.dll"] = data
    for relative in ("GwentAI.dll", "host/GwentAI.dll", "host-core/GwentAI.dll"):
        name = "runtime/ai/dist/" + relative
        if runtime_before[name] != "3c63e050e498bc922cc8e235aaff896ca076caf399feb7220d969a6fa138e768":
            raise ValueError("Expected unchanged test.29 AI binaries")
elif len(sys.argv) != 4:
    raise ValueError("Unsupported candidate mode")
for name, data in changes.items():
    path = package / name
    if name in sums and sha256(path.read_bytes()).hexdigest() != sums[name]:
        raise ValueError(f"Baseline checksum mismatch: {name}")
    path.write_bytes(data)
    sums[name] = sha256(data).hexdigest()

assert {name: digest for name, digest in sums.items() if name.startswith("runtime/")} == runtime_before
manifest.write_bytes("".join(f"{digest}  {name}\r\n" for name, digest in sorted(sums.items())).encode("ascii"))
build(package.resolve(), assets, version)
(assets / "REBORN-UPDATE.json").rename(assets / "REBORN-STORAGE-UPDATE.json")
with ZipFile(assets / "GWENT-Reborn-Storage-Windows-x64.zip", "w", ZIP_DEFLATED) as archive:
    for name in (*sums, "SHA256SUMS"):
        archive.write(package / name, name)
(assets / "UPDATE-SHA256SUMS").write_bytes("".join(
    f"{sha256(file.read_bytes()).hexdigest()}  {file.name}\r\n" for file in sorted(assets.iterdir())
).encode("ascii"))
