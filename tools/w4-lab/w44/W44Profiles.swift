
extension Launcher {
    private final class StarterButton: NSButton, NSTextFieldDelegate {
        weak var field: NSTextField?
        weak var createButton: NSButton?
        func controlTextDidChange(_ notification: Notification) { refresh() }
        func refresh() {
            let name = field?.stringValue.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            createButton?.isEnabled = isEnabled && selection != nil && (1...40).contains(name.unicodeScalars.count)
        }
        var selection: W44Deck?
        var browse: (() -> Void)?
        @objc func openGallery() { browse?() }
    }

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
            let pane = NSView(frame: NSRect(x: 0, y: 0, width: 385, height: 240))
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
            let name = InputField(frame: NSRect(x: 0, y: 210, width: 385, height: 24))
            name.placeholderString = "Игровое имя нового профиля"
            pane.addSubview(name)
            let deck = StarterButton(frame: NSRect(x: 0, y: 170, width: 385, height: 32))
            deck.title = "Выбрать стартовую колоду…"
            deck.bezelStyle = .rounded
            deck.target = deck
            deck.action = #selector(StarterButton.openGallery)
            pane.addSubview(deck)
            let summary = NSTextField(labelWithString: "")
            summary.frame = NSRect(x: 0, y: 146, width: 385, height: 21)
            summary.lineBreakMode = .byTruncatingTail
            pane.addSubview(summary)
            let old = list.profiles.filter { $0.id != list.active }
            label("Удаление с Mac · только неактивные профили", 116)
            let remove = picker(old.map { $0.title }, 84)
            label("Восстановление из локального архива", 42)
            let saved = picker(list.archives.map { $0.title }, 10)
            sheet.accessoryView = pane
            sheet.window.initialFirstResponder = name
            let create = sheet.addButton(withTitle: "Создать и выбрать")
            deck.field = name
            deck.createButton = create
            name.delegate = deck
            deck.refresh()
            deck.browse = { [weak self, weak deck, weak create, weak summary] in
                guard let self, let deck, let create, let summary else { return }
                deck.isEnabled = false
                create.isEnabled = false
                self.invoke("tavern.py", [self.root.path], showProgress: false) { code, json in
                    guard deck.window?.isVisible == true else { return }
                    defer {
                        deck.isEnabled = true
                        deck.refresh()
                    }
                    guard code == 0,
                          let data = try? JSONDecoder().decode(TavernCatalog.self, from: Data(json.utf8)) else {
                        summary.stringValue = "Не удалось открыть каталог. Попробуйте ещё раз."
                        return
                    }
                    let browser = DeckBrowser(data, choosing: true) { [weak self] index, done in
                        self?.portraits(index, done)
                    }
                    let screen = self.window.screen?.visibleFrame.size ?? self.window.frame.size
                    let width = min(1152, screen.width*0.94, (screen.height-58)*1.56)
                    let gallery = DeckGalleryWindow(browser, size: NSSize(width: width, height: width/1.56))
                    gallery.title = "Стартовые колоды · Новый профиль"
                    gallery.styleMask.remove(.miniaturizable)
                    gallery.center()
                    defer { gallery.close() }
                    guard NSApp.runModal(for: gallery) == .OK, let pick = browser.starter else { return }
                    guard let row = list.decks.first(where: { $0.key + ".json" == pick.file && $0.name == pick.name }) else {
                        summary.stringValue = "Каталог изменился. Проверьте обновления."
                        deck.selection = nil
                        deck.title = "Выбрать стартовую колоду…"
                        return
                    }
                    deck.selection = row
                    deck.title = row.name + "  ·  Изменить…"
                    summary.stringValue = browser.starterDetail
                    summary.toolTip = summary.stringValue
                }
            }
            sheet.addButton(withTitle: "Удалить с Mac…").isEnabled = !old.isEmpty
            sheet.addButton(withTitle: "Восстановить").isEnabled = !list.archives.isEmpty
            sheet.addButton(withTitle: "Отмена").keyEquivalent = "\u{1b}"
            sheet.beginSheetModal(for: self.window) { response in
                if response == .alertFirstButtonReturn && deck.selection != nil {
                    let nick = name.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
                    guard let chosen = deck.selection, !nick.isEmpty && nick.count <= 40 else {
                        self.finish("Введите имя от 1 до 40 символов."); return
                    }
                    self.w44Apply(["create", list.catalog, chosen.key, nick],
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
