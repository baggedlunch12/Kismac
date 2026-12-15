#!/bin/zsh
# Rebuild AppIcon.icns from icon.svg. Only needed after changing the icon.
set -e
cd -- "${0:A:h}"
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
mkdir "$work/AppIcon.iconset"
cat > "$work/draw.swift" <<'SWIFT'
import AppKit
let args = CommandLine.arguments, image = NSImage(contentsOfFile: args[1])!
for (name, size) in [("16x16", 16), ("16x16@2x", 32), ("32x32", 32), ("32x32@2x", 64), ("128x128", 128), ("128x128@2x", 256),
                     ("256x256", 256), ("256x256@2x", 512), ("512x512", 512), ("512x512@2x", 1024)] {
    let map = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: size, pixelsHigh: size, bitsPerSample: 8, samplesPerPixel: 4,
                               hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: map)
    image.draw(in: NSRect(x: 0, y: 0, width: size, height: size))
    try! map.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: "\(args[2])/icon_\(name).png"))
}
SWIFT
swift "$work/draw.swift" icon.svg "$work/AppIcon.iconset"
iconutil -c icns "$work/AppIcon.iconset" -o AppIcon.icns
