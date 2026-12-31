"""First Play and profile menu share the existing verified gallery."""
def install(root,edit,platform):
    profile=root/'tools/w44_profiles.py'
    edit(profile,"        profiles.append(dict(id=uid, name=name, token=digest(payload), linked=bool(payload['sync'])))",
         """        waiting=False
        if not payload['sync'] and exists(db,'reborn_solo_v1') and db.execute(
                "SELECT 1 FROM reborn_solo_v1 WHERE uid=?",(uid,)).fetchone():
            solo_path=path_at(root,f'Profiles/W4/Local/{uid}/account.sqlite3')
            with connect(solo_path,read_only=True) as account:
                waiting=account.execute('SELECT seal FROM solo').fetchone()[0] is not None
        profiles.append(dict(id=uid, name=name, token=digest(payload), linked=bool(payload['sync']),waiting=waiting))""")
    if platform=='windows':
        windows(root/'windows/Launcher',edit)
    elif platform=='mac':
        mac(root/'mac/app/main.swift',edit)
    else:
        raise ValueError(platform)


def windows(folder,edit):
    f=folder/'LauncherForm.cs'
    s=f.read_text(encoding="utf-8")
    a=s.index("        string? username = null;",s.index("private async void Play()"))
    b=s.index("        else if (catalog.ActiveId is null)",a)
    edit(f,s[a:b],"""        if (catalog.Profiles.Length == 0)
        {
            if (connection is null) await ManageW44();
            return;
        }
""")
    edit(f,s[s.index("            if (username is not null)",b):s.index("            string? sync=null;",b)],"")
    old=s[s.index('        panel.Controls.Add(new Button { Text = T("С нуля,'):s.index("        panel.Controls.Add(unify);")]
    edit(f,old,"")
    first='        panel.Controls.Add(new Label { Text = T("Новый профиль с полной коллекцией"'
    edit(f,first,old.replace('С нуля, удаление и архив…','Новый профиль, синхронизация и архив…').replace(
        'Fresh start, removal and archive…','New profile, sync and archive…')+first)
    edit(f,'к прогрессии W4 на Reborn Server? Сделайте это до первой игры.',
         'к Reborn Server? Будут перенесены коллекция и прогресс.')
    edit(f,'to W4 progression on Reborn Server? Do this before the first game.',
         'to Reborn Server? Your collection and progress will transfer.')
    edit(f,'Для нового профиля повторите подключение W4 до первой игры.',
         'Если перенос начался, повторите синхронизацию через меню профилей.')
    edit(f,'Retry W4 for a new profile before playing.', 'If a transfer started, retry from Profiles.')
    edit(folder/'LanMode.cs','статус, фракции и итоги Friend Match.', 'статус, фракции, итоги матчей и журнал развития коллекции.')
    edit(folder/'LanMode.cs','status, factions and Friend Match results.', 'status, factions, results and collection history.')
    w=folder/'W44Profiles.cs'
    edit(w,'bool Linked = false)','bool Linked = false, bool Waiting = false)')
    edit(w,'            using var dialog = new Form {','''            bool first = state.Profiles.Length == 0 && state.Archives.Length == 0;
            using var dialog = new Form {''')
    edit(w,'Text = T("Профили · W4", "Profiles · W4"),',
         'Text = first ? T("Новая коллекция", "New collection") : T("Профили", "Profiles"),')
    edit(w,'ClientSize = new(535, 610)','ClientSize = new(535, first ? 348 : 650)')
    edit(w,'Новый локальный профиль · уровень 1, ресурсы 0, одна колода и 3 бочки. Для первого подключения выберите новый профиль до начала игры.',
         'Введите имя и выберите одну из 78 колод. Вы начнёте с уровня 1, трёх бочек и трёх ежедневных заданий. Сервер можно подключить позже.')
    edit(w,'New local profile · level 1, zero resources, one deck and 3 kegs. Connect a fresh profile before playing.',
         'Enter your name and choose one of 78 decks. Start at level 1 with 3 kegs and 3 daily quests. You can connect a server later.')
    edit(w,'            Hint(T("Удалить с этого компьютера', '''            var archiveStart = box.Controls.Count;
            Hint(T("Удалить с этого компьютера''')
    edit(w,'            var current = state.Profiles.', '''            if (first)
                for (int i = archiveStart; i < box.Controls.Count; i++) box.Controls[i].Visible = false;
            var current = state.Profiles.''')
    edit(w,'                ActionButton(T("Подключить или синхронизировать W4", "Connect or sync W4"), DialogResult.OK);',
         '''                ActionButton(T("Синхронизировать с Reborn Server", "Sync with Reborn Server"), DialogResult.OK);
                if (current.Waiting) {
                    Hint(T("Перенос не подтверждён. Повторите синхронизацию или запросите отмену у сервера.",
                           "Transfer unconfirmed. Retry sync or ask the server to cancel."));
                    ActionButton(T("Запросить отмену переноса", "Request cancellation"), DialogResult.Abort);
                }''')
    edit(w,'                case DialogResult.OK when current != null:', '''                case DialogResult.Abort when current is { Waiting: true }:
                    var cancelReply = await Command<W44Reply>("cancel-transfer", current.Id.ToString(System.Globalization.CultureInfo.InvariantCulture));
                    status.Text = cancelReply.Saved ? T("Можно продолжать автономно.", "You can continue offline.") :
                        T("Сервер уже принял профиль. Повторите синхронизацию.", "Profile accepted. Retry sync.");
                    return;
                case DialogResult.OK when current != null:''')
    edit(w,'args = ["create", state.Catalog','args = ["begin", state.Catalog')
    edit(w,'"create" => T("Создан локальный профиль с нулевым прогрессом.", "Created a local profile with zero progress."),',
         '"begin" => T("Колода и 3 бочки готовы. Нажмите «Играть».", "Deck and 3 kegs ready. Press Play."),')
    edit(w,'T("Профили · W4", "Profiles · W4")','T("Профили", "Profiles")')


