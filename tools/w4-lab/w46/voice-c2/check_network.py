"""Generate real session scripts against the pinned upstream, without launching a game."""
import ast
import contextlib
import os
from pathlib import Path
import sys
import tempfile

base = Path(sys.argv[1]).resolve()
if not (base / 'mac').is_dir():
    runtime = (base / 'windows/Core/OfflineRuntime.cs').read_text('utf8')
    ui = (base / 'windows/Launcher/LauncherForm.cs').read_text('utf8')
    assert 'connection, preferences.VoicePilot' in ui
    assert 'lanProfile && voicePilot != VoicePilotMode.CollectionRu ? "disabled" : VoicePilotSession.Name(voicePilot)' in runtime
    assert 'lan: lan, voicePilot: voiceMode' in runtime
    assert 'info.Environment["REBORN_VOICE_C11_MODE"] = voicePilot;' in runtime
    assert 'lan.Configure(info);' in runtime
    print('PASS Windows local collection mode is forwarded alongside the paired adapter')
    sys.exit(0)

sys.path[:0] = [str(base / 'mac'), str(base / 'tools')]
import prototype as t
session = t.overlay.configure_session(Path(sys.argv[2]).read_text('utf8'))
os.environ.update(REBORN_LAN_HTTP='12345', REBORN_LAN_LOCAL_TOKEN='a'*64)

class Captured(Exception):
    pass

@contextlib.contextmanager
def observe(ai, renderer, fetch, env, transform, storage):
    text = transform(t.graphics.dxmt_session(session) if renderer == 'dxmt' else session)
    ast.parse(text)
    assert text.count("env['REBORN_VOICE_C11_PACK']") == int(voice)
    if voice:
        assignment, = [node for node in ast.walk(ast.parse(text)) if isinstance(node, ast.Assign)
                       and "REBORN_VOICE_C11_PACK" in ast.unparse(node.targets[0])]
        from pathlib import PureWindowsPath
        pack = PureWindowsPath(ast.literal_eval(assignment.value))
        assert pack.drive == 'C:' and str(pack).isascii() and len(pack.parts) == 6
        actual = storage.path('Runtime/macOS/Prefixes/' + renderer.upper() + '/drive_c').joinpath(*pack.parts[1:])
        assert (actual / 'MODE').read_bytes() == b'collection-ru\n'
        assert actual.name == t.voice_pilot.C5_NAME
    assert env.get('REBORN_VOICE_C11_MODE') == ('collection-ru' if voice else None)
    assert text.count("env['REBORN_LAN_CLIENT_LOG']") == int(lan)
    assert env.get('REBORN_LAN_LOCAL_TOKEN') == ('a'*64 if lan else None)
    assert 'a'*64 not in text and env['GWENT_AI_EMOTES'] == '0'
    assert text.count('backend.py') == int(lan or profile)
    if profile:
        assert env['REBORN_MAC_W4_IDENTITY'] == 'public-test'
        assert 'public-test' not in text and "os.environ.pop('REBORN_MAC_W4_IDENTITY')" in text
        assert "if name == 'server' else env" in text
    else:
        assert 'REBORN_MAC_W4_IDENTITY' not in env
    raise Captured
    yield

t.graphics.session_environment = observe
count = 0
with tempfile.TemporaryDirectory() as work:
    for folder in ('Apple', 'Игрок на Mac'):
        root = Path(work).resolve() / folder
        root.mkdir()
        storage = t.portable.Storage(root)
        storage.path('Logs/macOS/Sessions').mkdir(parents=True)
        (storage.work / 'client').mkdir(parents=True)
        v = t.voice_pilot
        marker = storage.path('Game/Client/Plugins/' + v.C5_NAME + '/MODE')
        marker.parent.mkdir(parents=True)
        marker.write_bytes(b'collection-ru\n')
        v.C5_AUDIO = {'fixture.ru.wav': (4, '')}
        source = storage.path('Dependencies/' + v.C5_NAME + '/fixture.ru.wav')
        source.parent.mkdir(parents=True)
        source.write_bytes(b'WAVE')
        for profile in (False, True):
            if profile:
                storage.path('Profiles/W4').mkdir(parents=True)
            for engine in ('dxvk', 'dxmt'):
                for lan in (False, True):
                    for voice in (False, True):
                        try:
                            t.session(storage.work, False, 0, 'practice', renderer=engine,
                                      display='game', storage=storage, lan=lan,
                                      voice_mode='collection-ru' if voice else 'disabled',
                                      identity='public-test' if profile else '')
                        except Captured:
                            assert not list(root.rglob('RebornVoice-*'))
                            count += 1
assert count == 32
print('PASS 32 Mac launch paths with/without W4, LAN, Unicode and voice on both Wine engines')
