"""Final W5.4.1 overlay. No modification of the game or pinned AI binaries."""
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent


def source(name):
    return (HERE / name).read_text(encoding="utf8")


def install(platform, root, change):
    generator = runpy.run_path(str(HERE / "build.py"))
    if platform == "windows":
        launcher = root / "windows/Launcher"
        (launcher / "OpponentEditor.cs").write_text(source("Editor.cs"),encoding="utf8")
        (launcher / "Club.cs").write_text("#nullable disable\n" + source("Club.cs"),encoding="utf8")
        (launcher / "OpponentCatalog.cs").write_text("\n".join(generator["catalog"]()),encoding="utf8")
        (root / "windows/Core/OpponentSession.cs").write_text(source("OpponentSession.cs"),encoding="utf8")
        change(launcher / "LauncherForm.cs", [
            ('bool TavernEffects = true);','bool TavernEffects = true, bool IndividualCasual = false);'),
            ('automaticWorkers: preferences.Workers == SearchWorkers.Automatic).GetAwaiter()',
             '''automaticWorkers: preferences.Workers == SearchWorkers.Automatic,
                casualLevel: !preferences.IndividualCasual ? "manual" :
                    preferences.Speed == SearchSpeed.Automatic ? "individual-auto" : "individual").GetAwaiter()''')])
        change(launcher / "Tavern.cs", [
            ('            box.SelectedIndex = originals[i].SelectedIndex;',
             '''            if(i==0) box.Items.Add(T("Индивидуальная сложность","Individual difficulty"));
            box.SelectedIndex = i==0 && preferences.IndividualCasual ? 4 : originals[i].SelectedIndex;'''),
            ('        copies[1].SelectedIndexChanged += (_,_) => Estimate();',
             '''        copies[0].SelectedIndexChanged += (_,_) => Estimate();
        copies[1].SelectedIndexChanged += (_,_) => Estimate();'''),
            ('            hint.Text = T($"Авто · до', '''            hint.Text = (copies[0].SelectedIndex == 4
                ? T($"Casual · уровень соперника. Тренировка · {difficulty.Text}.\\n",
                    $"Casual · opponent tier. Practice · {difficulty.Text}.\\n") : "") +
                T($"Авто · до'''),
            ('try { for (int i=0;i<4;i++) originals[i].SelectedIndex = copies[i].SelectedIndex; }',
             '''try
        {
            bool individual = copies[0].SelectedIndex == 4;
            preferences = preferences with { IndividualCasual = individual };
            for (int i=individual ? 1 : 0;i<4;i++) originals[i].SelectedIndex = copies[i].SelectedIndex;
        }'''),
            ("new Size(530,395)", "new Size(530,438)"),
            ("new(x,338,157,39)", "new(x,382,157,39)"),
            ('        Add(T("По умолчанию","Defaults"),18,DialogResult.None).Click', '''        var opponents = Add(T("Соперники в Casual · имена, оформление и история","Casual opponents · names, appearance and history"),18,DialogResult.None);
        opponents.Bounds = new(18,335,489,38);
        opponents.Click += (_,_) => { if (!busy) EditOpponents(form); };
        Add(T("По умолчанию","Defaults"),18,DialogResult.None).Click''')])
        change(root / "windows/Core/OfflineRuntime.cs", [
            ('bool automaticWorkers = false)', 'bool automaticWorkers = false, string casualLevel = "manual")'),
            ('voicePilot: voiceMode);','voicePilot: voiceMode, casualLevel: casualLevel);'),
            ('string voicePilot = "disabled")','string voicePilot = "disabled", string casualLevel = "manual")'),
            ('        info.Environment.Remove("REBORN_VOICE_C11_MODE");',
             '''        info.Environment["REBORN_CASUAL_LEVEL"] = casualLevel;
        info.Environment.Remove("REBORN_VOICE_C11_MODE");'''),
            ('            using var lanMod = LanConnection.Attach(package, storage, lan);',
             '''            using var lanMod = LanConnection.Attach(package, storage, lan);
            using var opponents = storage is null ? null : new OpponentSession(package, storage);''')])
        change(root / "windows/tools/BuildUnifiedCandidate.py", [
            ('"voice_pilot.py", "RebornVoice.C2.dll",','"voice_pilot.py", "RebornVoice.C2.dll", "RebornOpponents.dll",')])
        return
    bots = generator["ROLES"]["bots"]
    editor = source("Editor.swift.inc").replace("__IDS__",json.dumps([r[0] for r in bots])).replace(
        "__NAMES__",json.dumps([r[1] for r in bots],ensure_ascii=False))
    factions = dict(NorthernKingdom="Север", Skellige="Скеллиге", Scoiatael="Скоя’таэли",
                    Nilfgaard="Нильфгаард", Monster="Чудовища")
    editor = editor.replace("__ROLES__",json.dumps([factions.get(r[2],r[1]) for r in bots], ensure_ascii=False))
    editor = editor.replace("__LEVELS__",json.dumps([r[3] for r in bots]))
    change(root / "mac/app/main.swift", [
        ('            picker.selectItem(at: controls[i].indexOfSelectedItem)',
         '''            if i == 0 { picker.addItem(withTitle: "Индивидуальная сложность") }
            let personal = (settings.object(forKey: "individualCasual") as? Bool) == true
            picker.selectItem(at: i == 0 && personal ? 4 : controls[i].indexOfSelectedItem)'''),
        ('workerHint.stringValue = "Авто · максимум',
         r'''workerHint.stringValue = (botChoices[0].indexOfSelectedItem == 4
            ? "Casual · уровень соперника. Тренировка · \(difficulty.titleOfSelectedItem ?? "").\n" : "") +
            "Авто · максимум'''),
        ('                for (control, choice) in zip(controls, self.botChoices) { control.selectItem(at: choice.indexOfSelectedItem) }',
         '''                let personal = self.botChoices[0].indexOfSelectedItem == 4
                self.settings.set(personal, forKey: "individualCasual")
                for i in controls.indices where i != 0 || !personal {
                    controls[i].selectItem(at:self.botChoices[i].indexOfSelectedItem)
                }'''),
        ('        let measured = args + ["--machine"]',
         '''        let personal = (settings.object(forKey: "individualCasual") as? Bool) == true
        let autoClock = GameOptions.speeds[speed.indexOfSelectedItem] == "auto"
        let mode = !personal ? "manual" : (autoClock ? "individual-auto" : "individual")
        let measured = args + ["--casual-level",mode,"--machine"]'''),
        (r"\\(auto)). Нагрузка на CPU · \\(load).", r"\(auto)). Нагрузка на CPU · \(load)."),
        ("    private var profileName =",editor + "\n    private var profileName ="),
        ("        box.addSubview(reset)\n        alert.accessoryView = box",'''        box.addSubview(reset)
        let opponents = button("Соперники в Casual и история", #selector(editOpponents))
        opponents.frame = NSRect(x:160,y:0,width:300,height:30)
        box.addSubview(opponents)
        alert.accessoryView = box''')])
    change(root / "mac/prototype.py", [
        ('    play.add_argument("--machine",','''    play.add_argument("--casual-level", choices=("manual","individual","individual-auto"), default="manual")
    play.add_argument("--machine",'''),
        ('voice_mode="disabled", identity=""):', 'voice_mode="disabled", identity="", casual_level="manual"):'),
        ('voice_mode=args.voice_pilot, identity=identity))','voice_mode=args.voice_pilot, identity=identity, casual_level=args.casual_level))'),
        ('        env["GWENT_AI_CASUAL"] = "1"', '''        env["GWENT_AI_CASUAL"] = "1"
        env["REBORN_CASUAL_LEVEL"] = casual_level'''),
        ("@contextlib.contextmanager\ndef voice_session(",source("session.py.inc") + "@contextlib.contextmanager\ndef voice_session("),
        ("), voice_session(storage, args.voice_pilot):", "), voice_session(storage, args.voice_pilot), opponent_session(storage):")])
    change(root / "mac/app/build.sh", [
        ('"$root/tools/RebornVoice.C2.dll" "$resources/mac/session-assets/"',
         '"$root/tools/RebornVoice.C2.dll" "$root/tools/RebornOpponents.dll" "$resources/mac/session-assets/"'),
        ('    "ai_sha256": hashlib.sha256(','''    "opponents_sha256": hashlib.sha256((root / "RebornOpponents.dll").read_bytes()).hexdigest(),
    "ai_sha256": hashlib.sha256(''')])
