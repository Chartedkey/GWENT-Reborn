"""Final W5 overlay for the pinned, already staged W4 launchers."""
from pathlib import Path
import shutil

HERE = Path(__file__).parent


def install(platform, root, change):
    if platform == "mac":
        return mac(root / "mac/app/main.swift", change)
    win = root / "windows"
    shutil.copyfile(HERE / "BotTuning.cs", win / "Core/BotTuning.cs")
    change(win / "Core/SearchSpeed.cs", [("Deliberate, Maximum }", "Deliberate, Maximum, Automatic }")])
    change(win / "Launcher/LauncherForm.cs", [
        ('int Workers = SearchWorkers.Default, SearchSpeed Speed = SearchSpeed.Stock,',
         'int Workers = SearchWorkers.Automatic, SearchSpeed Speed = SearchSpeed.Automatic,'),
        ('T("Максимум · 20–30 с", "Maximum · 20–30 s")',
         'T("Максимум · 20–30 с", "Maximum · 20–30 s"), T("Авто · по сложности", "Auto · by tier")'),
        ('private int ResolveSearchWorkers() => ResolveSearchWorkers(preferences.Workers);', '''private int ResolveSearchWorkers()
    {
        if (preferences.Workers != SearchWorkers.Automatic) return preferences.Workers;
        try
        {
            var computer = new Microsoft.VisualBasic.Devices.ComputerInfo();
            int limit = SearchWorkers.Resolve(0, Environment.ProcessorCount, computer.AvailablePhysicalMemory);
            return BotTuning.Resolve(0, limit, storage.PathFor("Settings/BotTuning-Windows.json"),
                BotTuning.Key(computer.TotalPhysicalMemory));
        }
        catch (Exception e) when (e is IOException or InvalidOperationException or UnauthorizedAccessException
            or System.Security.SecurityException) { return 1; }
    }'''),
        ('CardText, ResolveSearchWorkers(), preferences.Speed,', 'CardText, ResolveSearchWorkers(), BotTuning.Speed(preferences.Speed, preferences.Difficulty),'),
        ('progress, ResolveSearchWorkers(), preferences.Speed)', 'progress, ResolveSearchWorkers(), BotTuning.Speed(preferences.Speed, preferences.Difficulty))')])
    change(win / "Launcher/Tavern.cs", [
        ("Рекомендация · Авто ({recommended})", "Авто · до {recommended} процессов"),
        ("Suggested · Auto ({recommended})", "Auto · up to {recommended} workers"),
        ("copies[i].SelectedIndex = i==0 ? 1 : 0;", "copies[i].SelectedIndex = new[] { 1, 4, 6, 0 }[i];")])
    change(win / "Tests/Program.cs", [
        ('"0.3.3-test.51", "0.3.3-test.52"', '"0.3.3-test.52", "0.3.3-test.53"'),
        ('runtimeChanges: true, aiChanges: false, runtimeComponentChanges: false',
         'runtimeChanges: true, aiChanges: true, runtimeComponentChanges: false')])
    change(win / "tools/BuildUnifiedCandidate.py", [
        ('0.3.3-test.52', '0.3.3-test.53'),
        ('    for relative in ("GwentAI.dll",', '''    patched = (tools / "W51.dll").read_bytes()
    target = "06f537d507333787d09872bdcd894d435f7af5d3643020feb59e00d45c184988"
    if sha256(patched).hexdigest() != target:
        raise ValueError("Unexpected W5.1 engine")
    for relative in ("GwentAI.dll",'''),
        ('raise ValueError("Expected unchanged test.29 AI binaries")', '''raise ValueError("Expected original test.52 AI binaries")
        changes[name] = patched
        runtime_before[name] = target''')])


def mac(path, change):
    change(path, [
        ("import AppKit", "import AppKit\n" + (HERE / "BotTuning.swift").read_text(encoding="utf8")),
        ('"deliberate", "maximum"]', '"deliberate", "maximum", "auto"]'),
        ('return defaults.integer(forKey: "workers") == 2 ? 1 : 0',
         '''if defaults.object(forKey: "workers") == nil { return 4 }
        return defaults.integer(forKey: "workers") == 2 ? 1 : 0'''),
        ('"Максимум · 20–30 с"])', '"Максимум · 20–30 с", "Авто · по сложности"])'),
        ('speed.selectItem(at: GameOptions.index("speed", in: GameOptions.speeds, defaults: defaults))',
         '''speed.selectItem(at: defaults.object(forKey: "speed") == nil ? 6 :
            GameOptions.index("speed", in: GameOptions.speeds, defaults: defaults))'''),
        ('zip(botChoices, [2,0,0,0])', 'zip(botChoices, [2,4,6,0])'),
        ('Рекомендация для Mac · Авто (', 'Авто · максимум ('),
        ('''        let tier = difficulty.indexOfSelectedItem
        let count = GameOptions.workerCount(GameOptions.workerModes[workers.indexOfSelectedItem])''',
         '''        let mode = GameOptions.workerModes[workers.indexOfSelectedItem]
        guard mode == 0 else { launchTuned(lan: lan, count: mode); return }
        start("Автонастройка ботов…")
        let cache = root.appendingPathComponent("Settings/BotTuning-macOS.json")
        DispatchQueue.global(qos: .userInitiated).async {
            let count = BotTuning.resolve(0, limit: GameOptions.workerCount(0), file: cache,
                                          key: BotTuning.hardwareKey())
            DispatchQueue.main.async { self.launchTuned(lan: lan, count: count) }
        }
    }

    private func launchTuned(lan: [String: String], count: Int) {
        let tier = difficulty.indexOfSelectedItem'''),
        ('"--speed", GameOptions.speeds[speed.indexOfSelectedItem]',
         '"--speed", BotTuning.speed(GameOptions.speeds[speed.indexOfSelectedItem], tier)'),
        ('guard GameOptions.workerIndex(before) == 0 else { exit(1) }',
         (HERE / "check.swift").read_text(encoding="utf8").strip())])
