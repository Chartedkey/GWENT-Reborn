private enum Machine {
    static func readInt(_ name: String, _ fallback: Int) -> Int {
        var n: Int32 = 0
        var size = MemoryLayout.size(ofValue: n)
        return sysctlbyname(name, &n, &size, nil, 0) == 0 ? Int(n) : fallback
    }
    static func limit(_ perf: Int, _ active: Int, _ mib: Int, _ available: Int,
                      _ thermal: Int, _ pressure: Int, _ saving: Bool) -> Int {
        if thermal >= 2 || pressure >= 4 { return 1 }
        // Keep one performance core plus half the efficiency cores free.
        let cpu = max(1, min(active - 1, perf - 1 + max(0, active - perf) / 2))
        let ram = max(1, (mib - 6144) / 2048)
        let free = available > 0 ? max(1, (available - 2048) / 1024) : 2
        // Warning alone was persistent even on idle Apple Silicon. Keep a 2 GiB reserve.
        let headroom = pressure == 1 || (pressure == 2 && mib >= 16384 && available >= 6144)
        let cap = saving || !headroom || thermal == 1 ? 2 : 4
        let budget = min(cpu, ram, free, cap)
        return [4,2,1].first(where: { $0 <= budget }) ?? 1
    }
    static func availableMiB() -> Int {
        var stats = vm_statistics64_data_t()
        var count = mach_msg_type_number_t(MemoryLayout.size(ofValue: stats) / MemoryLayout<integer_t>.size)
        let host = mach_host_self()
        defer { mach_port_deallocate(mach_task_self_, host) }
        let status = withUnsafeMutablePointer(to: &stats) { ptr in
            ptr.withMemoryRebound(to: integer_t.self, capacity: Int(count)) {
                host_statistics64(host, HOST_VM_INFO64, $0, &count)
            }
        }
        guard status == KERN_SUCCESS else { return 0 }
        return (Int(stats.free_count) + Int(stats.inactive_count)) * Int(vm_kernel_page_size) / 1048576
    }
    static func snapshot(_ auto: Bool) -> [Int] {
        let info = ProcessInfo.processInfo
        let total = info.activeProcessorCount
        let perf = max(1,readInt("hw.perflevel0.logicalcpu",total / 2))
        let mib = Int(info.physicalMemory >> 20)
        let available = availableMiB()
        let pressure = readInt("kern.memorystatus_vm_pressure_level", 0)
        let thermal = info.thermalState.rawValue
        let saving = info.isLowPowerModeEnabled
        let cap = limit(perf,total,mib,available,thermal,pressure,saving)
        return [auto ? 1 : 0,cap,thermal,pressure,saving ? 1 : 0,perf,mib,available]
    }
}
