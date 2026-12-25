guard GameOptions.workerIndex(before) == 4 else { exit(1) }
    let testURL = folder.appendingPathComponent("auto.json")
    var calls = 0
    func sample(_ n: Int) -> Double {
        calls += 1
        return [1:100.0,2:111.0,4:220.0,6:240.0][n]!
    }
    func testAuto(_ cap: Int, _ key: String = "fixture") -> Int {
        BotTuning.resolve(0, limit: cap, file: testURL, key: key, probe: sample)
    }
    guard testAuto(6) == 4, calls == 4, testAuto(2) == 1, calls == 4,
          testAuto(6,"changed") == 4, calls == 8,
          BotTuning.resolve(6, limit: 1, file: testURL, key: "manual", probe: sample) == 6, calls == 8,
          BotTuning.speed("auto",0) == "fast", BotTuning.speed("auto",1) == "fast",
          BotTuning.speed("lightning",0) == "lightning",
          BotTuning.speed("auto",2) == "balanced", BotTuning.speed("auto",3) == "deliberate",
          BotTuning.speed("stock",3) == "stock", BotTuning.speed("fast",2) == "fast" else { exit(1) }
    try Data("{".utf8).write(to: testURL)
    guard testAuto(4) == 4, calls == 11, testAuto(1) == 1, calls == 11,
          BotTuning.resolve(0, limit: 2, file: testURL, key: "bad", probe: { _ in 0 }) == 1,
          BotTuning.measure(1) > 0 else { exit(1) }
    print("PASS W5.2 calibration, memory cap, manual, tier, cache migration and failure")
