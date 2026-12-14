"""Prepare the two private Voice C.1 inputs from a verified Voice A.2 ZIP."""
import argparse
import ctypes
import ctypes.util
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dependency_archive import local_path, publish
from voice_archive import verify_zip

KEY = "CIRI_CIRILLA_01040512"
BUNDLE = "Native/Gwent_Data/StreamingAssets/AssetBundles/audio/highend/vo/en-us"
BUNDLE_SHA = "a7723811365431d371dea9141e2997bdb322ce628fd1099b141d1ae781e26fa9"
MP3_SHA = "ba6515c57c28f6d60c3ecc9118f9100f96d0c6971d430de32217460ed816fb7a"


def read_exact(stream, size):
    data = stream.read(size)
    if len(data) != size:
        raise ValueError("Truncated UnityFS bundle")
    return data


def fields(stream, fmt):
    return struct.unpack(fmt, read_exact(stream, struct.calcsize(fmt)))


def header_string(stream):
    value = bytearray()
    for _ in range(64):
        char = read_exact(stream, 1)
        if char == b"\0":
            return bytes(value)
        value.extend(char)
    raise ValueError("Invalid UnityFS header")


def inflate(data, encoding, size):
    if not 0 < size <= 64 * 1024 * 1024:
        raise ValueError("Invalid UnityFS block bounds")
    if encoding == 0 and len(data) == size:
        return data
    if encoding not in (2, 3):
        raise ValueError("Unexpected UnityFS compression")
    try:
        from lz4.block import decompress
    except ImportError:
        library = ctypes.util.find_library("lz4")
        if not library:
            raise RuntimeError("The preparation workstation needs liblz4 or the Python lz4 package")
        decoder = ctypes.CDLL(library).LZ4_decompress_safe
        decoder.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
        decoder.restype = ctypes.c_int
        output = ctypes.create_string_buffer(size)
        if decoder(data, output, len(data), size) != size:
            raise ValueError("Invalid LZ4 block")
        return output.raw
    return decompress(data, uncompressed_size=size)


def english_wem(bundle):
    if sha256(bundle).hexdigest() != BUNDLE_SHA:
        raise ValueError("Expected the pinned original EN battlecry bundle")
    stream = BytesIO(bundle)
    if header_string(stream) != b"UnityFS" or fields(stream, ">I") != (6,):
        raise ValueError("Unexpected UnityFS version")
    header_string(stream)
    header_string(stream)
    _, packed, unpacked, flags = fields(stream, ">QIII")
    if flags & 0x280:
        raise ValueError("Unexpected UnityFS block table layout")
    table = BytesIO(inflate(read_exact(stream, packed), flags & 0x3f, unpacked))
    read_exact(table, 16)
    count, = fields(table, ">I")
    blocks = [fields(table, ">IIH") for _ in range(count)]
    raw = b"".join(inflate(read_exact(stream, size), encoding & 0x3f, total)
                   for total, size, encoding in blocks)
    name = KEY.encode("ascii")
    # Match the exact serialized TextAsset name with length and alignment,
    # then read the immediately following byte-array field of that object.
    tag = struct.pack("<I", len(name)) + name + bytes(-len(name) % 4)
    start = raw.find(tag)
    if start < 0 or raw.find(tag, start + 1) != -1:
        raise ValueError("Missing or ambiguous original voice TextAsset")
    size, = struct.unpack_from("<I", raw, start + len(tag))
    offset = start + len(tag) + 4
    wem = raw[offset:offset + size]
    if (len(wem) != size or size > 1024 * 1024 or wem[:4] != b"RIFF"
            or wem[8:16] != b"WAVEfmt " or struct.unpack_from("<I", wem, 4)[0] + 8 != size):
        raise ValueError("The selected TextAsset is not the expected complete WEM")
    return wem


def prepare(source, output, ffmpeg):
    verify_zip(source)
    if output.exists():
        raise FileExistsError(output)
    with ZipFile(source) as archive:
        en = english_wem(archive.read(BUNDLE))
        mp3 = archive.read(f"MP3/objects/{MP3_SHA}.mp3")
        if sha256(mp3).hexdigest() != MP3_SHA:
            raise ValueError("The pilot MP3 differs from Voice A.2")
    with tempfile.TemporaryDirectory(prefix=".voice-c1-", dir=output.parent) as temp:
        stage = Path(temp) / "pack"
        stage.mkdir()
        en_path = stage / f"{KEY}.en.wem"
        en_path.write_bytes(en)
        ru_path = stage / f"{KEY}.ru.wav"
        subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-xerror", "-f", "mp3", "-i", "pipe:0",
                        "-map", "0:a:0", "-map_metadata", "-1", "-fflags", "+bitexact",
                        "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", "-f", "wav", str(ru_path)],
                       input=mp3, timeout=30, check=True)
        checksums = "".join(f"{sha256(path.read_bytes()).hexdigest()}  {path.name}\n"
                            for path in (en_path, ru_path))
        (stage / "SHA256SUMS").write_text(checksums, encoding="ascii")
        publish(stage, output)
    print(checksums, end="")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("voice_a2_zip")
    parser.add_argument("new_private_pack")
    parser.add_argument("--ffmpeg", default="ffmpeg")
    options = parser.parse_args()
    prepare(local_path(options.voice_a2_zip), local_path(options.new_private_pack), options.ffmpeg)
