import CryptoKit

private enum BotTuning {
    static let engine = "1a19ca908a9488eabbd18c91ba42de040e9f7b4c4e86e1e86fa04c91b9bad61f"
    static let counts = [1, 2, 4, 6]
    struct Sample: Codable { let workers: Int; let rate: Double }
    struct Report: Codable { let key: String; let samples: [Sample] }

    static func speed(_ mode: String, _ tier: Int) -> String {
        if mode != "auto" { return mode }
        let speeds = ["fast", "fast", "balanced", "deliberate"]
        return speeds.indices.contains(tier) ? speeds[tier] : "fast"
    }

    static func hardwareKey() -> String {
        let info = ProcessInfo.processInfo
        var model = [CChar](repeating: 0, count: 256)
        var size = model.count
        _ = sysctlbyname("hw.model", &model, &size, nil, 0)
        let hw = "\(info.hostName)|\(String(cString: model))|\(info.processorCount)|\(info.physicalMemory)"
        return "2-\(engine)-" + SHA256.hash(data: Data(hw.utf8)).map { String(format: "%02x", $0) }.joined()
    }

    static func select(_ samples: [Sample], _ limit: Int) -> Int {
        var best = 0.0, choice = 1
        for s in samples where s.workers <= min(4, limit) && s.rate > best * 1.15 {
            best = s.rate
            choice = s.workers
        }
        return choice
    }

    static func resolve(_ mode: Int, limit: Int, file: URL, key: String,
                        probe: (Int) -> Double = measure) -> Int {
        if mode != 0 { return counts.contains(mode) ? mode : 1 }
        guard limit > 1, counts.contains(limit) else { return 1 }
        let limit = min(4, limit)
        if let meta = try? file.resourceValues(forKeys: [.fileSizeKey,.isRegularFileKey,.isSymbolicLinkKey]),
           meta.isRegularFile == true, meta.isSymbolicLink != true, (meta.fileSize ?? 4096) < 4096,
           let data = try? Data(contentsOf: file), let old = try? JSONDecoder().decode(Report.self, from: data),
           old.key == key, (2...4).contains(old.samples.count),
           old.samples.map({ $0.workers }) == Array(counts.prefix(old.samples.count)),
           old.samples.allSatisfy({ $0.rate > 0 && $0.rate < 1e12 }),
           (old.samples.last?.workers ?? 0) >= limit {
            return select(old.samples, limit)
        }
        let rows = counts.filter { $0 <= limit }.map { Sample(workers: $0, rate: probe($0)) }
        guard rows.allSatisfy({ $0.rate > 0 && $0.rate < 1e12 }) else { return 1 }
        do {
            try JSONEncoder().encode(Report(key: key, samples: rows)).write(to: file, options: .atomic)
            return select(rows, limit)
        } catch { return 1 }
    }

    // Equivalent to BotTuning.cs. This short CPU sample never touches a real game.
    static func batch(_ seed: UInt32) -> UInt32 {
        var state = seed
        for _ in 0..<128 {
            var total: UInt32 = 0
            for step in 0..<4 {
                var best: UInt32 = 0
                for j in 0..<10 {
                    state ^= state << 13
                    state ^= state >> 17
                    state ^= state << 5
                    let value = (state & 31) + ((state >> 8) & 7) * UInt32(j)
                    best = max(best, step == 3 ? value : 100 - value)
                }
                total += best
            }
            state = (state ^ total) | 1
        }
        return state
    }

    final class Counter: @unchecked Sendable {
        private let lock = NSLock()
        private(set) var batches = 0
        private var checksum: UInt32 = 0
        func add(_ n: Int, _ state: UInt32) {
            lock.lock()
            batches += n
            checksum ^= state
            lock.unlock()
        }
    }

    static func measure(_ count: Int) -> Double {
        var rate = Double.greatestFiniteMagnitude
        for _ in 0..<2 {
            let counter = Counter()
            let start = DispatchTime.now().uptimeNanoseconds
            DispatchQueue.concurrentPerform(iterations: count) { _ in
                var state: UInt32 = 1729
                var n = 0
                while DispatchTime.now().uptimeNanoseconds - start < 85_000_000 {
                    state = batch(state)
                    n += 1
                }
                counter.add(n, state)
            }
            let elapsed = Double(DispatchTime.now().uptimeNanoseconds - start) / 1e9
            rate = min(rate, Double(counter.batches) / elapsed)
        }
        return rate
    }
}
