"""Import and attach an offline voice pilot without downloading media."""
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
LEADERS = "leaders-ru"
C3_NAME = "RebornVoice.C3"
C2_NAME = "RebornVoice.C2"
C2_DLL = C2_NAME + ".dll"
C2_SHA = "26e6a48fc6eaf2ffae446327e52281856ee663f064609d10e9468e7c6986d2e4"
# Earlier builds are recognized for cleanup only, never for playback.
C2_PREVIOUS_SHA = {
    "37c423b84645db97c23d37c41a04d04ab5d33850e0a5bf5a9fdcee469f48b4a2",
    "588e19006e4e14412329a4c64161c4f22702d82583ecb534ca34ee7d62313a00",
    "66a1375e374debbccfeb551b3e3c2f397317c940336c5c2cdde1773e28322191",
}
MODES = ("disabled", "en-wem", "ru-pcm", FOLTEST, LEADERS)
C3_LINES = {
    (131101, "ERDN_EREDIN_01040754"): (576232, "6edf1bb57d32e8b6f9501c2cf47519403b944740639f0cc38b279f7d429a45ad"),
    (131101, "ERDN_EREDIN_01040841"): (723688, "a08c8b4c86110f435f702d4e9b0d182e6078b420982fef1795a3d84ab733856f"),
    (131101, "ERDN_Q501_00534051"): (479464, "3acbf2f4e39af88c443554e62f015f484c7fca009aa13d77add02b340aa5ef2e"),
    (200055, "SAY.Battlecries_part3.255"): (700648, "3f7870b00ee0922331baded60f6f0f6e51251a435d65a8ee8f93e8fc842a9527"),
    (200055, "SAY.Battlecries_part3.256"): (737512, "f8de4c103ef8e0b6c0f9c4bff1d9bae0c5801c8e9235d5202dcafec05d85c354"),
    (200055, "SAY.Battlecries_part3.257"): (723688, "2df5c94520821e6e733c52d0cbe7acb6d91c2aab33744f81f792a59e8035a254"),
    (200159, "SAY.Battlecries.193"): (875752, "785f0eb5e95d9162dacf48a8c4bc17ce12c35f05055e845a18c72f3d643e295c"),
    (200159, "SAY.Battlecries.194"): (958696, "5cb41ebef20a0623826f962c08a6e19526d9138a9fae6c4012fb89156a054c37"),
    (200159, "SAY.Battlecries.195"): (746728, "1a4b2ce5ddcc4f90542fa62c3f1a2c9a68c06d39cc7f688491e89cae86ce6ef6"),
    (200160, "CRCH_CRACH_01001923"): (543976, "05efb62977dcd778b5be95383478b2f83f03a00758b0e17a5cc0121b3c170f0d"),
    (200160, "CRCH_CRACH_01040579"): (313576, "a1f4f0feeff7c9bdd5e894d87687e4669c09c7ac3a5f5262fb6565b75770f2f3"),
    (200160, "CRCH_CRACH_01040591"): (520936, "6ed3f96268d532d8c8d293c9dfcb937f4b5ff5a4b540de05e36ad80c52825866"),
    (200161, "SAY.Battlecries.196"): (516328, "12f6a0957b3ceb27cc4cac42250433cbb1c897312be42022af8cbe959ef19178"),
    (200161, "SAY.Battlecries.197"): (820456, "2f5f033d24d304cf50f216ada57b015fb8265b36035b108d4ca6ef354d98ffb0"),
    (200161, "SAY.Battlecries.198"): (861928, "187b89b290099b3a29450b2bf01faecb65d7b087458b34d3d5c478ae453c5d73"),
    (200162, "SAY.Battlecries.236"): (543976, "666cbaf51b2128b41ea74a20a9104fcca85a70dcd5f649e86e9e9366d36601ad"),
    (200162, "SAY.Battlecries.237"): (792808, "ecd88b1b3e483c15da7aba16e92f876658767ffad9bc3aebeba36765edef8d77"),
    (200162, "SAY.Battlecries.238"): (857320, "1ad11a76bee2aeeb407af993fd942240765dde48bd1f10803f2fd5c3299267a2"),
    (200163, "SAY.Battlecries.52"): (769768, "1ae9d674aeca5b3d39169e0decb24d6c776d2afebd2a5c061b7b184380021903"),
    (200163, "SAY.Battlecries.53"): (880360, "53f4ba5a1392aa0d0a62871337b2da66aa7cfcb384f79efa92c97cc985e3d55f"),
    (200163, "SAY.Battlecries.54"): (820456, "8f14c4ef436faa2d142eb9e1accbb7ceacdfdbdb623a6151579484ed88581efe"),
    (200164, "SAY.Battlecries.55"): (700648, "7428c726087e7bc9a2b21d74ca192bc7737459ddeddf63fa05e128ef3e85a73d"),
    (200164, "SAY.Battlecries.56"): (580840, "23ec576c3ca00171685f74fb52f53ba30ae83848dc5b6e94dcfe8eab5a151d5d"),
    (200164, "SAY.Battlecries.57"): (797416, "91d5e696ac76a5433c65381c9c74ef7c1c4428efa4e3b8ca6280915c00ea9536"),
    (200165, "SAY.Battlecries.130"): (456424, "703bc665a2ca270b5ac1fcd507fd273ad7e989d8ec8aef5c936839a94bac0d0a"),
    (200165, "SAY.Battlecries.131"): (461032, "bcccc1b83cc81894cbb37a386f8655b0c393b41b5345dd16db72d17bc7a8cb4f"),
    (200165, "SAY.Battlecries.132"): (516328, "832b4cf52f4cc45a84e12cdf1a7625502d23b043bcbad41d638007f087e9caaf"),
    (200166, "SAY.Battlecries.133"): (511720, "d004fcdf5cf3d738e59e450bf41d7add3bb33687fdb1a9ef7966ac6070dc9add"),
    (200166, "SAY.Battlecries.134"): (470248, "a089fe74e39f859fcd4818646c807f0c86fdda7319f2ddf1988e1fa582fbff14"),
    (200166, "SAY.Battlecries.135"): (580840, "979a44f57b281dd6f7c9a5780fd431d6c34c2d78e44ee2105fce11b27081e4be"),
    (200167, "SAY.Battlecries.136"): (709864, "4e72413fd39fa4fa45be6502796594858d3e5b30be6887697e0313dcbe405499"),
    (200167, "SAY.Battlecries.137"): (543976, "8210370e30333c1b8020cc62b16f1220bc8b57e965f9d570ca94d63c699f7d3f"),
    (200167, "SAY.Battlecries.138"): (645352, "2354e08850643439c6460b3d1df837b60bc285df9ada72d15874a5db4e203cef"),
    (200168, "VO_FLTS_000811_0001"): (488680, "f407718be26e9c2fcdd60a2a936d7372bb53be5c7b13463afadde14584e15971"),
    (200168, "VO_FLTS_000811_0002"): (350440, "ef71aaab81b7ffc320dd8f6621c17bce51e80e4722f3bc9a80ce114d1deba6f2"),
    (200168, "VO_FLTS_000811_0004"): (511720, "98457718feb4d8a98815f2214a7290e09612bab466796754343cd9ff4c592730"),
    (200169, "RADV_MQ3035_01064716"): (313576, "2b1e913577ddc2cb28b05043c15c1ec5c66342109f72cfa6cf85d9c71c035e61"),
    (200169, "RADV_MQ3035_01064777"): (590056, "74e872b2a39e2e9675051bae77edf19ef023c84242777677649acc86fc7291d5"),
    (200169, "RADV_MQ3035_01064783"): (428776, "3a23a495980f9c29bd209ee8be24e3c037c77976f561cc60e100d3d03fec4367"),
    (200169, "RADV_Q302_00512777"): (433384, "d0ad9ad751966887b463ddca86d221c68147841ba0fa5b48723a516334deea44"),
    (200169, "RADV_RADOVID_01040720"): (470248, "094d15c4485b39768f61ed5bec075fde0759e27a81b2dd52114facdd7aad4db0"),
    (200170, "VO_HSLT_200098_0254"): (802024, "54337761b8e363b3cee5f97de87da525bc9407f334595bbd57d29284e8b35520"),
    (200170, "VO_HSLT_200497_0001"): (829672, "975f6a83d5a36ea610927cce9059b2d484c59676540bee2385ff3870a4a3b397"),
    (201580, "SAY.Battlecries_part3.432"): (797416, "5c2e10b4e9f391776196ac171a13a1fc2e8253dffcbf1e269ca6cd0ecba4ab93"),
    (201580, "SAY.Battlecries_part3.434"): (649960, "56dad3bd187770b1d395a26e48f86775ea051af7b616fc3dfe3c3ff79f6d8757"),
    (201580, "SAY.Battlecries_part3.433"): (668392, "5d73828cec5e6623107b0232073eafcbae902b876fd6421af56c2cb0207f74bd"),
    (201587, "SAY.Battlecries_part5.1"): (534760, "5ef8a0013a6f93e9a0fb9400de37104419bfdd01ba65fe80088bc53a400d6e5b"),
    (201587, "SAY.Battlecries_part5.4"): (709864, "6778731ae4274bd06b75fa9d9c6d1163ea0e62826dabc8487e5f19d1b41bbd74"),
    (201587, "SAY.Battlecries_part5.3"): (488680, "ba12df6d657c37a747c769195d8ff8d605755ebe0cacabc7dad9cdbc07a5dc77"),
    (201587, "SAY.Battlecries_part5.2"): (502504, "dbcfca47adc09b4372a8e953b45aea14800ea711b9874939af09d1b0c3ad4bb8"),
    (201587, "SAY.Battlecries_part5.5"): (700648, "f0cad1356ac4877468d8e0c9cbe42dbb4c439e4c3617bdcf60fafcf1a132e062"),
    (201589, "SAY.Battlecries_part3.278"): (479464, "0ac826fe7558d8821a86517d65df6a82801a57721314aa279a155c3c3b16dc7e"),
    (201589, "SAY.Battlecries_part3.280"): (631528, "af4661e4fe527498e85633f6ed53870c775a5975fd093944e887d055b6cf56d3"),
    (201589, "SAY.Battlecries_part3.279"): (511720, "b166b09d17305b25082b0c4c7c3f6f9098c87ea46ce3b78bafcc9241464303a5"),
    (201595, "SAY.Battlecries_part3.193"): (543976, "8f98c1afd58c691930c1968c5eb59798b3cdbd9292e6bd03536e2deefe43a048"),
    (201595, "SAY.Battlecries_part3.195"): (507112, "42e7defd1b407191b3023790ea768e1b7b72e94188e44977448b8701ef69bb35"),
    (201595, "SAY.Battlecries_part3.194"): (622312, "09032249030ff1cd1571eac9e34ee6f0910fd222c911f035a8b571aaa9648a24"),
    (201597, "SAY.Battlecries_part3.47"): (668392, "4e93a22cdd842fa8724ed292e894c893174c0fa3db1bf302f670ecba532dabb2"),
    (201597, "SAY.Battlecries_part3.49"): (433384, "37d48e03c9b23c6441223d44b46758292f3216b2609d1223159083f81c64bf5f"),
    (201597, "SAY.Battlecries_part3.48"): (631528, "11095606d66b26aaeaee917b816e5527239d4eda0c8396b40ee843c0d0348f52"),
}
C3_AUDIO = {key + ".ru.wav": pin for (_, key), pin in C3_LINES.items()}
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
ZIP_LIMIT = 40 * 1024 * 1024
MANIFEST_LIMIT = 8192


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
    lines = payload.decode("ascii").splitlines()
    if len(lines) != len(audio):
        raise ValueError("Unexpected checksum manifest length.")
    refs = dict(line.split("  ", 1)[::-1] for line in lines)
    if refs != {name: pin for name, (_, pin) in audio.items()}:
        raise ValueError("Voice pilot checksums differ from the approved package.")
    return "".join(f"{digest}  {name}\n" for name, digest in sorted(refs.items())).encode("ascii")


