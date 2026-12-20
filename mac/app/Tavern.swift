import AppKit

let ivory = NSColor(red: 1, green: 0.94, blue: 0.79, alpha: 1)
let gold = NSColor(red: 0.94, green: 0.73, blue: 0.34, alpha: 1)
let ink = NSColor(red: 0.03, green: 0.07, blue: 0.065, alpha: 1)

class TavernButton: NSButton {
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
        let name, tip, source, family, change: String
        let tags: [Int]
        let leader, count, f: Int
        let cards: [[Int]]
    }
    struct Detail: Decodable { let name, text, info: String }
    let names: [String:String]
    let categories: [String]
    let decks: [Deck]
    let details: [String:Detail]
}

final class TavernSettings: NSView { override var isFlipped: Bool { true } }
