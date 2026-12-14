import AppKit
import SwiftUI

enum Section: String, CaseIterable, Identifiable {
    case overview, players, seasons, queue, history, storage, settings
    var id: Self { self }

    var title: String {
        switch self {
        case .overview: "Обзор"
        case .players: "Игроки"
        case .seasons: "Сезоны"
        case .queue: "Очередь матчей"
        case .history: "История матчей"
        case .storage: "Хранилище"
        case .settings: "Настройки"
        }
    }

    var icon: String {
        switch self {
        case .overview: "rectangle.grid.2x2"
        case .players: "person.2"
        case .seasons: "calendar"
        case .queue: "list.bullet.rectangle"
        case .history: "clock.arrow.circlepath"
        case .storage: "externaldrive"
        case .settings: "gearshape"
        }
    }

    var columns: [String] {
        switch self {
        case .players: ["Имя", "Компьютер", "Подключение", "Синхронизация", "Статистика"]
        case .seasons: ["Сезон", "Начало", "Завершение", "Состояние", "История"]
        case .queue: ["Запланировано", "В работе", "Завершено", "Ошибки"]
        case .history: ["Участники", "Фракции", "Результат и счёт", "Дата и длительность", "Сезон", "Рейтинг"]
        default: []
        }
    }
}

enum Palette {
    static let canvas = Color(red: 0.075, green: 0.086, blue: 0.105)
    static let sidebar = Color(red: 0.101, green: 0.112, blue: 0.133)
    static let card = Color(red: 0.114, green: 0.126, blue: 0.151)
    static let border = Color.white.opacity(0.10)
    static let text = Color(red: 0.94, green: 0.94, blue: 0.95)
    static let muted = Color(red: 0.65, green: 0.68, blue: 0.73)
    static let gold = Color(red: 0.86, green: 0.70, blue: 0.43)
    static let green = Color(red: 0.52, green: 0.78, blue: 0.66)
}

struct Panel<Content: View>: View {
    let title: String
    let icon: String
    let content: Content

    init(_ title: String, icon: String, @ViewBuilder content: () -> Content) {
        self.title = title
        self.icon = icon
        self.content = content()
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Label(title, systemImage: icon)
                .font(.system(size: 16, weight: .semibold))
                .foregroundStyle(Palette.gold)
            content
        }
        .padding(20)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Palette.card, in: RoundedRectangle(cornerRadius: 13))
        .overlay(RoundedRectangle(cornerRadius: 13).strokeBorder(Palette.border))
    }
}

private struct Fact: View {
    let name: String
    let value: String
    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Text(name).foregroundStyle(Palette.muted)
            Spacer(minLength: 0)
            Text(value).multilineTextAlignment(.trailing).textSelection(.enabled)
        }
        .font(.system(size: 13))
    }
}

struct CenterView: View {
    @ObservedObject var model: ServerModel
    @State var section: Section
    @State private var nasSheet = false
    @State private var confirmAutostart = false
    @State private var logText: String?
    @State private var showLogs = false
    @State private var mount = ""
    @State private var destination = ""
    @State private var restorePath: URL?
    @State private var confirmRestore = false

    init(model: ServerModel, section: Section) {
        self.model = model
        self._section = State(initialValue: section)
    }

    private var server: Overview? { model.state }
    private var available: Bool { server?.installed == true && !model.busy }

