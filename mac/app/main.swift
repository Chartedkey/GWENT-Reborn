import AppKit
import Darwin
import UniformTypeIdentifiers

private func versionLabel(_ version: String) -> String { "macOS · " + version }

private func releaseTag(_ bundle: Bundle) -> String {
    bundle.object(forInfoDictionaryKey: "RebornReleaseTag") as? String ??
        "mac-v" + (bundle.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "")
}

private struct GameOptions {
    static let workerModes = [1, 2, 4, 6, 0]
    static let speeds = ["stock", "lightning", "fast", "balanced", "deliberate", "maximum"]
    static let paces = ["original", "fast"]
    static let displays = ["windowed", "maximized", "fullscreen"]
    static let desktops = ["0", "1920", "2560", "3840"]
    static let windowSizes = ["auto", "manual"]

    static func manualWidth(_ text: String) -> Int? {
        guard let width = Int(text.trimmingCharacters(in: .whitespacesAndNewlines)),
              (320...7680).contains(width) else { return nil }
        return width
    }

    static func index(_ key: String, in choices: [String], defaults: UserDefaults) -> Int {
        choices.firstIndex(of: defaults.string(forKey: key) ?? "") ?? 0
    }

    static func workerIndex(_ defaults: UserDefaults) -> Int {
        if let saved = defaults.object(forKey: "workerMode") as? Int,
           let index = workerModes.firstIndex(of: saved) { return index }
        return defaults.integer(forKey: "workers") == 2 ? 1 : 0
    }

    static func saveWorkerMode(_ mode: Int, defaults: UserDefaults) {
        defaults.set(mode, forKey: "workerMode")
        // The older launcher understands only 1 and 2, and writes this key on play.
        if mode == 1 || mode == 2 { defaults.set(mode, forKey: "workers") }
    }

    static func automaticWorkers(cores: Int, bytes: UInt64) -> Int {
        // Mono workers have a 2 GiB RSS stop. Leave 6 GiB and one performance
        // core for macOS, the Wine client and the local backend.
        let gib = bytes / (1 << 30)
        let memorySlots = gib > 6 ? Int((gib - 6) / 2) : 0
        let capacity = min(max(1, cores - 1), memorySlots)
        return [6, 4, 2].first(where: { $0 <= capacity }) ?? 1
    }

    static func workerCount(_ option: Int) -> Int {
        guard option == 0 else { return option }
        var cores: Int32 = 0
        var size = MemoryLayout.size(ofValue: cores)
        let result = sysctlbyname("hw.perflevel0.logicalcpu", &cores, &size, nil, 0)
        let info = ProcessInfo.processInfo
        let budgetCPU = result == 0 && cores > 0 ? Int(cores) : max(1, info.activeProcessorCount / 2)
        return automaticWorkers(cores: budgetCPU, bytes: info.physicalMemory)
    }

    static func workArea(frame: NSRect, visible: NSRect, primaryTop: CGFloat) -> String? {
        let work = frame.intersection(visible)
        guard !work.isEmpty else { return nil }
        // AppKit points, with the primary screen's top as Wine's y=0.
        // Leave scale selection to the actual Win32 monitor.
        let bounds = [frame.minX, primaryTop - frame.maxY, frame.maxX, primaryTop - frame.minY]
        let insets = [work.minX - frame.minX, frame.maxY - work.maxY,
                      frame.maxX - work.maxX, work.minY - frame.minY]
        return (bounds.map { Int($0.rounded()) } + insets.map { Int(ceil($0)) })
            .map { String($0) }.joined(separator: ",")
    }

    static func currentWorkAreas() -> String {
        let screens = NSScreen.screens
        guard let primary = screens.first else { return "" }
        return screens.compactMap {
            workArea(frame: $0.frame, visible: $0.visibleFrame, primaryTop: primary.frame.maxY)
        }.joined(separator: ";")
    }

    static func launchSize(visible: NSSize, scale: CGFloat) -> (Int, Int) {
        // Wine RetinaMode uses backing pixels. Leave room for window chrome.
        (max(1, min(1280, Int(visible.width * scale))),
         max(1, min(720, Int(max(1, visible.height - 36) * scale))))
    }
}

private struct LocalProfile: Decodable {
    let id: Int64
    let username: String
}

private struct LocalProfiles: Decodable {
    let profiles: [LocalProfile]
    let activeId: Int64?
}