def validate(read, audio):
    payload = {}
    payload["SHA256SUMS"] = sums(read("SHA256SUMS", MANIFEST_LIMIT), audio)
    for name, (size, pin) in audio.items():
        data = read(name, size)
        if len(data) != size or hashlib.sha256(data).hexdigest() != pin:
            raise ValueError(f"Voice pilot checksum mismatch: {name}")
        payload[name] = data
    return payload


def directory_payload(source, audio):
    return validate(lambda name, limit: small_file(source / name, limit), audio)


def identify(names):
    for folder, audio in ((NAME, AUDIO), (C2_NAME, C2_AUDIO), (C3_NAME, C3_AUDIO)):
        if len(names) == len(audio) + 1 and set(names) == {*audio, "SHA256SUMS"}:
            return folder, audio
    raise ValueError("Select exactly one complete private Voice C.1, C.2 or C.3 package.")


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
            raise ValueError("Select the private Voice C.1, C.2 or C.3 ZIP or folder.")
        with ZipFile(io.BytesIO(raw)) as archive:
            pack, audio = identify(archive.namelist())
            if pack != C3_NAME and len(raw) > 1024 * 1024:
                raise ValueError("Legacy voice ZIP exceeds its limit.")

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
    return ordinary(parent / (C2_DLL if pack in (C2_NAME, C3_NAME) else DLL)), ordinary(parent / pack)


