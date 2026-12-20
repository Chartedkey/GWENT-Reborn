import AppKit

private let ivory = NSColor(red: 1, green: 0.94, blue: 0.79, alpha: 1)
private let gold = NSColor(red: 0.94, green: 0.73, blue: 0.34, alpha: 1)
private let ink = NSColor(red: 0.03, green: 0.07, blue: 0.065, alpha: 1)

final class TavernButton: NSButton {
    var symbol = ""
    var primary = false
    var plain = false
    var hover: (() -> Void)?
    private var hot = false
    private var tracking: NSTrackingArea?

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let tracking { removeTrackingArea(tracking) }
        let area = NSTrackingArea(rect: .zero, options: [.mouseEnteredAndExited, .activeInKeyWindow, .inVisibleRect],
                                  owner: self, userInfo: nil)
        addTrackingArea(area)
        tracking = area
    }
    override func becomeFirstResponder() -> Bool {
        let focused = super.becomeFirstResponder()
        if focused { hover?() }
        return focused
    }
    override func mouseEntered(with event: NSEvent) { hot = true; needsDisplay = true; hover?() }
    override func mouseExited(with event: NSEvent) { hot = false; needsDisplay = true }
    override func draw(_ dirtyRect: NSRect) {
        let focused = window?.firstResponder === self
        let lit = (hot || isHighlighted || focused) && isEnabled
        if !plain {
            let path = NSBezierPath(roundedRect: bounds.insetBy(dx: 1, dy: 1), xRadius: 8, yRadius: 8)
            let base = primary ? NSColor(red: 0.52, green: 0.25, blue: 0.035, alpha: 1) : ink
            NSGradient(starting: base.blended(withFraction: lit ? 0.36 : 0.08, of: gold)!, ending: base.shadow(withLevel: 0.55)!)?.draw(in: path, angle: 90)
            (lit ? ivory : gold).setStroke()
            path.lineWidth = primary || focused ? 2 : 1
            path.stroke()
        }
        let color = isEnabled ? (lit ? gold : ivory) : .gray
        let paragraph = NSMutableParagraphStyle()
        paragraph.alignment = .center
        paragraph.lineBreakMode = .byTruncatingTail
        let face = font ?? .systemFont(ofSize: 15)
        let space: CGFloat = symbol.isEmpty ? 0 : bounds.height
        if !symbol.isEmpty, let icon = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)?
            .withSymbolConfiguration(.init(paletteColors: [gold])) {
            icon.draw(in: NSRect(x: space*0.52, y: space*0.23, width: space*0.54, height: space*0.54))
        }
        let line = ceil(face.ascender - face.descender + face.leading)
        (title as NSString).draw(in: NSRect(x: space, y: (bounds.height-line)/2, width: bounds.width-space, height: line+2),
                                withAttributes: [.foregroundColor: color, .font: face, .paragraphStyle: paragraph])
    }
}

final class TavernView: NSView {
    override var isFlipped: Bool { true }
    let buttons = (0..<7).map { _ in TavernButton(frame: .zero) }
    let network = NSTextField(labelWithString: "")
    let notice = NSTextField(labelWithString: "")
    let version = NSTextField(labelWithString: "")
    private let scene = NSImage(contentsOf: Bundle.main.resourceURL!.appendingPathComponent("Tavern.png"))!
    var animated = true
    private var timer: Timer?
    private var scale: CGFloat { min(bounds.width/1536, bounds.height/1024) }
    private func rect(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat) -> NSRect {
        let s = scale
        return NSRect(x: bounds.midX+(x-768)*s, y: bounds.midY+(y-512)*s, width: w*s, height: h*s)
    }

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        for (i, title) in ["Профили", "ИГРАТЬ", "Стартовые колоды", "Боты", "Настройки", "Собрать журналы", "Проверить обновления"].enumerated() {
            let b = buttons[i]
            b.title = title
            b.isBordered = false
            b.primary = i == 1
            b.plain = i == 0 || i == 6
            b.symbol = ["", "", "rectangle.stack", "cpu", "gearshape", "doc.text", ""][i]
            addSubview(b)
        }
        buttons[1].keyEquivalent = "\r"
        for label in [network, notice, version] {
            label.textColor = ivory
            label.alignment = .center
            label.lineBreakMode = .byTruncatingTail
            addSubview(label)
        }
        version.alignment = .left
    }
    required init?(coder: NSCoder) { nil }
    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        timer?.invalidate()
        guard window != nil else { return }
        timer = Timer.scheduledTimer(withTimeInterval: 0.12, repeats: true) { [weak self] _ in
            guard let self, self.animated, self.window?.isKeyWindow == true, !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion else { return }
            self.setNeedsDisplay(self.rect(1170, 170, 366, 400))
        }
    }
    override func layout() {
        super.layout()
        let frames = [rect(450,316,636,55),rect(495,434,544,101),rect(499,559,538,72),rect(499,645,538,72),
                      rect(499,731,538,72),rect(499,817,538,72),rect(1110,948,410,58)]
        for (i, b) in buttons.enumerated() {
            b.frame = frames[i]
            b.font = NSFont(name: "Georgia", size: max(12, [33,60,30,30,30,30,22][i] * scale))
        }
        network.frame = rect(380,372,776,50)
        notice.frame = rect(40,901,1456,42)
        version.frame = rect(38,963,440,48)
        for label in [version, notice, network] {
            label.font = NSFont(name: "Georgia", size: max(12, (label === network ? 23 : 21) * scale))
        }
    }
    override func draw(_ dirtyRect: NSRect) {
        ink.setFill()
        bounds.fill()
        scene.draw(in: rect(0,0,1536,1024), from: .zero, operation: .sourceOver, fraction: 1, respectFlipped: true, hints: nil)
        guard animated, window?.isKeyWindow == true, !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion else { return }
        for (x,y) in [(1271,400),(1343,290),(1430,455)] {
            let glow = NSColor.orange.withAlphaComponent(CGFloat.random(in: 0.06...0.22))
            NSGradient(starting: glow, ending: .clear)?.draw(in: rect(CGFloat(x-86), CGFloat(y-86),172,172), relativeCenterPosition: .zero)
        }
    }
}

