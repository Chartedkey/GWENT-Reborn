import AppKit
import Darwin
import UniformTypeIdentifiers

private func versionLabel(_ version: String) -> String { "macOS · " + version }

final class Launcher: NSObject, NSApplicationDelegate, NSWindowDelegate {
    private let window = NSWindow(
        contentRect: NSRect(x: 0, y: 0, width: 550, height: 355),
        styleMask: [.titled, .closable, .miniaturizable], backing: .buffered, defer: false)
    private let status = NSTextField(wrappingLabelWithString: "Проверка установленного окружения…")
    private let progress = NSProgressIndicator()
    private lazy var play = button("Играть", #selector(runGame))
    private lazy var choose = button("Выбрать ZIP…", #selector(chooseArchive))
    private lazy var export = button("Экспорт журналов…", #selector(exportLogs))
    private lazy var update = button("Обновить…", #selector(installUpdate))
    private lazy var rollback = button("Откатить…", #selector(undoUpdate))
    private let language = NSPopUpButton(frame: .zero, pullsDown: false)
    private let difficulty = NSPopUpButton(frame: .zero, pullsDown: false)
    private let workers = NSPopUpButton(frame: .zero, pullsDown: false)
    private let graphics = NSPopUpButton(frame: .zero, pullsDown: false)
    private let mac = Bundle.main.resourceURL!.appendingPathComponent("mac")
    private let python = Bundle.main.resourceURL!.appendingPathComponent("python/bin/python3")
    private let root = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/GWENT-Reborn/Mac-0A-2")
    private let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "0.1.2"
    private var child: Process?
    private var availableUpdate: String?
    private var updateStatus = ""
    private var ready = false
    private var busy = true
    private var lockFD: Int32 = -1
    private let tiers = ["easy", "normal", "hard", "impossible"]

    func applicationDidFinishLaunching(_ note: Notification) {
        do {
            try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true,
                                                    attributes: [.posixPermissions: 0o700])
        } catch { abortLaunch("Не удалось открыть папку данных. " + error.localizedDescription); return }
        lockFD = Darwin.open(root.appendingPathComponent("launcher.lock").path, O_CREAT | O_RDWR | O_CLOEXEC, 0o600)
        guard lockFD >= 0, flock(lockFD, LOCK_EX | LOCK_NB) == 0 else {
            abortLaunch("Закройте другой экземпляр лаунчера и повторите запуск."); return
        }
        layout()
        invoke("app/updates.py", updater("init"), showProgress: true) { [weak self] code, output in
            guard let self else { return }
            self.ready = self.hasPrepared && code == 0
            self.finish(code == 0 ? (self.ready ? "Окружение готово." : "Выберите локальный ZIP GWENT Open Beta 0.9.24.3.432.") :
                            self.errorText(output, fallback: "Не удалось открыть установленное окружение."))
            if code == 0 {
                self.checkUpdates()
                if !self.ready { self.findArchive() }
            }
        }
    }

    private var hasPrepared: Bool {
        FileManager.default.fileExists(atPath: root.appendingPathComponent("ready.json").path)
    }

    private func abortLaunch(_ message: String) {
        let alert = NSAlert()
        alert.messageText = message
        alert.runModal()
        NSApp.terminate(nil)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if busy, child != nil {
            NSApp.requestUserAttention(.informationalRequest)
            return .terminateCancel
        }
        return .terminateNow
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool { !busy }

    private func button(_ title: String, _ action: Selector) -> NSButton {
        NSButton(title: title, target: self, action: action)
    }

    private func layout() {
        let heading = NSTextField(labelWithString: "GWENT Reborn")
        heading.font = NSFont.systemFont(ofSize: 24, weight: .semibold)
        let subtitle = NSTextField(labelWithString: versionLabel(version))
        subtitle.textColor = .secondaryLabelColor
        language.addItems(withTitles: ["Русский", "English"])
        difficulty.addItems(withTitles: ["Easy", "Normal", "Hard", "Impossible"])
        workers.addItems(withTitles: ["1", "2"])
        graphics.addItems(withTitles: ["DXVK", "DXMT"])
        let defaults = UserDefaults.standard
        language.selectItem(at: defaults.string(forKey: "language") == "en" ? 1 : 0)
        difficulty.selectItem(at: max(0, min(3, defaults.object(forKey: "tier") as? Int ?? 2)))
        workers.selectItem(at: defaults.integer(forKey: "workers") == 2 ? 1 : 0)
        graphics.selectItem(at: defaults.string(forKey: "graphics") == "dxmt" ? 1 : 0)
        status.maximumNumberOfLines = 4
        status.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        progress.style = .bar
        progress.isIndeterminate = true
        let options = NSStackView(views: [
            option("Тексты карт", language), option("Сложность ИИ", difficulty),
            option("Воркеры", workers), option("Графика", graphics)
        ])
        options.spacing = 18
        let actions = NSStackView(views: [choose, play])
        let secondary = NSStackView(views: [export, update, rollback])
        let body = NSStackView(views: [heading, subtitle, options, status, progress, actions, secondary])
        body.orientation = .vertical
        body.alignment = .leading
        body.spacing = 13
        body.translatesAutoresizingMaskIntoConstraints = false
        let panel = NSView()
        panel.addSubview(body)
        NSLayoutConstraint.activate([
            body.topAnchor.constraint(equalTo: panel.topAnchor, constant: 24),
            body.leadingAnchor.constraint(equalTo: panel.leadingAnchor, constant: 24),
            body.trailingAnchor.constraint(equalTo: panel.trailingAnchor, constant: -24),
            status.widthAnchor.constraint(equalTo: body.widthAnchor),
            progress.widthAnchor.constraint(equalTo: body.widthAnchor)
        ])
        window.title = "GWENT Reborn"
        window.delegate = self
        window.contentView = panel
        window.isReleasedWhenClosed = false
        window.center()
        play.keyEquivalent = "\r"
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        refresh()
    }

    private func option(_ title: String, _ control: NSView) -> NSStackView {
        let column = NSStackView(views: [NSTextField(labelWithString: title), control])
        column.orientation = .vertical
        column.alignment = .leading
        column.spacing = 5
        return column
    }

    private func refresh() {
        choose.isEnabled = !busy && !ready
        play.isEnabled = !busy && ready
        export.isEnabled = !busy
        update.isEnabled = !busy && availableUpdate != nil
        update.title = availableUpdate.map { "Обновить до " + String($0.dropFirst(5)) + "…" } ?? "Обновить…"
        rollback.isEnabled = !busy && FileManager.default.fileExists(atPath: root.appendingPathComponent("update.rollback.json").path)
        [language, difficulty, workers, graphics].forEach { $0.isEnabled = !busy }
        if busy { progress.startAnimation(nil) } else { progress.stopAnimation(nil) }
    }

    private func finish(_ message: String) {
        busy = false
        status.stringValue = message
        refresh()
    }

    private func start(_ message: String) {
        busy = true
        status.stringValue = message
        refresh()
    }

    private func errorText(_ output: String, fallback: String) -> String {
        if output.contains("REBORN_ROSETTA") {
            return "Для Wine требуется Rosetta. Установите её стандартным способом macOS и повторите попытку."
        }
        if output.contains("SHA-256 mismatch") {
            return "Выбранный архив или компонент не прошёл проверку SHA‑256. Проверьте ZIP клиента."
        }
        if output.contains("AppTranslocation") || output.contains("Read-only file system") {
            return "Переместите приложение в доступную для записи папку через Finder и откройте его снова."
        }
        if output.localizedCaseInsensitiveContains("address already in use") {
            return "Локальный порт занят. Закройте другой игровой сеанс и повторите запуск."
        }
        let line = output.split(separator: "\n").last.map(String.init) ?? ""
        return line.isEmpty ? fallback + " Экспортируйте журналы для диагностики." :
            fallback + "\n" + String(line.prefix(200))
    }

    private func showRosettaPrompt() {
        confirm("Требуется Rosetta", text: "macOS может предложить установить Rosetta для Wine. После установки повторите действие в лаунчере.") {
            let helper = Bundle.main.bundleURL.appendingPathComponent("Contents/Helpers/Rosetta Check.app")
            NSWorkspace.shared.openApplication(at: helper, configuration: NSWorkspace.OpenConfiguration()) { _, error in
                if let error {
                    DispatchQueue.main.async {
                        self.status.stringValue = "macOS не открыла окно Rosetta. " + error.localizedDescription
                    }
                }
            }
        }
    }

    private func updater(_ command: String, _ value: String? = nil) -> [String] {
        ["--root", root.path, "--app", Bundle.main.bundleURL.path, "--tag", "mac-v" + version, command] +
            (value.map { [$0] } ?? [])
    }

    private func invoke(_ script: String, _ args: [String], showProgress: Bool,
                        completion: @escaping (Int32, String) -> Void) {
        let process = Process()
        process.executableURL = python
        process.arguments = ["-E", "-s", "-B", mac.appendingPathComponent(script).path] + args
        var env = ProcessInfo.processInfo.environment
        env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
        env["REBORN_MAC_SUPPORT"] = root.appendingPathComponent("launcher-runtime").path
        process.environment = env
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = pipe
        if showProgress { child = process }
        do { try process.run() } catch {
            if showProgress { child = nil }
            completion(1, error.localizedDescription)
            return
        }
        DispatchQueue.global(qos: .userInitiated).async {
            var tail = Data()
            while let data = try? pipe.fileHandleForReading.read(upToCount: 4096), !data.isEmpty {
                tail.append(data)
                if tail.count > 32768 { tail = tail.suffix(32768) }
                if showProgress, let line = String(decoding: data, as: UTF8.self).split(separator: "\n").last {
                    let display = String(line.prefix(180))
                    DispatchQueue.main.async { self.status.stringValue = display }
                }
            }
            process.waitUntilExit()
            let output = String(decoding: tail, as: UTF8.self)
            if showProgress && process.terminationStatus != 0 {
                try? tail.write(to: self.root.appendingPathComponent("launcher.log"), options: .atomic)
            }
            DispatchQueue.main.async {
                if showProgress { self.child = nil }
                completion(process.terminationStatus, output)
            }
        }
    }

    private func findArchive() {
        let folder = Bundle.main.bundleURL.deletingLastPathComponent()
        start("Поиск оригинального архива рядом с приложением…")
        invoke("prototype.py", ["--root", root.path, "discover", folder.path], showProgress: true) { code, output in
            let path = (try? JSONSerialization.jsonObject(with: Data(output.utf8), options: .fragmentsAllowed)) as? String
            if code == 0, let path {
                self.prepareArchive(URL(fileURLWithPath: path))
            } else {
                self.finish("Выберите локальный ZIP GWENT Open Beta 0.9.24.3.432.")
                self.chooseArchive()
            }
        }
    }

    private func prepareArchive(_ url: URL) {
        start("Проверка архива и подготовка окружения…")
        invoke("prototype.py", ["--root", root.path, "prepare", url.path], showProgress: true) { code, output in
            self.ready = code == 0 && self.hasPrepared
            self.finish(self.ready ? "Окружение готово. Нажмите «Играть»." :
                self.errorText(output, fallback: "Не удалось подготовить игру."))
            if output.contains("REBORN_ROSETTA") { self.showRosettaPrompt() }
        }
    }

    @objc private func chooseArchive() {
        let panel = NSOpenPanel()
        panel.title = "Выберите оригинальный ZIP GWENT Open Beta"
        panel.allowedContentTypes = [.zip]
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.beginSheetModal(for: window) { [weak self] result in
            guard let self, result == .OK, let url = panel.url else { return }
            self.prepareArchive(url)
        }
    }

    @objc private func runGame() {
        let tier = difficulty.indexOfSelectedItem
        let count = workers.indexOfSelectedItem + 1
        let russian = language.indexOfSelectedItem == 0
        let renderer = graphics.indexOfSelectedItem == 1 ? "dxmt" : "dxvk"
        let defaults = UserDefaults.standard
        defaults.set(tier, forKey: "tier")
        defaults.set(count, forKey: "workers")
        defaults.set(renderer, forKey: "graphics")
        defaults.set(russian ? "ru" : "en", forKey: "language")
        start("Проверка окружения и запуск игры…")
        // The prototype performs its mandatory check before opening Practice.
        let args = ["--root", root.path, "play", "--workers", String(count), "--difficulty", tiers[tier],
                    "--renderer", renderer]
        invoke("prototype.py", args + (russian ? ["--ru"] : []), showProgress: true) { code, output in
            if code != 0 && renderer == "dxmt" && !output.contains("REBORN_ROSETTA") {
                self.graphics.selectItem(at: 0)
                defaults.set("dxvk", forKey: "graphics")
                self.finish(self.errorText(output, fallback: "Сбой DXMT. Для следующего запуска выбран DXVK."))
            } else {
                self.finish(code == 0 ? "Игровой сеанс завершён." :
                    self.errorText(output, fallback: "Игра завершилась с ошибкой."))
            }
            if output.contains("REBORN_ROSETTA") { self.showRosettaPrompt() }
        }
    }

    @objc private func exportLogs() {
        let panel = NSSavePanel()
        panel.allowedContentTypes = [.zip]
        panel.nameFieldStringValue = "GWENT-Reborn-logs.zip"
        panel.beginSheetModal(for: window) { [weak self] result in
            guard let self, result == .OK, let output = panel.url else { return }
            self.start("Сохранение журналов…")
            self.invoke("app/updates.py", self.updater("export", output.path), showProgress: true) { code, details in
                self.finish(code == 0 ? "Журналы сохранены." : self.errorText(details, fallback: "Ошибка экспорта."))
            }
        }
    }

    private func checkUpdates() {
        invoke("app/updates.py", updater("check"), showProgress: false) { code, output in
            if code == 0, let line = output.split(separator: "\n").first(where: { $0.hasPrefix("REBORN_UPDATE=") }) {
                let tag = String(line.dropFirst("REBORN_UPDATE=".count))
                self.availableUpdate = tag.isEmpty ? nil : tag
                self.updateStatus = tag.isEmpty ? "" : "Доступно обновление " + String(tag.dropFirst(5)) + "."
            }
            if !self.busy && !self.updateStatus.isEmpty { self.status.stringValue = self.updateStatus }
            self.refresh()
        }
    }

    private func confirm(_ title: String, text: String, action: @escaping () -> Void) {
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = text
        alert.addButton(withTitle: "Продолжить")
        alert.addButton(withTitle: "Отмена")
        alert.beginSheetModal(for: window) { response in
            if response == .alertFirstButtonReturn { action() }
        }
    }

    @objc private func installUpdate() {
        guard let tag = availableUpdate, !busy else { return }
        confirm("Установить " + String(tag.dropFirst(5)) + "?", text: "Обновление будет загружено из GitHub Releases. Профиль и история останутся в папке данных.") {
            self.updateAction("install", tag)
        }
    }

    @objc private func undoUpdate() {
        confirm("Вернуть предыдущую версию?", text: "Приложение перезапустится с сохранением игровых данных.") {
            self.updateAction("rollback", nil)
        }
    }

    private func updateAction(_ name: String, _ tag: String?) {
        guard !busy else { return }
        start("Подготовка обновления…")
        invoke("app/updates.py", updater(name, tag), showProgress: true) { code, output in
            guard code == 0 else {
                self.finish(self.errorText(output, fallback: "Не удалось переключить версию."))
                return
            }
            let appPath = Bundle.main.bundleURL.path
            // The new instance waits for this process to release its launcher lock.
            let restart = Process()
            restart.executableURL = URL(fileURLWithPath: "/bin/sh")
            restart.arguments = ["-c", "sleep 1; exec /usr/bin/open -n \"$1\"", "reborn-restart", appPath]
            do {
                try restart.run()
                self.busy = false
                NSApp.terminate(nil)
            } catch {
                self.finish("Версия переключена. Закройте приложение и откройте его снова через Finder.")
            }
        }
    }
}

if CommandLine.arguments.contains("--reborn-ci-smoke") {
    // Foundation and the bundle are exercised without an interactive WindowServer.
    print(Bundle.main.object(forInfoDictionaryKey: "CFBundleIdentifier") as? String ?? "")
} else if CommandLine.arguments.contains("--reborn-ci-version") {
    let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""
    print(versionLabel(version))
} else {
    let owner = Launcher()
    NSApplication.shared.delegate = owner
    NSApplication.shared.setActivationPolicy(.regular)
    NSApplication.shared.run()
}
