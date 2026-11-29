import AppKit

/// Menu bar template glyph for Bip.
enum BipMenuBarGlyph {
    /// BIP's identity at menu bar size: the cat-loaf head from the app icon with its two
    /// flat-lidded eyes cut out, drawn from the same geometry as `assets/brand/build_brand.py`
    /// (1000-unit design grid) so it stays crisp at every scale as a template image.
    static func make() -> NSImage {
        let size = NSSize(width: 20, height: 18)
        let image = NSImage(size: size, flipped: true) { _ in
            // Head spans x 132...868, y 186...806 on the design grid; fit it to 15.5 pt tall.
            let scale: CGFloat = 15.5 / 620
            let originX = (size.width - 736 * scale) / 2 - 132 * scale
            let originY = (size.height - 620 * scale) / 2 - 186 * scale
            func point(_ x: CGFloat, _ y: CGFloat) -> NSPoint {
                NSPoint(x: originX + x * scale, y: originY + y * scale)
            }
            let head = NSBezierPath()
            head.move(to: point(500, 300))
            head.line(to: point(612, 300))
            head.curve(to: point(650, 281), controlPoint1: point(628, 300), controlPoint2: point(640, 293))
            head.line(to: point(712, 207))
            head.curve(to: point(769, 219), controlPoint1: point(730, 186), controlPoint2: point(762, 192))
            head.line(to: point(790, 300))
            head.curve(to: point(868, 528), controlPoint1: point(838, 360), controlPoint2: point(868, 440))
            head.curve(to: point(500, 806), controlPoint1: point(868, 700), controlPoint2: point(712, 806))
            head.curve(to: point(132, 528), controlPoint1: point(288, 806), controlPoint2: point(132, 700))
            head.curve(to: point(210, 300), controlPoint1: point(132, 440), controlPoint2: point(162, 360))
            head.line(to: point(231, 219))
            head.curve(to: point(288, 207), controlPoint1: point(238, 192), controlPoint2: point(270, 186))
            head.line(to: point(350, 281))
            head.curve(to: point(388, 300), controlPoint1: point(360, 293), controlPoint2: point(372, 300))
            head.close()
            // Eyes are larger than in the icon so the cut-outs survive at 16 px.
            let eyeWidth: CGFloat = 176
            let eyeHeight: CGFloat = 112
            let eyeTop: CGFloat = 468
            for eyeCenterX in [CGFloat(382), CGFloat(618)] {
                let left = eyeCenterX - eyeWidth / 2
                let right = eyeCenterX + eyeWidth / 2
                head.move(to: point(left, eyeTop))
                head.line(to: point(right, eyeTop))
                head.curve(
                    to: point(eyeCenterX, eyeTop + eyeHeight),
                    controlPoint1: point(right, eyeTop + eyeHeight * 0.72),
                    controlPoint2: point(eyeCenterX + eyeWidth * 0.28, eyeTop + eyeHeight)
                )
                head.curve(
                    to: point(left, eyeTop),
                    controlPoint1: point(eyeCenterX - eyeWidth * 0.28, eyeTop + eyeHeight),
                    controlPoint2: point(left, eyeTop + eyeHeight * 0.72)
                )
                head.close()
            }
            head.windingRule = .evenOdd
            NSColor.black.setFill()
            head.fill()
            return true
        }
        image.isTemplate = true
        return image
    }
}
