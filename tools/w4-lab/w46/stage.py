"""Prepare disposable W4.6 launcher trees. Never run on an installed package."""
from pathlib import Path
import runpy
import shutil
import sys

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
previous = runpy.run_path(str(LAB / 'w45/prepare.py'))
change = previous['change']


def prepare(platform, root):
    tools = root / 'tools'
    previous[platform](root)
    previous['shared'](tools)
    w4 = tools / 'w45'
    shutil.copyfile(HERE / 'runtime.py', w4 / 'w46_runtime.py')
    shutil.copyfile(HERE / 'reports.py', w4 / 'reports.py')
    change(w4 / 'offline.py', [
        ('def play(self, game, *, finished, score, winner, reason="completed"):',
         'def play(self, game, *, finished, score, winner, reason="completed", recorded_at=None, report_name=None):'),
        ('            instant, day, packet = current(state, finished)', '''            if recorded_at is not None:
                # The device can read a finished report after opening another view.
                # Preserve the ledger clock and compute eligibility at completion.
                if finished > recorded_at:
                    raise Conflict("Future game")
                current(state, recorded_at)
                calendar_state = dict(state, at=quests.stamp(finished))
                instant, day, packet = current(calendar_state, finished)
            else:
                instant, day, packet = current(state, finished)''')])
    # Mark a consumed report in the same SQLite transaction as the queue entry.
    change(w4 / 'offline.py', [
        ('            db.execute("INSERT INTO seen VALUES (?,?)", (game, report))',
         '''            db.execute("INSERT INTO seen VALUES (?,?)", (game, report))
            if report_name is not None:
                db.execute("INSERT INTO pilot VALUES (?,?)", (report_name, instant))''')])
    change(w4 / 'multi_client.py', [
        ('        if self.recover() is None:\n            self.refresh()', '''        from reports import collect
        if self.bound:
            collect(self.game, self.player, self.owner, self.device, now())
        if self.recover() is None:
            self.refresh()
        collect(self.game, self.player, self.owner, self.device, now())''')])
    change(tools / 'local_profiles.py', [
        ('    for path in set(directory.glob("*.json")) - previous:', '''    if directory.parent.name == "ByProfile" and (directory.parents[3] / "Profiles/W4").is_dir():
        import sys
        base = Path(__file__).resolve().parent
        sys.path[:0] = [str(base / "w45"), str(base), str(base / "lan")]
        from reports import after_session
        after_session(directory, uid)
    for path in set(directory.glob("*.json")) - previous:''')])
    change(tools / 'lan-core/backend.py', [
        ('from legacy import install_backend_routes', '''import os


def install(scope):
    data = Path(scope["DATA_DIR"]).resolve(strict=True)
    if os.environ.get("REBORN_LAN_HTTP"):
        from legacy import install_backend_routes
        install_backend_routes(scope["GwentHandler"], scope["InternalHandler"])
    if data.name == "ServerData" and data.parent.name == "Profiles":
        root = data.parents[1]
        if (root / "Profiles/W4").is_dir():
            tools = Path(__file__).resolve().parents[1]
            sys.path[:0] = [str(tools / "w45"), str(tools)]
            from w46_runtime import install as attach
            attach(scope, root)'''),
        ('install_backend_routes(GwentHandler, InternalHandler)', 'install(globals())'),
        ('"install_backend_routes": install_backend_routes', '"install": install')])
    if platform == 'windows':
        change(root / 'windows/Tests/Program.cs', [
            ('"0.3.3-test.35", "0.3.3-test.36"', '"0.3.3-test.36", "0.3.3-test.37"')])
        change(root / 'windows/Core/OfflineRuntime.cs', [
            ('        info.Environment.Remove("REBORN_LAN_BOOTSTRAP");', '''        info.Environment.Remove("REBORN_LAN_BOOTSTRAP");
        if (profileModule is not null && createProfile is null && storage is not null &&
            Directory.Exists(storage.PathFor("Profiles/W4")))
            info.Environment["REBORN_LAN_BOOTSTRAP"] = ClientStore.SafePath(
                Path.GetDirectoryName(profileModule)!, "lan/backend.py");''')])
        change(root / 'windows/tools/BuildUnifiedCandidate.py', [
            ('(package / "tools/w45").mkdir(exist_ok=True)', """(package / "tools/w45").mkdir(exist_ok=True)
local = (tools / "local_profiles.py").read_text(encoding="utf8")
local = local.replace('runtime / "server-data"', 'runtime / "ServerData"').replace(' / "profiles" / str(uid)', ' / "ByProfile" / str(uid)')
changes["tools/local_profiles.py"] = local.encode("utf8")"""),
            ('0.3.3-test.36', '0.3.3-test.37'),
            ('("linked.py", "launcher_service.py",', '("backend.py", "linked.py", "launcher_service.py",')])
    else:
        change(root / 'mac/prototype.py', [
            ('    if lan:\n        base_transform = transform', '''    if not lan and storage and not check and create_profile is None and storage.path("Profiles/W4").is_dir():
        normal = transform
        helper = str(Path(__file__).with_name("lan") / "backend.py")
        def transform(source):
            return overlay.replace_once(normal(source), '            start(name, command, env)',
                f'            if name == "server":\\n                command = [sys.executable, "-B", {helper!r}, command[1]]\\n            start(name, command, env)')
    if lan:
        base_transform = transform''')])


if __name__ == '__main__':
    prepare(sys.argv[1], Path(sys.argv[2]).resolve(strict=True))
