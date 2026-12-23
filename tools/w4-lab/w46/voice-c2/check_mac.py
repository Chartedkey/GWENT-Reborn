"""Use only synthetic entries and a disposable root with the packaged Mac interpreter."""
import hashlib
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
    assert not v.needs_cleanup(root)
    command('remove-ru')
    assert not any(storage.path('Dependencies/' + p).exists() for p in (v.C5_NAME, v.C6_NAME))
    assert not storage.path('Profiles').exists()
    print('PASS packaged voice installation, verification, session, cleanup and removal')
