"""Repackage the accepted Windows release with only the hotfix launcher assembly."""
from hashlib import sha256
from pathlib import Path
import sys
from zipfile import ZipFile, ZIP_DEFLATED

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from BuildUpdate import build

package, assembly, assets = map(Path, sys.argv[1:])
manifest = package / "SHA256SUMS"
sums = dict(line.split("  ", 1)[::-1] for line in manifest.read_text("ascii").splitlines())
changes = {
    "GWENT-Reborn.dll": assembly.read_bytes(),
    "REBORN-VERSION": b"0.3.3-test.27\r\n",
}
for name, data in changes.items():
    assert sha256((package / name).read_bytes()).hexdigest() == sums[name]
    (package / name).write_bytes(data)
    sums[name] = sha256(data).hexdigest()

manifest.write_bytes("".join(f"{digest}  {name}\r\n" for name, digest in sums.items()).encode("ascii"))
build(package.resolve(), assets, "0.3.3-test.27")
(assets / "REBORN-UPDATE.json").rename(assets / "REBORN-STORAGE-UPDATE.json")
with ZipFile(assets / "GWENT-Reborn-Storage-Windows-x64.zip", "w", ZIP_DEFLATED) as archive:
    for name in (*sums, "SHA256SUMS"):
        archive.write(package / name, name)
(assets / "UPDATE-SHA256SUMS").write_bytes("".join(
    f"{sha256(file.read_bytes()).hexdigest()}  {file.name}\r\n" for file in sorted(assets.iterdir())
).encode("ascii"))
