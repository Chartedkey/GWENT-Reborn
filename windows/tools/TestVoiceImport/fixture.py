"""Prepare synthetic Voice media in a disposable copy of the package for GUI tests."""
from hashlib import sha256
from pathlib import Path
import sys
from zipfile import ZipFile

package, zip_path = map(Path, sys.argv[1:])
key = "CIRI_CIRILLA_01040512"
samples = {key + ".en.wem": b"synthetic WEM", key + ".ru.wav": b"synthetic PCM"}
pins = {name: (len(data), sha256(data).hexdigest()) for name, data in samples.items()}
with ZipFile(zip_path, "w") as archive:
    for name, data in samples.items():
        archive.writestr(name, data)
    archive.writestr("SHA256SUMS", "".join(f"{digest}  {name}\n" for name, (_, digest) in pins.items()))

tool = package / "tools/voice_pilot.py"
original = tool.read_bytes()
needle = b'if __name__ == "__main__":'
assert original.count(needle) == 1
modified = original.replace(needle, f"AUDIO = {pins!r}\n\n{needle.decode()}".encode("ascii"))
tool.write_bytes(modified)

manifest = package / "SHA256SUMS"
prior = f"{sha256(original).hexdigest()}  tools/voice_pilot.py".encode("ascii")
updated = f"{sha256(modified).hexdigest()}  tools/voice_pilot.py".encode("ascii")
sums = manifest.read_bytes()
assert sums.count(prior) == 1
manifest.write_bytes(sums.replace(prior, updated))
