"""Stage W5.7 after the platform baseline. Abort on source drift."""
from pathlib import Path
import hashlib,sys,shutil
here=Path(__file__).resolve().parent
def edit(path,old,new):
    s=path.read_text(encoding='utf8')
    if s.count(old)!=1: raise ValueError((path,old,s.count(old)))
    path.write_text(s.replace(old,new),encoding='utf8')
def stage(root,platform):
    tools=root/'tools'
    data=(here/'RebornOffline.dll').read_bytes()
    pin=hashlib.sha256(data).hexdigest()
    assert pin=='f987911542ffc7bbe256285185a58279988121cc4063d8099c340d11b876d0fa'
    (tools/'RebornOffline.dll').write_bytes(data)
    shutil.copyfile(here/'catchup.py',tools/'w45/catchup.py')
    menu=tools/'w44_profiles.py'
    edit(menu,'def command(root, operation, *args):','''def command(root, operation, *args):
    if operation=='outbox':
        import sys
        from pathlib import Path
        tools=Path(__file__).resolve().parent
        sys.path[:0]=[str(tools/'w45'),str(tools),str(tools/('lan' if (tools/'lan').is_dir() else 'lan-core'))]
        require(len(args)<=1)
        import catchup
        return catchup.status(root,*args)''')
    diag=tools/'diagnostic_export.py'
    edit(diag,'            expand_export(archive,root,platform,manifest)', '''            expand_export(archive,root,platform,manifest)
            try:
                import sys
                tools=Path(__file__).resolve().parent
                sys.path[:0]=[str(tools/'w45'),str(tools)]
                from catchup import diagnostic
                manifest['offline_queue']=diagnostic(root)
            except Exception:
                manifest['offline_queue']={'mode':'unavailable'}''')
    if platform=='mac':
        app=root/'mac/app'
        swift=app/'main.swift'
        edit(swift,'    private var profileName = "Профили"',(here/'Queue.swift').read_text()+'    private var profileName = "Профили" { didSet { if profileName != oldValue { outboxLabel = ""; checkOutbox() } } }')
        edit(swift,' + lanStatus.stringValue\n        tavern.network.toolTip = lanStatus.stringValue',' + lanStatus.stringValue + outboxLabel\n        tavern.network.toolTip = lanStatus.stringValue + outboxLabel')
        edit(swift,'            self.ready = self.hasPrepared\n            if self.ready && self.settings','            self.ready = self.hasPrepared\n            self.checkOutbox()\n            if self.ready && self.settings')
        edit(swift,'        case "link_state":\n            switch value','''        case "link_state":
            if let state = value["state"] as? String, ["connected","waiting"].contains(state) { checkOutbox(true) }
            switch value''')
        edit(swift,'                saveLinkedPlayer(lanPlayer ?? "")','                saveLinkedPlayer(lanPlayer ?? "")\n                checkOutbox(true)')
        edit(swift,'            if output.contains("REBORN_SYNC_CONFLICT") {','            defer { self.checkOutbox(self.lanConnection != nil && self.lanPlayer != nil && self.settings.string(forKey:"linkedPlayer") == self.lanPlayer) }\n            if output.contains("REBORN_SYNC_CONFLICT") {')
        edit(swift,'                        self.finishProfiles("\\(s.name) · Ур.', '                        self.checkOutbox()\n                        self.finishProfiles("\\(s.name) · Ур.')
        build=app/'build.sh'
        edit(build,'"$root/tools/RebornOpponents.dll" "$resources/mac/session-assets/"','"$root/tools/RebornOpponents.dll" "$root/tools/RebornOffline.dll" "$resources/mac/session-assets/"')
        p=root/'mac/prototype.py'
        edit(p,'@contextlib.contextmanager\ndef opponent_session(storage):',(here/'panel.inc').read_text().replace('__HASH__',pin)+'@contextlib.contextmanager\ndef opponent_session(storage):')
        edit(p,'identity="", casual_level="manual"):','identity="", casual_level="manual", panel_uid=""):')
        edit(p,'    env = storage_env(storage, difficulty) | {"REBORN_MAC_RUN_LOGS": str(logs)}','''    env = storage_env(storage, difficulty) | {"REBORN_MAC_RUN_LOGS": str(logs)}
    env["REBORN_OFFLINE_PANEL"] = panel_uid if not lan else ""''')
        edit(p,'opponent_session(storage):\n                        import diagnostic_export','opponent_session(storage), offline_panel(storage,lan) as panel_uid:\n                        import diagnostic_export')
        edit(p,'identity=identity, casual_level=args.casual_level','identity=identity, casual_level=args.casual_level, panel_uid=panel_uid')
        edit(root/'mac/launch_options.py','        print("[Casual] wine_env_ok", flush=True)','''        env["REBORN_OFFLINE_PANEL"] = "" if {lan!r} else os.environ.get("REBORN_OFFLINE_PANEL","")
        print("[Casual] wine_env_ok", flush=True)''')
        return
    win=root/'windows'
    edit(win/'Tests/Program.cs','"0.3.3-test.61", "0.3.3-test.62"','"0.3.3-test.62", "0.3.3-test.63"')
    build=win/'tools/BuildUnifiedCandidate.py'
    edit(build,'0.3.3-test.62','0.3.3-test.63')
    edit(build,'"RebornKegGold.dll",','"RebornKegGold.dll", "RebornOffline.dll",')
    core=win/'Core'
    (core/'PanelSession.cs').write_text((here/'PanelSession.cs').read_text().replace('__HASH__',pin))
    r=core/'OfflineRuntime.cs'
    edit(r,'            using var gold = requestedGold','''            using var panel = storage != null && !lanProfile && lan == null && Directory.Exists(storage.PathFor("Profiles/W4"))
                ? await PanelSession.Attach(package,storage,
                    () => RunUnifiedProfilesAsync(package,["w44","outbox"],token),token) : null;
            using var gold = requestedGold''')
    edit(r,'goldOwner: gold?.Owner);','goldOwner: gold?.Owner, panelOwner: panel?.Owner);')
    edit(r,'string? goldOwner = null)','string? goldOwner = null, string? panelOwner = null)')
    edit(r,'        info.Environment.Remove("REBORN_KEG_VISUAL");','''        info.Environment.Remove("REBORN_OFFLINE_PANEL");
        if (panelOwner != null && lan == null && !lanProfile) info.Environment["REBORN_OFFLINE_PANEL"] = panelOwner;
        info.Environment.Remove("REBORN_KEG_VISUAL");''')
    app=win/'Launcher'
    edit(app/'W44Profiles.cs','    private sealed record W44Deck', (here/'Queue.cs').read_text()+'    private sealed record W44Deck')
    edit(app/'Tavern.cs',' : app.lanStatus.Text);',' : app.lanStatus.Text) + app.outboxLabel;')
    edit(app/'LanMode.cs','                    case "link_state":','''                    case "link_state":
                        if (value.GetProperty("state").GetString() is "connected" or "waiting") CheckOutbox(true);''')
    edit(app/'LanMode.cs','                        lanInvitation = null;\n                        lanCode.Visible = false;','''                        if (value.TryGetProperty("linked", out var paired) && paired.GetBoolean()) CheckOutbox(true);
                        lanInvitation = null;
                        lanCode.Visible = false;''')
    f=app/'LauncherForm.cs'
    edit(f,'                if (preferences.CheckOnStartup) await CheckUpdates(startup: true);','                if (preferences.CheckOnStartup) await CheckUpdates(startup: true);\n                CheckOutbox();')
    edit(f,'            if (closeAfterSession || restartRequired) Close();\n            else RefreshPlay();','''            if (closeAfterSession || restartRequired) Close();
            else { RefreshPlay(); CheckOutbox(lanConnection != null && preferences.LinkedPlayer == lanPlayer); }''')
    edit(f,'            if (!IsDisposed) { busy = false; table.Enabled = true; RefreshPlay(); }','            if (!IsDisposed) { busy = false; table.Enabled = true; RefreshPlay(); CheckOutbox(); }')
if __name__=='__main__':stage(Path(sys.argv[1]),sys.argv[2])
