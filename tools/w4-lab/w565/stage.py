"""Windows-only W5.6.5 stage on top of test.63. No edits to installed profiles."""
from pathlib import Path
import sys, hashlib
here=Path(__file__).resolve().parent

def edit(path, old, new):
    s=path.read_text(encoding='utf8')
    if s.count(old)!=1: raise ValueError((path,old,s.count(old)))
    path.write_text(s.replace(old,new),encoding='utf8')

def stage(root):
    win=root/'windows'
    tools=root/'tools'
    core=win/'Core'
    menu=tools/'w44_profiles.py'
    launch=win/'Launcher/LauncherForm.cs'
    play=core/'OfflineRuntime.cs'
    catchup=tools/'w45/catchup.py'
    data=(here/'RebornKegGold.dll').read_bytes()
    if not data.startswith(b'MZ') or len(data)>250000: raise ValueError('bad module')
    edit(win/'Tests/Program.cs','"0.3.3-test.62", "0.3.3-test.63"','"0.3.3-test.63", "0.3.3-test.64"')
    edit(win/'tools/BuildUnifiedCandidate.py','0.3.3-test.63','0.3.3-test.64')

    # Mark only newly created visual probes, in the same transaction as the original grant.
    edit(tools/'w45/first_local.py','            db.execute("INSERT INTO w564_visual VALUES (?)",(uid,))','''            db.execute("INSERT INTO w564_visual VALUES (?)",(uid,))
            db.execute("CREATE TABLE w565_preview(player INTEGER PRIMARY KEY)")
            db.execute("INSERT INTO w565_preview VALUES (?)",(uid,))''')
    edit(menu,'keg_test=keg_visual=False','keg_test=keg_visual=preview=False')
    edit(menu,"                waiting=account.execute('SELECT seal",'''                    preview=keg_visual and exists(account,'w565_preview') and bool(account.execute(
                        "SELECT 1 FROM w565_preview WHERE player=?",(uid,)).fetchone())
                waiting=account.execute('SELECT seal''')
    edit(menu,'kegVisual=keg_visual)', 'kegVisual=keg_visual,kegPreview=preview)')
    edit(menu,"p['kegVisual']==visual]", "p['kegVisual']==visual and (not visual or p['kegPreview'])]")

    # Reuse the read-only, locked W5.7 lookup. No second command or scan of other accounts.
    edit(catchup,'def inspect(root):','def inspect(root, *, launch=False):')
    edit(catchup,"                            data['mode']='other'",'''                            data['mode']='other'
                            if launch and account.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='w565_preview'").fetchone():
                                seed=parse(account.execute("SELECT seed FROM solo WHERE id=1").fetchone()[0])
                                require(seed['player']==uid and account.execute(
                                    "SELECT 1 FROM w565_preview JOIN w564_visual USING(player) JOIN w562_reward USING(player) WHERE player=? AND origin=?",
                                    (uid,seed['origin'])).fetchone())
                                data['gold']=str(uid)''')
    edit(catchup,'uid,owner,data=inspect(root)','uid,owner,data=inspect(root,launch=expected is None)')
    edit(launch,'Оформление включится только на ближайший запуск.', 'Оформление доступно только в новом тестовом профиле. Дождитесь надписи «ЗОЛОТАЯ БОЧКА» перед открытием.')
    edit(launch,'for the next launch only?', 'in a new isolated profile? Wait for the gold label before opening.')
    edit(launch,'                offline.TryKegVisual = true;\n','')
    edit(play,'    public bool TryKegVisual { get; set; }\n','')
    edit(play,'        bool requestedGold = TryKegVisual;\n        TryKegVisual = false;\n','')
    edit(play,'            using var panel = storage', '            string? localStatus = null;\n            using var panel = storage')
    edit(play,'''                    () => RunUnifiedProfilesAsync(package,["w44","outbox"],token),token) : null;
            using var gold = requestedGold && storage != null && !lanProfile && lan == null
                ? await GoldSession.TryAttach(package,storage,
                    () => RunUnifiedProfilesAsync(package,["w44","list"],token),token) : null;''',
        '''                    async () => localStatus = await RunUnifiedProfilesAsync(package,["w44","outbox"],token),token) : null;''')
    edit(play,'            var captureStarted = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();','''            using var gold = storage != null && !lanProfile && lan == null && panel == null && localStatus != null
                ? GoldSession.TryAttach(package,storage,localStatus) : null;
            var captureStarted = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();''')
    (core/'GoldSession.cs').write_text((here/'GoldSession.cs').read_text(encoding='utf8').replace('__GOLD_HASH__',hashlib.sha256(data).hexdigest()),encoding='utf8')
    (tools/'RebornKegGold.dll').write_bytes(data)
    edit(tools/'diagnostic_export.py','(armed|label_only|gold|gold_fx|restored|fallback)',
        '(armed|label_only|gold|gold_fx|restored|fallback|gate_denied|attached|source_invalid|target_busy|attach_failed|opening|caption|loaded|no_shop)')
    edit(tools/'diagnostic_export.py',"    hit = re.fullmatch(r'(?:\\[RebornKegGold",r'''    if source in ('melonloader','latest') and line == r"Melon Assembly loaded: '.\Mods\RebornKegGold.dll'":
        return 'event=keg visual=loaded'
    hit = re.fullmatch(r'(?:\[RebornKegGold''')

if __name__=='__main__':stage(Path(sys.argv[1]))
