def _voice_copy(source, target, size):
    # APFS copy-on-write. Never link the game to a writable original.
    import ctypes
    clone = getattr(ctypes.CDLL(None), "clonefile", None)
    if clone is not None and clone(os.fsencode(source), os.fsencode(target), 0) == 0:
        return
    # Some external volumes do not support cloning. Bound memory to one clip.
    data = voice_pilot.small_file(source, size)
    if len(data) != size:
        raise ValueError("Unexpected voice clip size")
    with target.open("xb") as stream:
        stream.write(data)


def _voice_files(storage, root):
    marker = "Game/Client/Plugins/" + voice_pilot.C5_NAME + "/MODE"
    mode = voice_pilot.small_file(storage.path(marker), 16)
    if mode != b"collection-ru\n":
        raise ValueError("Invalid collection mode")
    count = 0
    for name, catalog in ((voice_pilot.C5_NAME, voice_pilot.C5_AUDIO),
                          (voice_pilot.C6_NAME, voice_pilot.AMBUSH_AUDIO)):
        base = storage.path("Dependencies/" + name)
        if name == voice_pilot.C6_NAME and not base.exists():
            continue
        dest = root / "Dependencies" / name
        dest.mkdir(parents=True, mode=0o700)
        for key, (size, _) in catalog.items():
            source = base / key
            try:
                entry = source.lstat()
            except FileNotFoundError:
                continue
            if stat.S_ISREG(entry.st_mode) and entry.st_size == size:
                # The plugin still verifies the pinned SHA256 on first play.
                _voice_copy(source, dest / key, size)
                count += 1
    if not count:
        raise ValueError("No accessible voice clips")
    path = root / marker
    path.parent.mkdir(parents=True, mode=0o700)
    path.write_bytes(mode)
    return path.parent, count


@contextlib.contextmanager
def mac_voice_drive(storage, renderer, mode, log):
    if mode == "disabled":
        yield None
        return
    with contextlib.ExitStack() as stack:
        pack = None
        try:
            if mode != voice_pilot.COLLECTION or renderer not in ("dxmt", "dxvk"):
                raise ValueError("Unsupported voice session")
            drive = storage.path("Runtime/macOS/Prefixes/" + renderer.upper() + "/drive_c")
            drive.mkdir(mode=0o700, parents=True, exist_ok=True)
            folder = stack.enter_context(tempfile.TemporaryDirectory(prefix="RebornVoice-", dir=drive))
            path, count = _voice_files(storage, Path(folder))
            pack = "C:\\" + "\\".join(path.relative_to(drive).parts)
            print("voice_drive ready clips=" + str(count), file=log, flush=True)
        except (OSError, ValueError) as error:
            print("voice_drive unavailable " + type(error).__name__, file=log, flush=True)
        yield pack
