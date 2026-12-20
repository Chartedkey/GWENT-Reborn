import AppKit
import Darwin
import UniformTypeIdentifiers

// A single POSIX read on a pipe returns the bytes already available.
private func consumeLanPipe(_ pipe: Pipe, receive: (Data) -> Bool) -> Int32? {
    let descriptor = pipe.fileHandleForReading.fileDescriptor
    defer { try? pipe.fileHandleForReading.close() }
    var buffer = [UInt8](repeating: 0, count: 4096)
    while true {
        let count = buffer.withUnsafeMutableBytes { Darwin.read(descriptor, $0.baseAddress, $0.count) }
        if count > 0 {
            if !receive(Data(buffer.prefix(count))) { return nil }
        } else if count == 0 {
            return nil
        } else if errno != EINTR {
            return errno
        }
    }
}

private enum LanDiagnostic: String, CaseIterable {
    case missingModule = "ModuleNotFoundError"
    case permissions = "PermissionError"
    case missingFile = "FileNotFoundError"
    case syntax = "SyntaxError"
    case loader = "dyld"
    case system = "OSError"
}

private let editCommands = [
    ("Вырезать", "cut:", "x"), ("Копировать", "copy:", "c"),
    ("Вставить", "paste:", "v"), ("Выбрать всё", "selectAll:", "a")
]

private func dispatchEditKey(_ event: NSEvent, in window: NSWindow?) -> NSEvent? {
    guard event.modifierFlags.intersection([.command, .option, .shift, .control]) == .command,
          let key = event.charactersIgnoringModifiers?.lowercased(),
          let command = editCommands.first(where: { $0.2 == key }),
          let editor = window?.firstResponder as? NSText,
          editor.tryToPerform(NSSelectorFromString(command.1), with: nil)
    else { return event }
    return nil
}

private func editMenu() -> NSMenu {
    let menu = NSMenu(title: "Правка")
    for (title, action, key) in editCommands {
        menu.addItem(withTitle: title, action: NSSelectorFromString(action), keyEquivalent: key)
    }
    return menu
}

private func installMainMenu(_ application: NSApplication) {
    let main = NSMenu()
    let appItem = NSMenuItem()
    let appMenu = NSMenu()
    appMenu.addItem(withTitle: "Завершить GWENT Reborn", action: #selector(NSApplication.terminate(_:)),
                    keyEquivalent: "q")
    appItem.submenu = appMenu
    main.addItem(appItem)
    let editItem = NSMenuItem(title: "Правка", action: nil, keyEquivalent: "")
    editItem.submenu = editMenu()
    main.addItem(editItem)
    application.mainMenu = main
}

private final class InputField: NSTextField {
    @objc func generatePairingCode() {
        window?.endEditing(for: self)
        let alphabet = Array("ABCDEFGHJKLMNPQRSTUVWXYZ23456789")
        stringValue = String((0..<8).compactMap { _ in alphabet.randomElement() })
    }

    override func menu(for event: NSEvent) -> NSMenu? {
        window?.makeFirstResponder(self)
        return editMenu()
    }
}

private final class PasteButton: NSButton {
    private weak var field: NSTextField?

    init(_ title: String, field: NSTextField) {
        self.field = field
        super.init(frame: .zero)
        self.title = title
        bezelStyle = .rounded
        target = self
        action = #selector(pasteField)
    }

    required init?(coder: NSCoder) { fatalError("Use the programmatic initializer.") }

    @objc private func pasteField() {
        guard let field, let text = NSPasteboard.general.string(forType: .string) else { return }
        field.window?.endEditing(for: field)
        field.stringValue = text.trimmingCharacters(in: .whitespacesAndNewlines)
    }
}

private func versionLabel(_ version: String) -> String { "macOS · " + version }

private func releaseTag(_ bundle: Bundle) -> String {
    bundle.object(forInfoDictionaryKey: "RebornReleaseTag") as? String ??
        "mac-v" + (bundle.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "")
}

private struct LauncherSettings {
    private let file: URL
    private var values: [String: Any] = [:]

    init(_ file: URL) throws {
        self.file = file
        if let status = try? file.resourceValues(forKeys: [.isSymbolicLinkKey, .isRegularFileKey, .fileSizeKey]) {
            guard status.isSymbolicLink == false, status.isRegularFile == true, (status.fileSize ?? 0) <= 64 * 1024,
                  let json = try JSONSerialization.jsonObject(with: Data(contentsOf: file)) as? [String: Any]
            else { throw CocoaError(.fileReadCorruptFile) }
            values = json
        } else {
            do {
                _ = try Data(contentsOf: file)
                throw CocoaError(.fileReadCorruptFile)
            } catch let error as CocoaError where error.code == .fileReadNoSuchFile { }
        }
    }

    func object(forKey key: String) -> Any? { values[key] }
    func string(forKey key: String) -> String? { values[key] as? String }
    func integer(forKey key: String) -> Int { values[key] as? Int ?? 0 }
    mutating func set(_ value: Any, forKey key: String) { values[key] = value }
    func save() throws {
        try JSONSerialization.data(withJSONObject: values, options: [.sortedKeys]).write(to: file, options: .atomic)
    }
}

private struct GameOptions {
    static let workerModes = [1, 2, 4, 6, 0]
    static let speeds = ["stock", "lightning", "fast", "balanced", "deliberate", "maximum"]
    static let paces = ["original", "fast"]
    static let voices = ["disabled", "en-wem", "ru-pcm"]
    static func index(_ key: String, in choices: [String], defaults: LauncherSettings) -> Int {
        choices.firstIndex(of: defaults.string(forKey: key) ?? "") ?? 0
    }

    static func workerIndex(_ defaults: LauncherSettings) -> Int {
        if let saved = defaults.object(forKey: "workerMode") as? Int,
           let index = workerModes.firstIndex(of: saved) { return index }
        return defaults.integer(forKey: "workers") == 2 ? 1 : 0
    }

    static func saveWorkerMode(_ mode: Int, defaults: inout LauncherSettings) {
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

    enum PlayAction { case create, select, launch }

    var playAction: PlayAction {
        if profiles.isEmpty { return .create }
        return profiles.contains { $0.id == activeId } ? .launch : .select
    }
}

private enum ProfileReply: Equatable {
    case cancelled, invalid, confirmed(String)

