import AppKit

let destination = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
for (name, pixels) in [("16x16", 16), ("16x16@2x", 32), ("32x32", 32), ("32x32@2x", 64),
                       ("128x128", 128), ("128x128@2x", 256), ("256x256", 256),
                       ("256x256@2x", 512), ("512x512", 512), ("512x512@2x", 1024)] {
    let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: pixels, pixelsHigh: pixels,
                                  bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                  colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    let context = NSGraphicsContext(bitmapImageRep: bitmap)!
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = context
    let scale = CGFloat(pixels) / 512
    context.cgContext.scaleBy(x: scale, y: scale)
    let box = NSBezierPath(roundedRect: NSRect(x: 38, y: 38, width: 436, height: 436), xRadius: 99, yRadius: 99)
    let top = NSColor(red: 0.18, green: 0.19, blue: 0.24, alpha: 1)
    let bottom = NSColor(red: 0.06, green: 0.07, blue: 0.09, alpha: 1)
    NSGradient(starting: bottom, ending: top)!.draw(in: box, angle: 90)
    let gold = NSColor(red: 0.86, green: 0.70, blue: 0.43, alpha: 1)
    for y: CGFloat in [162, 241, 320] {
        let row = NSBezierPath(roundedRect: NSRect(x: 127, y: y, width: 258, height: 53), xRadius: 12, yRadius: 12)
        gold.setStroke()
        row.lineWidth = 9
        row.stroke()
        gold.setFill()
        NSBezierPath(ovalIn: NSRect(x: 154, y: y + 20, width: 13, height: 13)).fill()
        NSBezierPath(roundedRect: NSRect(x: 290, y: y + 22, width: 57, height: 8), xRadius: 4, yRadius: 4).fill()
    }
    NSGraphicsContext.restoreGraphicsState()
    try bitmap.representation(using: .png, properties: [:])!
        .write(to: destination.appendingPathComponent("icon_\(name).png"))
}
