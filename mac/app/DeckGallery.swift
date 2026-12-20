import AppKit

private func face(_ size: CGFloat) -> NSFont {
    NSFont(name: "Georgia", size: size) ?? .systemFont(ofSize: size)
}

private func paint(_ text: String, _ rect: NSRect, _ size: CGFloat, _ color: NSColor = ivory,
                   centered: Bool = false) {
    let style = NSMutableParagraphStyle()
    style.alignment = centered ? .center : .left
    style.lineBreakMode = .byTruncatingTail
    let font = face(size)
    let line = ceil(font.ascender - font.descender + font.leading) + 2
    let box = NSRect(x: rect.minX, y: rect.midY-line/2, width: rect.width, height: line)
    (text as NSString).draw(in: box, withAttributes: [.font: font, .foregroundColor: color, .paragraphStyle: style])
}

private func rim(_ rect: NSRect, _ color: NSColor = gold) {
    color.setStroke()
    NSBezierPath(roundedRect: rect.insetBy(dx: 0.5, dy: 0.5), xRadius: 5, yRadius: 5).stroke()
}

final class GoldPicker: NSPopUpButton {
    override func draw(_ dirtyRect: NSRect) {
        ink.setFill()
        bounds.fill()
        rim(bounds, window?.firstResponder === self ? ivory : gold)
        paint(titleOfSelectedItem ?? "", NSRect(x: 12, y: 0, width: bounds.width-42, height: bounds.height),
              font?.pointSize ?? 15, isEnabled ? ivory : .gray)
        let arrow = NSBezierPath()
        let x = bounds.maxX-18, y = bounds.midY
        arrow.move(to: NSPoint(x: x-5, y: y-2))
        arrow.line(to: NSPoint(x: x, y: y+3))
        arrow.line(to: NSPoint(x: x+5, y: y-2))
        arrow.lineWidth = 2
        gold.setStroke()
        arrow.stroke()
    }
}

private final class RowPanel: NSView { override var isFlipped: Bool { true } }

private final class CardRow: TavernButton {
    var count = ""
    var active = false
    var locked = false
    override func draw(_ dirtyRect: NSRect) {
        if active {
            NSGradient(starting: NSColor(red: 0.42, green: 0.2, blue: 0.02, alpha: 1), ending: ink)?.draw(in: bounds, angle: 0)
        } else {
            ink.setFill()
            bounds.fill()
        }
        (active ? gold : gold.withAlphaComponent(0.25)).setFill()
        NSRect(x: 0, y: 0, width: bounds.width, height: 1).fill()
        if active { NSRect(x: 0, y: bounds.maxY-1, width: bounds.width, height: 1).fill() }
        let size = font?.pointSize ?? 16
        paint(title, NSRect(x: 13, y: 0, width: bounds.width-74, height: bounds.height), size)
        paint((locked ? "◆ " : "") + count, NSRect(x: bounds.width-60, y: 0, width: 56, height: bounds.height),
              size*0.9, locked ? gold : ivory, centered: true)
    }
}

private enum Ornament {
    static let images = Dictionary(uniqueKeysWithValues:
        ["Wood","Leather","Clasp","Bronze","Silver","Gold"].map { name in
            (name, NSImage(contentsOf: Bundle.main.resourceURL!.appendingPathComponent(name+".png"))!)
        })
    static func place(_ name: String, _ rect: NSRect) {
        images[name]?.draw(in: rect, from: .zero, operation: .sourceOver, fraction: 1, respectFlipped: true, hints: nil)
    }
}

final class DeckGalleryWindow: NSWindow {
    init(_ view: DeckBrowser, size: NSSize) {
        super.init(contentRect: NSRect(origin: .zero, size: size),
                   styleMask: [.titled, .closable, .resizable, .miniaturizable], backing: .buffered, defer: false)
        isReleasedWhenClosed = false
        appearance = NSAppearance(named: .darkAqua)
        title = "Стартовые колоды · Только просмотр"
        backgroundColor = ink
        contentMinSize = NSSize(width: 720, height: 500)
        contentView = view
        setContentSize(size)
        let crown = NSImageView(image: NSApp.applicationIconImage)
        crown.frame = NSRect(x: 0, y: 0, width: 28, height: 24)
        let accessory = NSTitlebarAccessoryViewController()
        accessory.view = crown
        accessory.layoutAttribute = .left
        addTitlebarAccessoryViewController(accessory)
    }
    override func cancelOperation(_ sender: Any?) { performClose(sender) }
}

