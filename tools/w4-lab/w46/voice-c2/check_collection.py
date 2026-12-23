"""Test installation, language switching and removal without distributing recordings."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import sys

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
import diagnostic_export
import voice_pilot as voice


def reject(fn, *args):
    try:
        fn(*args)
    except (ValueError, FileNotFoundError):
        return
    raise AssertionError('Expected rejection')


def test(home):
    assert len(voice.C5_LINES) == 998 and len(voice.C5_AUDIO) == 882
    assert len({card for card, _ in voice.C5_LINES}) == 303
    assert voice.C4_LINES.items() <= voice.C5_LINES.items()
    assert sum(n for n, _ in voice.C5_AUDIO.values()) == 460219276
    module = Path(sys.argv[1]).resolve() / voice.DLL
    pack = home / 'Dependencies' / voice.C5_NAME
    old = pack.with_name(voice.C4_NAME)
    old.mkdir(parents=True)
    (old / 'keep').write_bytes(b'old')
    data = {n: n.encode() for n in voice.C5_AUDIO}
    voice.C5_AUDIO = {n: (len(b), sha256(b).hexdigest()) for n, b in data.items()}
    manifest = ''.join(f'{pin}  {n}\n' for n, (_, pin) in voice.C5_AUDIO.items())
    assert len(manifest) > 48 * 1024
    archive = home / 'Пакет 1.0.0.zip'
    manage = voice.manage_collection
    reject(voice.attach, home, module, voice.COLLECTION)
    for broken in (True, False):
        with ZipFile(archive, 'w') as bundle:
            bundle.writestr('SHA256SUMS', manifest)
            for name, payload in data.items():
                bundle.writestr(name, b'broken' if broken and name == next(reversed(data)) else payload)
        if broken:
            reject(manage, home, 'install-ru', archive)
            assert not pack.exists()
    manage(home, 'install-ru', archive)
    manage(home, 'install-ru', archive)
    archive.unlink()
    manage(home, 'verify-ru')
    voice.attach(home, module, voice.COLLECTION)
    dll, folder = voice.targets(home, voice.C5_NAME)
    assert dll.exists() and list(folder.iterdir()) == [folder / 'MODE']
    assert (folder / 'MODE').read_bytes() == b'collection-ru\n'
    voice.attach(home, module, 'disabled')
    assert not voice.needs_cleanup(home)
    manage(home, 'verify-ru')
    assert len(voice.C6_LINES) == 1013 and len(voice.C6_AUDIO) == 894
    assert sum(n for n, _ in voice.C6_AUDIO.values()) == 466793068
    extension = pack.with_name(voice.C6_NAME)
    more = {n: n.encode() for n in voice.AMBUSH_AUDIO}
    voice.AMBUSH_AUDIO = {n: (len(b), sha256(b).hexdigest()) for n, b in more.items()}
    voice.C6_AUDIO = {**voice.C5_AUDIO, **voice.AMBUSH_AUDIO}
    manifest += ''.join(f'{pin}  {n}\n' for n, (_, pin) in voice.AMBUSH_AUDIO.items())
    original = pack / next(iter(data))
    before = original.stat().st_mtime_ns
    archive = home / 'Пакет 1.0.1.zip'
    for broken in (True, False):
        with ZipFile(archive, 'w') as bundle:
            bundle.writestr('SHA256SUMS', manifest)
            for name, payload in {**data, **more}.items():
                bundle.writestr(name, b'broken' if broken and name == next(reversed(more)) else payload)
        if broken:
            reject(manage, home, 'install-ru', archive)
            assert not extension.exists()
            manage(home, 'verify-ru')
            with voice.session(home, module, voice.COLLECTION):
                assert dll.exists()
    if sys.platform == 'darwin':
        (pack / '.DS_Store').write_bytes(b'finder')
    for _ in range(2):
        manage(home, 'install-ru', archive)
        manage(home, 'verify-ru')
        assert original.stat().st_mtime_ns == before
    assert len(list(extension.glob('*.wav'))) == 12
    (extension / next(iter(more))).write_bytes(b'bad')
    reject(manage, home, 'verify-ru')
    manage(home, 'remove-ru')
    assert not pack.exists() and not extension.exists()
    manage(home, 'install-ru', archive)
    archive.unlink()
    manage(home, 'verify-ru')
    extra = pack / 'other.txt'
    extra.write_bytes(b'keep')
    reject(manage, home, 'remove-ru')
    assert extension.exists() and extra.read_bytes() == b'keep'
    extra.unlink()
    (pack / next(iter(data))).write_bytes(b'corrupt')
    reject(manage, home, 'verify-ru')
    manage(home, 'remove-ru')
    assert not pack.exists() and (old / 'keep').read_bytes() == b'old'
    entry = diagnostic_export.voice_event('[Voice C.6] installed mode=collection-ru path=private', 'latest')
    assert 'voice_c6' in entry and 'collection-ru' in entry and 'private' not in entry


with TemporaryDirectory() as work:
    test(Path(work).resolve())
print('PASS Russian pack 1.0.0 -> 1.0.1 upgrade, rollback to original audio and isolation')
