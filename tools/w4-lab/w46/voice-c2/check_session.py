"""Run on disposable data only. Production audio is optional and never bundled."""
from hashlib import sha256
from pathlib import Path
import sys
import tempfile
from zipfile import ZipFile

tools = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(tools))
import diagnostic_export
import voice_pilot as pilot


def refuse(action):
    try:
        action()
    except (ValueError, FileNotFoundError):
        return
    raise AssertionError("Unexpected voice session accepted")


def check(root):
    module = tools / pilot.DLL
    assert sha256((tools / pilot.C2_DLL).read_bytes()).hexdigest() == pilot.C2_SHA
    files = {name: name.encode() for name in pilot.C2_AUDIO}
    if len(sys.argv) > 2:
        archive = Path(sys.argv[2]).absolute()
    else:
        archive = root / 'synthetic.zip'
        pilot.C2_AUDIO = {k: (len(v), sha256(v).hexdigest()) for k, v in files.items()}
        with ZipFile(archive, 'w') as bundle:
            for name, value in files.items():
                bundle.writestr(name, value)
            bundle.writestr('SHA256SUMS', ''.join(f'{pin}  {k}\n' for k, (_, pin) in pilot.C2_AUDIO.items()))
    refuse(lambda: pilot.attach(root, module, pilot.FOLTEST))
    pilot.import_pack(root, archive)
    pilot.import_pack(root, archive)
    assert not pilot.needs_cleanup(root)
    with pilot.session(root, module, pilot.FOLTEST):
        dll, folder = pilot.targets(root, pilot.C2_NAME)
        assert dll.read_bytes() == (tools / pilot.C2_DLL).read_bytes()
        assert (folder / 'MODE').read_bytes() == b'foltest-ru\n'
        assert not any(path.exists() for path in pilot.targets(root))
        assert set(p.name for p in folder.iterdir()) == {*files, 'MODE', 'SHA256SUMS'}
    assert not pilot.needs_cleanup(root)
    pilot.attach(root, module, pilot.FOLTEST)
    previous = pilot.C2_PREVIOUS_SHA
    try:
        # Simulate the exact prior module left behind by a killed launcher.
        old = b'known previous DLL'
        pilot.C2_PREVIOUS_SHA = {sha256(old).hexdigest()}
        dll.write_bytes(old)
        pilot.attach(root, module, 'disabled')
    finally:
        pilot.C2_PREVIOUS_SHA = previous
    assert not pilot.needs_cleanup(root)
    (root / 'Dependencies' / pilot.C2_NAME / next(iter(files))).write_bytes(b'damaged')
    refuse(lambda: pilot.attach(root, module, pilot.FOLTEST))
    assert not pilot.needs_cleanup(root)
    dll.write_bytes(b'foreign plugin')
    refuse(lambda: pilot.cleanup(root, module))
    assert dll.read_bytes() == b'foreign plugin'
    assert not (root / 'Profiles').exists()
    msg = '[RebornVoice_C.2] [Voice C.2] post key=VO_FLTS_000811_0004 source=wave_out result=accepted duration_ms=2665 path=private'
    event = diagnostic_export.voice_event(msg, 'latest')
    failure = diagnostic_export.voice_event('[Voice C.2] unavailable stage=pack reason=NotImplementedException path=private', 'latest')
    assert 'stage=pack' in failure and 'reason=NotImplementedException' in failure and 'private' not in failure
    assert 'duration_ms=2665' in event and 'voice_source=wave_out' in event
    assert 'voice_c2' in event and '0004' in event and 'private' not in event


with tempfile.TemporaryDirectory() as work:
    check(Path(work))
print('Voice C.2 optional import, isolation, recovery, diagnostics and integrity OK')
