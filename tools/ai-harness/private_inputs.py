"""W1.2: the exact private subset of the 4B-1C inputs. No network on packing."""
import hashlib
import os
from pathlib import Path
import stat
import sys
from tempfile import TemporaryFile
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from proof import LOCK, verify

PRIVATE = {name: sha for name, sha in LOCK.items()
           if name.startswith("client/") or name == "host/GwentAI.dll"}
COUNT = 116
SIZE = 37_563_465
MAX_ARCHIVE = 40 * 1024**2


def validated(archive):
    """Reject unexpected, duplicate, missing or corrupt members before staging any."""
    with ZipFile(archive) as package:
        members = package.infolist()
        if (len(members) != COUNT or len(PRIVATE) != COUNT
                or {m.orig_filename for m in members} != set(PRIVATE)
                or sum(m.file_size for m in members) != SIZE):
            raise ValueError("Unexpected private input inventory")
        payloads = {}
        for item in members:
            name = item.orig_filename
            if (item.filename != name or item.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                    or item.flag_bits & 1 or stat.S_IFMT(item.external_attr >> 16) not in (0, stat.S_IFREG)):
                raise ValueError("Unsafe private member")
            data = package.read(item)
            if len(data) != item.file_size or hashlib.sha256(data).hexdigest() != PRIVATE[name]:
                raise ValueError("Private member SHA-256 mismatch")
            payloads[name] = data
        return payloads


def pack(source, target):
    if target.resolve().is_relative_to(HERE.parents[1]):
        raise ValueError("Keep the private archive outside the repository")
    verify(source)
    with target.open("xb") as output:
        try:
            if os.name == "posix":
                os.fchmod(output.fileno(), 0o600)
            with ZipFile(output, "w") as package:
                for name in sorted(PRIVATE):
                    info = ZipInfo(name, (2020, 1, 1, 0, 0, 0))
                    info.compress_type = ZIP_DEFLATED
                    package.writestr(info, (source / name).read_bytes())
            output.flush()
            validated(target)
        except BaseException:
            output.close()
            target.unlink(missing_ok=True)
            raise


def stage(archive, root):
    data = validated(archive)
    for name, body in data.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as f:
            f.write(body)
    verify(root)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def receive(url, root, token=""):
    # A direct signed URL or a dedicated read-only token, never a GitHub token.
    # Both credentials come from this step's environment. No redirects, no URLs in logs.
    try:
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname or parts.username is not None or parts.fragment:
            raise ValueError()
        headers = {"Authorization": "Bearer " + token} if token else {}
        with TemporaryFile(dir=root.parent) as archive:
            with build_opener(NoRedirect()).open(Request(url, headers=headers), timeout=90) as response:
                if response.status != 200:
                    raise ValueError()
                while chunk := response.read(256 * 1024):
                    if archive.tell() + len(chunk) > MAX_ARCHIVE:
                        raise ValueError()
                    archive.write(chunk)
            archive.seek(0)
            stage(archive, root)
    except Exception:
        raise RuntimeError("Private HTTPS transfer or exact 4B-1C validation failed") from None


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("Expected local verified input directory and new private ZIP path")
    pack(Path(sys.argv[1]), Path(sys.argv[2]))
