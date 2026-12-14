import AppKit
import Foundation
import SwiftUI

struct Snapshot: Codable, Identifiable {
    let path: String
    let name: String
    let size: Int64
    let created: TimeInterval
    var id: String { path }
}

struct Metrics: Codable {
    let uptime: String
    let cpu: Double
    let ram: Int64
}

struct Overview: Codable {
    let installed: Bool
    let running: Bool
    let healthy: Bool
    let autostart: Bool
    let port: Int?
    let version: String?
    let metrics: Metrics?
    let state: String
    let database: String
    let databaseSize: Int64?
    let free: Int64
    let snapshotsPath: String
    let snapshots: [Snapshot]
    let nasPath: String?
    let nasMount: String?
}

private struct BridgeResponse<T: Decodable>: Decodable {
    let value: T?
    let error: String?
}

private struct BridgeError: LocalizedError {
    let message: String
    var errorDescription: String? { message }
}

enum Bridge {
    static func invoke<T: Decodable>(_ type: T.Type, _ action: String, _ args: [String] = []) async throws -> T {
        guard let kit = Bundle.main.resourceURL?.appendingPathComponent("Kit") else {
            throw BridgeError(message: "Серверный комплект отсутствует.")
        }
        return try await Task.detached {
            let process = Process()
            process.executableURL = kit.appendingPathComponent("python/bin/python3")
            process.arguments = ["-I", "-B", kit.appendingPathComponent("bridge.py").path, action] + args
            let pipe = Pipe()
            process.standardOutput = pipe
            process.standardError = pipe
            try process.run()
            let timeout = DispatchWorkItem {
                if process.isRunning { process.terminate() }
            }
            DispatchQueue.global().asyncAfter(deadline: .now() + (action == "nas" ? 4 : 145), execute: timeout)
            defer { timeout.cancel() }
            let bytes = pipe.fileHandleForReading.readDataToEndOfFile()
            process.waitUntilExit()
            guard let reply = try? JSONDecoder().decode(BridgeResponse<T>.self, from: bytes) else {
                throw BridgeError(message: action == "nas" ? "NAS не ответил." : "Команда управления не вернула результат.")
            }
            guard process.terminationStatus == 0, let value = reply.value else {
                throw BridgeError(message: reply.error ?? "Не удалось выполнить команду.")
            }
            return value
        }.value
    }
}

@MainActor final class ServerModel: ObservableObject {
    @Published private(set) var state: Overview?
    @Published private(set) var nas = "disabled"
    @Published private(set) var busy = false
    @Published private(set) var message: String?
    @Published private(set) var error: String?
    private var checkingNAS = false

    func readOverview() async throws {
        state = try await Bridge.invoke(Overview.self, "overview")
        if state?.nasPath == nil {
            nas = "disabled"
        } else if !checkingNAS {
            checkingNAS = true
            let expected = state?.nasPath
            Task {
                let status = (try? await Bridge.invoke(String.self, "nas")) ?? "unknown"
                if state?.nasPath == expected { nas = status }
                checkingNAS = false
            }
        }
    }

    func refresh() async {
        if busy { return }
        do { try await readOverview() }
        catch { self.error = error.localizedDescription }
    }

    @discardableResult
    func perform(_ action: String, _ args: [String] = []) async -> Bool {
        guard !busy else { return false }
        busy = true
        error = nil
        message = nil
        defer { busy = false }
        do {
            let reply = try await Bridge.invoke(String.self, action, args)
            message = action == "backup" ? "Снимок проверен и сохранён.\n\(reply)" :
                      action == "restore" ? "Копия восстановлена в тестовый каталог.\n\(reply)" : reply
            try await readOverview()
            return true
        } catch {
            self.error = error.localizedDescription
            try? await readOverview()
            return false
        }
    }
}
