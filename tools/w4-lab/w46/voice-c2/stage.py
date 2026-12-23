"""Install the optional Windows voice pilots into disposable launcher trees."""
from pathlib import Path
import shutil
import runpy


def install(platform, root, change):
    here = Path(__file__).resolve().parent
    tools = root / 'tools'
    shutil.copyfile(here.parents[2] / 'voice_pilot.py', tools / 'voice_pilot.py')
    shutil.copyfile(here / 'RebornVoice.C2.dll', tools / 'RebornVoice.C2.dll')
    pilot = runpy.run_path(str(tools / 'voice_pilot.py'))
    keys = ', '.join(repr(key) for _, key in pilot['C4_LINES'])
    change(tools / 'diagnostic_export.py', [
        (r'\[Voice C\.1\]', r'\[Voice C\.(?P<version>[1234])\]'),
        ('([a-z_]+)(?: (.*))?', '(?P<event>[a-z_]+)(?: (?P<fields>.*))?'),
        ('match[1] not in VOICE_EVENTS', 'match["event"] not in VOICE_EVENTS'),
        ('source=voice_c1 event={match[1]}', "source=voice_c{match['version']} event={match['event']}"),
        ('for field in (match[2] or "").split():', 'for field in (match["fields"] or "").split():'),
        ('VOICE_KEYS = {', 'VOICE_KEYS = {' + keys + ', '),
        ('"en_cache_fallback"}', '"en_cache_fallback", "native_en_fallback", "wave_out"}'),
        ('"mode": {"en-wem", "ru-pcm"}', '"mode": {"en-wem", "ru-pcm", "foltest-ru", "leaders-ru", "starters-ru"}'),
        ('"key": VOICE_KEYS,', '"stage": {"pack", "hook", "quit", "play", "samples", "open", "prepare", "write", "release"}, "reason": {"NotImplementedException", "IOException", "InvalidDataException", "HarmonyException", "EntryPointNotFoundException", "DllNotFoundException"}, "key": VOICE_KEYS,'),
        ('"not_available"},', '"not_available", "timeout", "stopped", "done"},'),
        ('{"request", "playing_id", "event"}', '{"request", "playing_id", "event", "duration_ms", "elapsed_ms", "mm_error"}'),
        ('"ru_pcm": {"0", "1"}', '"ru_pcm": {"0", "1", "3", "60", "320"}')])
    if platform == 'windows':
        change(root / 'windows/Core/VoicePilotSession.cs', [
            ('deadline.CancelAfter(TimeSpan.FromSeconds(20));', 'deadline.CancelAfter(TimeSpan.FromSeconds(command == "import" ? 180 : 20));'),
            ('Disabled, EnWem, RuPcm }', 'Disabled, EnWem, RuPcm, FoltestRu, LeadersRu, StartersRu }'),
            ('VoicePilotMode.RuPcm => "ru-pcm",', 'VoicePilotMode.RuPcm => "ru-pcm",\n        VoicePilotMode.FoltestRu => "foltest-ru",\n        VoicePilotMode.LeadersRu => "leaders-ru",\n        VoicePilotMode.StartersRu => "starters-ru",'),
            ('"tools/RebornVoice.dll" }', '"tools/RebornVoice.dll", "tools/RebornVoice.C2.dll" }'),
            ('"Game/Client/Plugins/RebornVoice.C1"));', '''"Game/Client/Plugins/RebornVoice.C1")) ||
        File.Exists(storage.PathFor("Game/Client/Plugins/RebornVoice.C2.dll")) ||
        Directory.Exists(storage.PathFor("Game/Client/Plugins/RebornVoice.C2")) ||
        Directory.Exists(storage.PathFor("Game/Client/Plugins/RebornVoice.C3")) ||
        Directory.Exists(storage.PathFor("Game/Client/Plugins/RebornVoice.C4"));''')])
        change(root / 'windows/Launcher/LauncherForm.cs', [
            ('Voice C.1 ZIP (*.zip)|*.zip', 'Voice C.1 ZIP (*.zip, *.zip.001)|*.zip;*.zip.001'),
            ('(VoicePilotMode.RuPcm, "RU PCM")', '''(VoicePilotMode.RuPcm, "RU PCM"),
                (VoicePilotMode.FoltestRu, T("RU · Фольтест (C.2)", "RU · Foltest (C.2)")),
                (VoicePilotMode.LeadersRu, T("RU · Лидеры (C.3)", "RU · Leaders (C.3)")),
                (VoicePilotMode.StartersRu, T("RU · Лидеры и стартовые колоды (C.4)", "RU · Leaders and starter decks (C.4)"))''')])
        change(root / 'windows/tools/BuildUnifiedCandidate.py', [
            ('    for filename in ("tavern.py",', '    for filename in ("voice_pilot.py", "RebornVoice.C2.dll", "tavern.py",')])
        messages = ['windows/Core/VoicePilotSession.cs', 'windows/Core/OfflineRuntime.cs', 'windows/Launcher/LauncherForm.cs']
    else:
        change(root / 'mac/app/main.swift', [
            ('"en-wem", "ru-pcm"]', '"en-wem", "ru-pcm", "foltest-ru"]'),
            ('"EN WEM", "RU PCM"]', '"EN WEM", "RU PCM", "RU · Фольтест (C.2)"]')])
        change(root / 'mac/prototype.py', [
            ('voice_pack = str(storage.path("Game/Client/Plugins/RebornVoice.C1"))',
             '''folder = voice_pilot.C2_NAME if voice_mode == voice_pilot.FOLTEST else voice_pilot.NAME
        voice_pack = str(storage.path("Game/Client/Plugins/" + folder))'''),
            ('        voice_pilot.attach(storage.root, module, mode)',
             '''        verify(assets / voice_pilot.C2_DLL, voice_pilot.C2_SHA)
        voice_pilot.attach(storage.root, module, mode)''')])
        change(root / 'mac/app/build.sh', [
            ('"$session_assets/RebornVoice.dll" "$resources/mac/session-assets/"',
             '"$session_assets/RebornVoice.dll" "$root/tools/RebornVoice.C2.dll" "$resources/mac/session-assets/"')])
        messages = ['mac/app/main.swift', 'mac/prototype.py']
    for path in messages:
        file = root / path
        file.write_text(file.read_text('utf8').replace('Voice C.1', 'Voice C.1 / C.2 / C.3 / C.4'), encoding='utf8')