final class DeckBrowser: NSView {
    override var isFlipped: Bool { true }
    private let catalog: TavernCatalog
    private let factions = GoldPicker(frame: .zero, pullsDown: false)
    private let decks = GoldPicker(frame: .zero, pullsDown: false)
    private let categories = GoldPicker(frame: .zero, pullsDown: false)
    private let variants = GoldPicker(frame: .zero, pullsDown: false)
    private var groups = [[Int]]()
    private var change = ""
    private let list = NSScrollView()
    private var rows = [CardRow]()
    private var header = "", tip = "", selected = "", name = "", effect = "", metal = "Gold"
    private var image: NSImage?
    private let load: (Int, @escaping ([String:String]) -> Void) -> Void
    private var pinned = false
    private var pictures = [String:String]()
    private var generation = 0
    private var fits = false
    private var scale: CGFloat { max(0.65, min(1.6, bounds.width/1152, bounds.height/728)) }
    private var margin: CGFloat { round(34*scale) }
    private var pane: NSRect {
        NSRect(x: bounds.midX+12*scale, y: list.frame.minY, width: list.frame.width, height: list.frame.height)
    }

    init(_ catalog: TavernCatalog, load: @escaping (Int, @escaping ([String:String]) -> Void) -> Void) {
        self.catalog = catalog
        self.load = load
        super.init(frame: NSRect(x: 0, y: 0, width: 1080, height: 690))
        wantsLayer = true
        factions.addItems(withTitles: ["Все фракции", "Нильфгаард", "Скоя’таэли", "Чудовища", "Север", "Скеллиге"])
        categories.addItems(withTitles: catalog.categories)
        for (picker,label) in [(factions,"Фракция"),(categories,"Категория"),(decks,"Колода"),(variants,"Вариант")] {
            picker.setAccessibilityLabel(label)
            picker.target = self
            picker.isBordered = false
            addSubview(picker)
        }
        factions.action = #selector(filter)
        categories.action = #selector(filter)
        decks.action = #selector(changeFamily)
        variants.action = #selector(changeDeck)
        list.hasVerticalScroller = true
        list.autohidesScrollers = true
        list.drawsBackground = false
        list.contentView.drawsBackground = false
        addSubview(list)
        filter()
    }
    required init?(coder: NSCoder) { nil }

    override func layout() {
        super.layout()
        let s = scale, m = margin
        let gap = round(12*s), w = bounds.width-2*m
        let first = floor(w*0.24), second = floor(w*0.26)
        factions.frame = NSRect(x: m, y: 19*s, width: first, height: 40*s)
        categories.frame = NSRect(x: m+first+gap, y: 19*s, width: second, height: 40*s)
        let end = m+first+second+2*gap
        decks.frame = NSRect(x: end, y: 19*s, width: bounds.width-m-end, height: 40*s)
        variants.frame = NSRect(x: end, y: 66*s, width: decks.frame.width, height: 34*s)
        for picker in [factions, categories, decks, variants] { picker.font = face(19*s) }
        let top: CGFloat = change.isEmpty ? 165*s : 192*s
        list.frame = NSRect(x: m, y: top, width: bounds.width/2-m-12*s, height: bounds.height-top-m)
        let h = floor(max(21, min(31*s, list.bounds.height/CGFloat(min(17,max(1,rows.count))))))
        let rowWidth = list.contentSize.width
        list.documentView?.setFrameSize(NSSize(width: rowWidth, height: h*CGFloat(rows.count)))
        for (i,row) in rows.enumerated() {
            row.frame = NSRect(x: 0, y: CGFloat(i)*h, width: rowWidth, height: h)
            row.font = face(max(13,min(20*s,h*0.68)))
        }
        needsDisplay = true
    }

    @objc private func filter() {
        let f = factions.indexOfSelectedItem, category = categories.indexOfSelectedItem
        let ids = catalog.decks.indices.filter { i in
            let d = catalog.decks[i]
            return (f == 0 || f == d.f) && (category == 0 || d.tags.contains(category))
        }
        let grouped = Dictionary(grouping: ids) { catalog.decks[$0].family }
        groups = grouped.values.sorted { $0[0] < $1[0] }
        decks.removeAllItems()
        decks.isEnabled = !groups.isEmpty
        for group in groups {
            let first = catalog.decks[group[0]]
            decks.addItem(withTitle: group.count == 1 ? first.name : "\(first.family)  ·  \(group.count)")
        }
        if groups.isEmpty {
            decks.addItem(withTitle: "Нет колод")
            variants.removeAllItems()
            variants.isHidden = true
            generation += 1
            header = "Нет колод по выбранным фильтрам"
            tip = "Выберите другую категорию или все фракции."
            change = ""
            rows.removeAll()
            list.documentView = nil
            pictures.removeAll()
            selected = ""
            pinned = false
            image = nil
            setAccessibilityLabel(header)
            needsLayout = true
            needsDisplay = true
            return
        }
        decks.selectItem(at: 0)
        changeFamily()
    }

