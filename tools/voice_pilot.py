"""Import and attach an offline Voice C.1 or C.2 pilot without downloading media."""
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
FOLTEST = "foltest-ru"
C2_NAME = "RebornVoice.C2"
C2_DLL = C2_NAME + ".dll"
C2_SHA = "37c423b84645db97c23d37c41a04d04ab5d33850e0a5bf5a9fdcee469f48b4a2"
# Earlier builds are recognized for cleanup only, never for playback.
C2_PREVIOUS_SHA = {
    "588e19006e4e14412329a4c64161c4f22702d82583ecb534ca34ee7d62313a00",
    "66a1375e374debbccfeb551b3e3c2f397317c940336c5c2cdde1773e28322191",
}
MODES = ("disabled", "en-wem", "ru-pcm", FOLTEST)
C2_AUDIO = {
    "VO_FLTS_000811_0001.ru.wav": (488680, "f407718be26e9c2fcdd60a2a936d7372bb53be5c7b13463afadde14584e15971"),
    "VO_FLTS_000811_0002.ru.wav": (350440, "ef71aaab81b7ffc320dd8f6621c17bce51e80e4722f3bc9a80ce114d1deba6f2"),
    "VO_FLTS_000811_0004.ru.wav": (511720, "98457718feb4d8a98815f2214a7290e09612bab466796754343cd9ff4c592730"),
}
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


def sums(payload, audio):
    refs = dict(line.split("  ", 1)[::-1] for line in payload.decode("ascii").splitlines())
    if refs != {name: pin for name, (_, pin) in audio.items()}:
        raise ValueError("Voice pilot checksums differ from the approved package.")
    return "".join(f"{digest}  {name}\n" for name, digest in sorted(refs.items())).encode("ascii")


def validate(read, audio):
    payload = {}
    payload["SHA256SUMS"] = sums(read("SHA256SUMS", 512), audio)
    for name, (size, pin) in audio.items():
        data = read(name, size)
        if len(data) != size or hashlib.sha256(data).hexdigest() != pin:
            raise ValueError(f"Voice pilot checksum mismatch: {name}")
        payload[name] = data
    return payload


def directory_payload(source, audio):
    return validate(lambda name, limit: small_file(source / name, limit), audio)


def identify(names):
    for folder, audio in ((NAME, AUDIO), (C2_NAME, C2_AUDIO)):
        if len(names) == len(audio) + 1 and set(names) == {*audio, "SHA256SUMS"}:
            return folder, audio
    raise ValueError("Select exactly one complete private Voice C.1 or C.2 package.")


def save_files(folder, payload):
    for name, data in payload.items():
        with (folder / name).open("xb") as stream:
            stream.write(data)


def import_pack(root, source):
    source = ordinary(source)
    if source.is_dir():
        pack, audio = identify([item.name for item in source.iterdir()])
        payload = directory_payload(source, audio)
    else:
        raw = small_file(source, ZIP_LIMIT)
        if not is_zipfile(io.BytesIO(raw)):
            raise ValueError("Select the private Voice C.1 or C.2 ZIP or folder.")
        with ZipFile(io.BytesIO(raw)) as archive:
            pack, audio = identify(archive.namelist())

            def read(name, limit):
                info = archive.getinfo(name)
                if info.orig_filename != name or info.file_size > limit or stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG):
                    raise ValueError("Invalid voice ZIP member.")
                with archive.open(info) as stream:
                    return read_bounded(stream, limit)

            payload = validate(read, audio)

    target = ordinary(root / "Dependencies" / pack)
    if target.exists():
        directory_payload(target, audio)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".voice-", dir=target.parent) as temp:
        stage = Path(temp) / pack
        stage.mkdir(mode=0o700)
        save_files(stage, payload)
        stage.rename(target)


def targets(root, pack=NAME):
    parent = ordinary(root / "Game" / "Client" / "Plugins")
    return ordinary(parent / (C2_DLL if pack == C2_NAME else DLL)), ordinary(parent / pack)


def needs_cleanup(root):
    return any(path.exists() for pack in (NAME, C2_NAME) for path in targets(root, pack))


def cleanup(root, module):
    _cleanup(root, module, NAME, AUDIO, (b"en-wem\n", b"ru-pcm\n"))
    _cleanup(root, module.with_name(C2_DLL), C2_NAME, C2_AUDIO, (b"foltest-ru\n",))


def _cleanup(root, module, pack, audio, modes):
    dll, folder = targets(root, pack)
    if not dll.exists() and not folder.exists():
        return
    if dll.exists():
        existing = small_file(dll, LIB_LIMIT)
        previous = pack == C2_NAME and hashlib.sha256(existing).hexdigest() in C2_PREVIOUS_SHA
        if not previous and existing != small_file(module, LIB_LIMIT):
            raise ValueError("A different voice module is already present in Plugins.")
    files = list(folder.iterdir()) if folder.exists() else []
    for path in files:
        if path.name in audio:
            size, digest = audio[path.name]
            data = small_file(path, size)
            if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
                raise ValueError("Existing Voice pilot session contains unexpected audio.")
        elif path.name == "MODE":
            if small_file(path, 16) not in modes:
                raise ValueError("Existing Voice pilot session contains an unexpected mode.")
        elif path.name == "SHA256SUMS":
            sums(small_file(path, 512), audio)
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
    pack, audio = (C2_NAME, C2_AUDIO) if mode == FOLTEST else (NAME, AUDIO)
    payload = directory_payload(ordinary(root / "Dependencies" / pack), audio)
    payload["MODE"] = (mode + "\n").encode("ascii")
    dll, folder = targets(root, pack)
    binary = small_file(module.with_name(C2_DLL) if mode == FOLTEST else module, LIB_LIMIT)
    if mode == FOLTEST and hashlib.sha256(binary).hexdigest() != C2_SHA:
        raise ValueError("Voice C.2 module checksum mismatch.")
    dll.parent.mkdir(parents=True, exist_ok=True)
    try:
        # Prepare both parts off their final names. The plugin cannot observe
        # partial files, including after a launcher process is interrupted.
        with tempfile.TemporaryDirectory(prefix=".voice-", dir=dll.parent) as temp:
            stage = Path(temp)
            (stage / pack).mkdir(mode=0o700)
            save_files(stage / pack, payload)
            (stage / dll.name).write_bytes(binary)
            (stage / pack).rename(folder)
            (stage / dll.name).rename(dll)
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
        parser.exit(1, f"Voice: {error}\n")


if __name__ == "__main__":
    main()
