"""Apply to a disposable Windows W5.6.2 candidate only. Prepare the test.61 to test.62 upgrade."""
from pathlib import Path
import hashlib,sys,runpy
here=Path(__file__).resolve().parent
edit=runpy.run_path(str(here.parent/'w562/stage.py'))['replace']

def stage(root, dll):
    win=root/'windows'
    tools=root/'tools'
    core=win/'Core'
    menu=tools/'w44_profiles.py'
    first=tools/'w45/first_local.py'
    runtime=tools/'w45/w46_runtime.py'
    bridge=tools/'w45/game_bridge.py'
    launcher=win/'Launcher/LauncherForm.cs'
    play=core/'OfflineRuntime.cs'
    diag=tools/'diagnostic_export.py'
    data=dll.read_bytes()
    if not data.startswith(b'MZ') or len(data)>250000 or not (win/'Launcher').is_dir():
        raise ValueError('Windows laboratory only')
    if (tools/'RebornKegGold.dll').exists(): raise ValueError('Already staged')
    edit(win/'Tests/Program.cs','"0.3.3-test.60", "0.3.3-test.61"','"0.3.3-test.61", "0.3.3-test.62"')
    edit(win/'tools/BuildUnifiedCandidate.py','0.3.3-test.61','0.3.3-test.62')
    edit(first,'def initialize_keg_test(root,uid):','def initialize_keg_test(root,uid,visual=False):')
    edit(first,'        solo.economy.grant_premium(','''        if visual:
            db.execute("CREATE TABLE w564_visual(player INTEGER PRIMARY KEY)")
            db.execute("INSERT INTO w564_visual VALUES (?)",(uid,))
        solo.economy.grant_premium(''')
    edit(menu,'        keg_test=False','        keg_test=keg_visual=False')
    edit(menu,"                keg_test=exists(account,'w562_reward')","""                keg_test=exists(account,'w562_reward')
                if keg_test and exists(account,'w564_visual'):
                    keg_visual=bool(account.execute(
                        "SELECT 1 FROM w564_visual JOIN w562_reward USING(player) WHERE player=?",(uid,)).fetchone())""")
    edit(menu,'kegTest=keg_test)', 'kegTest=keg_test,kegVisual=keg_visual)')
    edit(menu,"    probe = operation == 'keg-test'", """    visual = operation == 'keg-visual'
    probe = visual or operation == 'keg-test'""")
    edit(menu,"if p['kegTest']]","if p['kegTest'] and p['kegVisual']==visual]")
    edit(menu,"                name = 'KegTest'\n","                name = stem = 'KegTestGold' if visual else 'KegTest'\n")
    edit(menu,"name = 'KegTest' + str(n)","name = stem + str(n)")
    edit(menu,'initialize_keg_test(root,active)','initialize_keg_test(root,active,visual)')
    edit(launcher,'Проверить золотую бочку…','Проверить оформление бочки…')
    edit(launcher,'["w44", "keg-test"]','["w44", "keg-visual"]')
    edit(launcher,'Перейти в отдельный автономный профиль KegTest?', 'Проверить золотое оформление в отдельном автономном профиле KegTestGold? Оформление включится только на ближайший запуск.')
    edit(launcher,'Switch to the offline KegTest profile?', 'Try the gold effect in offline KegTestGold for the next launch only?')
    edit(launcher,'                profileName = result.Name;', '''                profileName = result.Name;
                offline.TryKegVisual = true;''')
    edit(play,'    private static readonly string[] Tiers', '''    public bool TryKegVisual { get; set; }
    private static readonly string[] Tiers''')
    edit(play,'        if (lanProfile != (lan is not null))', '''        bool requestedGold = TryKegVisual;
        TryKegVisual = false;
        if (lanProfile != (lan is not null))''')
    edit(play,'            var artwork = ui is null', '''            using var gold = requestedGold && storage != null && !lanProfile && lan == null
                ? await GoldSession.TryAttach(package,storage,
                    () => RunUnifiedProfilesAsync(package,["w44","list"],token),token) : null;
            var artwork = ui is null''')
    edit(play,'voicePilot: voiceMode, casualLevel: casualLevel);','voicePilot: voiceMode, casualLevel: casualLevel, goldOwner: gold?.Owner);')
    edit(play,'string voicePilot = "disabled", string casualLevel = "manual")','string voicePilot = "disabled", string casualLevel = "manual", string? goldOwner = null)')
    edit(play,'        info.Environment["REBORN_CASUAL_LEVEL"]', '''        info.Environment.Remove("REBORN_KEG_VISUAL");
        if (goldOwner != null && lan == null && !lanProfile) info.Environment["REBORN_KEG_VISUAL"] = goldOwner;
        info.Environment["REBORN_CASUAL_LEVEL"]''')
    (core/'GoldSession.cs').write_text((here/'GoldSession.cs').read_text().replace('__GOLD_HASH__',hashlib.sha256(data).hexdigest()))
    (tools/'RebornKegGold.dll').write_bytes(data)
    edit(win/'tools/BuildUnifiedCandidate.py','"RebornOpponents.dll",','"RebornOpponents.dll", "RebornKegGold.dll",')
    edit(diag,'def structured(line, source):',(here/'filter.py.inc').read_text()+'def structured(line, source):')
    edit(diag,'value = casual_event(content, source)', 'value = keg_event(content, source) or casual_event(content, source)')
    edit(bridge,'class Bridge:',(here/'events.py.inc').read_text()+'class Bridge:')
    edit(bridge,"            cards = [dict(id=i, is_hidden=False) for i in offers]", """            if getattr(self.client,'reward_item',None) is not None:
                _keg_trace('offer',offers)
            cards = [dict(id=i, is_hidden=False) for i in offers]""")
    edit(bridge,"                pack = self.open_keg(int(consume[1]))", """                pack = self.open_keg(int(consume[1]))
                reward = getattr(self.client,'reward_item',None)
                if reward is not None:
                    _keg_trace('open_premium' if reward==int(consume[1]) else 'open_regular')
            elif getattr(self.client,'reward_item',None) is not None:
                _keg_trace('pending')""")
    edit(bridge,"            return handler.collection_response([cards[i] for i in receipt['instances']])", """            if getattr(self.client,'reward_item',None) is not None:
                _keg_trace('saved',receipt.get('cards',[]))
            return handler.collection_response([cards[i] for i in receipt['instances']])""")
    edit(runtime,"                            item = self.route(handler, 'GET', path + '/' + str(pack['revision']), {})","""                            item = self.route(handler, 'GET', path + '/' + str(pack['revision']), {})
                            if getattr(self.client,'reward_item',None) is not None:
                                from game_bridge import _keg_trace
                                _keg_trace('resume')""")
    edit(bridge,"                handler.send_error(409, 'W4 request rejected')","""                if getattr(bridge.client,'reward_item',None) is not None:
                    if handler.path.endswith('/choice'): _keg_trace('choice_rejected')
                    if handler.path.endswith('/consumption'): _keg_trace('open_rejected')
                handler.send_error(409, 'W4 request rejected')""")

if __name__=='__main__':stage(Path(sys.argv[1]),Path(sys.argv[2]))