    init(_ response: NSApplication.ModalResponse, text: String) {
        guard response == .alertFirstButtonReturn else { self = .cancelled; return }
        let name = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if name.isEmpty || name.unicodeScalars.count > 40 ||
            name.unicodeScalars.contains(where: { $0.value < 32 || $0.value == 127 }) {
            self = .invalid
        } else {
            self = .confirmed(name)
        }
    }
}

final class Launcher: NSObject, NSApplicationDelegate, NSWindowDelegate {
    private let window = NSWindow(
        contentRect: NSRect(x: 0, y: 0, width: 550, height: 624),
        styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
    private let status = NSTextField(wrappingLabelWithString: "Проверка установленного окружения…")
    private let progress = NSProgressIndicator()
    private lazy var play = button("Играть", #selector(runGame))
    private lazy var choose = button("Выбрать ZIP…", #selector(chooseArchive))
    private lazy var profiles = button("Локальные профили…", #selector(manageProfiles))
    private lazy var export = button("Собрать журналы", #selector(exportLogs))
    private var exportingLogs = false
    private lazy var openRoot = button("Открыть папку игры", #selector(openGameFolder))
    private lazy var dependencies = button("Хранилище…", #selector(showStorage))
    private lazy var update = button("Проверить обновления", #selector(checkUpdates))
    private lazy var rollback = button("Откатить версию", #selector(rollbackUpdate))
    private lazy var importLegacy = button("Перенос прежних профилей…", #selector(confirmMigration))
    private lazy var receiveTests = NSButton(checkboxWithTitle: "Получать тестовые сборки", target: self,
                                             action: #selector(saveUpdatePreference))
    private let legacy = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/GWENT-Reborn/Mac-0A-2")
    private let language = NSPopUpButton(frame: .zero, pullsDown: false)
    private let difficulty = NSPopUpButton(frame: .zero, pullsDown: false)
    private let workers = NSPopUpButton(frame: .zero, pullsDown: false)
    private let graphics = NSPopUpButton(frame: .zero, pullsDown: false)
    private let speed = NSPopUpButton(frame: .zero, pullsDown: false)
    private let pace = NSPopUpButton(frame: .zero, pullsDown: false)
    private let mac = Bundle.main.resourceURL!.appendingPathComponent("mac")
    private let python = Bundle.main.resourceURL!.appendingPathComponent("python/bin/python3")
    private let root = Bundle.main.bundleURL.deletingLastPathComponent().resolvingSymlinksInPath()
    private var settings: LauncherSettings!
    private let installedTag = releaseTag(.main)
    private var child: Process?
    private var ready = false
    private var busy = true
    private var lockFD: Int32 = -1
    private lazy var syncButton = button("Синхронизация…", #selector(syncProfile))
    private lazy var lanModeButton = button("Режим игры…", #selector(chooseLanMode))
    private lazy var copyLanAddressButton = button("Копировать IP", #selector(copyLanAddress))
    private lazy var copyLanCodeButton = button("Копировать приглашение", #selector(copyLanCode))
    private lazy var copyLanTrustButton = button("Копировать карточку", #selector(copyLanTrust))
    private let lanStatus = NSTextField(wrappingLabelWithString: "Автономная игра")
    private var lanProcess: Process?
    private var lanInput: FileHandle?
    private var lanConnection: [String: String]?
    private var lanPlayer: String?
    private var lanDesired = false
    private var lanAddress = ""
    private var lanCode = ""
    private var lanCard = ""
    private var lanEndedMessage: String?
    private var lanDeadline: DispatchWorkItem?
    private var lanSheet: NSWindow?
    private var lanGuest = false
    private let tiers = ["easy", "normal", "hard", "impossible"]

    func applicationDidFinishLaunching(_ note: Notification) {
        invoke("prototype.py", ["--root", root.path, "init"], showProgress: true) { [weak self] code, output in
            guard let self else { return }
            guard code == 0 else {
                self.abortLaunch(self.errorText(output, fallback: "Распакуйте папку GWENT Reborn целиком и откройте приложение из неё."))
                return
            }
            self.lockFD = Darwin.open(self.root.appendingPathComponent("Integrity/Locks/launcher.lock").path,
                                      O_CREAT | O_RDWR | O_CLOEXEC | O_NOFOLLOW, 0o600)
            guard self.lockFD >= 0, flock(self.lockFD, LOCK_EX | LOCK_NB) == 0 else {
                self.abortLaunch("Закройте другой экземпляр лаунчера и повторите запуск."); return
            }
            let pending = self.root.appendingPathComponent("Backups/Transactions/StorageE/pending.json")
            if FileManager.default.fileExists(atPath: pending.path) {
                self.invoke("storage_maintenance.py", self.maintenanceArgs("recover"), showProgress: true) { code, output in
                    guard code == 0 else {
                        self.abortLaunch(self.errorText(output, fallback: "Не удалось восстановить прерванную операцию."))
                        return
                    }
                    self.finishInitialization()
                }
            } else {
                self.finishInitialization()
            }
        }
    }

    private func finishInitialization() {
        do {
            self.settings = try LauncherSettings(self.root.appendingPathComponent("Settings/Launcher.json"))
        } catch {
            self.abortLaunch("Не удалось прочитать Settings/Launcher.json. " + error.localizedDescription)
            return
        }
        self.invoke("app/portable_updates.py", self.updateArgs("recover"), showProgress: true) { code, output in
            guard code == 0 else {
                self.abortLaunch(self.errorText(output, fallback: "Не удалось восстановить обновление."))
                return
            }
            if output.contains("REBORN_RESTART") {
                self.restartLauncher()
                return
            }
            self.layout()
            self.ready = self.hasPrepared
            if self.ready && self.settings.string(forKey: "linkedPlayer") == nil {
                self.invoke("prototype.py", ["--root", self.root.path, "profiles"], showProgress: false) { code, text in
                    let decoder = JSONDecoder()
                    decoder.keyDecodingStrategy = .convertFromSnakeCase
                    if code == 0, self.profileName == "Профили",
                       let data = try? decoder.decode(LocalProfiles.self, from: Data(text.utf8)) { self.updateName(data) }
                }
            }
            self.finish(self.ready ? "Окружение готово." : "Импортируйте архивы зависимостей и выберите ZIP GWENT.")
            if self.migrationAvailable && self.settings.string(forKey: "legacyDecision") == nil {
                self.showLegacyChoice()
            } else {
                self.checkForUpdates(silent: true)
                if self.ready, let saved = self.settings.string(forKey: "linkedPlayer"), !saved.isEmpty {
                    self.readProfiles { catalog in
                        self.finish("Окружение готово.")
                        if let id = catalog.activeId, String(id) == saved {
                            self.startLan(host: false, address: "", code: "", replaceTrust: false, player: saved, linkedName: "")
                        } else {
                            self.lanStatus.stringValue = "Выбран другой профиль. Автономная игра."
                        }
                    }
                }
            }
        }
    }

    private var hasPrepared: Bool {
        FileManager.default.fileExists(atPath: root.appendingPathComponent("Integrity/Prepared/macOS.json").path)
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
        stopLan()
        return .terminateNow
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool { !busy }

    private func button(_ title: String, _ action: Selector) -> NSButton {
        NSButton(title: title, target: self, action: action)
    }

    private let tavern = TavernView(frame: NSRect(x: 0, y: 0, width: 960, height: 640))
    private var preferencesPage: NSView?
    private let effects = NSButton(checkboxWithTitle: "Подсветка свечей и переходы", target: nil, action: nil)
    private var profileName = "Профили"
    private var gallery: DeckGalleryWindow?
    private var loadingCatalog = false
    private var portraitsBusy = false
    private var pendingPortraits: (() -> Void)?

    private func configureHome(_ page: NSView) {
        preferencesPage = page
        let actions = [#selector(manageProfiles), #selector(runGame), #selector(browseDecks),
                       #selector(configureBots), #selector(showSettings), #selector(exportLogs), #selector(checkUpdates)]
        for (button, action) in zip(tavern.buttons, actions) {
            button.target = self
            button.action = action
        }
        tavern.version.stringValue = versionLabel(String(installedTag.dropFirst(5)))
        effects.state = (settings.object(forKey: "tavernEffects") as? Bool ?? true) ? .on : .off
        effects.target = self
        effects.action = #selector(rememberOptions)
        tavern.animated = effects.state == .on
        window.contentMinSize = NSSize(width: 750, height: 500)
        let visible = NSScreen.main?.visibleFrame.size ?? NSSize(width: 960, height: 680)
        let width = max(750, min(1050, visible.width*0.9, (visible.height-50)*1.5))
        window.setContentSize(NSSize(width: width, height: width/1.5))
        home()
        Timer.scheduledTimer(withTimeInterval: 0.4, repeats: true) { [weak self] timer in
            guard let self else { timer.invalidate(); return }
            if self.window.contentView === self.tavern { self.updateHome() }
        }
    }

    private func updateHome() {
        let row = tavern.buttons
        let profileTitle = profileName + "  ⌄"
        if row[0].title != profileTitle { row[0].title = profileTitle }
        for (b, enabled) in zip(row, [profiles.isEnabled, play.isEnabled, !loadingCatalog && !busy, !busy,
                                      true, export.isEnabled, update.isEnabled]) {
            if b.isEnabled != enabled { b.isEnabled = enabled }
        }
        tavern.network.stringValue = (lanConnection == nil ? "" : "●  ") + lanStatus.stringValue
        tavern.network.toolTip = lanStatus.stringValue
        tavern.network.textColor = lanConnection == nil ? tavern.version.textColor : .systemGreen
        tavern.notice.stringValue = ready || busy ? status.stringValue : "Настройки → " + status.stringValue
        tavern.notice.toolTip = status.stringValue
    }

    private func displayPage(_ view: NSView) {
        view.frame = window.contentView?.bounds ?? tavern.bounds
        window.contentView = view
        if tavern.animated && !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion {
            view.alphaValue = 0.65
            NSAnimationContext.runAnimationGroup { context in
                context.duration = 0.16
                view.animator().alphaValue = 1
            }
        } else { view.alphaValue = 1 }
    }

    @objc private func home() { updateHome(); displayPage(tavern) }
    @objc private func showSettings() { if let page = preferencesPage { displayPage(page) } }

    private func updateName(_ catalog: LocalProfiles) {
        profileName = catalog.profiles.first(where: { $0.id == catalog.activeId })?.username ?? "Профили"
    }

    @objc private func browseDecks() {
        guard !loadingCatalog, !busy else { return }
        if let gallery, gallery.isVisible || gallery.isMiniaturized {
            gallery.makeKeyAndOrderFront(nil)
            return
        }
        loadingCatalog = true
        updateHome()
        invoke("tavern.py", [root.path], showProgress: false) { code, json in
            self.loadingCatalog = false
            self.updateHome()
            guard code == 0, let data = try? JSONDecoder().decode(TavernCatalog.self, from: Data(json.utf8)) else {
                self.status.stringValue = "Не удалось открыть каталог колод."
                return
            }
            let browser = DeckBrowser(data) { [weak self] index, done in
                self?.portraits(index, done)
            }
            let screen = self.window.screen?.visibleFrame.size ?? self.window.frame.size
            let width = min(1152, screen.width*0.94, (screen.height-58)*1.56)
            let gallery = DeckGalleryWindow(browser, size: NSSize(width: width, height: width/1.56))
            gallery.center()
            self.gallery = gallery
            gallery.makeKeyAndOrderFront(nil)
        }
    }

    private func portraits(_ index: Int, _ done: @escaping ([String:String]) -> Void) {
        if portraitsBusy {
            pendingPortraits = { [weak self] in self?.portraits(index, done) }
            return
        }
        portraitsBusy = true
        invoke("tavern.py", [root.path, String(index)], showProgress: false) { _, output in
            self.portraitsBusy = false
            done((try? JSONDecoder().decode([String:String].self, from: Data(output.utf8))) ?? [:])
            let next = self.pendingPortraits
            self.pendingPortraits = nil
            next?()
        }
    }

    private let workerHint = NSTextField(wrappingLabelWithString: "")
    private var botChoices = [NSPopUpButton]()
    @objc private func estimate() {
        let auto = GameOptions.workerCount(0)
        let actual = GameOptions.workerCount(GameOptions.workerModes[botChoices[1].indexOfSelectedItem])
        let load = actual > 2 ? "высокая" : actual > 1 ? "средняя" : "низкая"
        workerHint.stringValue = "Рекомендация для Mac · Авто (\\(auto)). Нагрузка на CPU · \\(load).\n" +
            (actual > auto ? "Выше рекомендации. Возможны задержки и нехватка памяти." : "Больше воркеров требует больше памяти и ядер.")
        workerHint.textColor = actual > auto ? .systemOrange : .labelColor
    }
    @objc private func resetBots() {
        for (picker, index) in zip(botChoices, [2,0,0,0]) { picker.selectItem(at: index) }
        estimate()
    }
    @objc private func configureBots() {
        guard !busy else { return }
        let alert = NSAlert()
        alert.messageText = "Боты"
        alert.icon = NSApp.applicationIconImage
        alert.window.appearance = NSAppearance(named: .darkAqua)
        alert.window.backgroundColor = ink
        alert.informativeText = "Сложность меняет силу ИИ. Поиск определяет время на решение, а темп Practice регулирует скорость игры."
        let controls = [difficulty, workers, speed, pace]
        let box = NSView(frame: NSRect(x: 0, y: 0, width: 462, height: 258))
        botChoices = []
        for (i, label) in ["Сложность", "Воркеры", "Скорость поиска", "Темп Practice"].enumerated() {
            let name = NSTextField(labelWithString: label)
            let y = CGFloat(225-40*i)
            name.frame = NSRect(x: 0, y: y, width: 146, height: 24)
            box.addSubview(name)
            let picker = GoldPicker(frame: NSRect(x: 150,y: y,width: 300,height: 30), pullsDown: false)
            picker.addItems(withTitles: controls[i].itemTitles)
            picker.selectItem(at: controls[i].indexOfSelectedItem)
            picker.target = self
            picker.action = #selector(estimate)
            box.addSubview(picker)
            botChoices.append(picker)
        }
        workerHint.frame = NSRect(x: 0, y: 32, width: 460, height: 63)
        box.addSubview(workerHint)
        estimate()
        let reset = button("По умолчанию", #selector(resetBots))
        reset.frame = NSRect(x: 0, y: 0, width: 150, height: 30)
        box.addSubview(reset)
        alert.accessoryView = box
        alert.addButton(withTitle: "Сохранить")
        alert.addButton(withTitle: "Отмена").keyEquivalent = "\u{1b}"
        alert.beginSheetModal(for: window) { response in
            if response == .alertFirstButtonReturn {
                for (control, choice) in zip(controls, self.botChoices) { control.selectItem(at: choice.indexOfSelectedItem) }
                self.rememberOptions()
            }
            self.botChoices = []
        }
    }

    private func layout() {
        let heading = NSTextField(labelWithString: "Настройки")
        heading.font = NSFont(name: "Georgia", size: 24)
        heading.textColor = gold
        let subtitle = NSTextField(labelWithString: versionLabel(String(installedTag.dropFirst(5))))
        subtitle.textColor = .secondaryLabelColor
        language.addItems(withTitles: ["Русский", "English"])
        difficulty.addItems(withTitles: ["Easy", "Normal", "Hard", "Impossible"])
        workers.addItems(withTitles: ["1", "2", "4", "6", "Авто"])
        speed.addItems(withTitles: ["Штатная", "Молниеносная · 1 с", "Быстрая · 3 с",
                                  "Сбалансированная · 5 с", "Вдумчивая · 10 с", "Максимум · 20–30 с"])
        pace.addItems(withTitles: ["Оригинальный", "Ускоренный"])
        graphics.addItems(withTitles: ["DXVK", "DXMT"])
        let defaults = settings!
        language.selectItem(at: defaults.string(forKey: "language") == "en" ? 1 : 0)
        difficulty.selectItem(at: max(0, min(3, defaults.object(forKey: "tier") as? Int ?? 2)))
        workers.selectItem(at: GameOptions.workerIndex(defaults))
        speed.selectItem(at: GameOptions.index("speed", in: GameOptions.speeds, defaults: defaults))
        pace.selectItem(at: GameOptions.index("pace", in: GameOptions.paces, defaults: defaults))
        for picker in [language, difficulty, workers, graphics, speed, pace] {
            picker.target = self
            picker.action = #selector(rememberOptions)
        }
        graphics.selectItem(at: defaults.string(forKey: "graphics") == "dxmt" ? 1 : 0)
        status.maximumNumberOfLines = 4
        status.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        progress.style = .bar
        progress.isIndeterminate = true
        let back = button("‹ В таверну", #selector(home))
        func section(_ text: String) -> NSTextField {
            let field = NSTextField(labelWithString: text)
            field.font = NSFont(name: "Georgia", size: 17)
            field.textColor = gold
            return field
        }
        let options = NSStackView(views: [option("Тексты карт", language), option("Графика", graphics), effects])
        options.spacing = 18
        receiveTests.state = settings.object(forKey: "receiveTestBuilds") as? Bool == true ? .on : .off
        let maintenance = NSStackView(views: [update, rollback, importLegacy])
        let actions = NSStackView(views: [profiles, lanModeButton, syncButton])
        let secondary = NSStackView(views: [choose, dependencies, openRoot, play])
        let network = NSStackView(views: [copyLanAddressButton, copyLanCodeButton, copyLanTrustButton])
        let body = NSStackView(views: [NSStackView(views: [back, heading, subtitle]),
            section("Профили и подключение"), actions, lanStatus, network,
            section("Игровое окружение и озвучка"), secondary, status, progress,
            section("Локализация и оформление"), options,
            section("Обслуживание"), maintenance, NSStackView(views: [receiveTests, export])])
        body.orientation = .vertical
        body.alignment = .leading
        body.spacing = 10
        body.translatesAutoresizingMaskIntoConstraints = false
        let panel = NSView()
        panel.addSubview(body)
        NSLayoutConstraint.activate([
            body.topAnchor.constraint(equalTo: panel.topAnchor, constant: 24),
            body.leadingAnchor.constraint(equalTo: panel.leadingAnchor, constant: 24),
            body.trailingAnchor.constraint(equalTo: panel.trailingAnchor, constant: -24),
            status.widthAnchor.constraint(equalTo: body.widthAnchor),
            lanStatus.widthAnchor.constraint(equalTo: body.widthAnchor),
            progress.widthAnchor.constraint(equalTo: body.widthAnchor)
        ])
        window.appearance = NSAppearance(named: .darkAqua)
        window.backgroundColor = ink
        window.title = "GWENT Reborn"
        window.delegate = self
        let scroll = NSScrollView()
        scroll.hasVerticalScroller = true
        scroll.backgroundColor = ink
        for group in [actions, secondary, maintenance] {
            for case let item as NSButton in group.arrangedSubviews { item.contentTintColor = ivory }
        }
        let document = TavernSettings(frame: NSRect(x: 0, y: 0, width: 720, height: 720))
        panel.frame = document.bounds
        panel.autoresizingMask = [.width, .height]
        document.addSubview(panel)
        scroll.documentView = document
        configureHome(scroll)
        window.isReleasedWhenClosed = false
        window.center()
        play.keyEquivalent = "\r"
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        refresh()
        if FileManager.default.fileExists(atPath: diagnosticFolder.path) {
            invoke("diagnostic_export.py", ["--root", root.path, "--platform", "macOS",
                                           "--version", installedTag, "--prune"], showProgress: false) { _, _ in }
        }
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
        play.isEnabled = !busy && ready && (!lanDesired || lanConnection != nil)
        syncButton.isEnabled = !busy && ready && lanConnection != nil && settings?.string(forKey: "linkedPlayer") == lanPlayer
        lanModeButton.isEnabled = !busy && ready
        copyLanAddressButton.isHidden = lanProcess == nil || lanGuest || lanAddress.isEmpty
        copyLanAddressButton.title = lanAddress + " · Копировать IP"
        copyLanCodeButton.isHidden = lanCode.isEmpty
        copyLanCodeButton.title = lanCode + " · Копировать код"
        copyLanTrustButton.isHidden = lanCard.isEmpty
        profiles.isEnabled = !busy && ready && lanProcess == nil
        export.isEnabled = !exportingLogs
        dependencies.isEnabled = !busy
        update.isEnabled = !busy
        rollback.isEnabled = !busy && FileManager.default.fileExists(
            atPath: root.appendingPathComponent("Updates/State/macOS.json").path)
        receiveTests.isEnabled = !busy
        importLegacy.isEnabled = !busy && migrationAvailable
        [language, difficulty, workers, graphics, speed, pace].forEach { $0.isEnabled = !busy }
        if busy { progress.startAnimation(nil) } else { progress.stopAnimation(nil) }
        updateHome()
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

    private func invoke(_ script: String, _ args: [String], showProgress: Bool,
                        environment: [String: String] = [:], completion: @escaping (Int32, String) -> Void) {
        let process = Process()
        process.executableURL = python
        process.arguments = ["-E", "-s", "-B", mac.appendingPathComponent(script).path] +
            (script == "prototype.py" ? ["--portable"] : []) + args
        var env = ProcessInfo.processInfo.environment
        env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
        env["REBORN_MAC_SUPPORT"] = mac.appendingPathComponent("support").path
        for key in ["REBORN_LAN_HTTP", "REBORN_LAN_LOCAL_TOKEN", "REBORN_LAN_PROFILE_ID"] { env.removeValue(forKey: key) }
        process.environment = env.merging(environment) { _, value in value }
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
                let limit = script == "tavern.py" ? 4 * 1024 * 1024 : 32768
                if tail.count > limit { tail = tail.suffix(limit) }
                if showProgress, let line = String(decoding: data, as: UTF8.self).split(separator: "\n").last {
                    let display = String(line.prefix(180))
                    DispatchQueue.main.async { self.status.stringValue = display }
                }
            }
            process.waitUntilExit()
            let output = String(decoding: tail, as: UTF8.self)
            if showProgress && process.terminationStatus != 0 {
                try? tail.write(to: self.root.appendingPathComponent("Logs/macOS/launcher.log"), options: .atomic)
            }
            DispatchQueue.main.async {
                if showProgress { self.child = nil }
                completion(process.terminationStatus, output)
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

    @objc private func rememberOptions() {
        var defaults = settings!
        tavern.animated = effects.state == .on
        defaults.set(tavern.animated, forKey: "tavernEffects")
        defaults.set(difficulty.indexOfSelectedItem, forKey: "tier")
        GameOptions.saveWorkerMode(GameOptions.workerModes[workers.indexOfSelectedItem], defaults: &defaults)
        defaults.set(graphics.indexOfSelectedItem == 1 ? "dxmt" : "dxvk", forKey: "graphics")
        defaults.set(language.indexOfSelectedItem == 0 ? "ru" : "en", forKey: "language")
        defaults.set(GameOptions.speeds[speed.indexOfSelectedItem], forKey: "speed")
        defaults.set(GameOptions.paces[pace.indexOfSelectedItem], forKey: "pace")
        do {
            try defaults.save()
            settings = defaults
        } catch { status.stringValue = "Не удалось сохранить настройки. " + error.localizedDescription }
    }

    @objc private func runGame() {
        guard ready && !busy else { return }
        if lanDesired {
            if let connection = lanConnection { launchGame(lan: connection) }
            return
        }
        readProfiles { catalog in
            switch catalog.playAction {
            case .create: self.newProfile(startGame: true, first: true)
            case .select: self.showProfiles(catalog, startGame: true)
            case .launch: self.launchGame()
            }
        }
    }

    private func launchGame(lan: [String: String] = [:]) {
        window.makeFirstResponder(nil)
        rememberOptions()
        let tier = difficulty.indexOfSelectedItem
        let count = GameOptions.workerCount(GameOptions.workerModes[workers.indexOfSelectedItem])
        let russian = language.indexOfSelectedItem == 0
        let renderer = graphics.indexOfSelectedItem == 1 ? "dxmt" : "dxvk"
        start("Проверка окружения и запуск игры…")
        let args = (lan.isEmpty ? [] : ["--lan-profile"]) + ["--root", root.path, "play", "--workers", String(count), "--difficulty", tiers[tier],
                    "--renderer", renderer, "--speed", GameOptions.speeds[speed.indexOfSelectedItem],
                    "--pace", GameOptions.paces[pace.indexOfSelectedItem],
                    "--display", "game", "--voice-pilot",
                    GameOptions.voices[GameOptions.index("voicePilot", in: GameOptions.voices, defaults: settings)]]
        let sync = !lan.isEmpty && lanPlayer != nil && settings.string(forKey: "linkedPlayer") == lanPlayer
        invoke("prototype.py", args + (russian ? ["--ru"] : []) + (sync ? ["--profile-sync"] : []), showProgress: true, environment: lan) { code, output in
            if output.contains("REBORN_SYNC_CONFLICT") {
                self.finish("Проверьте версии в разделе «Синхронизация». Можно играть автономно.")
            } else if code == 0, sync, let line = output.split(separator: "\n").last(where: { $0.hasPrefix("PROFILE_SYNC ") }) {
                self.finish(self.syncNotice(String(line.dropFirst("PROFILE_SYNC ".count))))
            } else if output.contains("REBORN_CASUAL_LOADER_MISSING") {
                self.finish("MelonLoader не подтвердил загрузку модов. Соберите журналы для проверки Casual.")
            } else if output.contains("REBORN_CASUAL_HOOKS_FAILED") {
                self.finish("Не удалось подключить окно Casual. Соберите журналы.")
            } else if output.contains("REBORN_CASUAL_LAN_MISSING") {
                self.finish("Адаптер Friend Match не подтвердил запуск. Соберите журналы.")
            } else if output.contains("REBORN_CASUAL_PRESENCE_FAILED") {
                self.finish("Игра не подтвердила связь с LAN. Переподключитесь и соберите журналы.")
            } else if code != 0 && output.contains("REBORN_VOICE_C1") {
                self.finish(self.errorText(output, fallback: "Проверьте настройку и частный пакет Voice C.1."))
            } else if code != 0 && output.contains("REBORN_PROFILE_MODE") {
                self.stopLan()
                self.lanDesired = false
                self.lanStatus.stringValue = "Автономная игра"
                self.finish(self.errorText(output, fallback: "Проверьте выбранный профиль и переподключитесь к LAN."))
            } else if code != 0 && renderer == "dxmt" && !output.contains("REBORN_ROSETTA") {
                self.graphics.selectItem(at: 0)
                self.rememberOptions()
                self.finish(self.errorText(output, fallback: "Сбой DXMT. Для следующего запуска выбран DXVK."))
            } else {
                self.finish(code == 0 ? "Игровой сеанс завершён." :
                    self.errorText(output, fallback: "Игра завершилась с ошибкой."))
            }
            if output.contains("REBORN_ROSETTA") { self.showRosettaPrompt() }
        }
    }

    private struct UnifiedInventory: Decodable {
        struct Profile: Decodable {
            let source: String
            let id: Int64
            let username: String
            var title: String { "\(source.uppercased()) · \(username) · \(id)" }
        }

        let migrated: Bool
        let profiles: [Profile]
    }

    private func ensureUnifiedProfiles(interactive: Bool, completed: @escaping (Bool) -> Void) {
        start("Проверка локальных профилей…")
        let command = ["--root", root.path, "profile-unify"]
        invoke("prototype.py", command + ["inventory"], showProgress: true) { code, output in
            guard code == 0, let data = output.data(using: .utf8),
                  let inventory = try? JSONDecoder().decode(UnifiedInventory.self, from: data) else {
                self.finish(self.errorText(output, fallback: "Не удалось загрузить список профилей."))
                completed(false)
                return
            }
            guard !inventory.migrated && inventory.profiles.contains(where: { $0.source == "lan" }) else {
                self.finish(interactive ? "Перенос профилей не требуется." : "Окружение готово.")
                completed(true)
                return
            }
            let alert = NSAlert()
            alert.messageText = "Выберите основной профиль Offline и LAN"
            alert.informativeText = "Сохраняются его ID, коллекция, ресурсы и прогресс. Перед переносом создаются резервные копии обеих баз. Для отката старый лаунчер сможет использовать общий профиль в автономном режиме."
            let primary = NSPopUpButton(frame: NSRect(x: 0, y: 0, width: 400, height: 28), pullsDown: false)
            primary.addItems(withTitles: ["Выберите профиль…"] + inventory.profiles.map { $0.title })
            alert.accessoryView = primary
            alert.addButton(withTitle: "Продолжить")
            alert.addButton(withTitle: "Отмена").keyEquivalent = "\u{1b}"
            alert.beginSheetModal(for: self.window) { response in
                guard response == .alertFirstButtonReturn && primary.indexOfSelectedItem > 0 else {
                    self.finish("Перенос профилей отменён.")
                    completed(false)
                    return
                }
                let selected = inventory.profiles[primary.indexOfSelectedItem - 1]
                let others = inventory.profiles.filter { $0.source != selected.source }
                self.confirmUnifiedProfiles(command, selected: selected, others: others, completed: completed)
            }
        }
    }

    private func confirmUnifiedProfiles(_ command: [String], selected: UnifiedInventory.Profile,
                                        others: [UnifiedInventory.Profile], completed: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = "Основной профиль: \(selected.title)"
        alert.informativeText = "При желании выберите профиль, из которого нужно перенести совместимые колоды или историю."
        let secondary = NSPopUpButton()
        secondary.addItems(withTitles: ["Без дополнительного переноса"] + others.map { $0.title })
        let decks = NSButton(checkboxWithTitle: "Перенести доступные колоды", target: nil, action: nil)
        let history = NSButton(checkboxWithTitle: "Перенести историю матчей", target: nil, action: nil)
        let fields = NSStackView(views: [secondary, decks, history])
        fields.orientation = .vertical
        fields.alignment = .leading
        fields.frame = NSRect(x: 0, y: 0, width: 400, height: 100)
        alert.accessoryView = fields
        alert.addButton(withTitle: "Создать копии и перенести")
        alert.addButton(withTitle: "Отмена").keyEquivalent = "\u{1b}"
        alert.beginSheetModal(for: window) { response in
            guard response == .alertFirstButtonReturn else {
                self.finish("Перенос профилей отменён.")
                completed(false)
                return
            }
            var arguments = command + ["migrate", selected.source, String(selected.id)]
            if secondary.indexOfSelectedItem > 0 && (decks.state == .on || history.state == .on) {
                let profile = others[secondary.indexOfSelectedItem - 1]
                arguments += ["--secondary", profile.source, "--old-id", String(profile.id)]
                if decks.state == .on { arguments.append("--decks") }
                if history.state == .on { arguments.append("--history") }
            }
            self.start("Создание резервных копий и перенос профилей…")
            self.invoke("prototype.py", arguments, showProgress: true) { code, output in
                if code == 0, let data = output.data(using: .utf8),
                   let report = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
                   let decks = report["deck_import"] as? [String: [String]] {
                    self.finish("Профили перенесены. Пропущено колод: \(decks["skipped"]?.count ?? 0). Копии сохранены в Backups.")
                } else {
                    self.finish(self.errorText(output, fallback: "Не удалось перенести профили."))
                }
                completed(code == 0)
            }
        }
    }

    @objc private func manageProfiles() {
        guard ready && !busy && lanProcess == nil else { return }
        readProfiles { self.showProfiles($0) }
    }

    private func readProfiles(lan: Bool = false, _ completed: @escaping (LocalProfiles) -> Void) {
        start("Загрузка локальных профилей…")
        invoke("prototype.py", (lan ? ["--lan-profile"] : []) + ["--root", root.path, "profiles"], showProgress: true) { code, output in
            let decoder = JSONDecoder()
            decoder.keyDecodingStrategy = .convertFromSnakeCase
            guard code == 0, let data = output.data(using: .utf8),
                  let catalog = try? decoder.decode(LocalProfiles.self, from: data) else {
                self.finish(self.errorText(output, fallback: "Не удалось загрузить локальные профили."))
                return
            }
            self.updateName(catalog)
            completed(catalog)
        }
    }

    private func showProfiles(_ catalog: LocalProfiles, startGame: Bool = false) {
        let alert = NSAlert()
        alert.messageText = "Локальные профили"
        alert.icon = NSApp.applicationIconImage
        alert.window.appearance = NSAppearance(named: .darkAqua)
        alert.window.backgroundColor = ink
        let picker = GoldPicker(frame: NSRect(x: 0, y: 0, width: 280, height: 28), pullsDown: false)
        picker.addItems(withTitles: catalog.profiles.map { $0.username })
        if let active = catalog.profiles.firstIndex(where: { $0.id == catalog.activeId }) {
            picker.selectItem(at: active)
        }
        alert.accessoryView = picker
        let select = alert.addButton(withTitle: "Выбрать")
        select.isEnabled = !catalog.profiles.isEmpty
        alert.addButton(withTitle: "Новый профиль…")
        alert.addButton(withTitle: "Отмена").keyEquivalent = "\u{1b}"
        if !startGame { alert.addButton(withTitle: "Перенос Offline / LAN…") }
        alert.beginSheetModal(for: window) { response in
            if response == .alertFirstButtonReturn && picker.indexOfSelectedItem >= 0 {
                let profile = catalog.profiles[picker.indexOfSelectedItem]
                self.invoke("prototype.py", ["--root", self.root.path, "profiles", "--select", String(profile.id)],
                            showProgress: true) { result, details in
                    if result == 0 { self.profileName = profile.username }
                    if result == 0 && startGame { self.launchGame() }
                    else {
                        self.finish(result == 0 ? "Выбран профиль \(profile.username)." :
                                    self.errorText(details, fallback: "Не удалось выбрать профиль."))
                    }
                }
            } else if response == .alertSecondButtonReturn {
                self.newProfile(startGame: startGame)
            } else if !startGame && response.rawValue == NSApplication.ModalResponse.alertThirdButtonReturn.rawValue + 1 {
                self.ensureUnifiedProfiles(interactive: true) { _ in }
            } else {
                self.finish("Окружение готово.")
            }
        }
    }

    private func newProfile(startGame: Bool = false, first: Bool = false, lan: Bool = false,
                            registered: (() -> Void)? = nil) {
        let alert = NSAlert()
        alert.messageText = "Введите игровой никнейм"
        alert.icon = NSApp.applicationIconImage
        alert.window.appearance = NSAppearance(named: .darkAqua)
        alert.window.backgroundColor = ink
        let name = InputField(frame: NSRect(x: 0, y: 0, width: 260, height: 24))
        alert.accessoryView = name
        alert.window.initialFirstResponder = name
        alert.addButton(withTitle: "Создать профиль")
        alert.addButton(withTitle: "Отмена").keyEquivalent = "\u{1b}"
        alert.beginSheetModal(for: window) { response in
            let username: String
            switch ProfileReply(response, text: name.stringValue) {
            case .cancelled:
                self.finish("Окружение готово.")
                return
            case .invalid:
                self.finish("Введите имя профиля от 1 до 40 символов без управляющих знаков.")
                return
            case .confirmed(let value):
                username = value
            }
            self.start("Создание локального профиля…")
            let args = (lan ? ["--lan-profile"] : []) + ["--root", self.root.path, "profile-create"] + (first ? ["--first"] : []) + ["--", username]
            self.invoke("prototype.py", args, showProgress: true) { result, details in
                if result == 0 { self.profileName = username }
                if result == 0, let registered { registered() }
                else if result == 0 && startGame { self.launchGame() }
                else {
                    self.finish(result == 0 ? "Создан профиль \(username)." :
                                self.errorText(details, fallback: "Не удалось создать профиль."))
                }
                if details.contains("REBORN_ROSETTA") { self.showRosettaPrompt() }
            }
        }
    }

    private func privateIPv4(_ text: String) -> Bool {
        let chunks = text.split(separator: ".", omittingEmptySubsequences: false)
        let bytes = chunks.compactMap { part -> UInt8? in
            guard let byte = UInt8(part), String(byte) == part else { return nil }
            return byte
        }
        guard bytes.count == 4, chunks.count == 4 else { return false }
        return bytes[0] == 10 || (bytes[0] == 172 && (16...31).contains(bytes[1])) ||
            (bytes[0] == 192 && bytes[1] == 168)
    }

    private func localAddresses() -> [String] {
        var head: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&head) == 0, let head else { return [] }
        defer { freeifaddrs(head) }
        var result: Set<String> = []
        for pointer in sequence(first: head, next: { $0.pointee.ifa_next }) {
            let item = pointer.pointee
            guard item.ifa_flags & UInt32(IFF_UP) != 0, let address = item.ifa_addr,
                  address.pointee.sa_family == UInt8(AF_INET) else { continue }
            var buffer = [CChar](repeating: 0, count: Int(NI_MAXHOST))
            if getnameinfo(address, socklen_t(address.pointee.sa_len), &buffer, socklen_t(buffer.count),
                           nil, 0, NI_NUMERICHOST) == 0 {
                let text = String(cString: buffer)
                if privateIPv4(text) { result.insert(text) }
            }
        }
        return result.sorted()
    }

    private struct SyncPreview: Decodable {
        let code: String
        let stamp, name, here, there: String?
    }

    private func syncNotice(_ code: String) -> String {
        switch code {
        case "current", "acknowledged", "published", "downloaded": return "Профиль синхронизирован."
        case "restored": return "Профиль восстановлен."
        case "consent-required": return "Профиль хранится локально. Для переноса нажмите «Синхронизация»."
        case "disabled": return "Разрешите синхронизацию в разделе «Компьютеры» сервера 0.2.7."
        case "unconfirmed", "offline": return "Нет подтверждения сервера. Прогресс сохранён локально. Повторите позже."
        case "conflict", "local-changed": return "Версии различаются. Откройте «Синхронизация» перед следующей игрой."
        case "wrong-server", "diverged": return "Сервер или версия изменились. Замена заблокирована."
        case "identity-conflict", "occupied": return "Проверьте ID выбранного профиля. Замена заблокирована."
        default: return "Проверьте подключение, профиль и завершите открытие бочек."
        }
    }

    @objc private func syncProfile() {
        guard ready && !busy else { return }
        guard let uid = lanPlayer, lanConnection != nil, settings.string(forKey: "linkedPlayer") == uid else {
            status.stringValue = "Сначала подключитесь к Reborn Server."
            return
        }
        start("Сравнение профилей…")
        let command = ["--root", root.path, "profile-sync", uid]
        invoke("prototype.py", command + ["preview"], showProgress: false) { code, output in
            guard code == 0, let view = try? JSONDecoder().decode(SyncPreview.self, from: Data(output.utf8)) else {
                self.finish(self.syncNotice("invalid"))
                return
            }
            guard let stamp = view.stamp else {
                self.finish(self.syncNotice(view.code))
                return
            }
            let dialog = NSAlert()
            dialog.messageText = (view.name ?? "") + " · ID " + uid
            let here = (view.here ?? "").isEmpty ? "—" : (view.here ?? "")
            let there = (view.there ?? "").isEmpty ? "—" : (view.there ?? "")
            dialog.informativeText = "Карты / Колоды / Уровень / Опыт / Руда / Обрывки / Пыль / Бочки\n\nНа компьютере   \(here)\nНа сервере   \(there)\n\nВыберите версию для автоматической синхронизации при запуске и после игры через Reborn Server. Балансы не суммируются."
            dialog.addButton(withTitle: "Отмена").keyEquivalent = "\u{1b}"
            if view.code == "restore" {
                dialog.addButton(withTitle: "Восстановить")
            } else if view.code == "server" {
                dialog.addButton(withTitle: "Взять с сервера")
            } else {
                dialog.addButton(withTitle: "Сохранить локальную на сервере")
                if view.code == "choose" { dialog.addButton(withTitle: "Взять с сервера") }
            }
            dialog.beginSheetModal(for: self.window) { answer in
                guard answer == .alertSecondButtonReturn || answer == .alertThirdButtonReturn else {
                    self.finish("Перенос отменён.")
                    return
                }
                let action = view.code == "choose" ? (answer == .alertSecondButtonReturn ? "local" : "server") : view.code
                self.invoke("prototype.py", command + [action, stamp], showProgress: false) { result, response in
                    let reply = try? JSONDecoder().decode(SyncPreview.self, from: Data(response.utf8))
                    self.finish(self.syncNotice(result == 0 ? (reply?.code ?? "invalid") : "invalid"))
                }
            }
        }
    }

    @objc private func chooseLanMode() {
        guard ready && !busy else { return }
        let dialog = NSAlert()
        dialog.messageText = "Режим игры"
        dialog.addButton(withTitle: "Автономная игра")
        dialog.addButton(withTitle: "Создать LAN-сервер")
        dialog.addButton(withTitle: "Подключиться к LAN-серверу")
        dialog.addButton(withTitle: "Reborn Server")
        dialog.addButton(withTitle: "Отмена").keyEquivalent = "\u{1b}"
        dialog.beginSheetModal(for: window) { answer in
            switch answer {
            case .alertFirstButtonReturn:
                self.saveLinkedPlayer("")
                self.lanDesired = false
                self.stopLan()
                self.lanStatus.stringValue = "Автономная игра"
            case .alertSecondButtonReturn: self.lanForm(host: true)
            case .alertThirdButtonReturn: self.lanForm(host: false)
            case NSApplication.ModalResponse(rawValue: NSApplication.ModalResponse.alertFirstButtonReturn.rawValue + 3):
                self.linkForm()
            default: break
            }
        }
    }

    private func saveLinkedPlayer(_ player: String) {
        guard settings != nil else { return }
        settings.set(player, forKey: "linkedPlayer")
        do { try settings.save() }
        catch { status.stringValue = "Не удалось запомнить режим подключения." }
    }

    private func linkForm() {
        stopLan()
        lanDesired = false
        refresh()
        ensureUnifiedProfiles(interactive: false) { allowed in
            guard allowed else { return }
            self.readProfiles(lan: true) { catalog in
                self.finish("Окружение готово.")
                let player = catalog.profiles.first(where: { $0.id == catalog.activeId })
                let dialog = NSAlert()
                if let player = player {
                dialog.messageText = "Reborn Server · " + player.username
                dialog.informativeText = "Сервер получит никнейм, ID \(player.id), статус, фракции и итоги Friend Match. Вставьте карточку из раздела «Компьютеры» своего сервера. Для повторного входа оставьте поле пустым."
                } else if catalog.profiles.isEmpty {
                    dialog.messageText = "Восстановление профиля"
                    dialog.informativeText = "Вставьте карточку RS2 из раздела «Компьютеры → Заменить». После подтверждения прежний компьютер потеряет доступ. Затем нажмите «Синхронизация»."
                } else {
                    self.lanStatus.stringValue = "Сначала выберите локальный профиль."
                    return
                }
                let field = InputField(frame: .zero)
                field.placeholderString = player == nil ? "RS2 …" : "RS1 …"
                field.widthAnchor.constraint(equalToConstant: 270).isActive = true
                let fields = NSStackView(views: [field, PasteButton("Вставить", field: field)])
                fields.frame = NSRect(x: 0, y: 0, width: 390, height: 32)
                dialog.accessoryView = fields
                dialog.window.initialFirstResponder = field
                dialog.addButton(withTitle: "Подключить")
                dialog.addButton(withTitle: "Отмена").keyEquivalent = "\u{1b}"
                dialog.beginSheetModal(for: self.window) { response in
                    guard response == .alertFirstButtonReturn else { return }
                    let card = field.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
                    guard let player = player else {
                        let parts = card.components(separatedBy: " ")
                        guard card.range(of: #"\ARS2 [1-9][0-9]{0,18} [0-9.]{7,15} [a-f0-9]{64} [a-f0-9]{64}\z"#, options: .regularExpression) != nil,
                              parts.count == 5, Int64(parts[1]) != nil else {
                            self.lanStatus.stringValue = "Для восстановления нужна карточка RS2."
                            return
                        }
                        self.startLan(host: false, address: "", code: "RS1 " + parts.dropFirst(2).joined(separator: " "),
                                      replaceTrust: false, player: parts[1], linkedName: "Restore")
                        return
                    }
                    guard card.isEmpty || card.range(of: #"\ARS1 [0-9.]{7,15} [a-f0-9]{64} [a-f0-9]{64}\z"#,
                                                     options: .regularExpression) != nil else {
                        self.lanStatus.stringValue = "Проверьте карточку Reborn Server."
                        return
                    }
                    self.startLan(host: false, address: "", code: card, replaceTrust: false,
                                  player: String(player.id), linkedName: player.username)
                }
            }
        }
    }

    private func lanForm(host: Bool) {
        let addresses = host ? localAddresses() : []
        if host && addresses.isEmpty {
            lanStatus.stringValue = "Локальный IPv4 не найден."
            return
        }
        let dialog = NSAlert()
        dialog.messageText = host ? "Создать LAN-сервер" : "Подключиться к LAN-серверу"
        let interfaces = NSPopUpButton()
        interfaces.addItems(withTitles: addresses)
        let address = InputField(frame: .zero)
        address.stringValue = settings.string(forKey: "lastLanAddress") ?? ""
        address.placeholderString = "IPv4 хоста"
        let invite = InputField(frame: .zero)
        invite.placeholderString = host ? "Код из 6–12 символов или пустое поле" : "Короткий код или длинное приглашение"
        let retry = NSButton(checkboxWithTitle: "Подтвердить сервер заново", target: nil, action: nil)
        let generate = NSButton(title: "Сгенерировать", target: invite, action: #selector(InputField.generatePairingCode))
        let fields = NSStackView(views: host ? [interfaces, NSStackView(views: [invite, generate])] : [
            NSStackView(views: [address, PasteButton("Вставить IP", field: address)]),
            NSStackView(views: [invite, PasteButton("Вставить приглашение", field: invite)]), retry
        ])
        fields.orientation = .vertical
        fields.alignment = .leading
        fields.frame = NSRect(x: 0, y: 0, width: 410, height: host ? 64 : 105)
        address.widthAnchor.constraint(equalToConstant: 225).isActive = true
        invite.widthAnchor.constraint(equalToConstant: 225).isActive = true
        dialog.accessoryView = fields
        dialog.window.initialFirstResponder = host ? invite : address
        dialog.addButton(withTitle: "Продолжить")
        dialog.addButton(withTitle: "Отмена").keyEquivalent = "\u{1b}"
        dialog.beginSheetModal(for: window) { response in
            guard response == .alertFirstButtonReturn else { return }
            let ip = host ? interfaces.titleOfSelectedItem ?? "" : address.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
            let code = invite.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
            let short = code.range(of: #"\A[A-Za-z0-9]{6,12}\z"#, options: .regularExpression) != nil
            let long = code.range(of: #"\AR1-[0-9a-f]{64}-[0-9a-f]{32}\z"#, options: .regularExpression) != nil
            guard self.privateIPv4(ip), host ? (code.isEmpty || short) : (short || long) else {
                self.lanStatus.stringValue = "Проверьте IPv4 и код. Короткий код содержит 6–12 латинских букв или цифр."
                return
            }
            self.saveLinkedPlayer("")
            self.stopLan()
            self.lanDesired = true
            self.prepareLanProfile(host: host, address: ip, code: code, replaceTrust: retry.state == .on, create: true)
        }
    }

    private func confirmServerCard() {
        let dialog = NSAlert()
        dialog.messageText = "Подтвердите сервер"
        dialog.informativeText = "Вставьте карточку, полученную от хоста через доверенный канал."
        let field = InputField(frame: .zero)
        field.widthAnchor.constraint(equalToConstant: 290).isActive = true
        let fields = NSStackView(views: [field, PasteButton("Вставить", field: field)])
        fields.frame = NSRect(x: 0, y: 0, width: 385, height: 32)
        dialog.accessoryView = fields
        dialog.window.initialFirstResponder = field
        dialog.addButton(withTitle: "Сверить и подключиться")
        dialog.addButton(withTitle: "Отмена").keyEquivalent = "\u{1b}"
        guard let process = lanProcess else { return }
        lanSheet = dialog.window
        dialog.beginSheetModal(for: window) { response in
            guard self.lanProcess === process else { return }
            self.lanSheet = nil
            let card = field.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
            if response == .alertFirstButtonReturn && !card.isEmpty {
                self.replyLan(["command": "trust", "card": card],
                              status: "Ожидание подтверждения хоста…", timeout: 195)
            } else {
                self.stopLan()
                self.lanStatus.stringValue = "Подключение отменено."
            }
        }
    }

    private func prepareLanProfile(host: Bool, address: String, code: String, replaceTrust: Bool, create: Bool) {
        ensureUnifiedProfiles(interactive: false) { allowed in
            guard allowed else {
                self.lanDesired = false
                self.lanStatus.stringValue = "Автономная игра"
                self.refresh()
                return
            }
            self.readLanProfile(host: host, address: address, code: code, replaceTrust: replaceTrust, create: create)
        }
    }

    private func readLanProfile(host: Bool, address: String, code: String, replaceTrust: Bool, create: Bool) {
        readProfiles(lan: true) { catalog in
            if let uid = catalog.activeId {
                self.finish("Окружение готово.")
                self.startLan(host: host, address: address, code: code, replaceTrust: replaceTrust, player: String(uid))
            } else if catalog.profiles.isEmpty && create {
                self.newProfile(first: true, lan: true) {
                    self.readLanProfile(host: host, address: address, code: code, replaceTrust: replaceTrust, create: false)
                }
            } else {
                self.finish("LAN-профиль недоступен.")
            }
        }
    }

    private func startLan(host: Bool, address: String, code: String, replaceTrust: Bool, player: String, linkedName: String? = nil) {
        let process = Process()
        process.executableURL = python
        process.arguments = ["-E", "-s", "-B", "-u", mac.appendingPathComponent("lan/launcher_service.py").path,
            "--source", root.appendingPathComponent("Runtime/macOS/gwent-ai").path,
            "--database", root.appendingPathComponent("Profiles/LAN/Matches.sqlite3").path,
            "--cache", root.appendingPathComponent("Cache/Sessions").path,
            "--state", root.appendingPathComponent("Settings/LAN").path,
            "--diagnostics", root.appendingPathComponent("Logs/macOS/lan-service.log").path]
        process.environment = ["PATH": "/usr/bin:/bin:/usr/sbin:/sbin"]
        let input = Pipe()
        let output = Pipe()
        let diagnostics = Pipe()
        process.standardInput = input
        process.standardOutput = output
        process.standardError = diagnostics
        _ = fcntl(input.fileHandleForWriting.fileDescriptor, F_SETNOSIGPIPE, 1)
        do {
            try process.run()
        } catch {
            recordLan("launch_failed", number: (error as NSError).code)
            lanStatus.stringValue = "Служба LAN не запустилась. См. журнал LAN."
            return
        }
        lanProcess = process
        lanDesired = true
        lanPlayer = player
        lanInput = input.fileHandleForWriting
        lanAddress = address
        lanGuest = !host
        lanEndedMessage = nil
        let saved = root.appendingPathComponent("Settings/LAN/Trusted").appendingPathComponent(address)
        let waitsForHost = !host && (code.hasPrefix("R1-") ||
            (!replaceTrust && FileManager.default.fileExists(atPath: saved.path)))
        lanStatus.stringValue = waitsForHost ? "Ожидание подтверждения хоста…" : "Подключение LAN…"
        armLanDeadline(waitsForHost ? 195 : 20)
        recordLan(host ? "host_started" : "join_started")
        refresh()
        watchLan(process, output: output, diagnostics: diagnostics)
        do {
            try sendLan(["command": linkedName != nil ? "linked" : (host ? "host" : "join"), "nickname": linkedName ?? "",
                         "address": address, "invitation": code,
                         "code": host ? code : "", "replace_trust": replaceTrust, "player": player])
        } catch {
            failLan("Не удалось передать запрос службе LAN. Повторите подключение.", reason: "stdin_failed")
        }
    }

    private func watchLan(_ process: Process, output: Pipe, diagnostics: Pipe) {
        let readers = DispatchGroup()
        DispatchQueue.global(qos: .utility).async(group: readers) {
            var pending = Data()
            let failure = consumeLanPipe(output) { chunk in
                pending.append(chunk)
                while let newline = pending.firstIndex(of: 10) {
                    let line = Data(pending[..<newline])
                    pending.removeSubrange(...newline)
                    DispatchQueue.main.async {
                        guard self.lanProcess === process else { return }
                        self.lanEvent(line)
                    }
                }
                return pending.count <= 4096
            }
            if failure != nil || !pending.isEmpty {
                DispatchQueue.main.async {
                    guard self.lanProcess === process else { return }
                    self.failLan("Нарушен обмен данными со службой LAN. Повторите подключение.", reason: "stdout_failed")
                }
            }
        }
        DispatchQueue.global(qos: .utility).async(group: readers) {
            var tail = Data()
            var kinds = Set<LanDiagnostic>()
            var received = false
            let failure = consumeLanPipe(diagnostics) { chunk in
                received = true
                tail.append(chunk)
                let sample = String(decoding: tail, as: UTF8.self)
                for kind in LanDiagnostic.allCases where sample.contains(kind.rawValue) { kinds.insert(kind) }
                tail = Data(tail.suffix(128))
                return true
            }
            let labels = kinds.map(\.rawValue).sorted()
            let hasDiagnostics = received
            DispatchQueue.main.async {
                guard self.lanProcess === process else { return }
                if let failure { self.recordLan("stderr_read_failed", number: Int(failure)) }
                if hasDiagnostics {
                    self.recordLan("stderr " + (labels.isEmpty ? "unclassified" : labels.joined(separator: ",")))
                }
            }
        }
        readers.notify(queue: .main) {
            guard self.lanProcess === process else { return }
            if process.isRunning { self.recordLan("pipes_closed") }
            else { self.recordLan("service_exit", number: Int(process.terminationStatus)) }
            let message = self.lanEndedMessage ?? (self.lanConnection == nil
                ? "Служба LAN завершилась до подключения. См. журнал LAN."
                : "LAN-сеанс завершён.")
            self.lanDesired = false
            self.stopLan()
            self.lanStatus.stringValue = message
        }
    }

    private func recordLan(_ label: String, number: Int? = nil) {
        // Only fixed stage names, allowlisted exception categories and numeric exit statuses.
        let line = ISO8601DateFormatter().string(from: Date()) + " " + label +
            (number.map { " \($0)" } ?? "") + "\n"
        let path = root.appendingPathComponent("Logs/macOS/lan-launcher.log").path
        let descriptor = Darwin.open(path, O_WRONLY | O_APPEND | O_CREAT | O_NOFOLLOW | O_NONBLOCK, 0o600)
        guard descriptor >= 0 else { return }
        defer { Darwin.close(descriptor) }
        var entry = stat()
        guard fstat(descriptor, &entry) == 0, entry.st_mode & mode_t(S_IFMT) == mode_t(S_IFREG), entry.st_size < 65536 else { return }
        Data(line.utf8).withUnsafeBytes { bytes in
            _ = Darwin.write(descriptor, bytes.baseAddress, bytes.count)
        }
    }

    private func armLanDeadline(_ seconds: TimeInterval) {
        lanDeadline?.cancel()
        let task = DispatchWorkItem { [weak self] in
            self?.failLan("Служба LAN не ответила вовремя. Проверьте адрес хоста и повторите подключение.", reason: "timeout")
        }
        lanDeadline = task
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds, execute: task)
    }

    private func failLan(_ message: String, reason: String) {
        recordLan(reason)
        stopLan()
        lanStatus.stringValue = message
    }

    private func replyLan(_ value: [String: Any], status: String, timeout: TimeInterval) {
        do {
            try sendLan(value)
            lanStatus.stringValue = status
            armLanDeadline(timeout)
        } catch {
            failLan("Связь со службой LAN потеряна. Повторите подключение.", reason: "stdin_failed")
        }
    }

    private func sendLan(_ value: [String: Any]) throws {
        guard let lanInput else { throw CocoaError(.fileWriteUnknown) }
        var data = try JSONSerialization.data(withJSONObject: value)
        data.append(10)
        try lanInput.write(contentsOf: data)
    }

    private func lanEvent(_ data: Data) {
        guard let value = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let event = value["event"] as? String else { return }
        switch event {
        case "approval":
            armLanDeadline(195)
            lanStatus.stringValue = "Подтвердите в «Компьютеры» · " + (value["fingerprint"] as? String ?? "")
        case "link_failed":
            lanEndedMessage = "Проверьте карточку, выбранный профиль и доступ к серверу."
        case "link_state":
            switch value["state"] as? String {
            case "connected": lanStatus.stringValue = "Reborn Server · второй игрок подключён"
            case "waiting": lanStatus.stringValue = "Reborn Server · ожидание второго игрока"
            case "revoked": lanEndedMessage = "Доступ к Reborn Server отозван."
            case "pin": lanEndedMessage = "Сертификат Reborn Server изменился."
            default: lanStatus.stringValue = "Reborn Server · повтор подключения…"
            }
        case "invitation":
            recordLan("invitation")
            armLanDeadline(190)
            lanCode = value["code"] as? String ?? ""
            lanCard = value["card"] as? String ?? ""
            lanStatus.stringValue = "Код действует 3 минуты. Для первого подключения передайте карточку сервера."
        case "trust_required":
            recordLan("trust_required")
            armLanDeadline(190)
            confirmServerCard()
        case "expired", "attempts_exhausted":
            lanEndedMessage = "Код аннулирован. Создайте новый LAN-сеанс."
        case "error" where value["reason"] as? String == "certificate_mismatch":
            recordLan("certificate_mismatch")
            lanEndedMessage = "Сертификат изменился. Получите карточку у хоста и подтвердите сервер заново."
        case "error":
            let known = value["reason"] as? String
            if known == "pairing_refused" {
                recordLan("pairing_refused")
                lanEndedMessage = "Хост отклонил запрос либо код неверен или истёк."
            } else {
                let allowed = ["OSError", "PermissionError", "FileNotFoundError", "TimeoutError", "ValueError",
                               "InvalidStatusCode", "SSLCertVerificationError", "ConnectionRefusedError"]
                recordLan("service_error " + (allowed.first { $0 == known } ?? "unclassified"))
                lanEndedMessage = "Не удалось подключиться к LAN. Проверьте адрес, код и журнал LAN."
            }
        case "rejected":
            lanEndedMessage = "Подключение отклонено."
        case "disconnected":
            lanEndedMessage = "Связь со службой LAN потеряна. Повторите подключение."
        case "confirm_guest":
            recordLan("confirm_guest")
            guard let process = lanProcess, let request = value["request_id"] as? String else { return }
            let dialog = NSAlert()
            dialog.messageText = "Разрешить подключение гостя с кодом приглашения?"
            dialog.addButton(withTitle: "Разрешить")
            dialog.addButton(withTitle: "Отклонить").keyEquivalent = "\u{1b}"
            lanSheet = dialog.window
            dialog.beginSheetModal(for: window) { answer in
                guard self.lanProcess === process else { return }
                self.lanSheet = nil
                let accepted = answer == .alertFirstButtonReturn
                self.replyLan(["command": "decision", "request_id": request, "accept": accepted],
                              status: accepted ? "Подключение подтверждено…" : "Подключение отклонено.",
                              timeout: 20)
            }
        case "ready":
            guard let port = value["port"] as? Int, (1...65535).contains(port),
                  let token = value["token"] as? String, token.utf8.count == 64 else { return }
            lanDeadline?.cancel()
            lanDeadline = nil
            recordLan("ready")
            lanConnection = ["REBORN_LAN_HTTP": String(port), "REBORN_LAN_LOCAL_TOKEN": token,
                             "REBORN_LAN_PROFILE_ID": lanPlayer ?? ""]
            lanCode = ""
            if value["linked"] as? Bool == true {
                saveLinkedPlayer(lanPlayer ?? "")
            } else if lanGuest {
                var defaults = settings!
                defaults.set(lanAddress, forKey: "lastLanAddress")
                if (try? defaults.save()) != nil { settings = defaults }
            }
        case "reconnecting":
            lanStatus.stringValue = "Восстановление связи LAN…"
        case "presence":
            lanStatus.stringValue = value["connected"] as? Bool == true
                ? "LAN · второй игрок подключён" : "LAN · ожидание второго игрока"
        default: break
        }
        refresh()
    }

    private func stopLan() {
        let process = lanProcess
        lanProcess = nil
        lanDeadline?.cancel()
        lanDeadline = nil
        if let sheet = lanSheet, window.attachedSheet === sheet {
            window.endSheet(sheet, returnCode: .abort)
        }
        lanSheet = nil
        lanConnection = nil
        lanPlayer = nil
        lanCode = ""
        lanCard = ""
        lanAddress = ""
        try? lanInput?.close()
        lanInput = nil
        if let process {
            DispatchQueue.global(qos: .utility).asyncAfter(deadline: .now() + 6) {
                if process.isRunning { process.terminate() }
            }
        }
        if settings != nil { refresh() }
    }

    fileprivate static func verifyLan(role: String, card: String?) {
        func require(_ condition: Bool, _ label: String) {
            if !condition {
                FileHandle.standardError.write(Data(("Swift LAN check failed: " + label + "\n").utf8))
                exit(1)
            }
        }
        func wait(_ label: String, seconds: TimeInterval = 10, for condition: () -> Bool) {
            let end = Date().addingTimeInterval(seconds)
            while !condition(), Date() < end {
                RunLoop.current.run(until: Date().addingTimeInterval(0.025))
            }
            require(condition(), label)
        }
        func inputField(in view: NSView) -> InputField? {
            (view as? InputField) ?? view.subviews.lazy.compactMap { inputField(in: $0) }.first
        }
        let app = NSApplication.shared
        app.setActivationPolicy(.regular)
        installMainMenu(app)
        app.finishLaunching()
        let launcher = Launcher()
        // The native probe bypasses the normal profile dialog and launch lock.
        // Never allow it to use a player installation.
        let environment = ProcessInfo.processInfo.environment
        guard environment["CI"] == "true", let temporary = environment["RUNNER_TEMP"],
              launcher.root.path.hasPrefix(URL(fileURLWithPath: temporary).resolvingSymlinksInPath().path + "/")
        else { exit(2) }
        launcher.ready = true
        launcher.settings = try! LauncherSettings(launcher.root.appendingPathComponent("Settings/Launcher.json"))
        launcher.layout()
        launcher.finish("Проверка интерфейса")
        let fixture = URL(fileURLWithPath: temporary).appendingPathComponent("Tavern.png")
        let originalSize = launcher.window.contentView!.bounds.size
        for (width, height) in [(750,500), (1280,550), (800,850), (1420,946), (960,640)] {
            launcher.tavern.setFrameSize(NSSize(width: CGFloat(width), height: CGFloat(height)))
            launcher.tavern.layoutSubtreeIfNeeded()
            require(launcher.tavern.buttons.allSatisfy { launcher.tavern.bounds.contains($0.frame) && $0.action != nil && $0.frame.height > 25 }, "Tavern layout")
        }
        if role == "host" {
            let view = launcher.tavern
            view.alphaValue = 1
            guard let bitmap = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { exit(1) }
            view.cacheDisplay(in: view.bounds, to: bitmap)
            try! bitmap.representation(using: .png, properties: [:])!.write(to: fixture)
            let json = try! Data(contentsOf: launcher.mac.appendingPathComponent("tavern.json"))
            var sample = try! JSONSerialization.jsonObject(with: json) as! [String:Any]
            sample["details"] = [String:String]()
            let catalog = try! JSONDecoder().decode(TavernCatalog.self, from: JSONSerialization.data(withJSONObject: sample))
            let browser = DeckBrowser(catalog) { _,_ in exit(1) }
            let gallery = DeckGalleryWindow(browser, size: NSSize(width: 960, height: 640))
            for (w,h) in [(720,500), (1100,530), (800,850), (1152,728)] {
                gallery.setContentSize(NSSize(width: CGFloat(w), height: CGFloat(h)))
                browser.layoutSubtreeIfNeeded()
                require(browser.verifySelection(), "Pin, filters and layout")
                require(browser.verifyLongCard(), "Card text and frame fit")
            }
            require(browser.verifySelection(), "Restore initial selection")
            guard let preview = browser.bitmapImageRepForCachingDisplay(in: browser.bounds) else { exit(1) }
            browser.cacheDisplay(in: browser.bounds, to: preview)
            try! preview.representation(using: .png, properties: [:])!.write(to:
                fixture.deletingLastPathComponent().appendingPathComponent("Deck.png"))
            gallery.close()
        }
        launcher.tavern.setFrameSize(originalSize)
        launcher.showSettings()
        launcher.home()
        require(launcher.window.contentView === launcher.tavern, "Tavern navigation")
        launcher.lanDesired = true
        launcher.refresh()
        require(!launcher.tavern.buttons[1].isEnabled, "Play must wait for LAN")
        defer { launcher.stopLan() }

        let address = environment["REBORN_CI_LAN_ADDRESS"] ?? "127.0.0.1"
        let code = "FA82XK9M" // Only used by the local CI fixture.
        if role == "host" {
            launcher.startLan(host: true, address: address, code: code, replaceTrust: false, player: "1000000000101")
            wait("host card while service remains open") {
                !launcher.lanCard.isEmpty && !launcher.copyLanTrustButton.isHidden
            }
            require(launcher.lanProcess?.isRunning == true, "host service still running")
            let publication = try! JSONSerialization.data(withJSONObject: ["card": launcher.lanCard])
            FileHandle.standardOutput.write(publication + Data([10]))
            wait("host confirmation sheet") { launcher.lanSheet != nil && launcher.window.attachedSheet === launcher.lanSheet }
            launcher.window.endSheet(launcher.lanSheet!, returnCode: .alertFirstButtonReturn)
        } else if role == "join", let card {
            func join(using certificate: String) {
                launcher.startLan(host: false, address: address, code: code, replaceTrust: true, player: "1000000000102")
                wait("guest trust sheet while service remains open") {
                    launcher.lanSheet != nil && launcher.window.attachedSheet === launcher.lanSheet
                }
                require(launcher.lanProcess?.isRunning == true, "guest service still running")
                guard let content = launcher.lanSheet?.contentView, let field = inputField(in: content) else {
                    require(false, "certificate field missing")
                    return
                }
                field.window?.endEditing(for: field)
                field.stringValue = certificate
                launcher.window.endSheet(launcher.lanSheet!, returnCode: .alertFirstButtonReturn)
            }
            join(using: String(card.dropLast(64)) + String(repeating: "0", count: 64))
            wait("wrong fingerprint reported and service stopped") {
                launcher.lanProcess == nil && launcher.lanStatus.stringValue.contains("Сертификат изменился")
            }
            join(using: card)
        } else if role == "failure" {
            let process = Process()
            process.executableURL = launcher.python
            process.arguments = ["-u", "-c",
                "import sys; sys.stderr.write('PermissionError UNIQUE_PRIVATE_TEST_DATA\\n')"]
            let output = Pipe()
            let diagnostics = Pipe()
            process.standardOutput = output
            process.standardError = diagnostics
            try! process.run()
            launcher.lanProcess = process
            launcher.watchLan(process, output: output, diagnostics: diagnostics)
            wait("early process exit reported") {
                launcher.lanProcess == nil && launcher.lanStatus.stringValue.contains("до подключения")
            }
            launcher.armLanDeadline(0.1)
            wait("no-response watchdog") { launcher.lanStatus.stringValue.contains("не ответила") }
            let file = launcher.root.appendingPathComponent("Logs/macOS/lan-launcher.log")
            let journal = try! String(contentsOf: file, encoding: .utf8)
            require(journal.contains("stderr PermissionError") && journal.contains("timeout"), "safe diagnostics")
            require(!journal.contains("UNIQUE_PRIVATE_TEST_DATA"), "raw stderr was recorded")
            print("PASS: early service failure, sanitized stderr and no-response timeout.")
            return
        } else {
            require(false, "unknown CI role")
            return
        }
        wait("connection and peer presence", seconds: 15) {
            launcher.lanConnection != nil && launcher.lanStatus.stringValue == "LAN · второй игрок подключён"
        }
        if environment["REBORN_CI_LAN_ADDRESS"] != nil {
            FileHandle.standardOutput.write(Data("{\"phase\":\"ready\"}\n".utf8))
            let process = launcher.lanProcess
            let connected = launcher.lanConnection
            let deadline = ProcessInfo.processInfo.systemUptime + 120
            var recovering = false
            while ProcessInfo.processInfo.systemUptime < deadline {
                require(launcher.lanProcess === process && launcher.lanConnection == connected &&
                        process?.isRunning == true, "LAN service or local bridge changed during idle session")
                recovering = recovering || launcher.lanStatus.stringValue == "Восстановление связи LAN…"
                RunLoop.current.run(until: Date().addingTimeInterval(0.1))
            }
            require(launcher.lanStatus.stringValue == "LAN · второй игрок подключён", "peer lost after idle session")
            if role == "join" { require(recovering, "temporary transport failure was not observed") }
            print("PASS: packaged Swift LAN \(role), 120s on private IPv4 with the same live bridge.")
        } else {
            print("PASS: packaged Swift LAN \(role), AppKit presentation, TLS connection and peer presence.")
        }
    }

    @objc private func copyLanAddress() { copyLanText(lanAddress) }
    @objc private func copyLanCode() { copyLanText(lanCode) }
    @objc private func copyLanTrust() { copyLanText(lanCard) }

    private func copyLanText(_ text: String) {
        guard !text.isEmpty else { return }
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(text, forType: .string)
    }

    private var diagnosticFolder: URL {
        root.appendingPathComponent("Cache/DiagnosticExports", isDirectory: true)
    }

    @objc private func exportLogs() {
        guard !exportingLogs else { return }
        exportingLogs = true
        refresh()
        invoke("prototype.py", ["--root", root.path, "export",
                                "--version", String(installedTag.dropFirst(5))], showProgress: false) { code, _ in
            self.exportingLogs = false
            self.refresh()
            if code == 0 {
                NSWorkspace.shared.open(self.diagnosticFolder)
                if !self.busy { self.status.stringValue = "Диагностический архив сохранён." }
            } else {
                let alert = NSAlert()
                alert.messageText = "Не удалось собрать журналы."
                alert.informativeText = "Проверьте доступ к папке Cache/DiagnosticExports."
                alert.beginSheetModal(for: self.window)
            }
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

    private func updateArgs(_ command: String) -> [String] {
        ["--root", root.path, "--tag", installedTag] +
            (settings.object(forKey: "receiveTestBuilds") as? Bool == true ? ["--test-builds"] : []) + [command]
    }

    @objc private func saveUpdatePreference() {
        settings.set(receiveTests.state == .on, forKey: "receiveTestBuilds")
        do { try settings.save() }
        catch { status.stringValue = "Не удалось сохранить настройки обновления." }
    }

    @objc private func checkUpdates() { checkForUpdates(silent: false) }

    private func checkForUpdates(silent: Bool) {
        guard !busy else { return }
        if !silent { start("Проверка обновлений…") }
        invoke("app/portable_updates.py", updateArgs("check"), showProgress: !silent) { code, output in
            if silent && self.busy { return }
            guard code == 0,
                  let line = output.split(separator: "\n").first(where: { $0.hasPrefix("REBORN_UPDATE=") }) else {
                if !silent { self.finish(self.errorText(output, fallback: "Проверка обновлений не удалась.")) }
                return
            }
            let tag = String(line.dropFirst("REBORN_UPDATE=".count))
            if !tag.isEmpty || !silent {
                self.finish(tag.isEmpty ? "Обновлений для этой установки нет." : "Найдена версия " + tag)
            }
            if !tag.isEmpty {
                self.confirm("Установить " + tag + "?", text: "Обновление будет загружено из GitHub Releases.") {
                    self.changeVersion("install", [tag])
                }
            }
        }
    }

    @objc private func rollbackUpdate() {
        confirm("Вернуть предыдущую версию?", text: "Профили, настройки и история сохранятся.") {
            self.changeVersion("rollback", [])
        }
    }

    private func changeVersion(_ command: String, _ arguments: [String]) {
        start("Проверка и переключение версии…")
        invoke("app/portable_updates.py", updateArgs(command) + arguments, showProgress: true) { code, output in
            if code == 0 { self.restartLauncher() }
            else { self.finish(self.errorText(output, fallback: "Не удалось переключить версию.")) }
        }
    }

    private func restartLauncher() {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/bin/sh")
        process.arguments = ["-c", "sleep 1; exec /usr/bin/open -n \"$1\"", "reborn-restart", Bundle.main.bundleURL.path]
        do {
            try process.run()
            busy = false
            NSApp.terminate(nil)
        } catch { finish("Закройте приложение и откройте его снова через Finder.") }
    }

    private var migrationAvailable: Bool {
        FileManager.default.fileExists(atPath: legacy.path) &&
            settings.string(forKey: "legacyDecision") != "imported"
    }

    private func showLegacyChoice() {
        guard migrationAvailable, settings.string(forKey: "legacyDecision") == nil else { return }
        let alert = NSAlert()
        alert.messageText = "Обнаружена прежняя установка"
        alert.informativeText = "Можно продолжить с новой установкой или перенести прежние профили."
        alert.addButton(withTitle: "Продолжить с новой установкой")
        alert.addButton(withTitle: "Импортировать профили…")
        alert.beginSheetModal(for: window) { response in
            if response == .alertFirstButtonReturn {
                self.settings.set("separate", forKey: "legacyDecision")
                do { try self.settings.save() }
                catch { self.status.stringValue = "Не удалось сохранить выбор." }
                self.checkForUpdates(silent: true)
            } else if response == .alertSecondButtonReturn { self.confirmMigration() }
        }
    }

    @objc private func confirmMigration() {
        confirm("Перенести прежние профили?", text: "Закройте прежнюю игру и лаунчер. Архив старой установки сохранится, а его прежний путь будет заблокирован для записи.") {
            self.start("Создание и проверка снимка профилей…")
            let domain = UserDefaults.standard.persistentDomain(forName: "com.chartedkey.gwent-reborn") ?? [:]
            let allowed = ["language", "tier", "workerMode", "workers", "graphics", "speed", "pace",
                           "display", "desktop", "windowSize", "windowWidth", "receiveTestBuilds"]
            let settings = domain.filter { allowed.contains($0.key) && ($0.value is String || $0.value is NSNumber) }
            let json = (try? JSONSerialization.data(withJSONObject: settings)).flatMap {
                String(data: $0, encoding: .utf8)
            } ?? "{}"
            self.invoke("app/migration.py", ["--root", self.root.path, json], showProgress: true) { code, output in
                if code == 0 { self.restartLauncher() }
                else { self.finish(self.errorText(output, fallback: "Перенос профилей остановлен.")) }
            }
        }
    }

    @objc private func openGameFolder() {
        NSWorkspace.shared.open(root)
    }

    @objc private func showStorage() {
        let menu = NSMenu()
        let actions: [(String, Selector)] = [
            ("Проверить комплектность", #selector(checkDependencies)),
            ("Скачать недостающие файлы", #selector(downloadDependencies)),
            ("Импортировать зависимости…", #selector(importDependencies)),
            ("Экспортировать зависимости…", #selector(exportDependencies)),
            ("Открыть папку зависимостей", #selector(openDependencies))
        ]
        for (title, action) in actions {
            menu.addItem(withTitle: title, action: action, keyEquivalent: "").target = self
        }
        let voice = NSMenu(title: "Пилот озвучки")
        for (index, label) in ["Disabled · Оригинальная", "EN WEM", "RU PCM"].enumerated() {
            let item = voice.addItem(withTitle: label, action: #selector(saveVoiceMode(_:)), keyEquivalent: "")
            item.target = self
            item.tag = index
            item.state = index == GameOptions.index("voicePilot", in: GameOptions.voices, defaults: settings) ? .on : .off
        }
        voice.addItem(.separator())
        voice.addItem(withTitle: "Импортировать частный ZIP…", action: #selector(importVoice), keyEquivalent: "").target = self
        let voiceItem = NSMenuItem(title: voice.title, action: nil, keyEquivalent: "")
        voiceItem.submenu = voice
        menu.addItem(voiceItem)
        menu.addItem(.separator())
        let maintenance: [(String, Selector)] = [
            ("Создать резервную копию…", #selector(createBackup)),
            ("Восстановить резервную копию…", #selector(restoreBackup)),
            ("Найти и очистить старые установки…", #selector(findOldInstallations)),
            ("Вернуть из карантина…", #selector(restoreQuarantine))
        ]
        for (title, action) in maintenance {
            menu.addItem(withTitle: title, action: action, keyEquivalent: "").target = self
        }
        menu.popUp(positioning: nil, at: NSPoint(x: 0, y: dependencies.bounds.height), in: dependencies)
    }

    @objc private func saveVoiceMode(_ item: NSMenuItem) {
        guard !busy, GameOptions.voices.indices.contains(item.tag) else { return }
        var updated = settings!
        updated.set(GameOptions.voices[item.tag], forKey: "voicePilot")
        do {
            try updated.save()
            settings = updated
            status.stringValue = "Режим озвучки применяется в следующем автономном сеансе."
        } catch { status.stringValue = "Не удалось сохранить режим Voice C.1. " + error.localizedDescription }
    }

    @objc private func importVoice() {
        guard !busy else { return }
        let picker = NSOpenPanel()
        picker.title = "Выберите частный ZIP Voice C.1"
        picker.allowedContentTypes = [.zip]
        picker.canChooseDirectories = false
        picker.allowsMultipleSelection = false
        picker.beginSheetModal(for: window) { response in
            guard response == .OK, let url = picker.url, !self.busy else { return }
            self.start("Проверка частного пакета Voice C.1…")
            self.invoke("prototype.py", ["--root", self.root.path, "voice-import", url.path], showProgress: true) { code, output in
                self.finish(code == 0 ? "Частный пакет Voice C.1 проверен и сохранён." :
                    self.errorText(output, fallback: "Не удалось импортировать частный пакет Voice C.1."))
            }
        }
    }

    @objc private func checkDependencies() { dependencyAction("check") }
    @objc private func downloadDependencies() { dependencyAction("download") }
    @objc private func openDependencies() {
        NSWorkspace.shared.open(root.appendingPathComponent("Dependencies"))
    }

    @objc private func importDependencies() { selectDependencyPath(exporting: false) }
    @objc private func exportDependencies() { selectDependencyPath(exporting: true) }

    private func selectDependencyPath(exporting: Bool) {
        let picker = NSOpenPanel()
        picker.title = exporting ? "Выберите место для папки личного архива" : "Выберите файл или папку с архивами"
        picker.canChooseFiles = !exporting
        picker.canChooseDirectories = true
        picker.allowsMultipleSelection = false
        picker.beginSheetModal(for: window) { [weak self] result in
            guard let self, result == .OK, var url = picker.url else { return }
            if exporting && url.lastPathComponent != "GWENT Reborn Archive" {
                url.appendPathComponent("GWENT Reborn Archive")
            }
            self.dependencyAction(exporting ? "export" : "import", path: url.path)
        }
    }

    private func dependencyAction(_ action: String, path: String? = nil) {
        start("Проверка локальных архивов…")
        let log = root.appendingPathComponent("Logs/macOS/dependencies.log")
        var arguments = ["--registry", mac.appendingPathComponent("preservation-registry.json").path,
                         "--platform", "macos", "--root", root.path, "--log", log.path, action]
        if let path { arguments.append(path) }
        invoke("dependency_archive.py", arguments, showProgress: true) { code, _ in
            self.finish(code == 0 ? "Операция завершена. Отчёт в Logs/macOS/dependencies.log." :
                "Есть недостающие или повреждённые файлы. См. Logs/macOS/dependencies.log.")
        }
    }

    private var pendingMaintenance: Bool {
        FileManager.default.fileExists(atPath: root.appendingPathComponent("Backups/Transactions/StorageE/pending.json").path)
    }

    private func maintenanceArgs(_ action: String, _ path: String? = nil) -> [String] {
        ["--platform", "macos", "--root", root.path, action] + (path.map { [$0] } ?? [])
    }

    private func maintenance(_ action: String, _ path: String? = nil,
                             then: @escaping (String) -> Void) {
        start("Проверка данных хранилища…")
        invoke("storage_maintenance.py", maintenanceArgs(action, path), showProgress: true) { code, output in
            if code != 0 {
                if self.pendingMaintenance {
                    self.abortLaunch(self.errorText(output, fallback: "Перезапустите лаунчер для восстановления данных."))
                    return
                }
                self.finish(self.errorText(output, fallback: "Операция хранилища не выполнена."))
                return
            }
            self.finish("Операция хранилища завершена.")
            then(output)
        }
    }

    @objc private func createBackup() {
        let picker = NSSavePanel()
        picker.nameFieldStringValue = "GWENT-Reborn-Backup.zip"
        picker.beginSheetModal(for: window) { answer in
            if answer == .OK, let url = picker.url {
                self.maintenance("backup", url.path) { _ in
                    self.finish("Резервная копия проверена и сохранена.")
                }
            }
        }
    }

    @objc private func restoreBackup() {
        let picker = NSOpenPanel()
        picker.canChooseFiles = true
        picker.canChooseDirectories = false
        picker.beginSheetModal(for: window) { answer in
            guard answer == .OK, let url = picker.url else { return }
            self.confirm("Восстановить резервную копию?",
                         text: "Данные из ZIP заменят текущий прогресс. Перед заменой текущие данные будут сохранены в Backups.") {
                self.maintenance("restore", url.path) { output in
                    let alert = NSAlert()
                    alert.messageText = "Данные восстановлены"
                    alert.informativeText = output
                    alert.runModal()
                    self.restartLauncher()
                }
            }
        }
    }

    private struct StorageCandidate: Decodable {
        let name: String
        let version: String?
        let path: String
        let size: Int64?
        let user_data: String
        let safe: Bool
        let reason: String

        var details: String {
            let bytes = size.map { String($0) } ?? "?"
            return "\(name) · \(version ?? "?")\n\(path)\n\(bytes) Б · пользовательские данные: \(user_data)\n\(reason)"
        }
    }

    @objc private func findOldInstallations() {
        maintenance("scan") { output in
            let known = (try? JSONDecoder().decode([StorageCandidate].self, from: Data(output.utf8))) ?? []
            let details = known.isEmpty ? "В известных путях ничего не найдено."
                : known.map { $0.details }.joined(separator: "\n\n")
            self.confirm("Проверить другую папку?", text: details) {
                let picker = NSOpenPanel()
                picker.canChooseDirectories = true
                picker.canChooseFiles = false
                picker.beginSheetModal(for: self.window) { answer in
                    guard answer == .OK, let url = picker.url else { return }
                    self.maintenance("inspect", url.path) { result in
                        guard let item = try? JSONDecoder().decode(StorageCandidate.self, from: Data(result.utf8)) else {
                            self.finish("Не удалось прочитать результат проверки папки.")
                            return
                        }
                        if item.safe {
                            self.confirm("Переместить в обратимый карантин?", text: item.details) {
                                self.maintenance("quarantine", item.path) { _ in
                                    self.finish("Копия программы помещена в карантин.")
                                }
                            }
                        } else {
                            let alert = NSAlert()
                            alert.messageText = "Очистка этой папки недоступна"
                            alert.informativeText = item.details
                            alert.runModal()
                        }
                    }
                }
            }
        }
    }

    private struct StoredCandidate: Decodable {
        let id: String
        let path: String
        let version: String?
    }

    @objc private func restoreQuarantine() {
        maintenance("quarantined") { output in
            let items = (try? JSONDecoder().decode([StoredCandidate].self, from: Data(output.utf8))) ?? []
            guard !items.isEmpty else { self.finish("Карантин пуст."); return }
            let alert = NSAlert()
            alert.messageText = "Выберите папку для возврата"
            let selector = NSPopUpButton(frame: NSRect(x: 0, y: 0, width: 420, height: 28), pullsDown: false)
            selector.addItems(withTitles: items.map { "\($0.version ?? "?") · \($0.path)" })
            alert.accessoryView = selector
            alert.addButton(withTitle: "Вернуть")
            alert.addButton(withTitle: "Отмена")
            guard alert.runModal() == .alertFirstButtonReturn, selector.indexOfSelectedItem >= 0 else { return }
            self.maintenance("undo-quarantine", items[selector.indexOfSelectedItem].id) { _ in
                self.finish("Папка возвращена из карантина.")
            }
        }
    }

}

private func verifyClipboard() {
    func check(_ condition: Bool, _ message: String) {
        if !condition {
            FileHandle.standardError.write(Data(("Clipboard check: " + message + "\n").utf8))
            exit(1)
        }
    }

    let app = NSApplication.shared
    app.setActivationPolicy(.regular)
    installMainMenu(app)
    app.finishLaunching()
    let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 360, height: 110),
                          styleMask: [.titled], backing: .buffered, defer: false)
    let field = InputField(frame: NSRect(x: 15, y: 45, width: 260, height: 24))
    window.contentView?.addSubview(field)
    window.makeKeyAndOrderFront(nil)
    app.activate(ignoringOtherApps: true)
    RunLoop.current.run(until: Date().addingTimeInterval(0.35))
    window.makeKey()
    check(window.makeFirstResponder(field), "cannot focus the editable field")
    check(field.currentEditor() != nil, "AppKit did not start field editing")
    let general = NSPasteboard.general
    general.clearContents()
    general.setString("Ведьмак-42", forType: .string)

    func press(_ key: String, _ keyCode: UInt16) {
        let event = NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: .command,
                                     timestamp: 0, windowNumber: window.windowNumber, context: nil,
                                     characters: key, charactersIgnoringModifiers: key,
                                     isARepeat: false, keyCode: keyCode)!
        check(dispatchEditKey(event, in: window) == nil, "Cmd+" + key + " did not dispatch")
    }

    press("v", 9)
    check(field.currentEditor()?.string == "Ведьмак-42", "Cmd+V did not paste")
    press("a", 0)
    press("c", 8)
    check(general.string(forType: .string) == "Ведьмак-42", "Cmd+A/C did not copy")
    press("x", 7)
    check(field.currentEditor()?.string == "", "Cmd+X did not cut")
    let menu = field.menu(for: NSEvent.mouseEvent(with: .rightMouseDown, location: .zero,
                          modifierFlags: [], timestamp: 0, windowNumber: window.windowNumber,
                          context: nil, eventNumber: 0, clickCount: 1, pressure: 1)!)
    check(menu?.items.compactMap(\.action).count == 4, "missing context menu commands")
    for (title, value) in [("Вставить IP", "192.168.1.25"), ("Вставить приглашение", "ABCD1234")] {
        general.clearContents()
        general.setString(value, forType: .string)
        let button = PasteButton(title, field: field)
        button.performClick(nil)
        check(field.stringValue == value, title + " did not paste")
    }
    print("PASS: AppKit Edit shortcuts, text-field context menu, IP and invitation paste buttons.")
}

if CommandLine.arguments.count >= 3, CommandLine.arguments[1] == "--reborn-ci-lan" {
    Launcher.verifyLan(role: CommandLine.arguments[2], card: CommandLine.arguments.dropFirst(3).first)
} else if CommandLine.arguments.contains("--reborn-ci-clipboard") {
    verifyClipboard()
} else if CommandLine.arguments.contains("--reborn-ci-work-areas") {
    print(GameOptions.currentWorkAreas())
} else if CommandLine.arguments.contains("--reborn-ci-settings") {
    let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: false)
    defer { try? FileManager.default.removeItem(at: folder) }
    let file = folder.appendingPathComponent("Launcher.json")
    var before = try LauncherSettings(file)
    guard GameOptions.workerIndex(before) == 0 else { exit(1) }
    before.set(2, forKey: "workers")
    guard GameOptions.workerIndex(before) == 1 else { exit(1) }
    GameOptions.saveWorkerMode(0, defaults: &before)
    guard before.integer(forKey: "workers") == 2 else { exit(1) }
    before.set("balanced", forKey: "speed")
    before.set("fast", forKey: "pace")
    before.set("maximized", forKey: "display")
    before.set("2560", forKey: "desktop")
    before.set("manual", forKey: "windowSize")
    before.set("1600", forKey: "windowWidth")
    before.set("separate", forKey: "legacyDecision")
    try before.save()
    let after = try LauncherSettings(file)
    guard after.string(forKey: "legacyDecision") == "separate",
          GameOptions.workerIndex(after) == 4,
          GameOptions.index("speed", in: GameOptions.speeds, defaults: after) == 3,
          GameOptions.index("pace", in: GameOptions.paces, defaults: after) == 1,
          after.string(forKey: "display") == "maximized",
          after.string(forKey: "desktop") == "2560",
          after.string(forKey: "windowSize") == "manual",
          after.string(forKey: "windowWidth") == "1600",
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
} else if CommandLine.arguments.contains("--reborn-ci-profiles") {
    let first = LocalProfile(id: 17, username: "Ведьмак")
    let other = LocalProfile(id: 29, username: "Rival")
    guard LocalProfiles(profiles: [], activeId: nil).playAction == .create,
          LocalProfiles(profiles: [first], activeId: 17).playAction == .launch,
          LocalProfiles(profiles: [first, other], activeId: nil).playAction == .select,
          LocalProfiles(profiles: [first, other], activeId: 42).playAction == .select,
          ProfileReply(.alertSecondButtonReturn, text: "Ведьмак") == .cancelled,
          ProfileReply(.alertFirstButtonReturn, text: " Ведьмак ") == .confirmed("Ведьмак"),
          ProfileReply(.alertFirstButtonReturn, text: "Rival") == .confirmed("Rival"),
          ProfileReply(.alertFirstButtonReturn, text: " ") == .invalid
    else { exit(1) }
    print("PASS: launcher routes existing profiles, confirms EN/RU names and discards cancelled input")
} else if CommandLine.arguments.contains("--reborn-ci-smoke") {
    // Foundation and the bundle are exercised without an interactive WindowServer.
    print(Bundle.main.object(forInfoDictionaryKey: "CFBundleIdentifier") as? String ?? "")
} else if CommandLine.arguments.contains("--reborn-ci-version") {
    print(versionLabel(String(releaseTag(.main).dropFirst(5))))
} else {
    let owner = Launcher()
    installMainMenu(NSApplication.shared)
    NSApplication.shared.delegate = owner
    NSApplication.shared.setActivationPolicy(.regular)
    let editorKeys = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
        dispatchEditKey(event, in: event.window ?? NSApplication.shared.keyWindow)
    }
    NSApplication.shared.run()
    if let editorKeys { NSEvent.removeMonitor(editorKeys) }
}
