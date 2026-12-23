"""Use disposable launchers. Optionally pass an approved C.4 archive."""
from hashlib import sha256
from pathlib import Path
import sys
import tempfile
from zipfile import ZipFile

tools = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(tools))
import diagnostic_export
import voice_pilot as pilot


def refuse(fn, *args):
    try:
        fn(*args)
    except (ValueError, FileNotFoundError):
        return
    raise AssertionError('Expected validation failure')


def check(home):
    assert len(pilot.C4_AUDIO) == 320 and len(pilot.C4_LINES) == 324
    assert len({c for c, k in pilot.C4_LINES}) == 102
    assert pilot.C3_LINES.items() <= pilot.C4_LINES.items()
    assert sum(size for size, _ in pilot.C4_AUDIO.values()) == 177138740
    module = tools / pilot.DLL
    refuse(pilot.attach, home, module, pilot.STARTERS)
    if len(sys.argv) > 2:
        archive = Path(sys.argv[2]).absolute()
    else:
        archive = home / 'synthetic.zip'
        data = {k: k.encode() for k in pilot.C4_AUDIO}
        pilot.C4_AUDIO = {k: (len(v), sha256(v).hexdigest()) for k, v in data.items()}
        sums = ''.join(f'{pin}  {k}\n' for k, (_, pin) in pilot.C4_AUDIO.items())
        for corrupt in (True, False):
            with ZipFile(archive, 'w') as bundle:
                bundle.writestr('SHA256SUMS', sums)
                for k, v in data.items():
                    bundle.writestr(k, b'broken' if corrupt and k == next(reversed(data)) else v)
            if corrupt:
                refuse(pilot.import_pack, home, archive)
                assert not list((home / 'Dependencies').iterdir())
        first = home / 'synthetic.zip.001'
        second = home / 'synthetic.zip.002'
        payload = archive.read_bytes()
        half = len(payload) // 2
        first.write_bytes(payload[:half])
        refuse(pilot.import_pack, home, first)
        second.write_bytes(payload[half:])
        limit = pilot.ZIP_LIMIT
        try:
            pilot.ZIP_LIMIT = len(payload) - 1
            refuse(pilot.import_pack, home, first)
        finally:
            pilot.ZIP_LIMIT = limit
        assert not list((home / 'Dependencies').iterdir())
        pilot.import_pack(home, first)
    pilot.import_pack(home, archive)
    pilot.import_pack(home, archive)
    dll, folder = pilot.targets(home, pilot.C4_NAME)
    source = home / 'Dependencies' / pilot.C4_NAME
    pilot.attach(home, module, pilot.STARTERS)
    assert dll.exists() and set(folder.iterdir()) == {folder / 'MODE'}
    assert (folder / 'MODE').read_bytes() == b'starters-ru\n'
    assert len(list(source.glob('*.wav'))) == 320
    # Interrupted session followed by a network launch must leave the library intact.
    pilot.attach(home, module, 'disabled')
    assert not pilot.needs_cleanup(home) and len(list(source.glob('*.wav'))) == 320
    with pilot.session(home, module, pilot.STARTERS):
        assert dll.exists() and folder.exists()
    assert not pilot.needs_cleanup(home)
    (source / 'SHA256SUMS').write_bytes(b'broken')
    refuse(pilot.attach, home, module, pilot.STARTERS)
    assert not pilot.needs_cleanup(home)
    row = diagnostic_export.voice_event('[Voice C.4] post key=SAY.Battlecries.821 path=private', 'latest')
    assert 'voice_c4' in row and '821' in row and 'private' not in row


with tempfile.TemporaryDirectory() as work:
    check(Path(work).resolve())
print('PASS combined pack integrity, streaming import, isolation and cleanup')