final class Launcher: NSObject, NSApplicationDelegate, NSWindowDelegate {
    private let window = NSWindow(
        contentRect: NSRect(x: 0, y: 0, width: 550, height: 498),
        styleMask: [.titled, .closable, .miniaturizable], backing: .buffered, defer: false)
    private let status = NSTextField(wrappingLabelWithString: "Проверка установленного окружения…")
    private let progress = NSProgressIndicator()
    private lazy var play = button("Играть", #selector(runGame))
    private lazy var choose = button("Выбрать ZIP…", #selector(chooseArchive))
    private lazy var profiles = button("Локальные профили…", #selector(manageProfiles))
    private lazy var export = button("Экспорт журналов…", #selector(exportLogs))
    private lazy var update = button("Обновить…", #selector(installUpdate))
    private lazy var testBuilds = NSButton(checkboxWithTitle: "Получать тестовые сборки", target: self,
                                          action: #selector(testBuildsChanged))
    private lazy var rollback = button("Откатить…", #selector(undoUpdate))
    private let language = NSPopUpButton(frame: .zero, pullsDown: false)
    private let difficulty = NSPopUpButton(frame: .zero, pullsDown: false)
    private let workers = NSPopUpButton(frame: .zero, pullsDown: false)
    private let graphics = NSPopUpButton(frame: .zero, pullsDown: false)
    private let speed = NSPopUpButton(frame: .zero, pullsDown: false)
    private let pace = NSPopUpButton(frame: .zero, pullsDown: false)
    private let display = NSPopUpButton(frame: .zero, pullsDown: false)
    private let desktop = NSPopUpButton(frame: .zero, pullsDown: false)
    private let windowSize = NSPopUpButton(frame: .zero, pullsDown: false)
    private let windowWidth = NSTextField(string: "1280")
    private let mac = Bundle.main.resourceURL!.appendingPathComponent("mac")
    private let python = Bundle.main.resourceURL!.appendingPathComponent("python/bin/python3")
    private let root = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/GWENT-Reborn/Mac-0A-2")
    private let installedTag = releaseTag(.main)
    private var checkingUpdates = false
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
                if self.ready { self.checkUpdates() }
                else { self.findArchive() }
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
        let subtitle = NSTextField(labelWithString: versionLabel(String(installedTag.dropFirst(5))))
        subtitle.textColor = .secondaryLabelColor
        language.addItems(withTitles: ["Русский", "English"])
        difficulty.addItems(withTitles: ["Easy", "Normal", "Hard", "Impossible"])
        workers.addItems(withTitles: ["1", "2", "4", "6", "Авто"])
        speed.addItems(withTitles: ["Штатная", "Молниеносная · 1 с", "Быстрая · 3 с",
                                  "Сбалансированная · 5 с", "Вдумчивая · 10 с", "Максимум · 20–30 с"])
        pace.addItems(withTitles: ["Оригинальный", "Ускоренный"])
        display.addItems(withTitles: ["Оконный", "Максимизированный", "Полноэкранный"])
        graphics.addItems(withTitles: ["DXVK", "DXMT"])
        desktop.addItems(withTitles: ["Авто", "1920 × 1080", "2560 × 1440", "3840 × 2160"])
        desktop.toolTip = "Логический размер для расчёта окна. Режим дисплея macOS сохраняется."
        windowSize.addItems(withTitles: ["Авто", "Вручную"])
        windowWidth.toolTip = "Максимальная ширина игровой области от 320 до 7680 px. Высота подбирается в формате 16:9."
        windowWidth.widthAnchor.constraint(equalToConstant: 94).isActive = true
        windowWidth.target = self
        windowWidth.action = #selector(rememberOptions)
        (windowWidth.cell as? NSTextFieldCell)?.sendsActionOnEndEditing = true
        let defaults = UserDefaults.standard
        language.selectItem(at: defaults.string(forKey: "language") == "en" ? 1 : 0)
        difficulty.selectItem(at: max(0, min(3, defaults.object(forKey: "tier") as? Int ?? 2)))
        workers.selectItem(at: GameOptions.workerIndex(defaults))
        speed.selectItem(at: GameOptions.index("speed", in: GameOptions.speeds, defaults: defaults))
        pace.selectItem(at: GameOptions.index("pace", in: GameOptions.paces, defaults: defaults))
        display.selectItem(at: GameOptions.index("display", in: GameOptions.displays, defaults: defaults))
        desktop.selectItem(at: GameOptions.index("desktop", in: GameOptions.desktops, defaults: defaults))
        windowSize.selectItem(at: GameOptions.index("windowSize", in: GameOptions.windowSizes, defaults: defaults))
        windowWidth.stringValue = String(GameOptions.manualWidth(defaults.string(forKey: "windowWidth") ?? "") ?? 1280)
        for picker in [language, difficulty, workers, graphics, speed, pace, display, desktop, windowSize] {
            picker.target = self
            picker.action = #selector(rememberOptions)
        }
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
        let timing = NSStackView(views: [
            option("Скорость поиска", speed), option("Темп Practice", pace), option("Окно игры", display)
        ])
        timing.spacing = 18
        let geometry = NSStackView(views: [
            option("Логическое разрешение", desktop), option("Размер окна", windowSize),
            option("Ширина до, px", windowWidth)
        ])
        geometry.spacing = 18
        testBuilds.state = defaults.bool(forKey: "receiveTestBuilds") ? .on : .off
        let actions = NSStackView(views: [choose, play, profiles])
        let secondary = NSStackView(views: [export, update, rollback])
        let body = NSStackView(views: [heading, subtitle, options, timing, geometry, status, progress, actions, secondary, testBuilds])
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
        choose.isEnabled = !busy && !checkingUpdates && !ready
        play.isEnabled = !busy && !checkingUpdates && ready
        testBuilds.isEnabled = !busy && !checkingUpdates
        profiles.isEnabled = !busy && !checkingUpdates && ready
        export.isEnabled = !busy
        update.isEnabled = !busy && !checkingUpdates && availableUpdate != nil
        update.title = availableUpdate.map { "Обновить до " + String($0.dropFirst(5)) + "…" } ?? "Обновить…"
        rollback.isEnabled = !busy && !checkingUpdates && FileManager.default.fileExists(atPath: root.appendingPathComponent("update.rollback.json").path)
        [language, difficulty, workers, graphics, speed, pace, display].forEach { $0.isEnabled = !busy }
        refreshGeometryControls()
        if busy { progress.startAnimation(nil) } else { progress.stopAnimation(nil) }
    }

    private func refreshGeometryControls() {
        let mode = GameOptions.displays[display.indexOfSelectedItem]
        let manual = windowSize.indexOfSelectedItem == 1
        windowSize.isEnabled = !busy && mode != "fullscreen"
        desktop.isEnabled = !busy && (mode == "maximized" || (mode == "windowed" && manual))
        windowWidth.isEnabled = !busy && mode != "fullscreen" && manual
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
        ["--root", root.path, "--app", Bundle.main.bundleURL.path, "--tag", installedTag] +
            (UserDefaults.standard.bool(forKey: "receiveTestBuilds") ? ["--test-builds"] : []) +
            [command] + (value.map { [$0] } ?? [])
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
            if self.ready { self.checkUpdates() }
            else if output.contains("REBORN_ROSETTA") { self.showRosettaPrompt() }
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

    @objc private func rememberOptions() {
        let defaults = UserDefaults.standard
        defaults.set(difficulty.indexOfSelectedItem, forKey: "tier")
        GameOptions.saveWorkerMode(GameOptions.workerModes[workers.indexOfSelectedItem], defaults: defaults)
        defaults.set(graphics.indexOfSelectedItem == 1 ? "dxmt" : "dxvk", forKey: "graphics")
        defaults.set(language.indexOfSelectedItem == 0 ? "ru" : "en", forKey: "language")
        defaults.set(GameOptions.speeds[speed.indexOfSelectedItem], forKey: "speed")
        defaults.set(GameOptions.paces[pace.indexOfSelectedItem], forKey: "pace")
        defaults.set(GameOptions.displays[display.indexOfSelectedItem], forKey: "display")
        defaults.set(GameOptions.desktops[desktop.indexOfSelectedItem], forKey: "desktop")
        defaults.set(GameOptions.windowSizes[windowSize.indexOfSelectedItem], forKey: "windowSize")
        if let width = GameOptions.manualWidth(windowWidth.stringValue) {
            defaults.set(String(width), forKey: "windowWidth")
        }
        refreshGeometryControls()
    }

    @objc private func runGame() {
        guard !busy && !checkingUpdates else { return }
        window.makeFirstResponder(nil)
        rememberOptions()
        let mode = GameOptions.displays[display.indexOfSelectedItem]
        var manualWidth = 0
        if mode != "fullscreen" && windowSize.indexOfSelectedItem == 1 {
            guard let width = GameOptions.manualWidth(windowWidth.stringValue) else {
                finish("Введите ширину игрового окна от 320 до 7680 px.")
                return
            }
            manualWidth = width
        }
        let tier = difficulty.indexOfSelectedItem
        let count = GameOptions.workerCount(GameOptions.workerModes[workers.indexOfSelectedItem])
        let russian = language.indexOfSelectedItem == 0
        let renderer = graphics.indexOfSelectedItem == 1 ? "dxmt" : "dxvk"
        let defaults = UserDefaults.standard
        // Keep the existing Unity startup dimensions for every mode.
        let screen = NSScreen.screens.first ?? window.screen
        let (width, height) = screen.map {
            GameOptions.launchSize(visible: $0.visibleFrame.size, scale: $0.backingScaleFactor)
        } ?? (1280, 720)
        start("Проверка окружения и запуск игры…")
        var args = ["--root", root.path, "play", "--workers", String(count), "--difficulty", tiers[tier],
                    "--renderer", renderer, "--speed", GameOptions.speeds[speed.indexOfSelectedItem],
                    "--pace", GameOptions.paces[pace.indexOfSelectedItem],
                    "--display", mode, "--width", String(width), "--height", String(height)]
        if mode == "maximized" || manualWidth > 0 {
            args += ["--work-areas", GameOptions.currentWorkAreas(),
                     "--desktop-width", GameOptions.desktops[desktop.indexOfSelectedItem],
                     "--window-client-width", String(manualWidth)]
        }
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

    @objc private func manageProfiles() {
        guard ready && !busy else { return }
        start("Загрузка локальных профилей…")
        invoke("prototype.py", ["--root", root.path, "profiles"], showProgress: true) { code, output in
            let decoder = JSONDecoder()
            decoder.keyDecodingStrategy = .convertFromSnakeCase
            guard code == 0, let data = output.data(using: .utf8),
                  let catalog = try? decoder.decode(LocalProfiles.self, from: data) else {
                self.finish(self.errorText(output, fallback: "Не удалось загрузить локальные профили."))
                return
            }
            let alert = NSAlert()
            alert.messageText = "Локальные профили"
            let picker = NSPopUpButton(frame: NSRect(x: 0, y: 0, width: 280, height: 28), pullsDown: false)
            picker.addItems(withTitles: catalog.profiles.map { $0.username })
            if let active = catalog.profiles.firstIndex(where: { $0.id == catalog.activeId }) {
                picker.selectItem(at: active)
            }
            alert.accessoryView = picker
            let select = alert.addButton(withTitle: "Выбрать")
            select.isEnabled = !catalog.profiles.isEmpty
            alert.addButton(withTitle: "Новый профиль…")
            alert.addButton(withTitle: "Отмена")
            alert.beginSheetModal(for: self.window) { response in
                if response == .alertFirstButtonReturn && picker.indexOfSelectedItem >= 0 {
                    let profile = catalog.profiles[picker.indexOfSelectedItem]
                    self.invoke("prototype.py", ["--root", self.root.path, "profiles", "--select", String(profile.id)],
                                showProgress: true) { result, details in
                        self.finish(result == 0 ? "Выбран профиль \(profile.username)." :
                                    self.errorText(details, fallback: "Не удалось выбрать профиль."))
                    }
                } else if response == .alertSecondButtonReturn {
                    self.newProfile()
                } else {
                    self.finish("Окружение готово.")
                }
            }
        }
    }

    private func newProfile() {
        let alert = NSAlert()
        alert.messageText = "Имя нового профиля"
        let name = NSTextField(frame: NSRect(x: 0, y: 0, width: 260, height: 24))
        alert.accessoryView = name
        alert.window.initialFirstResponder = name
        alert.addButton(withTitle: "Создать")
        alert.addButton(withTitle: "Отмена")
        alert.beginSheetModal(for: window) { response in
            guard response == .alertFirstButtonReturn else { self.finish("Окружение готово."); return }
            let username = name.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !username.isEmpty && username.count <= 40 else {
                self.finish("Введите имя профиля от 1 до 40 символов.")
                return
            }
            self.start("Создание локального профиля…")
            self.invoke("prototype.py", ["--root", self.root.path, "profile-create", "--", username],
                        showProgress: true) { result, details in
                self.finish(result == 0 ? "Создан профиль \(username)." :
                            self.errorText(details, fallback: "Не удалось создать профиль."))
                if details.contains("REBORN_ROSETTA") { self.showRosettaPrompt() }
            }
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

    @objc private func testBuildsChanged() {
        UserDefaults.standard.set(testBuilds.state == .on, forKey: "receiveTestBuilds")
        availableUpdate = nil
        updateStatus = ""
        checkUpdates()
    }

    private func checkUpdates() {
        guard !busy && !checkingUpdates else { return }
        checkingUpdates = true
        refresh()
        invoke("app/updates.py", updater("check"), showProgress: false) { code, output in
            self.checkingUpdates = false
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
        guard let tag = availableUpdate, !busy, !checkingUpdates else { return }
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
        guard !busy && !checkingUpdates else { return }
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

if CommandLine.arguments.contains("--reborn-ci-work-areas") {
    print(GameOptions.currentWorkAreas())
} else if CommandLine.arguments.contains("--reborn-ci-settings") {
    let suite = "com.chartedkey.gwent-reborn.ci." + UUID().uuidString
    let before = UserDefaults(suiteName: suite)!
    defer { before.removePersistentDomain(forName: suite) }
    guard GameOptions.workerIndex(before) == 0 else { exit(1) }
    before.set(2, forKey: "workers")
    guard GameOptions.workerIndex(before) == 1 else { exit(1) }
    GameOptions.saveWorkerMode(0, defaults: before)
    guard before.integer(forKey: "workers") == 2 else { exit(1) }
    before.set(1, forKey: "workers") // A game was launched after rolling back to 0.1.4.
    before.set("balanced", forKey: "speed")
    before.set("fast", forKey: "pace")
    before.set("maximized", forKey: "display")
    before.set("2560", forKey: "desktop")
    before.set("manual", forKey: "windowSize")
    before.set("1600", forKey: "windowWidth")
    guard !before.bool(forKey: "receiveTestBuilds") else { exit(1) }
    before.set(true, forKey: "receiveTestBuilds")
    let after = UserDefaults(suiteName: suite)!
    guard after.bool(forKey: "receiveTestBuilds"),
          GameOptions.workerIndex(after) == 4,
          GameOptions.index("speed", in: GameOptions.speeds, defaults: after) == 3,
          GameOptions.index("pace", in: GameOptions.paces, defaults: after) == 1,
          GameOptions.index("display", in: GameOptions.displays, defaults: after) == 1,
          GameOptions.index("desktop", in: GameOptions.desktops, defaults: after) == 2,
          GameOptions.index("windowSize", in: GameOptions.windowSizes, defaults: after) == 1,
          GameOptions.manualWidth(after.string(forKey: "windowWidth") ?? "") == 1600,
          GameOptions.manualWidth("319") == nil,
          GameOptions.automaticWorkers(cores: 4, bytes: 16 << 30) == 2,
          GameOptions.automaticWorkers(cores: 8, bytes: 24 << 30) == 6,
          GameOptions.automaticWorkers(cores: 8, bytes: 8 << 30) == 1,
          GameOptions.launchSize(visible: NSSize(width: 600, height: 340), scale: 2) == (1200, 608)
    else { exit(1) }
    let above = NSRect(x: -1600, y: 900, width: 1600, height: 900)
    guard GameOptions.workArea(frame: above, visible: NSRect(x: -1520, y: 970, width: 1520, height: 806),
                               primaryTop: 900) == "-1600,-900,0,0,80,24,0,70",
          GameOptions.workArea(frame: above, visible: NSRect(x: -1600, y: 900, width: 1510, height: 900),
                               primaryTop: 900) == "-1600,-900,0,0,0,0,90,0"
    else { exit(1) }
    print("PASS: macOS preferences, automatic workers, Retina sizing and native work area")
} else if CommandLine.arguments.contains("--reborn-ci-smoke") {
    // Foundation and the bundle are exercised without an interactive WindowServer.
    print(Bundle.main.object(forInfoDictionaryKey: "CFBundleIdentifier") as? String ?? "")
} else if CommandLine.arguments.contains("--reborn-ci-version") {
    print(versionLabel(String(releaseTag(.main).dropFirst(5))))
} else {
    let owner = Launcher()
    NSApplication.shared.delegate = owner
    NSApplication.shared.setActivationPolicy(.regular)
    NSApplication.shared.run()
}
