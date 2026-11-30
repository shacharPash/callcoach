import AppKit

let size = 1024.0
let img = NSImage(size: NSSize(width: size, height: size))
img.lockFocus()
let bg = NSBezierPath(roundedRect: NSRect(x: 100, y: 100, width: 824, height: 824), xRadius: 185, yRadius: 185)
NSGradient(starting: NSColor(calibratedRed: 0.27, green: 0.33, blue: 0.86, alpha: 1),
           ending: NSColor(calibratedRed: 0.13, green: 0.12, blue: 0.42, alpha: 1))!.draw(in: bg, angle: -90)
// A compass, designed on a 130x130 tile with the origin at the top left, scaled to the rounded square.
let scale = 824.0 / 130
func at(_ x: Double, _ y: Double) -> NSPoint { NSPoint(x: 100 + x * scale, y: 924 - y * scale) }
let radius = 36 * scale
let center = at(65, 65)
let ring = NSBezierPath(ovalIn: NSRect(x: center.x - radius, y: center.y - radius, width: radius * 2, height: radius * 2))
let needle = NSBezierPath()
needle.move(to: at(80, 50))
for point in [at(71, 71), at(50, 80), at(59, 59)] { needle.line(to: point) }
needle.close()
NSColor.white.setStroke()
for path in [ring, needle] {
    path.lineWidth = 7 * scale
    path.lineJoinStyle = .round
    path.lineCapStyle = .round
    path.stroke()
}
img.unlockFocus()
let rep = NSBitmapImageRep(data: img.tiffRepresentation!)!
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
