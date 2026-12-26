from pathlib import Path

HERE = Path(__file__).parent


def install(platform,root,change):
    change(root/"tools/diagnostic_export.py",[
        ('MAX_SESSIONS = 8','MAX_SESSIONS = 10'),
        ('MAX_TAIL = 256 * 1024','MAX_TAIL = 512 * 1024'),
        ('or structured(content, source)','or structured(content, source) or add_event(content, source)'),
        ('    for index, (path, item) in enumerate(files[:MAX_FILES], 1):',
         '''    total = 0
            for index, (path, item) in enumerate(files[:MAX_FILES], 1):
                if total >= 24 << 20:
                    manifest["limited"] = True
                    break'''),
        ('archive.writestr(member, snapshot)','total += len(snapshot)\n                archive.writestr(member, snapshot)'),
        ('archive.writestr("manifest.json",','expand_export(archive,root,platform,manifest)\n            archive.writestr("manifest.json",'),
        ('if __name__ == "__main__":',(HERE/"records.py").read_text(encoding="utf8")+'\n\nif __name__ == "__main__":'),
        ('    args = parser.parse_args()\n    if args.prune:', '''    parser.add_argument("--capture")
    args = parser.parse_args()
    if args.capture and args.platform == "Windows":
        capture_windows(args.root,json.loads(args.capture))
    elif args.prune:''')])
    if platform=="windows":
        change(root/'windows/Core/OfflineRuntime.cs',[
            ('    public async Task<int> PlayAsync(', (HERE/'Session.cs').read_text(encoding="utf8")+'    public async Task<int> PlayAsync('),
            ('            try\n            {\n                await RunAsync(arguments, difficulty,', '''            var captureStarted = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
            var ticks = OperatingSystem.IsWindows() ? SystemTicks() : default;
            bool failed = true;
            try
            {
                await RunAsync(arguments, difficulty,'''),
            ('voicePilot: voiceMode);\n            }\n            finally\n            {', '''voicePilot: voiceMode);
                failed = false;
            }
            finally
            {
                await RecordBotSession(package,captureStarted,difficulty,searchWorkers,ticks,failed,
                    textOptions.Enabled,voiceMode != "disabled");''')])
        return
    change(root/'mac/app/main.swift',[
        ('private enum BotTuning {',(HERE/'Machine.swift').read_text(encoding="utf8")+'\nprivate enum BotTuning {'),
        ('let auto = GameOptions.workerCount(0)','let auto = Machine.snapshot(true)[1]'),
        ('let count = BotTuning.resolve(0, limit: GameOptions.workerCount(0), file: cache,',
         'let count = BotTuning.resolve(0, limit: Machine.snapshot(true)[1], file: cache,'),
        ('let tier = difficulty.indexOfSelectedItem\n        let russian', '''let tier = difficulty.indexOfSelectedItem
        let machine = Machine.snapshot(GameOptions.workerModes[workers.indexOfSelectedItem] == 0)
        let russian'''),
        ('invoke("prototype.py", args + (russian ?','let measured = args + ["--machine"] + machine.map { String($0) }\n        invoke("prototype.py", measured + (russian ?'),
        ('    let testURL = folder.appendingPathComponent("auto.json")','''    guard Machine.limit(4,10,24576,16000,0,1,false) == 6,
          Machine.limit(4,10,24576,16000,0,1,true) == 2,
          Machine.limit(4,10,24576,16000,2,1,false) == 1,
          Machine.limit(4,10,24576,16000,0,4,false) == 1,
          Machine.limit(4,10,24576,3000,0,1,false) == 1,
          Machine.limit(4,10,8192,6000,0,1,false) == 1,
          Machine.snapshot(true).count == 8 else { exit(1) }
    let testURL = folder.appendingPathComponent("auto.json")''')])
    change(root/'mac/prototype.py',[
        ('    play.add_argument("--workers",','    play.add_argument("--machine", nargs=8, type=int, default=[0]*8)\n    play.add_argument("--workers",'),
        ('                        session(root, False, args.workers, "practice", args.difficulty, renderer,',
         '''                        import diagnostic_export
                        diagnostic_export.observed_mac_session(storage, args,
                            lambda actual: session(root, False, actual, "practice", args.difficulty, renderer,'''),
        ('voice_mode=args.voice_pilot, identity=identity)','voice_mode=args.voice_pilot, identity=identity))')])
