"""Install the optional local voice pack into disposable launcher trees."""
from pathlib import Path
import shutil
import runpy


def install(platform, root, change):
    here = Path(__file__).resolve().parent
    tools = root / 'tools'
    shutil.copyfile(here.parents[2] / 'voice_pilot.py', tools / 'voice_pilot.py')
    shutil.copyfile(here / 'RebornVoice.C2.dll', tools / 'RebornVoice.C2.dll')
    pilot = runpy.run_path(str(tools / 'voice_pilot.py'))
    keys = ', '.join(repr(key) for _, key in pilot['C6_LINES'])
    change(tools / 'diagnostic_export.py', [
        (r'\[Voice C\.1\]', r'\[Voice C\.(?P<version>[123456])\]'),
        ('([a-z_]+)(?: (.*))?', '(?P<event>[a-z_]+)(?: (?P<fields>.*))?'),
        ('match[1] not in VOICE_EVENTS', 'match["event"] not in VOICE_EVENTS'),
        ('source=voice_c1 event={match[1]}', "source=voice_c{match['version']} event={match['event']}"),
        ('for field in (match[2] or "").split():', 'for field in (match["fields"] or "").split():'),
        ('VOICE_KEYS = {', 'VOICE_KEYS = {' + keys + ', '),
        ('"en_cache_fallback"}', '"en_cache_fallback", "native_en_fallback", "wave_out"}'),
        ('"mode": {"en-wem", "ru-pcm"}', '"mode": {"en-wem", "ru-pcm", "foltest-ru", "leaders-ru", "starters-ru", "collection-ru"}'),
        ('"key": VOICE_KEYS,', '"stage": {"pack", "hook", "requests", "quit", "play", "samples", "open", "prepare", "write", "release"}, "reason": {"NotImplementedException", "IOException", "InvalidDataException", "HarmonyException", "EntryPointNotFoundException", "DllNotFoundException"}, "key": VOICE_KEYS,'),
        ('"not_available"},', '"not_available", "timeout", "stopped", "done"},'),
        ('{"request", "playing_id", "event"}', '{"request", "playing_id", "event", "duration_ms", "elapsed_ms", "mm_error"}'),
        ('"ru_pcm": {"0", "1"}', '"ru_pcm": {"0", "1", "3", "60", "320", "882", "894"}')])
    if platform == 'windows':
        change(root / 'windows/Core/VoicePilotSession.cs', [
            ('deadline.CancelAfter(TimeSpan.FromSeconds(20));', 'deadline.CancelAfter(TimeSpan.FromSeconds(command is "install-ru" or "verify-ru" or "remove-ru" ? 300 : 20));'),
            ('Disabled, EnWem, RuPcm }', 'Disabled, EnWem, RuPcm, FoltestRu, LeadersRu, StartersRu, CollectionRu }'),
            ('VoicePilotMode.RuPcm => "ru-pcm",', 'VoicePilotMode.RuPcm => "ru-pcm",\n        VoicePilotMode.FoltestRu => "foltest-ru",\n        VoicePilotMode.LeadersRu => "leaders-ru",\n        VoicePilotMode.StartersRu => "starters-ru",\n        VoicePilotMode.CollectionRu => "collection-ru",'),
            ('"tools/RebornVoice.dll" }', '"tools/RebornVoice.dll", "tools/RebornVoice.C2.dll" }'),
            ('"Game/Client/Plugins/RebornVoice.C1"));', '''"Game/Client/Plugins/RebornVoice.C1")) ||
        File.Exists(storage.PathFor("Game/Client/Plugins/RebornVoice.C2.dll")) ||
        Directory.Exists(storage.PathFor("Game/Client/Plugins/RebornVoice.C2")) ||
        Directory.Exists(storage.PathFor("Game/Client/Plugins/RebornVoice.C3")) ||
        Directory.Exists(storage.PathFor("Game/Client/Plugins/RebornVoice.C4")) ||
        Directory.Exists(storage.PathFor("Game/Client/Plugins/RebornVoice.C5"));''')])
        change(root / 'windows/Core/OfflineRuntime.cs', [
            ('var voiceMode = lanProfile ? "disabled" : VoicePilotSession.Name(voicePilot);',
             'var voiceMode = lanProfile && voicePilot != VoicePilotMode.CollectionRu ? "disabled" : VoicePilotSession.Name(voicePilot);'),
            ('public async Task ImportVoicePilotAsync(string package, string archive, CancellationToken token)',
             'public async Task ManageVoiceAsync(string package, string command, string[] args, CancellationToken token)'),
            ('"import", token, archive);', 'command, token, args);')])
        form = root / 'windows/Launcher/LauncherForm.cs'
        source = form.read_text(encoding="utf8")
        menu = source[source.index('            var voice = new ToolStripMenuItem('):
                      source.index('            menu.Items.Add(voice);') + len('            menu.Items.Add(voice);')]
        picker = source[source.index('    private void ImportVoicePilot()'):source.index('    private void ExportLocalization()')]
        change(form, [(menu, '            AddVoiceMenu(menu);'),
                      (picker, (here / 'VoiceMenu.cs.inc').read_text(encoding='utf8')),
                      ('AddButton("Локализация карт", "Card localization",', 'AddButton("Локализация", "Localization",')])
        change(root / 'windows/tools/BuildUnifiedCandidate.py', [
            ('    for filename in ("tavern.py",', '    for filename in ("voice_pilot.py", "RebornVoice.C2.dll", "tavern.py",')])
        messages = ['windows/Core/VoicePilotSession.cs', 'windows/Core/OfflineRuntime.cs', 'windows/Launcher/LauncherForm.cs']
    else:
        main = root / 'mac/app/main.swift'
        src = main.read_text('utf8')
        menu = src[src.index('        let voice = NSMenu(title:'):src.index('        menu.addItem(voiceItem)') + len('        menu.addItem(voiceItem)')]
        actions = src[src.index('    @objc private func saveVoiceMode'):src.index('    @objc private func checkDependencies')]
        change(main, [
            ('["disabled", "en-wem", "ru-pcm"]', '["disabled", "collection-ru"]'),
            ('    private lazy var dependencies =', '    private lazy var voiceButton = button("Озвучка…", #selector(showVoice))\n    private lazy var dependencies ='),
            ('section("Локализация и оформление"), options,', 'section("Локализация и оформление"), options, voiceButton,'),
            ('section("Игровое окружение и озвучка")', 'section("Игровое окружение")'),
            ('width: 720, height: 720)', 'width: 720, height: 780)'),
            ('        dependencies.isEnabled = !busy', '        voiceButton.isEnabled = !busy\n        dependencies.isEnabled = !busy'),
            (menu, ''), (actions, (here / 'VoiceMenu.swift.inc').read_text('utf8')),
            ('        launcher.showSettings()', '''        launcher.showSettings()
        let voiceItems = launcher.voiceMenu().items
        require(launcher.voiceButton.superview != nil && launcher.voiceButton.action != nil, "Voice settings")
        require(voiceItems.filter { $0.action != nil }.count == 5 && GameOptions.voices == ["disabled", "collection-ru"], "Voice commands")
        if role == "voice" {
            require(voiceItems[2].state == .on && !voiceItems[3].isEnabled, "Default voice without pack")
            print("PASS macOS voice menu and original audio default")
            return
        }'''),
            ('Проверьте настройку и частный пакет Voice C.1.', 'Проверьте пакет озвучки или выберите оригинальную озвучку.')])
        change(root / 'mac/prototype.py', [
            ('commands.add_parser("voice-import").add_argument("archive", type=Path)',
             '''commands.add_parser("install-ru").add_argument("archive", type=Path)
    commands.add_parser("verify-ru")
    commands.add_parser("remove-ru")'''),
            ('"export", "voice-import")', '"export", "install-ru", "verify-ru", "remove-ru")'),
            ('''elif args.action == "voice-import":
                with storage.exclusive():
                    voice_pilot.import_pack(storage.root, args.archive.absolute())
                    print("Частный пакет Voice C.1 проверен и сохранён.")''',
             '''elif args.action in ("install-ru", "verify-ru", "remove-ru"):
                with storage.exclusive():
                    source = args.archive.absolute() if args.action == "install-ru" else None
                    voice_pilot.manage_collection(storage.root, args.action, source)'''),
            ('choices=voice_pilot.MODES', 'choices=("disabled", voice_pilot.COLLECTION)'),
            ('voice_session(storage, "disabled" if lan else args.voice_pilot)', 'voice_session(storage, args.voice_pilot)'),
            ('voice_mode="disabled" if lan else args.voice_pilot', 'voice_mode=args.voice_pilot'),
            ('Пилоту требуется переносимая установка.', 'Озвучке требуется переносимая установка.'),
            ('@contextlib.contextmanager\ndef voice_session(',
             (here / 'mac_drive.py.inc').read_text('utf8').rstrip() + '\n\n\n' +
             '@contextlib.contextmanager\ndef voice_session('),
            ('        base_transform = transform\n        voice_pack = str(storage.path("Game/Client/Plugins/RebornVoice.C1"))',
             '        before_voice = transform'),
            ('overlay.replace_once(base_transform(source),', 'overlay.replace_once(before_voice(source),'),
            ("""                f"        session.game_environment(args, env)\\n"
                f"        env['REBORN_VOICE_C11_PACK'] = wine_path(Path({voice_pack!r}))")""",
             """                "        session.game_environment(args, env)\\n" +
                (f"        env['REBORN_VOICE_C11_PACK'] = {voice_pack!r}" if voice_pack else
                 "        env.pop('REBORN_VOICE_C11_MODE', None)"))"""),
            ('          graphics.session_environment(ai, renderer, fetch_asset, env, transform, storage) as env):',
             """          mac_voice_drive(storage, renderer, voice_mode, log) as voice_pack,
          graphics.session_environment(ai, renderer, fetch_asset, env, transform, storage) as env):"""),
            ('        voice_pilot.attach(storage.root, module, mode)',
             '''        verify(assets / voice_pilot.C2_DLL, voice_pilot.C2_SHA)
        voice_pilot.attach(storage.root, module, mode)''')])
        change(root / 'mac/app/build.sh', [
            ('"$session_assets/RebornVoice.dll" "$resources/mac/session-assets/"',
             '"$session_assets/RebornVoice.dll" "$root/tools/RebornVoice.C2.dll" "$resources/mac/session-assets/"')])
        messages = ['mac/app/main.swift', 'mac/prototype.py']
    for path in messages:
        file = root / path
        file.write_text(file.read_text('utf8').replace('Voice C.1', 'Reborn Voice'), encoding='utf8')
