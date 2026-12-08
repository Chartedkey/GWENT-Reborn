"""Validate the macOS 15 build outputs and install the app-local runtime."""
from pathlib import Path
import hashlib
import shutil
import struct
import sys
import tarfile

COMPONENTS = {
    "mono-x86_64/bin/mono": 0x01000007,
    "nginx/sbin/nginx": 0x0100000C,
    "session_net.dylib": 0x01000007,
}


def macho_target(path):
    with path.open("rb") as stream:
        magic, cpu, _, _, count, size, _, _ = struct.unpack("<8I", stream.read(32))
        if magic != 0xFEEDFACF or count > 1000 or size > 1_000_000:
            raise ValueError(f"Expected a single-architecture 64-bit Mach-O: {path.name}")
        commands = stream.read(size)
    offset = 0
    for _ in range(count):
        command, length = struct.unpack_from("<II", commands, offset)
        if length < 8 or offset + length > len(commands):
            raise ValueError(f"Malformed Mach-O load commands: {path.name}")
        if command in (0x24, 0x32):
            (minimum,) = struct.unpack_from("<I", commands, offset + (8 if command == 0x24 else 12))
            return cpu, (minimum >> 16, minimum >> 8 & 255, minimum & 255)
        offset += length
    raise ValueError(f"No macOS deployment target: {path.name}")


def validate(root):
    for name, expected_cpu in COMPONENTS.items():
        binary = (root / name).resolve(strict=True)
        if not binary.is_relative_to(root.resolve()):
            raise ValueError(f"Support executable is outside the distribution: {name}")
        cpu, target = macho_target(binary)
        if cpu != expected_cpu or target > (15, 0, 0):
            raise ValueError(f"Incompatible support binary: {name}, CPU={cpu:#x}, minimum={target}")
        print(f"{name}: CPU={cpu:#x}, minimum={'.'.join(map(str, target))}", flush=True)


def install(archive, ai, temporary):
    with archive.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    reference = archive.with_suffix(".xz.sha256").read_text().split()[0]
    if actual != reference:
        raise ValueError("Support archive SHA-256 mismatch")
    with tarfile.open(archive, "r:xz") as source:
        source.extractall(temporary, filter="data")
    validate(temporary)
    local = ai / ".local"
    local.mkdir()
    for name in ("nginx", "mono-x86_64"):
        shutil.move(temporary / name, local / name)
    shutil.copyfile(temporary / "session_net.dylib", ai / "dist/session_net.dylib")


if __name__ == "__main__":
    validate(Path(sys.argv[1]))
