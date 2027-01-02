@contextlib.contextmanager
def offline_panel(storage, lan):
    uid = ''
    target = None
    expected = '__HASH__'
    if storage and not lan and storage.path('Profiles/W4').is_dir():
        try:
            import w44_profiles
            owner = w44_profiles.command(storage.root,'outbox').get('panel','')
            if owner and owner.isdecimal():
                name='RebornOffline.dll'
                source=Path(__file__).with_name('session-assets') / name
                verify(source,expected)
                dest=storage.path('Game/Client/Mods/'+name)
                if dest.is_symlink():
                    raise ValueError('Unsafe panel destination')
                if not dest.exists():
                    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
                        staged=Path(tmp)/name
                        shutil.copyfile(source,staged)
                        verify(staged,expected)
                        # Publish on the same filesystem without overwriting an unrelated mod.
                        try:
                            os.link(staged,dest)
                        except FileExistsError:
                            raise
                        except OSError:
                            with dest.open('xb') as out:
                                try:
                                    out.write(staged.read_bytes())
                                    out.flush()
                                    verify(dest,expected)
                                except BaseException:
                                    dest.unlink(missing_ok=True)
                                    raise
                verify(dest,expected)
                target,uid=dest,owner
        except Exception:
            print('[OfflinePanel] unavailable',flush=True)
    try:
        yield uid
    finally:
        try:
            if target and target.is_file() and not target.is_symlink() and digest(target)==expected:
                target.unlink()
        except OSError:
            pass