struct TavernCatalog: Decodable {
    struct Deck: Decodable {
        let name, tip, source: String
        let leader, count, f: Int
        let cards: [[Int]]
    }
    struct Detail: Decodable { let name, text, info: String }
    let names: [String:String]
    let decks: [Deck]
    let details: [String:Detail]
}

final class DeckBrowser: NSView {
    private let catalog: TavernCatalog
    private let factions = NSPopUpButton()
    private let decks = NSPopUpButton()
    private let tip = NSTextField(wrappingLabelWithString: "")
    private let list = NSScrollView()
    private let image = NSImageView()
    private let detail = NSTextField(wrappingLabelWithString: "")
    private let load: (Int, @escaping ([String:String]) -> Void) -> Void
    private var selected = ""
    private var pinned = false
    private var pictures = [String:String]()
    private var generation = 0

    init(_ catalog: TavernCatalog, load: @escaping (Int, @escaping ([String:String]) -> Void) -> Void) {
        self.catalog = catalog
        self.load = load
        super.init(frame: NSRect(x: 0, y: 0, width: 660, height: 448))
        wantsLayer = true
        layer?.backgroundColor = ink.cgColor
        factions.addItems(withTitles: ["Все фракции", "Нильфгаард", "Скоя’таэли", "Чудовища", "Север", "Скеллиге"])
        factions.frame = NSRect(x: 12, y: 403, width: 200, height: 32)
        decks.frame = NSRect(x: 220, y: 403, width: 425, height: 32)
        factions.target = self
        decks.target = self
        factions.action = #selector(filter)
        decks.action = #selector(changeDeck)
        tip.frame = NSRect(x: 18, y: 328, width: 624, height: 72)
        tip.textColor = ivory
        list.frame = NSRect(x: 12, y: 12, width: 310, height: 314)
        list.hasVerticalScroller = true
        list.drawsBackground = false
        image.frame = NSRect(x: 415, y: 165, width: 112, height: 159)
        image.imageScaling = .scaleProportionallyUpOrDown
        detail.frame = NSRect(x: 333, y: 8, width: 313, height: 152)
        detail.textColor = ivory
        detail.alignment = .center
        for v: NSView in [factions, decks, tip, list, image, detail] { addSubview(v) }
        filter()
    }
    required init?(coder: NSCoder) { nil }
    @objc private func filter() {
        decks.removeAllItems()
        let f = factions.indexOfSelectedItem
        for (index, deck) in catalog.decks.enumerated() where f == 0 || deck.f == f {
            decks.addItem(withTitle: deck.name)
            decks.lastItem?.tag = index
        }
        changeDeck()
    }
    @objc private func changeDeck() {
        guard let index = decks.selectedItem?.tag else { return }
        let deck = catalog.decks[index]
        tip.stringValue = "\(factions.itemTitle(at: deck.f)) · \(deck.count) карт · \(deck.source)\n\(deck.tip)"
        let rows = [[deck.leader, 1]] + deck.cards
        let panel = NSView(frame: NSRect(x: 0, y: 0, width: 288, height: CGFloat(rows.count*35)))
        for (i, pair) in rows.enumerated() {
            let key = String(pair[0])
            let row = TavernButton(frame: NSRect(x: 1, y: CGFloat((rows.count-1-i)*35), width: 286, height: 34))
            row.title = (i == 0 ? "Лидер · " : "\(pair[1]) × ") + (catalog.details[key]?.name ?? catalog.names[key] ?? key)
            row.toolTip = row.title
            row.hover = { [weak self] in if self?.pinned == false { self?.showCard(key) } }
            row.target = self
            row.action = #selector(selectCard(_:))
            row.tag = pair[0]
            panel.addSubview(row)
        }
        list.documentView = panel
        panel.scroll(NSPoint(x: 0, y: max(0, panel.frame.height-list.contentSize.height)))
        pinned = false
        pictures = [:]
        generation += 1
        showCard(String(deck.leader))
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
    func verifySelection() -> Bool {
        guard let row = list.documentView?.subviews.first as? TavernButton else { return false }
        selectCard(row)
        let retained = pinned && selected == String(row.tag)
        selectCard(row)
        return retained && !pinned
    }
    private func showCard(_ key: String) {
        selected = key
        image.image = pictures[key].flatMap { Data(base64Encoded: $0) }.flatMap { NSImage(data: $0) }
        if let card = catalog.details[key] {
            detail.stringValue = "\(card.name) · \(card.info)\n\n\(card.text)"
        } else {
            detail.stringValue = (catalog.names[key] ?? key) + "\n\nДля описаний и иллюстраций подготовьте клиент Open Beta 0.9.24.3.432."
        }
        if pinned { detail.stringValue = "◆ Закреплено · Нажмите ещё раз\n" + detail.stringValue }
        detail.toolTip = detail.stringValue
    }
}

final class TavernSettings: NSView { override var isFlipped: Bool { true } }