    @objc private func changeFamily() {
        let i = decks.indexOfSelectedItem
        guard groups.indices.contains(i) else { return }
        let group = groups[i]
        variants.removeAllItems()
        variants.isHidden = group.count < 2
        for (number,index) in group.enumerated() {
            variants.addItem(withTitle: "\(number+1)/\(group.count)  ·  \(catalog.decks[index].name)")
            variants.lastItem?.tag = index
        }
        variants.selectItem(at: 0)
        changeDeck()
    }

    @objc private func changeDeck() {
        guard let index = variants.selectedItem?.tag else { return }
        let deck = catalog.decks[index]
        header = "\(factions.itemTitle(at: deck.f)) · \(deck.count) карт · \(deck.source)"
        if categories.indexOfSelectedItem == 2 { header += " · Кандидат" }
        tip = deck.tip
        change = deck.change
        let panel = RowPanel(frame: .zero)
        rows.removeAll()
        for (i,pair) in ([[deck.leader, 1]] + deck.cards).enumerated() {
            let key = String(pair[0])
            let row = CardRow(frame: .zero)
            row.title = (i == 0 ? "Лидер · " : "") + (catalog.details[key]?.name ?? catalog.names[key] ?? key)
            row.count = i == 0 ? "" : "×\(pair[1])"
            row.toolTip = row.title + " " + row.count + " · Нажмите, чтобы закрепить или открепить"
            row.isBordered = false
            row.hover = { [weak self] in if self?.pinned == false && self?.selected != key { self?.showCard(key) } }
            row.target = self
            row.action = #selector(selectCard(_:))
            row.tag = pair[0]
            panel.addSubview(row)
            rows.append(row)
        }
        list.documentView = panel
        needsLayout = true
        layoutSubtreeIfNeeded()
        panel.scroll(.zero)
        pinned = false
        pictures = [:]
        generation += 1
        showCard(String(deck.cards.first?[0] ?? deck.leader))
        let request = generation
        if !catalog.details.isEmpty {
            load(index) { [weak self] values in
                guard let self, self.generation == request else { return }
                self.pictures = values
                self.showCard(self.selected)
            }
        }
    }

    @objc private func selectCard(_ sender: NSButton) {
        let key = String(sender.tag)
        pinned = !pinned || selected != key
        showCard(key)
    }

    private func showCard(_ key: String) {
        selected = key
        for row in rows {
            row.active = String(row.tag) == selected
            row.locked = row.active && pinned
            row.needsDisplay = true
        }
        image = pictures[key].flatMap { Data(base64Encoded: $0) }.flatMap { NSImage(data: $0) }
        let card = catalog.details[key]
        name = card?.name ?? catalog.names[key] ?? key
        effect = card?.text ?? "Для описаний и иллюстраций подготовьте клиент Open Beta 0.9.24.3.432."
        metal = card?.info.hasPrefix("Бронза") == true ? "Bronze" : card?.info.hasPrefix("Серебро") == true ? "Silver" : "Gold"
        setAccessibilityLabel(name + ". " + effect)
        needsDisplay = true
    }

    override func draw(_ dirtyRect: NSRect) {
        let s = scale, m = margin, w = bounds.width-2*m
        NSColor(patternImage: Ornament.images["Wood"]!).setFill()
        bounds.fill()
        let inner = bounds.insetBy(dx: 7, dy: 7)
        ink.setFill()
        inner.fill()
        rim(inner)
        let line = list.frame.minY-12*s
        let labelWidth = variants.isHidden ? w : variants.frame.minX-m-8*s
        paint(header, NSRect(x: m, y: 66*s, width: labelWidth, height: 34*s), 18*s)
        let hint = NSAttributedString(string: tip, attributes: [.font: face(16*s), .foregroundColor: ivory])
        hint.draw(with: NSRect(x: m, y: 105*s, width: w, height: 46*s), options: [.usesLineFragmentOrigin, .usesFontLeading])
        if !change.isEmpty { paint(change, NSRect(x: m, y: 150*s, width: w, height: 25*s), 16*s, gold) }
        gold.setFill()
        NSRect(x: m, y: line, width: w, height: 1).fill()
        paint("◆", NSRect(x: 0, y: line-12*s, width: bounds.width, height: 24*s), 14*s, gold, centered: true)
        guard !groups.isEmpty else { return }
        rim(list.frame.insetBy(dx: -2, dy: -2))
        drawPortrait(in: pane)
    }

