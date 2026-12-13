import Foundation
import Darwin

// Reproduce test.13's exact stdout read on a live bundled Python child.
let child = Process()
child.executableURL = URL(fileURLWithPath: CommandLine.arguments[1])
child.arguments = ["-u", "-c", "import sys; print('{\"event\":\"trust_required\"}', flush=True); sys.stdin.read()"]
let input = Pipe()
let output = Pipe()
child.standardInput = input
child.standardOutput = output
try child.run()
var descriptor = pollfd(fd: output.fileHandleForReading.fileDescriptor, events: Int16(POLLIN), revents: 0)
guard poll(&descriptor, 1, 5000) == 1, child.isRunning else {
    fatalError("The live child did not flush its short JSON event")
}
let finished = DispatchSemaphore(value: 0)
DispatchQueue.global().async {
    _ = try? output.fileHandleForReading.read(upToCount: 4096)
    finished.signal()
}
let oldRead = finished.wait(timeout: .now() + 1)
try input.fileHandleForWriting.close()
child.waitUntilExit()
guard oldRead == .timedOut, finished.wait(timeout: .now() + 5) == .success else {
    fatalError("The old Foundation read did not block until the short-record pipe closed")
}
print("PASS: macOS Foundation read(upToCount: 4096) blocked with flushed JSON available until EOF.")
