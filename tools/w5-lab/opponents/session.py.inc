@contextlib.contextmanager
def opponent_session(storage):
    if not storage:
        yield
        return
    name = "RebornOpponents.dll"
    assets = Path(__file__).with_name("session-assets")
    source = assets / name
    expected = json.loads((assets / "manifest.json").read_bytes())["opponents_sha256"]
    verify(source, expected)
    target = storage.path("Game/Client/Plugins/" + name)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink():
        raise ValueError("Unexpected Casual plugin link")
    if target.exists():
        verify(target, expected)
    else:
        import tempfile
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            candidate = Path(tmp) / name
            shutil.copyfile(source, candidate)
            verify(candidate, expected)
            os.link(candidate, target)
    try:
        yield
    finally:
        if target.is_file() and not target.is_symlink() and digest(target) == expected:
            target.unlink()