    private func drawPortrait(in area: NSRect) {
        fits = false
        let s = scale
        let style = NSMutableParagraphStyle()
        style.alignment = .center
        let body = NSAttributedString(string: effect, attributes: [.font: face(max(13,19*s)), .foregroundColor: ivory, .paragraphStyle: style])
        let width = min(area.width-34*s, max(340*s, area.height*0.67))
        let textHeight = ceil(body.boundingRect(with: NSSize(width: width-32*s, height: 1000),
            options: [.usesLineFragmentOrigin,.usesFontLeading]).height)+3
        let labelH = 64*s+textHeight
        let artW = floor(min(width, (area.height-labelH)*400/510))
        guard artW > 0 else { return }
        let art = NSRect(x: area.midX-artW/2, y: area.minY, width: artW, height: artW*510/400)
        let plaque = NSRect(x: area.midX-width/2, y: art.maxY, width: width, height: labelH)
        fits = area.insetBy(dx: -1, dy: -1).contains(plaque) && area.insetBy(dx: -1, dy: -1).contains(art)
        let inside = art.insetBy(dx: art.width*0.021, dy: art.width*0.021)
        NSColor(patternImage: Ornament.images["Leather"]!).setFill()
        plaque.fill()
        inside.fill()
        if let image {
            let crop = image.size.width * inside.height / inside.width
            let src = NSRect(x: 0, y: (image.size.height-crop)/2, width: image.size.width, height: crop)
            image.draw(in: inside, from: src, operation: .sourceOver, fraction: 1, respectFlipped: true, hints: nil)
        } else {
            let crest = inside.insetBy(dx: inside.width*0.27, dy: (inside.height-inside.width*0.46)/2)
            NSApp.applicationIconImage.draw(in: crest, from: .zero, operation: .sourceOver, fraction: 0.85, respectFlipped: true, hints: nil)
        }
        Ornament.place(metal, art)
        let f = catalog.decks[variants.selectedItem?.tag ?? 0].f
        let dyes: [NSColor] = [.brown, .brown, .systemGreen, .systemRed, .systemBlue, .systemPurple]
        let tint = dyes[f].blended(withFraction: 0.38, of: .black) ?? ink
        let flag = NSBezierPath()
        func point(_ x: CGFloat,_ y: CGFloat) -> NSPoint { NSPoint(x: art.minX+x*artW/400, y: art.minY+y*artW/400) }
        flag.move(to: point(-10,30))
        for p in [point(41,32),point(41,282),point(15,240),point(-10,282)] { flag.line(to:p) }
        flag.close()
        NSGradient(colors: [tint, tint.highlight(withLevel: 0.22) ?? tint, tint])?.draw(in: flag, angle: 0)
        gold.setStroke()
        flag.stroke()
        Ornament.place("Clasp", NSRect(x: art.minX-19*artW/400, y: art.minY-7*artW/400, width: artW*0.22, height: artW*0.2575))
        NSGradient(starting: .clear, ending: NSColor.black.withAlphaComponent(0.6))?.draw(in: plaque, angle: 90)
        rim(plaque)
        let title = name.uppercased()
        var size = 25*s
        while size > 12 && (title as NSString).size(withAttributes: [.font: face(size)]).width > width-20*s { size -= 1 }
        paint(title, NSRect(x: plaque.minX+8*s, y: plaque.minY+6*s, width: width-16*s, height: 39*s), size, ivory, centered: true)
        body.draw(with: NSRect(x: plaque.minX+16*s, y: plaque.minY+48*s, width: width-32*s, height: textHeight),
                  options: [.usesLineFragmentOrigin, .usesFontLeading])
    }

    // Synthetic prose as long as the longest client description. No game files in CI.
    func verifyLongCard() -> Bool {
        name = "Проверка длинного описания"
        effect = String(repeating: "Длинное описание карты в окне. ", count: 8) + "Конец."
        metal = "Silver"
        needsDisplay = true
        guard let bitmap = bitmapImageRepForCachingDisplay(in: bounds) else { return false }
        cacheDisplay(in: bounds, to: bitmap)
        return fits
    }

    func verifySelection() -> Bool {
        guard let row = rows.first else { return false }
        selectCard(row)
        rows.last?.hover?()
        let retained = pinned && selected == String(row.tag)
        selectCard(row)
        guard groups.count == 51, variants.numberOfItems == 8 else { return false }
        variants.selectItem(at: 3)
        changeDeck()
        guard header.contains("53732"), change.contains("Мардрём"), !pinned else { return false }
        for f in 1...5 {
            factions.selectItem(at: f)
            filter()
            if rows.isEmpty || pinned || !bounds.contains(list.frame) || !bounds.contains(pane) { return false }
        }
        categories.selectItem(at: 4)
        filter()
        guard groups.isEmpty, rows.isEmpty, !decks.isEnabled, selected.isEmpty else { return false }
        factions.selectItem(at: 0)
        for (i,total) in [78,10,10,35,9,34,19].enumerated() {
            categories.selectItem(at: i)
            filter()
            guard groups.flatMap({ $0 }).count == total, decks.isEnabled else { return false }
        }
        categories.selectItem(at: 0)
        filter()
        return retained && !pinned
    }
}