def needs_cleanup(root):
    return any(path.exists() for pack in (NAME, C2_NAME, C3_NAME) for path in targets(root, pack))


def cleanup(root, module):
    _cleanup(root, module, NAME, AUDIO, (b"en-wem\n", b"ru-pcm\n"))
    # Both Windows modes use the same DLL. Only one session directory may exist.
    if targets(root, C3_NAME)[1].exists():
        if targets(root, C2_NAME)[1].exists():
            raise ValueError("Conflicting voice session folders.")
        _cleanup(root, module.with_name(C2_DLL), C3_NAME, C3_AUDIO, (b"leaders-ru\n",))
    else:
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
            sums(small_file(path, MANIFEST_LIMIT), audio)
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
    pack, audio = {FOLTEST: (C2_NAME, C2_AUDIO), LEADERS: (C3_NAME, C3_AUDIO)}.get(mode, (NAME, AUDIO))
    windows = mode in (FOLTEST, LEADERS)
    payload = directory_payload(ordinary(root / "Dependencies" / pack), audio)
    payload["MODE"] = (mode + "\n").encode("ascii")
    dll, folder = targets(root, pack)
    binary = small_file(module.with_name(C2_DLL) if windows else module, LIB_LIMIT)
    if windows and hashlib.sha256(binary).hexdigest() != C2_SHA:
        raise ValueError("Windows voice module checksum mismatch.")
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
