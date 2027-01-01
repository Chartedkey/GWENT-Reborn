    @objc private func editOpponents() {
        guard !busy else { return }
        readProfiles { catalog in
            self.finish("")
            self.showOpponents(catalog.profiles.first(where: { $0.id == catalog.activeId })?.id)
        }
    }

    private func showOpponents(_ opponentOwner: Int64?) {
        let fm = FileManager.default
        func error(_ text: String) {
            let alert = NSAlert()
            alert.messageText = text
            alert.runModal()
        }
        guard let id = opponentOwner, id > 0 else { error("Сначала выберите профиль игрока."); return }
        let home = root.appendingPathComponent("Profiles/History/ByProfile/\(id)/Opponents")
        let config = home.appendingPathComponent("settings.tsv")
        let roles = __ROLES__
        var levels = __LEVELS__
        let ids = __IDS__
        var names = __NAMES__
        var styles = Array(repeating: 0, count: ids.count)
        var choice = "auto"
        func valid(_ names: [String]) -> Bool {
            Set(names.map { $0.lowercased() }).count == names.count && names.allSatisfy {
                $0.range(of: #"\A[A-Za-zА-Яа-яЁё0-9][A-Za-zА-Яа-яЁё0-9 _-]{0,15}\z"#, options: .regularExpression) != nil && !$0.hasSuffix(" ")
            }
        }
        do {
            let invalid = CocoaError(.fileReadCorruptFile)
            let base = root.resolvingSymlinksInPath().standardizedFileURL.path + "/"
            guard home.resolvingSymlinksInPath().standardizedFileURL.path == base + "Profiles/History/ByProfile/\(id)/Opponents",
                  (try? fm.destinationOfSymbolicLink(atPath: config.path)) == nil else { throw invalid }
            if fm.fileExists(atPath: config.path) {
                let data = try Data(contentsOf: config)
                guard data.count <= 4096, let text = String(data: data, encoding: .utf8) else { throw invalid }
                let lines = text.split(whereSeparator: { $0.isNewline }).map(String.init)
                let count = lines.count - 1
                guard count == 7 || count == ids.count, (["auto"] + Array(ids.prefix(count))).contains(lines[0]) else { throw invalid }
                choice = lines[0]
                for i in 0..<count {
                    let row = lines[i+1].components(separatedBy: "\t")
                    guard row.count == 3, row[0] == ids[i], let style = Int(row[1]), (0...7).contains(style) else { throw invalid }
                    styles[i] = style
                    names[i] = row[2]
                }
                var used = Set(names.prefix(count).map { $0.lowercased() })
                for i in count..<ids.count {
                    let original = names[i]
                    var n = 2
                    while used.contains(names[i].lowercased()) {
                        names[i] = original + "-\(n)"
                        n += 1
                    }
                    used.insert(names[i].lowercased())
                }
                guard valid(names) else { throw invalid }
            }
            let localNames = names
            let localStyles = styles
            let originalChoice = choice
            var enabled = Array(repeating:true, count:ids.count)
            func readShared() -> String? {
                let lan = root.appendingPathComponent("Settings/LAN")
                func read(_ file: String, _ limit: Int) -> Data? {
                    let url = lan.appendingPathComponent(file)
                    guard url.resolvingSymlinksInPath().standardizedFileURL.path == base + "Settings/LAN/" + file,
                          let attrs = try? url.resourceValues(forKeys:[.fileSizeKey,.isRegularFileKey]),
                          attrs.isRegularFile == true, let size = attrs.fileSize, size > 0, size <= limit else {return nil}
                    return try? Data(contentsOf:url)
                }
                func hash(_ data:Data) -> String {
                    SHA256.hash(data:data).map { String(format:"%02x",$0) }.joined()
                }
                guard let data=read("Casual.v1",65536), let device=read("Device.v1",16384),
                      let text=String(data:data,encoding:.utf8), let line=text.firstIndex(of:"\n") else { return nil }
                let body=String(text[text.index(after:line)...])
                let expected="C1\t"+hash(device)+"\t"+hash(Data(body.utf8))
                let lines=body.components(separatedBy:"\n")
                guard String(text[..<line])==expected, lines.count==ids.count+2,
                      lines.last=="", let revision=Int64(lines[0]), revision>=0 else {return nil}
                let allowed:[[Int]] = __ALLOWED__
                let deckKeys:[String] = __DECKKEYS__
                var nn=names, ss=styles, ll=levels, ee=enabled
                for i in ids.indices {
                    let fields=lines[i+1].components(separatedBy:"\t")
                    guard fields.count==6, fields[0]==ids[i], let index=Int(fields[1]), (0...7).contains(index),
                          ["Easy","Normal","Hard","Impossible"].contains(fields[3]),
                          ["1","0"].contains(fields[4]) else {return nil}
                    let keys=fields[5].components(separatedBy:",")
                    let validKeys=Set(allowed[i].map { deckKeys[$0] })
                    guard keys.count<=validKeys.count, Set(keys).count==keys.count,
                          Set(keys).isSubset(of:validKeys) else {return nil}
                    nn[i]=fields[2]
                    ss[i]=index
                    ll[i]=fields[3]
                    ee[i]=fields[4]=="1"
                }
                guard valid(nn), ee.contains(true) else {return nil}
                names=nn
                styles=ss
                levels=ll
                enabled=ee
                return String(revision)
            }
            let revision = readShared()
            let shared = revision != nil
            let available = ids.indices.filter{enabled[$0]}
            let choices = ["auto"] + available.map{ids[$0]}
            let initialPick = choices.firstIndex(of:choice) ?? 0

            var history = [[String]]()
            if fm.fileExists(atPath: home.path) {
                let files = try fm.contentsOfDirectory(at: home, includingPropertiesForKeys: [.fileSizeKey,.isSymbolicLinkKey])
                for file in files.filter({ $0.pathExtension == "match" }).sorted(by: { $0.path > $1.path }) {
                    guard let info = try? file.resourceValues(forKeys: [.fileSizeKey,.isSymbolicLinkKey]),
                          info.isSymbolicLink == false, (info.fileSize ?? 1025) <= 1024,
                          let line = try? String(contentsOf: file, encoding: .utf8) else { continue }
                    let row = line.components(separatedBy: "\t")
                    if row.count == 8 && row[0] == file.deletingPathExtension().lastPathComponent &&
                        row[0].range(of: #"^\d{8}-\d{6}--?\d{1,10}$"#, options: .regularExpression) != nil &&
                        ids.contains(row[1]) && ["W","D","L"].contains(row[2]) { history.append(row) }
                }
            }
            let alert = NSAlert()
            alert.messageText = "Соперники в Casual · " + profileName
            alert.informativeText = revision.map { "Reborn Server · список №\($0). Изменить соперников можно в панели сервера." } ?? "Свой уровень действует в режиме «Индивидуальная сложность». Выбор соперника сохраняется до смены."
            let box = NSView(frame: NSRect(x:0,y:0,width:694,height:420))
            var container = box
            func label(_ text: String, _ x: CGFloat, _ y: CGFloat, _ w: CGFloat) {
                let field = NSTextField(labelWithString: text)
                field.frame = NSRect(x:x,y:y,width:w,height:22)
                container.addSubview(field)
            }
            func picker(_ titles: [String], _ index: Int, _ x: CGFloat, _ y: CGFloat, _ w: CGFloat) -> NSPopUpButton {
                let view = NSPopUpButton(frame:NSRect(x:x,y:y,width:w,height:26), pullsDown:false)
                view.addItems(withTitles:titles)
                view.selectItem(at:index)
                container.addSubview(view)
                return view
            }
            label("Следующая встреча",0,389,162)
            let titles = available.map { i in [names[i], roles[i], levels[i]].joined(separator:" · ") }
            let pick = picker(["Автоматически"] + titles,
                              initialPick,168,389,516)
            label("Предпочтение",0,355,160)
            label("Имя",168,355,153)
            label("Свой уровень",334,355,108)
            label("Оформление",445,355,115)
            label("Ваши В / Н / П",570,355,110)
            let rows = NSScrollView(frame:NSRect(x:0,y:140,width:694,height:211))
            rows.hasVerticalScroller = true
            rows.drawsBackground = false
            let height = CGFloat(ids.count * 31)
            container = NSView(frame:NSRect(x:0,y:0,width:674,height:height))
            rows.documentView = container
            box.addSubview(rows)
            var fields = [NSTextField]()
            var presets = [NSPopUpButton]()
            for i in ids.indices {
                let y = height - CGFloat((i+1)*31) + 2
                label(enabled[i] ? levels[i] : "Вне подбора",334,y,108)
                label(roles[i],0,y,165)
                let field = NSTextField(string:names[i])
                field.frame = NSRect(x:168,y:y,width:156,height:24)
                container.addSubview(field)
                field.isEditable = !shared
                fields.append(field)
                presets.append(picker((1...8).map { "Вариант \($0)" },styles[i],445,y,115))
                presets.last?.isEnabled = !shared
                let stats = ["W","D","L"].map { r in String(history.filter { $0[1] == ids[i] && $0[2] == r }.count) }
                label(stats.joined(separator:" / "),570,y,102)
            }
            rows.contentView.scroll(to:NSPoint(x:0,y:height - rows.contentView.bounds.height))
            rows.reflectScrolledClipView(rows.contentView)
            container = box
            label("История встреч · время UTC",0,110,400)
            let scroll = NSTextView.scrollableTextView()
            scroll.frame = NSRect(x:0,y:0,width:694,height:105)
            if let text = scroll.documentView as? NSTextView {
                text.isEditable = false
                text.font = NSFont.systemFont(ofSize:12)
                let outcomes = ["W":"Победа","D":"Ничья","L":"Поражение"]
                let lines = history.map { h -> String in
                    let key = h[0]
                    let stamp = "\(key.dropFirst(6).prefix(2)).\(key.dropFirst(4).prefix(2)).\(key.prefix(4)) \(key.dropFirst(9).prefix(2)):\(key.dropFirst(11).prefix(2))"
                    return [stamp, h[6], outcomes[h[2]] ?? "", h[5], h[4]].joined(separator:"   ")
                }
                text.string = lines.isEmpty ? "Завершённых встреч пока нет" : lines.joined(separator:"\n")
            }
            box.addSubview(scroll)
            alert.accessoryView = box
            alert.addButton(withTitle:"Сохранить")
            alert.addButton(withTitle:"Отмена")
            while alert.runModal() == .alertFirstButtonReturn {
                names = fields.map { $0.stringValue.trimmingCharacters(in:.whitespacesAndNewlines) }
                guard valid(names) else {
                    error("Нужны разные имена до 16 символов. Начните с буквы или цифры. Допустимы пробел, дефис и подчёркивание.")
                    continue
                }
                choice = pick.indexOfSelectedItem == initialPick ? originalChoice : choices[pick.indexOfSelectedItem]
                if shared {
                    names = localNames
                    for i in ids.indices { presets[i].selectItem(at: localStyles[i]) }
                }
                let rows = ids.indices.map { i in "\(ids[i])\t\(presets[i].indexOfSelectedItem)\t\(names[i])" }
                try fm.createDirectory(at:home, withIntermediateDirectories:true)
                try (choice + "\n" + rows.joined(separator:"\n") + "\n").write(to:config,atomically:true,encoding:.utf8)
                return
            }
        } catch {
            let alert = NSAlert(error:error)
            alert.messageText = "Не удалось прочитать или сохранить профили соперников"
            alert.runModal()
        }
    }