    var body: some View {
        HStack(spacing: 0) {
            sidebar
            ScrollView {
                VStack(alignment: .leading, spacing: 18) {
                    HStack {
                        Text(section.title).font(.system(size: 30, weight: .semibold))
                        Spacer()
                        if model.busy { ProgressView().controlSize(.small).accessibilityLabel("Выполняется операция") }
                    }
                    if let error = model.error { notice(error, tint: .orange, icon: "exclamationmark.triangle") }
                    else if let message = model.message { notice(message, tint: Palette.green, icon: "checkmark.circle") }
                    switch section {
                    case .overview: overview
                    case .storage: storage
                    case .settings: settings
                    default: unavailable
                    }
                }
                .padding(28)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .background(Palette.canvas)
        }
        .foregroundStyle(Palette.text)
        .background(Palette.canvas)
        .tint(Palette.gold)
        .sheet(isPresented: $nasSheet) { nasForm }
        .sheet(isPresented: $showLogs) {
            VStack(alignment: .leading, spacing: 14) {
                Text("Журнал сервера").font(.title2)
                ScrollView {
                    Text((logText ?? "").isEmpty ? "Журнал пока пуст." : (logText ?? ""))
                        .font(.system(.body, design: .monospaced)).textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                Button("Закрыть") { showLogs = false }
            }
            .padding(20).frame(minWidth: 620, minHeight: 420)
        }
        .confirmationDialog("Включить автозапуск после входа в macOS?", isPresented: $confirmAutostart, titleVisibility: .visible) {
            Button("Включить") { command("autostart", ["on"]) }
            Button("Отмена", role: .cancel) {}
        } message: { Text("Подтвердите, что сервер уже проверен на этом Mac.") }
        .confirmationDialog("Восстановить в отдельный тестовый каталог?", isPresented: $confirmRestore, titleVisibility: .visible) {
            Button("Проверить и восстановить") {
                if let path = restorePath?.path { command("restore", [path]) }
            }
            Button("Отмена", role: .cancel) {}
        } message: {
            Text("Будет создан новый каталог в Restored. Рабочая база продолжит обслуживать сервер.")
        }
    }

    private var sidebar: some View {
        VStack(alignment: .leading, spacing: 9) {
            HStack(spacing: 12) {
                Image(systemName: "server.rack").font(.system(size: 21)).foregroundStyle(Palette.gold)
                Text("Reborn Server").font(.system(size: 17, weight: .semibold))
            }
            .padding(.horizontal, 10).padding(.bottom, 16)
            ForEach(Section.allCases) { page in
                Button {
                    section = page
                } label: {
                    Label(page.title, systemImage: page.icon)
                        .font(.system(size: 13, weight: section == page ? .semibold : .regular))
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.vertical, 10).padding(.horizontal, 10)
                        .background(section == page ? Palette.gold.opacity(0.14) : Color.clear,
                                    in: RoundedRectangle(cornerRadius: 7))
                        .foregroundStyle(section == page ? Palette.gold : Palette.muted)
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(section == page ? .isSelected : [])
            }
            Spacer()
        }
        .padding(.horizontal, 15).padding(.top, 30)
        .frame(width: 212)
        .background(Palette.sidebar)
        .overlay(alignment: .trailing) { Rectangle().fill(Palette.border).frame(width: 1) }
    }

    @ViewBuilder private var overview: some View {
        Panel("Сервер", icon: "server.rack") {
            if let server {
                if server.installed {
                    HStack {
                        Circle().fill(server.healthy ? Palette.green : Palette.muted).frame(width: 8, height: 8)
                        Text(server.healthy ? "Работает" : server.running ? "Запущен, ожидает доступности" : "Остановлен")
                            .font(.system(size: 20, weight: .semibold))
                    }
                    Fact(name: "Версия ядра", value: server.version ?? "Не определена")
                    Fact(name: "Проверка healthz", value: server.healthy ? "HTTP 200" : server.running ? "Сервер не ответил" : "Ожидает запуска")
                    if let metrics = server.metrics {
                        Fact(name: "Время работы", value: metrics.uptime)
                        Fact(name: "CPU", value: metrics.cpu.formatted(.number.precision(.fractionLength(1))) + " %")
                        Fact(name: "Память процесса", value: formatBytes(metrics.ram))
                    }
                    HStack(spacing: 12) {
                        Button("Запустить") { command("start") }.buttonStyle(.borderedProminent)
                            .disabled(model.busy || server.running)
                        Button("Остановить") { command("stop") }.disabled(model.busy || !server.running)
                        Button("Перезапустить") { command("restart") }.disabled(model.busy)
                    }.controlSize(.large)
                } else {
                    Text("Сервер ещё не установлен.")
                    Button("Установить сервер") { command("install") }.buttonStyle(.borderedProminent).disabled(model.busy)
                }
            } else {
                Text("Проверка установки…").foregroundStyle(Palette.muted)
            }
        }
        if let server, server.installed {
            HStack(alignment: .top, spacing: 15) {
                Panel("Локальное хранилище", icon: "internaldrive") {
                    Fact(name: "База", value: formatBytes(server.databaseSize))
                    Fact(name: "Свободно", value: formatBytes(server.free))
                }
                Panel("Резервное копирование", icon: "arrow.clockwise") {
                    Fact(name: "Последняя локальная копия", value: formatted(server.snapshots.first?.created))
                    Fact(name: "NAS", value: nasLabel)
                }
            }
        }
    }

    private var storage: some View {
        VStack(alignment: .leading, spacing: 16) {
            if let server {
                Panel("Рабочая база", icon: "internaldrive") {
                    Fact(name: "Файл", value: server.database)
                    Fact(name: "Размер", value: formatBytes(server.databaseSize))
                    Fact(name: "Свободно на диске", value: formatBytes(server.free))
                }
                Panel("Локальные снимки", icon: "externaldrive") {
                    Fact(name: "Последняя успешная копия", value: formatted(server.snapshots.first?.created))
                    HStack {
                        Button("Создать копию сейчас") { command("backup") }.buttonStyle(.borderedProminent)
                        Button("Открыть каталог") { open(server.snapshotsPath) }.disabled(server.snapshots.isEmpty)
                        Button("Тестовое восстановление…") { chooseBackup() }
                    }.disabled(!available)
                    if server.snapshots.isEmpty {
                        Text(server.installed ? "Проверенные снимки пока отсутствуют." : "Сначала установите сервер.")
                            .foregroundStyle(Palette.muted)
                    } else {
                        ForEach(server.snapshots) { snapshot in
                            Divider().overlay(Palette.border)
                            HStack {
                                VStack(alignment: .leading, spacing: 4) {
                                    Text(snapshot.name).font(.system(.callout, design: .monospaced)).textSelection(.enabled)
                                    Text(formatted(snapshot.created)).font(.caption).foregroundStyle(Palette.muted)
                                }
                                Spacer()
                                Text(formatBytes(snapshot.size)).foregroundStyle(Palette.muted)
                            }
                        }
                    }
                }
                Panel("Копии на NAS", icon: "server.rack") {
                    Fact(name: "Состояние", value: nasLabel)
                    if let path = server.nasPath { Fact(name: "Каталог", value: path) }
                    HStack {
                        Button("Настроить NAS…") {
                            mount = server.nasMount ?? ""
                            destination = server.nasPath ?? ""
                            nasSheet = true
                        }
                        Button("Отключить NAS") { command("set-nas", ["", ""]) }.disabled(server.nasPath == nil)
                    }.disabled(!available)
                }
            }
        }
    }

    private var settings: some View {
        VStack(alignment: .leading, spacing: 16) {
            Panel("Автозапуск", icon: "power") {
                Fact(name: "При входе пользователя", value: server?.autostart == true ? "Включён" : "Отключён")
                if server?.autostart == true {
                    Button("Отключить автозапуск") { command("autostart", ["off"]) }.disabled(!available)
                } else {
                    Button("Включить автозапуск…") { confirmAutostart = true }
                        .disabled(!available || server?.healthy != true)
                }
            }
            Panel("Сеть", icon: "network") {
                Fact(name: "Интерфейс", value: "127.0.0.1 · loopback")
                Fact(name: "Health endpoint", value: (server?.port).map { "http://127.0.0.1:\($0)/healthz" } ?? "После установки")
            }
            Panel("Файлы и журнал", icon: "folder") {
                HStack {
                    Button("Открыть каталог данных") { if let path = server?.state { open(path) } }
                    Button("Просмотреть журнал") {
                        Task {
                            do { logText = try await Bridge.invoke(String.self, "logs") }
                            catch { logText = error.localizedDescription }
                            showLogs = true
                        }
                    }
                }.disabled(!available)
            }
        }
    }

    private var unavailable: some View {
        Panel(section.title, icon: section.icon) {
            Text("Раздел пока недоступен.").foregroundStyle(Palette.muted)
            HStack(spacing: 12) {
                ForEach(section.columns, id: \.self) { column in
                    Text(column).font(.system(size: 12, weight: .medium))
                        .foregroundStyle(Palette.muted).frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            Divider().overlay(Palette.border)
        }
    }

    private var nasForm: some View {
        VStack(alignment: .leading, spacing: 13) {
            Text("Настройка NAS").font(.title2)
            Text("Точка монтирования")
            TextField("/Volumes/RebornBackup", text: $mount)
            Text("Каталог копий")
            TextField("/Volumes/RebornBackup/Mac-M4", text: $destination)
            Text("Настройка вступит в силу после перезапуска сервера.").foregroundStyle(Palette.muted)
            HStack {
                Spacer()
                Button("Отмена") { nasSheet = false }
                Button("Сохранить") {
                    nasSheet = false
                    command("set-nas", [mount.trimmingCharacters(in: .whitespacesAndNewlines),
                                        destination.trimmingCharacters(in: .whitespacesAndNewlines)])
                }.buttonStyle(.borderedProminent).disabled(mount.isEmpty || destination.isEmpty)
            }
        }.padding(24).frame(width: 500)
    }

    private var nasLabel: String {
        guard server?.nasPath != nil else { return "Отключён" }
        switch model.nas {
        case "available": return "Каталог доступен"
        case "unavailable": return "Недоступен · копии остаются локально"
        default: return "Проверка доступности"
        }
    }

    private func notice(_ text: String, tint: Color, icon: String) -> some View {
        Label(text, systemImage: icon)
            .font(.callout).foregroundStyle(tint).textSelection(.enabled)
            .padding(12).frame(maxWidth: .infinity, alignment: .leading)
            .background(tint.opacity(0.10), in: RoundedRectangle(cornerRadius: 8))
    }

    private func command(_ action: String, _ args: [String] = []) {
        Task { await model.perform(action, args) }
    }

    private func open(_ path: String) {
        NSWorkspace.shared.open(URL(fileURLWithPath: path, isDirectory: true))
    }

    private func chooseBackup() {
        let picker = NSOpenPanel()
        picker.canChooseFiles = false
        picker.canChooseDirectories = true
        picker.prompt = "Выбрать снимок"
        if let path = server?.snapshotsPath { picker.directoryURL = URL(fileURLWithPath: path) }
        picker.begin { response in
            if response == .OK {
                restorePath = picker.url
                confirmRestore = picker.url != nil
            }
        }
    }

    private func formatBytes(_ bytes: Int64?) -> String {
        guard let bytes else { return "—" }
        return ByteCountFormatter.string(fromByteCount: bytes, countStyle: .file)
    }

    private func formatted(_ timestamp: TimeInterval?) -> String {
        guard let timestamp else { return "—" }
        return Date(timeIntervalSince1970: timestamp).formatted(date: .abbreviated, time: .shortened)
    }
}
