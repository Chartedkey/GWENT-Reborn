    private struct Outbox: Decodable {
        let matches, commands, conflicts: Int
        let result: String
    }
    private var outboxLabel = ""
    private var outboxTicket = 0
    private func checkOutbox(_ send: Bool = false, attempt: Int = 0) {
        outboxTicket += 1
        let ticket = outboxTicket
        let link = lanProcess
        let target = send && lanConnection != nil && settings?.string(forKey:"linkedPlayer") == lanPlayer ? lanPlayer : nil
        func run() {
            guard ticket == self.outboxTicket, self.ready else { return }
            if self.busy || self.window.attachedSheet != nil {
                DispatchQueue.main.asyncAfter(deadline:.now()+1) { run() }
                return
            }
            guard !send || (target != nil && self.lanPlayer == target && self.lanProcess === link && self.lanConnection != nil) else { return }
            let args = ["--root", self.root.path, "profile-unify", "w44", "outbox"] + (target.map { [$0] } ?? [])
            self.busy = true
            self.refresh()
            self.invoke("prototype.py", args, showProgress:false) { code, output in
                self.busy = false
                defer { self.refresh() }
                guard ticket == self.outboxTicket else { return }
                guard code == 0, let q = try? JSONDecoder().decode(Outbox.self,from:Data(output.utf8)) else {
                    self.outboxLabel = " · Проверьте синхронизацию"
                    return
                }
                self.outboxLabel = q.conflicts > 0 ? " · Конфликт синхронизации" :
                    q.matches > 0 ? " · Матчей в очереди \(q.matches)" :
                    q.result == "retry" ? " · Проверьте синхронизацию" : ""
                if q.result == "sent" { self.status.stringValue = "Прогресс синхронизирован." }
                if send && ["retry","pending"].contains(q.result) && attempt < 3 {
                    DispatchQueue.main.asyncAfter(deadline:.now()+Double(10 << attempt)) {
                        if ticket == self.outboxTicket && self.lanProcess === link && self.lanPlayer == target {
                            self.checkOutbox(true,attempt:attempt+1)
                        }
                    }
                }
            }
        }
        DispatchQueue.main.asyncAfter(deadline:.now()+0.35) { run() }
    }
