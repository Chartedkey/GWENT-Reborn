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
    change(tools / 'profile_contract.py', [
        ('MAX_SIZE = 1_500_000', 'MAX_SIZE = 20_000_000'),
        ('items(data["cards"], 10000)', 'items(data["cards"], 100000)')])
    # Inline the shared connection helper into the pinned adapter used by both packages.
    adapter = tools / 'lan-core/linked.py'
    source = adapter.read_text(encoding='utf8')
    begin = source.index("    host = bind_address(config['address'])")
    end = source.index("        conn = http.client.HTTPSConnection", begin)
    adapter.write_text(source[:begin] + "    host, tls = _connect(ctx, config, op)\n    with tls:\n" +
                       source[end:], encoding="utf8")
    helpers = (HERE / 'home.py').read_text(encoding='utf8')
    change(adapter, [
        ("2_000_000 if op == 'profile'", "24_000_000 if op == 'profile'"),
        ("json.dumps(dict(body, player=config['player']))",
         "json.dumps(dict(body, player=config['player']), separators=(',', ':'))"),
        ("    with tls:", "    if op == 'profile':\n        tls.settimeout(30)\n    with tls:"),
        ('from contextlib import AsyncExitStack, suppress', 'from contextlib import AsyncExitStack, suppress, closing'),
        ('def vault(path, data=None):', helpers + '\n\ndef vault(path, data=None):'),
        ('            return value\n    elif sys.platform', '            return _remember_store(path, value)\n    elif sys.platform'),
        ('return c.string_at(ptr.value, size.value)', 'return _remember_store(path, c.string_at(ptr.value, size.value))'),
        ("status('unavailable')", "status('searching')")])
    if platform == 'windows':
        change(root / 'windows/Launcher/LanMode.cs', [
            ('"waiting" => T("ожидание второго игрока", "waiting for peer"),',
             '"waiting" => T("ожидание второго игрока", "waiting for peer"),\n                            "searching" => T("поиск сервера в домашней сети…", "looking for the paired server…"),')])
        change(root / 'windows/Launcher/Tavern.cs', [
            ('network.ForeColor = app.lanConnection is null ? Color.Cornsilk : Color.PaleGreen;',
             'network.ForeColor = app.lanConnection is null || app.lanStatus.Text.Contains("…") ? Color.Cornsilk : Color.PaleGreen;')])
    else:
        change(root / 'mac/app/main.swift', [
            ('case "waiting": lanStatus.stringValue = "Reborn Server · ожидание второго игрока"',
             'case "waiting": lanStatus.stringValue = "Reborn Server · ожидание второго игрока"\n            case "searching": lanStatus.stringValue = "Reborn Server · поиск сервера в домашней сети…"')])
    w4 = tools / 'w45'
    shutil.copyfile(HERE / 'runtime.py', w4 / 'w46_runtime.py')
    shutil.copyfile(HERE / 'progress/w471_view.py', w4 / 'w471_view.py')
    shutil.copyfile(HERE / 'progress/w473_daily.py', w4 / 'w473_daily.py')
    shutil.copyfile(HERE / 'reports.py', w4 / 'reports.py')
    change(w4 / 'offline.py', [
        ('goals=packet["active"] if packet else [],',
         'goals=packet["active"] if packet else [],\n                        replaced_slot=packet["replaced"]["slot"] if packet and packet["replaced"] else None,'),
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
            ('"0.3.3-test.35", "0.3.3-test.36"', '"0.3.3-test.51", "0.3.3-test.52"')])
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
            ('0.3.3-test.36', '0.3.3-test.52'),
            ('("linked.py", "launcher_service.py",', '("backend.py", "bridge.py", "linked.py", "launcher_service.py",')])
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

    runpy.run_path(str(HERE / 'keg_patch.py'))['install'](platform, root, change)
    runpy.run_path(str(HERE / 'profile_switch.py'))['install'](platform, root, change)
    runpy.run_path(str(HERE / 'progress/adapter.py'))['install'](platform, root, change)
    runpy.run_path(str(HERE / 'friend.py'))['install'](tools / 'lan-core', change)
    runpy.run_path(str(HERE / 'voice-c2/stage.py'))['install'](platform, root, change)
    if platform == 'mac':
        runpy.run_path(str(HERE / 'mac_launch.py'))['install'](root, change)
    runpy.run_path(str(LAB.parent / 'w5-lab/auto/stage.py'))['install'](platform, root, change)
    runpy.run_path(str(LAB.parent / 'w5-lab/session/stage.py'))['install'](platform, root, change)
    runpy.run_path(str(LAB / "w411/stage.py"))["install"](platform, root, change)
    runpy.run_path(str(LAB.parent / 'w5-lab/opponents/stage.py'))['install'](platform, root, change)

    runpy.run_path(str(LAB / "w553/stage.py"))["install"](platform, root, change)


if __name__ == '__main__':
    prepare(sys.argv[1], Path(sys.argv[2]).resolve(strict=True))
