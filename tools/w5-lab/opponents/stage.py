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
        change(launcher / "Tavern.cs", [
            ("new Size(530,395)", "new Size(530,438)"),
            ("new(x,338,157,39)", "new(x,382,157,39)"),
            ('        Add(T("По умолчанию","Defaults"),18,DialogResult.None).Click', '''        var opponents = Add(T("Соперники в Casual · имена, оформление и история","Casual opponents · names, appearance and history"),18,DialogResult.None);
        opponents.Bounds = new(18,335,489,38);
        opponents.Click += (_,_) => { if (!busy) EditOpponents(form); };
        Add(T("По умолчанию","Defaults"),18,DialogResult.None).Click''')])
        change(root / "windows/Core/OfflineRuntime.cs", [
            ('            using var lanMod = LanConnection.Attach(package, storage, lan);',
             '''            using var lanMod = LanConnection.Attach(package, storage, lan);
            using var opponents = storage is null ? null : new OpponentSession(package, storage);''')])
        change(root / "windows/tools/BuildUnifiedCandidate.py", [
            ('"voice_pilot.py", "RebornVoice.C2.dll",','"voice_pilot.py", "RebornVoice.C2.dll", "RebornOpponents.dll",')])
        return
    bots = generator["ROLES"]["bots"]
    editor = source("Editor.swift.inc").replace("__IDS__",json.dumps([r[0] for r in bots])).replace(
        "__NAMES__",json.dumps([r[1] for r in bots],ensure_ascii=False))
    change(root / "mac/app/main.swift", [
        (r"\\(auto)). Нагрузка на CPU · \\(load).", r"\(auto)). Нагрузка на CPU · \(load)."),
        ("    private var profileName =",editor + "\n    private var profileName ="),
        ("        box.addSubview(reset)\n        alert.accessoryView = box",'''        box.addSubview(reset)
        let opponents = button("Соперники в Casual и история", #selector(editOpponents))
        opponents.frame = NSRect(x:160,y:0,width:300,height:30)
        box.addSubview(opponents)
        alert.accessoryView = box''')])
    change(root / "mac/prototype.py", [
        ("@contextlib.contextmanager\ndef voice_session(",source("session.py.inc") + "@contextlib.contextmanager\ndef voice_session("),
        ("), voice_session(storage, args.voice_pilot):", "), voice_session(storage, args.voice_pilot), opponent_session(storage):")])
    change(root / "mac/app/build.sh", [
        ('"$root/tools/RebornVoice.C2.dll" "$resources/mac/session-assets/"',
         '"$root/tools/RebornVoice.C2.dll" "$root/tools/RebornOpponents.dll" "$resources/mac/session-assets/"'),
        ('    "ai_sha256": hashlib.sha256(','''    "opponents_sha256": hashlib.sha256((root / "RebornOpponents.dll").read_bytes()).hexdigest(),
    "ai_sha256": hashlib.sha256(''')])
