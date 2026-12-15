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
if len(sys.argv) == 5:
    version = "0.3.3-test.29"
    changes["REBORN-VERSION"] = (version + "\r\n").encode("ascii")
    changes["tools/diagnostic_export.py"] = (tools / "diagnostic_export.py").read_bytes()
    lan = tools / "lan-core/client"
    data = (lan / "RebornLan.dll").read_bytes()
    if sha256(data).hexdigest() != (lan / "RebornLan.sha256").read_text().strip():
        raise ValueError("LAN client hash mismatch")
    changes["tools/lan/RebornLan.dll"] = data
    for relative in ("GwentAI.dll", "host/GwentAI.dll", "host-core/GwentAI.dll"):
        name = "runtime/ai/dist/" + relative
        if runtime_before[name] != "b2adba5d9dd8f818a596284ff30fb2a8582f9ed876db7ec8b26c733be7a8904f":
            raise ValueError("Expected the test.28 AI binaries")
        changes[name] = Path(sys.argv[4]).read_bytes()
        runtime_before[name] = sha256(changes[name]).hexdigest()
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
