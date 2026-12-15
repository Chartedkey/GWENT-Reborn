import AppKit
import Darwin
import SwiftUI

@main @MainActor struct RebornServerApp: App {
    @StateObject private var model = ServerModel()

    var body: some Scene {
        Window("Reborn Server", id: "control") {
            CenterView(model: model, section: .overview)
                .frame(minWidth: 970, minHeight: 680)
                .preferredColorScheme(.dark)
                .task {
                    let env = ProcessInfo.processInfo.environment
                    if env["CI"] == "true", let command = env["REBORN_CC_TEST_COMMAND"] {
                        let args = try? JSONDecoder().decode([String].self, from: Data(command.utf8))
                        guard let args else { _exit(EXIT_FAILURE) }
                        await verify(args)
                    } else {
                        while !Task.isCancelled {
                            await model.refresh()
                            try? await Task.sleep(for: .seconds(3))
                        }
                    }
                }
        }
        .defaultSize(width: 1100, height: 760)
        .windowStyle(.hiddenTitleBar)
    }

    @MainActor private func verify(_ args: [String]) async {
        do {
            guard ProcessInfo.processInfo.environment["REBORN_CC_TEST_ROOT"] != nil else { exit(2) }
            switch args.first {
            case "state":
                try await model.readOverview()
                guard let state = model.state else { exit(1) }
                print(String(decoding: try JSONEncoder().encode(state), as: UTF8.self))
            case "nas":
                try await model.readOverview()
                print(model.nas)
            case "screens":
                guard args.count == 2 else { exit(2) }
                try await model.readOverview()
                let destination = URL(fileURLWithPath: args[1], isDirectory: true)
                for section in [Section.overview, .storage, .settings, .players] {
                    let image = ImageRenderer(content: CenterView(model: model, section: section)
                        .frame(width: 1100, height: 760)
                        .environment(\.colorScheme, .dark))
                    image.scale = 1
                    guard let native = image.nsImage, let data = native.tiffRepresentation,
                          let bitmap = NSBitmapImageRep(data: data),
                          let png = bitmap.representation(using: .png, properties: [:]) else { exit(1) }
                    try png.write(to: destination.appendingPathComponent(section.rawValue + ".png"))
                }
            default:
                guard let action = args.first else { exit(2) }
                guard await model.perform(action, Array(args.dropFirst())) else {
                    throw NSError(domain: "RebornServer", code: 1,
                                  userInfo: [NSLocalizedDescriptionKey: model.error ?? "Unknown error"])
                }
                if let message = model.message { print(message) }
            }
            fflush(stdout)
            _exit(EXIT_SUCCESS)
        } catch {
            FileHandle.standardError.write(Data((error.localizedDescription + "\n").utf8))
            exit(1)
        }
    }
}
