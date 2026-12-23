    private func voiceMenu() -> NSMenu {
        let menu = NSMenu(title: "Озвучка")
        menu.autoenablesItems = false
        let current = GameOptions.index("voicePilot", in: GameOptions.voices, defaults: settings)
        let parent = root.appendingPathComponent("Dependencies")
        func exists(_ relative: String) -> Bool {
            FileManager.default.fileExists(atPath: parent.appendingPathComponent(relative).path)
        }
        let base = exists("RebornVoice.C5/SHA256SUMS")
        let extended = exists("RebornVoice.C6")
        let found = exists("RebornVoice.C5") || extended
        let version = extended ? "1.0.1" : "1.0.0"
        let available = base && (!extended || exists("RebornVoice.C6/SHA256SUMS"))
        let summary = available ? "Русский пакет " + version :
            (found ? "Проверьте файлы озвучки" : "Русский пакет не установлен")
        menu.addItem(withTitle: summary, action: nil, keyEquivalent: "").isEnabled = false
        menu.addItem(.separator())
        for (index, label) in ["Оригинальная", "Русская · вся коллекция"].enumerated() {
            let item = menu.addItem(withTitle: label, action: #selector(saveVoiceMode(_:)), keyEquivalent: "")
            item.target = self
            item.tag = index
            item.state = current == index ? .on : .off
            item.isEnabled = index == 0 || available
        }
        menu.addItem(.separator())
        let commands: [(String, Selector, Bool)] = [
            ("Установить или обновить озвучку…", #selector(importVoice), true),
            ("Проверить целостность", #selector(verifyVoice), found),
            ("Удалить пакет…", #selector(removeVoice), found)
        ]
        for (label, action, enabled) in commands {
            let item = menu.addItem(withTitle: label, action: action, keyEquivalent: "")
            item.target = self
            item.isEnabled = enabled
        }
        menu.addItem(.separator())
        menu.addItem(withTitle: "Автономно и через Reborn Server", action: nil, keyEquivalent: "").isEnabled = false
        return menu
    }

    @objc private func showVoice() {
        guard !busy else { return }
        voiceMenu().popUp(positioning: nil, at: NSPoint(x: 0, y: voiceButton.bounds.height), in: voiceButton)
    }

    private func selectVoice(_ mode: String) throws {
        var updated = settings!
        updated.set(mode, forKey: "voicePilot")
        try updated.save()
        settings = updated
    }

    @objc private func saveVoiceMode(_ item: NSMenuItem) {
        guard !busy, GameOptions.voices.indices.contains(item.tag) else { return }
        do {
            try selectVoice(GameOptions.voices[item.tag])
            status.stringValue = "Озвучка изменится при следующем запуске игры."
        } catch { status.stringValue = "Не удалось сохранить выбор озвучки. " + error.localizedDescription }
    }

    @objc private func importVoice() {
        guard !busy else { return }
        let picker = NSOpenPanel()
        picker.title = "Выберите ZIP с русской озвучкой"
        picker.allowedContentTypes = [.zip]
        picker.canChooseDirectories = false
        picker.allowsMultipleSelection = false
        picker.beginSheetModal(for: window) { response in
            guard response == .OK, let url = picker.url else { return }
            self.manageVoice("install-ru", arguments: [url.path])
        }
    }

    @objc private func verifyVoice() { manageVoice("verify-ru") }

    @objc private func removeVoice() {
        confirm("Удалить русскую озвучку с этого Mac?", text: "Игра вернётся к оригинальной озвучке. Скачанный ZIP и профили сохранятся.") {
            self.manageVoice("remove-ru")
        }
    }

    private func manageVoice(_ command: String, arguments: [String] = []) {
        guard !busy else { return }
        if command == "remove-ru" {
            do { try selectVoice("disabled") }
            catch { status.stringValue = "Не удалось отключить озвучку. Пакет сохранён."; return }
        }
        start(command == "remove-ru" ? "Удаление озвучки…" : "Проверка русской озвучки…")
        invoke("prototype.py", ["--root", root.path, command] + arguments, showProgress: true) { code, output in
            guard code == 0 else {
                self.finish(self.errorText(output, fallback: "Проверьте пакет озвучки и свободное место на диске."))
                return
            }
            if command == "install-ru" {
                do { try self.selectVoice("collection-ru") }
                catch { self.finish("Пакет установлен. Выберите русскую озвучку вручную."); return }
                self.finish("Русская озвучка установлена и выбрана. ZIP можно удалить.")
            } else {
                self.finish(command == "remove-ru" ? "Пакет удалён. Выбрана оригинальная озвучка." : "Целостность озвучки подтверждена.")
            }
        }
    }
