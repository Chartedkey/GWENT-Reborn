    private var linkedSession = false
    private var resumeAfterProfiles = false
    private struct ResumeTarget: Decodable {
        let id: Int64
        let name, mode: String
    }

    @objc private func manageProfiles() {
        guard ready && !busy else { return }
        guard let process = lanProcess else {
            readProfiles { self.showProfiles($0) }
            return
        }
        let ask = NSAlert()
        ask.messageText = "Локальные профили"
        guard linkedSession && lanConnection != nil else {
            ask.informativeText = "Дождитесь подключения или выберите «Режим игры → Автономная игра»."
            ask.beginSheetModal(for: window, completionHandler: nil)
            return
        }
        ask.informativeText = "Временно отключиться от Reborn Server? После закрытия списка лаунчер вернётся на сервер с выбранным привязанным профилем."
        ask.addButton(withTitle: "Продолжить")
        ask.addButton(withTitle: "Отмена").keyEquivalent = "\u{1b}"
        ask.beginSheetModal(for: window) { answer in
            guard answer == .alertFirstButtonReturn, self.lanProcess === process, !self.busy else { return }
            self.start("Завершение подключения…")
            self.lanDesired = false
            self.stopLan()
            self.lanStatus.stringValue = "Соединение приостановлено"
            self.waitForProfiles(process, remaining: 100)
        }
    }

    private func waitForProfiles(_ process: Process, remaining: Int) {
        if !process.isRunning {
            resumeAfterProfiles = true
            readProfiles { self.showProfiles($0) }
        } else if remaining > 0 {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) {
                self.waitForProfiles(process, remaining: remaining - 1)
            }
        } else {
            lanStatus.stringValue = "Автономная игра"
            finish("Не удалось завершить подключение. Перезапустите лаунчер.")
        }
    }

    private func finishProfiles(_ message: String) {
        guard resumeAfterProfiles else { finish(message); return }
        resumeAfterProfiles = false
        lanStatus.stringValue = "Автономная игра"
        w44Command(["resume"]) { (target: ResumeTarget) in
            self.profileName = target.name
            let uid = String(target.id)
            func reconnect(_ text: String) {
                self.finish(text)
                self.startLan(host: false, address: "", code: "", replaceTrust: false,
                              player: uid, linkedName: target.name)
            }
            switch target.mode {
            case "ready": reconnect(message)
            case "starter":
                let confirm = NSAlert()
                confirm.messageText = "Подключить профиль «\(target.name)» к прогрессии W4?"
                confirm.informativeText = "Подключите профиль к Reborn Server до первой игры."
                confirm.addButton(withTitle: "Подключить W4")
                confirm.addButton(withTitle: "Остаться автономно").keyEquivalent = "\u{1b}"
                confirm.beginSheetModal(for: self.window) { answer in
                    guard answer == .alertFirstButtonReturn else { self.finish(message); return }
                    self.w44Command(["sync", uid]) { (s: W45Summary) in
                        guard s.conflicts == 0 else { self.finish("Проверьте конфликты W4 до начала игры."); return }
                        reconnect("\(s.name) · Ур. \(s.level) · Опыт \(s.xp)")
                    }
                }
            default:
                self.lanStatus.stringValue = "Локальный профиль · автономная игра"
                self.finish(message)
            }
        }
    }
