"""W5.6.2 Windows only. Apply to a disposable candidate after W5.5.6 staging."""
from pathlib import Path
import sys


def replace(path, old, new):
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise ValueError(f"{path}: unexpected anchor {old[:80]!r}")
    path.write_text(text.replace(old, new), encoding="utf-8")


def stage(root):
    windows = root / 'windows'
    tools = root / 'tools'
    local = tools / 'w45'
    form = windows / 'Launcher/LauncherForm.cs'
    profiles = tools / 'w44_profiles.py'
    first = local / 'first_local.py'
    pilot = local / 'w46_runtime.py'
    replace(windows / 'Tests/Program.cs', '"0.3.3-test.59", "0.3.3-test.60"',
            '"0.3.3-test.60", "0.3.3-test.61"')
    replace(windows / 'tools/BuildUnifiedCandidate.py', '0.3.3-test.60', '0.3.3-test.61')

    # A launcher operation with no arguments. Never accept a target profile or a quantity.
    replace(profiles, "    progression = operation == 'begin'", """    probe = operation == 'keg-test'
    if probe:
        require(not args)
        operation = 'create'
    progression = operation == 'begin' or probe""")
    replace(profiles, "        if operation == 'create':\n            require(len(args) == 3)", """        if probe:
            require(rows, 'Create a normal profile first.')
            tests = [p for p in overview(root, db, rows, active)['profiles'] if p['kegTest']]
            if tests:
                active = tests[0]['id']
                operation = 'select-test'
            else:
                used = {value.casefold() for value in rows.values()}
                used.update(row[2].casefold() for row in archived(db))
                name = 'KegTest'
                n = 1
                while name.casefold() in used:
                    n += 1
                    name = 'KegTest' + str(n)
                args = (VERSION, next(iter(_catalog['decks'])), name)
        if operation == 'create':
            require(len(args) == 3)""")
    replace(profiles, "                begin(root,db,active,args[2].strip(),args[1])\n        else:",
            """                begin(root,db,active,args[2].strip(),args[1])
                if probe:
                    from first_local import initialize_keg_test
                    initialize_keg_test(root,active)
        elif operation != 'select-test':""")
    replace(profiles, '        waiting=False', '        waiting=False\n        keg_test=False')
    replace(profiles, "                waiting=account.execute", """                keg_test=exists(account,'w562_reward')
                waiting=account.execute""")
    replace(profiles, 'waiting=waiting))', 'waiting=waiting,kegTest=keg_test))')
    replace(profiles, "        raise ValueError('Сначала синхронизируйте автономный профиль. Его журнал нужен для восстановления.')",
            """        # The immutable test marker stays with its local account across archive/restore.
        with connect(path_at(root,f'Profiles/W4/Local/{uid}/account.sqlite3'),read_only=True) as account:
            if not exists(account,'w562_reward'):
                raise ValueError('Сначала синхронизируйте автономный профиль. Его журнал нужен для восстановления.')""")

    # Reject even a new device card before sending enrollment or touching Device.v1.
    replace(tools / 'lan-core/linked.py', 'async def enroll(state, data, emit):', """async def enroll(state, data, emit):
    root = state.parent.parent
    if (root / 'Profiles/W4').is_dir():
        tools = Path(__file__).resolve().parents[1]
        sys.path[:0] = [str(tools), str(tools / 'w45')]
        from first_local import is_keg_test
        if await asyncio.to_thread(is_keg_test, root, int(data['player'])):
            raise ValueError('KegTest · только автономная игра.')""")
    replace(profiles, "        if operation=='cancel-transfer':", """        from first_local import is_keg_test
        require(not is_keg_test(root,int(args[0])), 'KegTest · только автономная игра.')
        if operation=='cancel-transfer':""")
    replace(first, 'def pending(root,uid):', '''def initialize_keg_test(root,uid):
    # Only called for a newly allocated UID inside the launcher's profile creation.
    account=solo.Local(path_for(root,uid))
    with account.write() as (db,owner,seed,seal):
        require(owner[1]==uid and seal is None and not db.execute("SELECT 1 FROM moves").fetchone())
        db.execute("CREATE TABLE w562_reward(origin TEXT PRIMARY KEY, player INTEGER UNIQUE NOT NULL)")
        db.execute("INSERT INTO w562_reward VALUES (?,?)",(owner[2],uid))
        solo.economy.grant_premium(solo.Unit(db),*owner,award_id=owner[2])


def is_keg_test(root,uid):
    path=path_for(root,uid)
    if not path.is_file():
        return False
    with connect(path,read_only=True) as db:
        return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='w562_reward'").fetchone())


def pending(root,uid):''')
    replace(first, "        self.account=solo.Local(path_for(game,player))", """        self.account=solo.Local(path_for(game,player))
        self.reward_item=player+3000000000 if is_keg_test(game,player) else None""")
    replace(first, "    def guard(self):", '''    def open_test_reward(self,item):
        self.guard()
        require(self.reward_item is not None and item==self.reward_item)
        self.sync()
        with self.account.write() as (db,owner,seed,seal):
            require(seal is None and owner[1]==self.player and db.execute(
                "SELECT 1 FROM w562_reward WHERE origin=? AND player=?",(owner[2],self.player)).fetchone())
            pack=solo.economy.execute(solo.Unit(db),*owner,request=str(uuid4()),
                                     base=solo.w4.verified_owner(db,*owner),action='open_premium')
        self.refresh()
        return pack

    def guard(self):''')
    replace(first, '    account=solo.Local(path_for(root,uid))\n    seed,seal,target,remote=', """    if is_keg_test(root,uid):
        raise ValueError('KegTest · только автономная игра.')
    account=solo.Local(path_for(root,uid))
    seed,seal,target,remote=""")
    replace(local / 'solo.py', "            events = [parse(r[0]) for r in db.execute('SELECT cmd FROM moves ORDER BY n')]",
            """            require(not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='w562_reward'").fetchone())
            events = [parse(r[0]) for r in db.execute('SELECT cmd FROM moves ORDER BY n')]""")
    replace(local / 'multi_client.py', """    uid = active(root)
    config = parse(vault""", """    uid = active(root)
    from first_local import is_keg_test
    if is_keg_test(root,uid):
        name, _, _ = local(root,uid)
        return dict(id=uid,name=name,mode='local')
    config = parse(vault""")
    replace(pilot, '    def open_keg(self, item):', """    def open_keg(self, item):
        if item == getattr(self.client,'reward_item',None):
            return self.client.open_test_reward(item)""")
    replace(pilot, "                        row['id'] = slot", """                        row['id'] = slot
                    reward = getattr(self.client,'reward_item',None)
                    if reward is not None and self.data()['inventory'].get('900001') == 1:
                        # Keep ordinary slot numbering and purchase tickets completely independent.
                        items = [dict(id=reward,item_definition=w471_view.keg(),state='New',user_id=int(uid)),*items]""")

    replace(form, 'ClientSize = new(420, 334)', 'ClientSize = new(420, 390)')
    replace(form, '        panel.Controls.Add(use);', '''        panel.Controls.Add(use);
        if (catalog.Profiles.Length > 0)
            panel.Controls.Add(new Button { Text = T("Проверить золотую бочку…", "Test a premium keg…"),
                AutoSize = true, DialogResult = DialogResult.TryAgain });''')
    replace(form, '        if (response == DialogResult.Ignore)\n        {\n            await ManageW44();', '''        if (response == DialogResult.TryAgain)
        {
            if (MessageBox.Show(this, T(
                "Перейти в отдельный автономный профиль KegTest? При первом запуске в нём будет одна премиальная бочка и три обычные. Откройте первую бочку в магазине. Повторный вход сохранит результат. Синхронизация этого профиля отключена.",
                "Switch to the offline KegTest profile? It starts with one premium keg and three regular kegs. Open the first keg in the shop. Returning preserves the result. This profile cannot sync."),
                T("Проверка золотой бочки", "Premium keg test"), MessageBoxButtons.YesNo,
                MessageBoxIcon.Question, MessageBoxDefaultButton.Button2) != DialogResult.Yes) return;
            await PerformAsync(() =>
            {
                using var timeout = new CancellationTokenSource(TimeSpan.FromMinutes(2));
                var json = offline.UnifiedProfilesAsync(AppContext.BaseDirectory, ["w44", "keg-test"], timeout.Token)
                    .GetAwaiter().GetResult();
                var result = JsonSerializer.Deserialize<W44Reply>(json, new JsonSerializerOptions { PropertyNameCaseInsensitive = true });
                if (result is not { Saved: true, Refresh: false, Name: not null })
                    throw new InvalidDataException(T("Проверьте выбранный профиль.", "Check the selected profile."));
                profileName = result.Name;
                return T("Тест бочки · автономно. Нажмите «Играть».", "Offline keg test. Press Play.");
            });
            return;
        }
        if (response == DialogResult.Ignore)
        {
            await ManageW44();''')
    menu = windows / 'Launcher/W44Profiles.cs'
    replace(menu, 'bool Waiting = false)', 'bool Waiting = false, bool KegTest = false)')
    replace(menu, '                ActionButton(T("Синхронизировать с Reborn Server",', '''                if (current.KegTest) Hint(T("Тест бочки · только автономная игра", "Keg test · offline only"));
                else ActionButton(T("Синхронизировать с Reborn Server",''')
    replace(menu, 'case DialogResult.OK when current != null:', 'case DialogResult.OK when current is { KegTest: false }:')


if __name__ == '__main__':
    stage(Path(sys.argv[1]).resolve())