def mac(m,edit):
    edit(m,'case .create: self.newProfile(startGame: true, first: true)','case .create: self.manageW44()')
    edit(m,'С нуля, удаление и архив…','Новый профиль, синхронизация и архив…')
    edit(m,'к прогрессии W4?', 'к Reborn Server?')
    edit(m,'Подключите профиль к Reborn Server до первой игры.', 'На сервер будут перенесены коллекция и прогресс.')
    edit(m,'Подключить W4','Подключить')
    edit(m,'Проверьте конфликты W4 до начала игры.', 'Проверьте синхронизацию профиля.')
    edit(m,'статус, фракции и итоги Friend Match.', 'статус, фракции, итоги матчей и журнал развития коллекции.')
    edit(m,'        let name, token: String\n        var title:', '        let name, token: String\n        let waiting: Bool?\n        var title:')
    edit(m,'start("Локальные профили · W4")','start("Локальные профили")')
    edit(m,'            sheet.messageText = "Локальные профили · W4"', '''            let first = list.profiles.isEmpty && list.archives.isEmpty
            sheet.messageText = first ? "Новая коллекция" : "Локальные профили"''')
    edit(m,'Новый профиль получит одну колоду и три бочки. Уровень 1, ресурсы 0. Для первого подключения выберите новый профиль до начала игры.',
         'Введите имя и выберите одну из 78 колод. Вы начнёте с уровня 1, трёх бочек и трёх ежедневных заданий. Сервер можно подключить позже.')
    edit(m,'            let old = list.profiles.filter', '''            let firstFields = pane.subviews
            let old = list.profiles.filter''')
    edit(m,'            sheet.accessoryView = pane\n            sheet.window.initialFirstResponder = name', '''            if first {
                for subview in pane.subviews { subview.isHidden = !firstFields.contains(subview) }
                for subview in firstFields { subview.frame.origin.y -= 136 }
                pane.frame.size.height = 104
            }
            sheet.accessoryView = pane
            sheet.window.initialFirstResponder = name''')
    edit(m,'            sheet.addButton(withTitle: "Удалить с Mac…").isEnabled = !old.isEmpty\n            sheet.addButton(withTitle: "Восстановить").isEnabled = !list.archives.isEmpty',
         '''            if !first {
                sheet.addButton(withTitle: "Удалить с Mac…").isEnabled = !old.isEmpty
                sheet.addButton(withTitle: "Восстановить").isEnabled = !list.archives.isEmpty
            }''')
    edit(m,'                sheet.addButton(withTitle: "Подключить или синхронизировать W4")',
         '''                sheet.addButton(withTitle: "Синхронизировать")
                if current.waiting == true {
                    sheet.informativeText += "\\nПеренос не подтверждён. Повторите синхронизацию или запросите отмену у сервера."
                    sheet.addButton(withTitle: "Отменить перенос")
                }''')
    edit(m,'                if let current = current, response.rawValue == NSApplication.ModalResponse.alertThirdButtonReturn.rawValue + 2 {',
         '''                if let current = current, current.waiting == true, response.rawValue == NSApplication.ModalResponse.alertThirdButtonReturn.rawValue + 3 {
                    self.w44Command(["cancel-transfer",String(current.id)]) { (reply: W44Reply) in
                        self.finishProfiles(reply.saved ? "Можно продолжать автономно." : "Сервер уже принял профиль. Повторите синхронизацию.")
                    }
                } else if let current = current, response.rawValue == NSApplication.ModalResponse.alertThirdButtonReturn.rawValue + 2 {''')
    edit(m,'self.w44Apply(["create", list.catalog, chosen.key, nick]', 'self.w44Apply(["begin", list.catalog, chosen.key, nick]')
    edit(m,'Создан локальный профиль с нулевым прогрессом.','Колода и 3 бочки готовы. Нажмите «Играть».')
    edit(m,'} else if response == .alertSecondButtonReturn && remove.indexOfSelectedItem >= 0 {',
         '} else if !first && response == .alertSecondButtonReturn && remove.indexOfSelectedItem >= 0 {')
