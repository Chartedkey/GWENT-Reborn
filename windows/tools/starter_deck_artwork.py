"""Generate a private, versioned Starter Deck cache from the installed client."""
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import struct
import sys
import tempfile

VERSION = 1
SIZE = (520, 730)
MAX_PNG = 2 * 1024 * 1024
PNG_HEADER = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + struct.pack(">II", *SIZE)
BUNDLE_DIR = Path("Gwent_Data/StreamingAssets/AssetBundles/cardassets/fronts")
BUNDLES = {
    "medium": (961075, "37285748f320472c51d5af7122f55aef74209baa0a9b0d3fe668d8efac52fe2d"),
    "highuber": (9626867, "c406d0bcface5e6c083282e95a1f575b623eb095b7e2ce39a2e3920313ee98e0"),
}
FAN = (
    ("Skellige", 107, 425, 22),
    ("Scoiatael", 413, 425, -22),
    ("Northern", 182, 449, 12),
    ("Nilfgaard", 338, 449, -12),
    ("Monsters", 260, 463, 0),
)


def verified_bundle(client):
    for name, (size, digest) in BUNDLES.items():
        path = client / BUNDLE_DIR / name
        try:
            with path.open("rb") as stream:
                data = stream.read(size + 1)
        except OSError:
            continue
        if len(data) == size and hashlib.sha256(data).hexdigest() == digest:
            return data
    raise ValueError("No verified Open Beta cardback bundle")


def compose(client):
    import UnityPy
    from PIL import Image

    assets = UnityPy.load(verified_bundle(client))
    names = {faction + "_LargeCardMesh_CardBack" for faction, *_ in FAN}
    backs = {}
    for entry in assets.objects:
        if entry.type.name != "Texture2D":
            continue
        name = entry.peek_name()
        if name in names:
            if name in backs:
                raise ValueError("Duplicate cardback: " + name)
            backs[name] = entry.read().image.convert("RGBA")
    if set(backs) != names:
        raise ValueError("Original faction cardbacks are missing")

    width, height = SIZE
    background = []
    for y in range(height):
        dy = (height - 1 - y - 445) / 390
        for x in range(width):
            light = max(0, 1 - ((x - 260) / 310) ** 2 - dy ** 2)
            background.append((int(13 + 36 * light), int(11 + 24 * light), int(9 + 12 * light), 255))
    artwork = Image.new("RGBA", SIZE)
    artwork.putdata(background)
    for faction, x, y, angle in FAN:
        source = backs[faction + "_LargeCardMesh_CardBack"]
        # The original square texture contains the card in its top-left UV region.
        w, h = source.size
        card = source.resize(
            (144, 196), Image.Resampling.BILINEAR,
            box=(w * .018, h * .018, w * .498, h * .671),
        )
        if card.getpixel((72, 98))[3] < 128:
            raise ValueError("Empty cardback: " + faction)
        card = card.rotate(angle, Image.Resampling.BICUBIC, expand=True)
        artwork.alpha_composite(card, (x - card.width // 2, height - y - card.height // 2))
    output = BytesIO()
    artwork.save(output, "PNG")
    return output.getvalue()


def digest_png(data):
    if len(data) > MAX_PNG or not data.startswith(PNG_HEADER):
        raise ValueError("Unexpected Starter Deck image format")
    return hashlib.sha256(data).hexdigest()


def read_bounded(path, maximum):
    with path.open("rb") as stream:
        return stream.read(maximum + 1)


def atomic_write(path, data):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def ensure_artwork(client, png):
    receipt = png.with_suffix(".json")
    try:
        metadata = read_bounded(receipt, 512)
        if len(metadata) <= 512:
            data = read_bounded(png, MAX_PNG)
            digest = digest_png(data)
            if json.loads(metadata) == {"version": VERSION, "size": len(data), "sha256": digest}:
                return digest
    except (OSError, ValueError):
        pass

    data = compose(client)
    digest = digest_png(data)
    png.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(png, data)
    atomic_write(receipt, json.dumps({"version": VERSION, "size": len(data), "sha256": digest}).encode("ascii"))
    return digest


if __name__ == "__main__":
    try:
        print(ensure_artwork(Path(sys.argv[1]), Path(sys.argv[2])))
    except Exception as error:
        print(f"Starter Deck artwork unavailable: {type(error).__name__}: {error}", file=sys.stderr)
        sys.exit(1)
