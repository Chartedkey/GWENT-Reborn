"""Use only synthetic entries and a disposable root with the packaged Mac interpreter."""
import hashlib
import io
from pathlib import Path
import sys
import tempfile
from zipfile import ZipFile

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
import prototype
v = prototype.voice_pilot


def fixtures(catalog):
    return {name: (len(name), hashlib.sha256(name.encode('ascii')).hexdigest()) for name in catalog}


def command(*args):
    sys.argv = ['prototype.py', '--portable', '--root', str(root), *args]
    prototype.main()


with tempfile.TemporaryDirectory() as work:
    root = Path(work).resolve() / 'Пример с пробелами'
    root.mkdir()
    storage = prototype.portable.Storage(root)
    storage.path('Integrity/Locks').mkdir(parents=True)
    pack = root / 'Пакет.zip'
    v.C5_AUDIO = fixtures(v.C5_AUDIO)
    v.AMBUSH_AUDIO = fixtures(v.AMBUSH_AUDIO)
    v.C6_AUDIO = {**v.C5_AUDIO, **v.AMBUSH_AUDIO}
    assert len(v.C6_AUDIO) == 894
    with ZipFile(pack, 'w') as archive:
        for name in v.C6_AUDIO:
            archive.writestr(name, name)
        archive.writestr('SHA256SUMS', ''.join(f'{pin}  {n}\n' for n, (_, pin) in v.C6_AUDIO.items()))
    command('install-ru', str(pack))
    pack.unlink()
    command('verify-ru')
    with storage.exclusive():
        with prototype.voice_session(storage, 'collection-ru'):
            dll, folder = v.targets(root, v.C5_NAME)
            assert hashlib.sha256(dll.read_bytes()).hexdigest() == v.C2_SHA
            assert (folder / 'MODE').read_bytes() == b'collection-ru\n'
            assert not list(folder.parent.rglob('*.wav'))
            for renderer in ('dxmt', 'dxvk'):
                drive = storage.path('Runtime/macOS/Prefixes/' + renderer.upper() + '/drive_c')
                with prototype.mac_voice_drive(storage, renderer, v.COLLECTION, io.StringIO()) as name:
                    assert name.startswith('C:') and name.isascii()
                    staged = drive / name.split(chr(92))[1]
                    assert (staged/'Game/Client/Plugins'/v.C5_NAME/'MODE').read_bytes() == b'collection-ru\n'
                    for key in v.C6_AUDIO:
                        group = v.C5_NAME if key in v.C5_AUDIO else v.C6_NAME
                        file = staged/'Dependencies'/group/key
                        assert file.read_bytes() == key.encode('ascii')
                        assert not file.samefile(root/'Dependencies'/group/key)
                assert not staged.exists()
                with prototype.mac_voice_drive(storage, renderer, 'disabled', io.StringIO()) as name:
                    assert name is None and not list(drive.glob("RebornVoice-*"))
    assert not v.needs_cleanup(root)
    command('remove-ru')
    assert not any(storage.path('Dependencies/' + p).exists() for p in (v.C5_NAME, v.C6_NAME))
    assert not storage.path('Profiles').exists()
    print('PASS packaged voice installation, verification, session, cleanup and removal')
