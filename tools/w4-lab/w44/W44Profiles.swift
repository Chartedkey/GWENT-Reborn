
extension Launcher {
    private struct W44Row: Decodable {
        let id: Int64
        let name, token: String
        var title: String { "\(name) · \(id)" }
    }
    private struct W44Deck: Decodable { let key, name: String }
    private struct W44List: Decodable {
        let active: Int64?
        let profiles, archives: [W44Row]
        let decks: [W44Deck]
        let catalog: String
    }
    private struct W44Reply: Decodable {
        let saved, refresh: Bool
        let name: String?
    }

    private func w44Command<T: Decodable>(_ args: [String], _ done: @escaping (T) -> Void) {
        start("Локальные профили · W4")
        invoke("prototype.py", ["--root", root.path, "profile-unify", "w44"] + args,
               showProgress: true) { code, output in
            guard code == 0, let data = output.data(using: .utf8),
                  let result = try? JSONDecoder().decode(T.self, from: data) else {
                self.finish(self.errorText(output, fallback: "Проверьте имя и состояние профиля. Откройте список заново."))
                return
            }
            done(result)
        }
    }

    private func w44Apply(_ args: [String], _ message: String) {
        w44Command(args) { (reply: W44Reply) in
            guard reply.saved else { self.finish("Профиль не сохранён."); return }
            self.profileName = reply.name ?? "Профили"
            self.finish(reply.refresh ? "Сохранено. Проверьте выбор профиля." : message)
        }
    }

    private func manageW44() {
        w44Command(["list"]) { (list: W44List) in
            let sheet = NSAlert()
            sheet.messageText = "Локальные профили · W4"
            sheet.informativeText = "Новый профиль получит одну колоду и три бочки. Уровень 1, ресурсы 0. Серверная прогрессия W4 пока отключена."
            sheet.icon = NSApp.applicationIconImage
            sheet.window.appearance = NSAppearance(named: .darkAqua)
            sheet.window.backgroundColor = ink
            let pane = NSView(frame: NSRect(x: 0, y: 0, width: 385, height: 222))
            func picker(_ names: [String], _ y: Int) -> GoldPicker {
                let field = GoldPicker(frame: NSRect(x: 0, y: y, width: 385, height: 28), pullsDown: false)
                field.addItems(withTitles: names)
                field.isEnabled = !names.isEmpty
                pane.addSubview(field)
                return field
            }
            func label(_ text: String, _ y: Int) {
                let view = NSTextField(labelWithString: text)
                view.frame = NSRect(x: 0, y: y, width: 385, height: 21)
                pane.addSubview(view)
            }
            let name = InputField(frame: NSRect(x: 0, y: 192, width: 385, height: 24))
            name.placeholderString = "Игровое имя нового профиля"
            pane.addSubview(name)
            let deck = picker(list.decks.map { $0.name }, 155)
            let old = list.profiles.filter { $0.id != list.active }
            label("Удаление с Mac · только неактивные профили", 116)
            let remove = picker(old.map { $0.title }, 84)
            label("Восстановление из локального архива", 42)
            let saved = picker(list.archives.map { $0.title }, 10)
            sheet.accessoryView = pane
            sheet.window.initialFirstResponder = name
            sheet.addButton(withTitle: "Создать и выбрать")
            sheet.addButton(withTitle: "Удалить с Mac…").isEnabled = !old.isEmpty
            sheet.addButton(withTitle: "Восстановить").isEnabled = !list.archives.isEmpty
            sheet.addButton(withTitle: "Отмена").keyEquivalent = "\u{1b}"
            sheet.beginSheetModal(for: self.window) { response in
                if response == .alertFirstButtonReturn && deck.indexOfSelectedItem >= 0 {
                    let nick = name.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
                    guard !nick.isEmpty && nick.count <= 40 else {
                        self.finish("Введите имя от 1 до 40 символов."); return
                    }
                    self.w44Apply(["create", list.catalog, list.decks[deck.indexOfSelectedItem].key, nick],
                                  "Создан локальный профиль с нулевым прогрессом.")
                } else if response == .alertSecondButtonReturn && remove.indexOfSelectedItem >= 0 {
                    let row = old[remove.indexOfSelectedItem]
                    let confirm = NSAlert()
                    confirm.messageText = "Удалить «\(row.title)» с Mac?"
                    confirm.informativeText = "Сначала будет проверена копия в Backups. История и данные на сервере сохранятся."
                    confirm.alertStyle = .warning
                    confirm.addButton(withTitle: "Отмена")
                    confirm.addButton(withTitle: "Удалить с Mac")
                    confirm.beginSheetModal(for: self.window) { answer in
                        guard answer == .alertSecondButtonReturn else { self.finish("Отменено."); return }
                        self.w44Apply(["remove", String(row.id), row.token], "Профиль удалён с Mac. Копия проверена.")
                    }
                } else if response == .alertThirdButtonReturn && saved.indexOfSelectedItem >= 0 {
                    let row = list.archives[saved.indexOfSelectedItem]
                    self.w44Apply(["restore", String(row.id), row.token], "Профиль восстановлен.")
                } else {
                    self.finish("Окружение готово.")
                }
            }
        }
    }
}
