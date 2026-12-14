"""Import and attach the one-clip Voice C.1 pilot without downloading media."""
import argparse
from contextlib import contextmanager
import hashlib
import io
import os
from pathlib import Path
import stat
import tempfile
from zipfile import BadZipFile, ZipFile, is_zipfile

NAME = "RebornVoice.C1"
DLL = "RebornVoice.dll"
KEY = "CIRI_CIRILLA_01040512"
MODES = ("disabled", "en-wem", "ru-pcm")
AUDIO = {
    KEY + ".en.wem": (26198, "ba293c763110b6ebb047c890d0371b1cbbcfa9390bf949c3dac2f7417d602247"),
    KEY + ".ru.wav": (461032, "9912379f77c6afe1fdf32c9c67c7d7ff42d4bce1d2eae5df66bdde9c2754fcb0"),
}
LIB_LIMIT = 256 * 1024
ZIP_LIMIT = 1024 * 1024


def ordinary(path):
    for entry in reversed((path, *path.parents)):
        try:
            info = entry.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError(f"Voice pilot refuses a linked path: {entry.name}")
        if entry != path and not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"Voice pilot expects a directory: {entry.name}")
    return path


def small_file(path, limit):
    path = ordinary(path)
    if not stat.S_ISREG(path.stat().st_mode):
        raise ValueError(f"Voice pilot expects a regular file: {path.name}")
    with path.open("rb") as stream:
        return read_bounded(stream, limit)


def read_bounded(stream, limit):
    data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Voice pilot file exceeds its limit.")
    return data


def sums(payload):
    refs = dict(line.split("  ", 1)[::-1] for line in payload.decode("ascii").splitlines())
    if refs != {name: pin for name, (_, pin) in AUDIO.items()}:
        raise ValueError("Voice pilot checksums differ from the approved one-clip package.")
    return "".join(f"{digest}  {name}\n" for name, digest in sorted(refs.items())).encode("ascii")


def validate(read):
    payload = {}
    payload["SHA256SUMS"] = sums(read("SHA256SUMS", 512))
    for name, (size, pin) in AUDIO.items():
        data = read(name, size)
        if len(data) != size or hashlib.sha256(data).hexdigest() != pin:
            raise ValueError(f"Voice pilot checksum mismatch: {name}")
        payload[name] = data
    return payload


def directory_payload(source):
    return validate(lambda name, limit: small_file(source / name, limit))


def save_files(folder, payload):
    for name, data in payload.items():
        with (folder / name).open("xb") as stream:
            stream.write(data)


def import_pack(root, source):
    source = ordinary(source)
    if source.is_dir():
        payload = directory_payload(source)
    else:
        raw = small_file(source, ZIP_LIMIT)
        if not is_zipfile(io.BytesIO(raw)):
            raise ValueError("Select the private Voice C.1 ZIP or folder.")
        with ZipFile(io.BytesIO(raw)) as archive:
            names = archive.namelist()
            if len(names) != 3 or set(names) != {*AUDIO, "SHA256SUMS"}:
                raise ValueError("The voice ZIP must contain two audio files and SHA256SUMS at its root.")

            def read(name, limit):
                info = archive.getinfo(name)
                if info.orig_filename != name or info.file_size > limit or stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG):
                    raise ValueError("Invalid voice ZIP member.")
                with archive.open(info) as stream:
                    return read_bounded(stream, limit)

            payload = validate(read)

    target = ordinary(root / "Dependencies" / NAME)
    if target.exists():
        directory_payload(target)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".voice-", dir=target.parent) as temp:
        stage = Path(temp) / NAME
        stage.mkdir(mode=0o700)
        save_files(stage, payload)
        stage.rename(target)


def targets(root):
    parent = ordinary(root / "Game" / "Client" / "Plugins")
    return ordinary(parent / DLL), ordinary(parent / NAME)


def needs_cleanup(root):
    return any(path.exists() for path in targets(root))


def cleanup(root, module):
    dll, folder = targets(root)
    if not dll.exists() and not folder.exists():
        return
    if dll.exists() and small_file(dll, LIB_LIMIT) != small_file(module, LIB_LIMIT):
        raise ValueError("A different RebornVoice.dll is already present in Plugins.")
    files = list(folder.iterdir()) if folder.exists() else []
    for path in files:
        if path.name in AUDIO:
            size, digest = AUDIO[path.name]
            data = small_file(path, size)
            if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
                raise ValueError("Existing Voice pilot session contains unexpected audio.")
        elif path.name == "MODE":
            if small_file(path, 16) not in (b"en-wem\n", b"ru-pcm\n"):
                raise ValueError("Existing Voice pilot session contains an unexpected mode.")
        elif path.name == "SHA256SUMS":
            sums(small_file(path, 512))
        else:
            raise ValueError("Existing Voice pilot session contains an unknown file.")
    dll.unlink(missing_ok=True)
    for path in files:
        path.unlink()
    if folder.exists():
        folder.rmdir()


def attach(root, module, mode):
    if mode not in MODES:
        raise ValueError("Unknown voice pilot mode.")
    cleanup(root, module)
    if mode == "disabled":
        return
    payload = directory_payload(ordinary(root / "Dependencies" / NAME))
    payload["MODE"] = (mode + "\n").encode("ascii")
    dll, folder = targets(root)
    binary = small_file(module, LIB_LIMIT)
    dll.parent.mkdir(parents=True, exist_ok=True)
    try:
        # Prepare both parts off their final names. The plugin cannot observe
        # partial files, including after a launcher process is interrupted.
        with tempfile.TemporaryDirectory(prefix=".voice-", dir=dll.parent) as temp:
            stage = Path(temp)
            (stage / NAME).mkdir(mode=0o700)
            save_files(stage / NAME, payload)
            (stage / DLL).write_bytes(binary)
            (stage / NAME).rename(folder)
            (stage / DLL).rename(dll)
    except OSError:
        cleanup(root, module)
        raise


@contextmanager
def session(root, module, mode):
    attach(root, module, mode)
    try:
        yield
    finally:
        if mode != "disabled":
            cleanup(root, module)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("import").add_argument("source", type=Path)
    start = sub.add_parser("attach")
    start.add_argument("module", type=Path)
    start.add_argument("mode", choices=MODES)
    sub.add_parser("cleanup").add_argument("module", type=Path)
    args = parser.parse_args()
    root = ordinary(args.root.absolute())
    try:
        if args.command == "import":
            import_pack(root, args.source.absolute())
        elif args.command == "attach":
            attach(root, args.module.absolute(), args.mode)
        else:
            cleanup(root, args.module.absolute())
    except (OSError, ValueError, BadZipFile) as error:
        parser.exit(1, f"Voice C.1: {error}\n")


if __name__ == "__main__":
    main()
