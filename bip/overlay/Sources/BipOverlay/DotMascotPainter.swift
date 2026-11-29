import BipOverlayCore
import SwiftUI

// MARK: - Bip, the blue dot: painter
//
// Draws one `DotPose`. The dense fur is baked once per process into two bitmaps (blue and
// crimson, the same recipe as the HTML reference); a frame costs two image draws, about 420 live
// guard hairs in six paths and the face. This file depends on SwiftUI and BipOverlayCore only.

/// The reference page's generator (mulberry32), so the baked fur is the same strand for strand.
private struct DotFurRandom {
    private var state: UInt32

    init(seed: UInt32) { state = seed }

    mutating func next() -> Double {
        state &+= 0x6D2B_79F5
        var t = (state ^ (state >> 15)) &* (1 | state)
        t = (t &+ ((t ^ (t >> 7)) &* (61 | t))) ^ t
        return Double(t ^ (t >> 14)) / 4_294_967_296.0
    }
}

private struct DotRGB {
    var r: Double
    var g: Double
    var b: Double

    static let white = DotRGB(r: 1.0, g: 1.0, b: 1.0)
    static let navy = DotRGB(r: 10.0 / 255.0, g: 8.0 / 255.0, b: 34.0 / 255.0)
    static let sky = DotRGB(r: 0x3B / 255.0, g: 0x9B / 255.0, b: 1.0)
    static let crimson = DotRGB(r: 0xEF / 255.0, g: 0x44 / 255.0, b: 0x44 / 255.0)

    func mixed(_ other: DotRGB, _ amount: Double) -> DotRGB {
        let t = min(max(amount, 0.0), 1.0)
        return DotRGB(r: r + (other.r - r) * t, g: g + (other.g - g) * t, b: b + (other.b - b) * t)
    }

    func cgColor(_ alpha: Double = 1.0) -> CGColor {
        CGColor(srgbRed: r, green: g, blue: b, alpha: alpha)
    }

    func color(_ alpha: Double = 1.0) -> Color {
        Color(.sRGB, red: r, green: g, blue: b, opacity: min(max(alpha, 0.0), 1.0))
    }
}

/// The fur palette of one body colour.
private struct DotPalette {
    let base: DotRGB
    let light: DotRGB
    let dark: DotRGB
    let deep: DotRGB

    init(_ base: DotRGB) {
        self.base = base
        light = base.mixed(.white, 0.42)
        dark = base.mixed(.navy, 0.45)
        deep = base.mixed(.navy, 0.7)
    }

    /// `1` lit side, `0.5` the body colour, `0` shadow side, below zero the shaded lower right.
    func strand(_ level: Double) -> DotRGB {
        if level > 0.5 { return base.mixed(light, (level - 0.5) * 2.0) }
        if level >= 0.0 { return dark.mixed(base, level * 2.0) }
        return dark.mixed(deep, -level * 1.6)
    }
}

/// One live guard hair on the rim, in design units around the centre of the ball.
private struct DotGuardHair {
    let angle: Double
    let rootX: Double
    let rootY: Double
    let softOffset: Double
    let spikyOffset: Double
    let softLength: Double
    let spikyLength: Double
    let flex: Double
    let bucket: Int
}

/// Baked once per process: the two fur bitmaps and the guard hairs.
private final class DotFurAtlas: @unchecked Sendable {
    static let radius = 30.0
    static let buckets = 6
    static let pixelsPerUnit = 4
    static let shared = DotFurAtlas()

    let blue: Image?
    let crimson: Image?
    let hairs: [DotGuardHair]
    let blueBuckets: [DotRGB]
    let crimsonBuckets: [DotRGB]
    let brow: DotRGB

    private init() {
        let sky = DotPalette(.sky)
        let red = DotPalette(.crimson)
        blue = Self.bake(sky).map { Image(decorative: $0, scale: 1.0) }
        crimson = Self.bake(red).map { Image(decorative: $0, scale: 1.0) }
        brow = red.deep

        // Typed steps: the one-line closure hit "unable to type-check this expression in reasonable time"
        // on some Xcode toolchains.
        let bucketCount = Double(Self.buckets)
        let levels: [Double] = (0..<Self.buckets).map { (i: Int) -> Double in
            let x: Double = Double(i) + 0.5
            let t: Double = x / bucketCount
            return -0.3 + 1.3 * t
        }
        blueBuckets = levels.map(sky.strand)
        crimsonBuckets = levels.map(red.strand)

        var rnd = DotFurRandom(seed: 23)
        let r = Self.radius
        var hairs: [DotGuardHair] = []
        hairs.reserveCapacity(420)
        for _ in 0..<420 {
            let angle = rnd.next() * 2.0 * .pi
            let distance = r - 2.5 + rnd.next() * 1.5
            let x = cos(angle) * distance
            let y = sin(angle) * distance
            let level = Self.light(x: x, y: y) + (rnd.next() - 0.5) * 0.3 - Self.shade(x: x, y: y) * 0.9
            let slot = Int(((level + 0.3) / 1.3) * Double(Self.buckets))
            hairs.append(DotGuardHair(
                angle: angle,
                rootX: x,
                rootY: y,
                softOffset: (rnd.next() - 0.5) * 1.1,
                spikyOffset: (rnd.next() - 0.5) * 0.22,
                softLength: 1.4 + rnd.next() * 1.9,
                spikyLength: 4.0 + rnd.next() * 4.5,
                flex: 0.55 + rnd.next() * 0.65,
                bucket: min(Self.buckets - 1, max(0, slot))
            ))
        }
        self.hairs = hairs
    }

    /// Light comes from the upper left.
    private static func light(x: Double, y: Double) -> Double {
        -(x * 0.6 + y * 0.75) / radius * 0.5 + 0.5
    }

    /// Opacity of the lower-right shade at a point (the reference's source-atop gradient).
    private static func shade(x: Double, y: Double) -> Double {
        let r = radius
        let ax = -r * 0.4, ay = -r * 0.5, bx = r * 0.75, by = r * 0.9
        let t = min(max(((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / ((bx - ax) * (bx - ax) + (by - ay) * (by - ay)), 0.0), 1.0)
        return t < 0.55 ? 0.05 * t / 0.55 : 0.05 + 0.45 * (t - 0.55) / 0.45
    }

    /// The reference's `bake(hex, false)` with every length halved (its ball has radius 60).
    private static func bake(_ palette: DotPalette) -> CGImage? {
        let side = 100 * pixelsPerUnit
        guard let space = CGColorSpace(name: CGColorSpace.sRGB),
              let context = CGContext(
                  data: nil,
                  width: side,
                  height: side,
                  bitsPerComponent: 8,
                  bytesPerRow: 0,
                  space: space,
                  bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
              )
        else { return nil }

        let r = radius
        context.translateBy(x: 0.0, y: CGFloat(side))
        context.scaleBy(x: CGFloat(pixelsPerUnit), y: -CGFloat(pixelsPerUnit))
        context.translateBy(x: 50.0, y: 50.0)
        context.setLineCap(.round)

        // Gradient core
        if let gradient = CGGradient(
            colorsSpace: space,
            colors: [palette.light.cgColor(), palette.base.cgColor(), palette.dark.cgColor()] as CFArray,
            locations: [0.0, 0.55, 1.0]
        ) {
            context.saveGState()
            context.addEllipse(in: CGRect(x: -(r - 1.0), y: -(r - 1.0), width: (r - 1.0) * 2.0, height: (r - 1.0) * 2.0))
            context.clip()
            context.drawRadialGradient(
                gradient,
                startCenter: CGPoint(x: -r * 0.35, y: -r * 0.42),
                startRadius: r * 0.1,
                endCenter: .zero,
                endRadius: r * 1.05,
                options: [.drawsBeforeStartLocation, .drawsAfterEndLocation]
            )
            context.restoreGState()
        }

        var rnd = DotFurRandom(seed: 11)
        func strand(count: Int, alpha: Double, width: Double, sag: Double, place: (inout DotFurRandom) -> (Double, Double), jitter: Double, spread: Double, length: (Double, Double)) {
            context.setLineWidth(width)
            for _ in 0..<count {
                let (angle, distance) = place(&rnd)
                let x = cos(angle) * distance
                let y = sin(angle) * distance
                let level = light(x: x, y: y) + (rnd.next() - 0.5) * jitter
                let direction = angle + (rnd.next() - 0.5) * spread
                let reach = length.0 + rnd.next() * length.1
                context.setStrokeColor(palette.strand(max(0.0, level)).cgColor(alpha))
                context.move(to: CGPoint(x: x, y: y))
                context.addLine(to: CGPoint(x: x + cos(direction) * reach, y: y + sin(direction) * reach + sag))
                context.strokePath()
            }
        }
        // About 2,800 inner strands, then 760 short soft rim strands
        strand(
            count: 2800, alpha: 0.5, width: 0.55, sag: 0.5,
            place: { rnd in
                let angle = rnd.next() * 6.2832
                return (angle, rnd.next().squareRoot() * (r - 0.5))
            },
            jitter: 0.4, spread: 1.3, length: (1.5, 2.0)
        )
        strand(
            count: 760, alpha: 0.85, width: 0.65, sag: 0.0,
            place: { rnd in
                let angle = rnd.next() * 6.2832
                return (angle, r - 2.5 + rnd.next() * 1.5)
            },
            jitter: 0.3, spread: 1.1, length: (1.25, 1.75)
        )

        // Soft shade toward the lower right, only where there is fur
        if let shadeGradient = CGGradient(
            colorsSpace: space,
            colors: [palette.deep.cgColor(0.0), palette.deep.cgColor(0.05), palette.deep.cgColor(0.5)] as CFArray,
            locations: [0.0, 0.55, 1.0]
        ) {
            context.setBlendMode(.sourceAtop)
            context.drawLinearGradient(
                shadeGradient,
                start: CGPoint(x: -r * 0.4, y: -r * 0.5),
                end: CGPoint(x: r * 0.75, y: r * 0.9),
                options: [.drawsBeforeStartLocation, .drawsAfterEndLocation]
            )
        }
        return context.makeImage()
    }
}

// MARK: - Painter

enum DotMascotPainter {
    private static let ink = Color(.sRGB, red: 11.0 / 255.0, green: 13.0 / 255.0, blue: 20.0 / 255.0, opacity: 1.0)
    private static let ground = 91.0

    /// All geometry is authored in a 100 x 100 design square and scaled to the canvas.
    static func draw(_ pose: DotPose, in graphics: inout GraphicsContext, size: CGSize) {
        let atlas = DotFurAtlas.shared
        let r = DotFurAtlas.radius
        let unit = min(size.width, size.height) / 100.0
        graphics.translateBy(x: (size.width - 100.0 * unit) / 2.0, y: (size.height - 100.0 * unit) / 2.0)
        graphics.scaleBy(x: unit, y: unit)

        // 1. Ground shadow (a squashed radial gradient, shrinking as he leaves the ground)
        var shadow = graphics
        shadow.translateBy(x: 50.0 + pose.shiftX, y: ground + 2.0)
        shadow.scaleBy(x: 1.0, y: 0.18)
        let shadowRadius = r * 1.1 * (1.0 - pose.hop / 45.0) * pose.scaleX * pose.grow
        shadow.fill(
            Path(ellipseIn: CGRect(x: -shadowRadius, y: -shadowRadius, width: shadowRadius * 2.0, height: shadowRadius * 2.0)),
            with: .radialGradient(
                Gradient(colors: [Color.black.opacity(0.45), Color.black.opacity(0.0)]),
                center: .zero,
                startRadius: 0.0,
                endRadius: shadowRadius
            )
        )

        // 2. Body: leans about the ground, squashes, then rolls about its own centre
        var body = graphics
        body.translateBy(x: 50.0 + pose.shiftX, y: ground - pose.hop)
        body.rotate(by: .radians(pose.lean))
        body.scaleBy(x: pose.scaleX * pose.grow, y: pose.scaleY * pose.grow)
        body.translateBy(x: 0.0, y: -r)
        body.rotate(by: .radians(pose.roll))

        furLayers(pose, in: &body, atlas: atlas, radius: r, pressHairsToGround: true)

        // 4. Eyes: the left one is a little bigger, which is half the joke
        let turned = min(1.0, abs(pose.faceOffsetX) / 6.0)
        let spread = 9.5 * (1.0 - 0.1 * turned)
        let faceX = Double(pose.look.dx) * 4.0 + pose.faceOffsetX
        let eyeY = -2.5 + Double(pose.look.dy) * 3.5
        let leftScale = pose.eyeScale * (pose.faceOffsetX < 0.0 ? pose.farEyeScale : 1.0)
        let rightScale = pose.eyeScale * (pose.faceOffsetX > 0.0 ? pose.farEyeScale : 1.0)
        let brow = atlas.brow.color(pose.angry)
        eye(&body, x: -spread + faceX + pose.cross * 3.8, y: eyeY, rx: 3.8 * leftScale, ry: 4.9 * leftScale, lid: pose.lidLeft, side: -1.0, pose: pose, brow: brow)
        eye(&body, x: spread + faceX - pose.cross * 3.8, y: eyeY + 0.5, rx: 3.1 * rightScale, ry: 4.0 * rightScale, lid: pose.lidRight, side: 1.0, pose: pose, brow: brow)

        // 5. Mouth: a frown on guard, a wobbling wavy mouth when dizzy, a smile when pleased, an "o" while talking, otherwise none
        let mouthX = Double(pose.look.dx) * 2.5 + pose.faceOffsetX
        let mouthY = 7.5 + Double(pose.look.dy) * 2.0
        let line = StrokeStyle(lineWidth: 1.6, lineCap: .round)
        if pose.frown > 0.5 {
            var frown = Path()
            frown.move(to: CGPoint(x: mouthX - 3.0, y: mouthY + 1.0))
            frown.addQuadCurve(to: CGPoint(x: mouthX + 3.0, y: mouthY + 1.0), control: CGPoint(x: mouthX, y: mouthY - 0.9))
            body.stroke(frown, with: .color(ink.opacity(pose.frown)), style: line)
        } else if pose.dizzy > 0.35 {
            var wavy = Path()
            let halfW = 4.2
            let wavePhase = pose.furRipple.phase * 0.7
            let amp = 1.25 * pose.dizzy
            let steps = 16
            for i in 0...steps {
                let u = Double(i) / Double(steps)
                let px = mouthX - halfW + u * halfW * 2.0
                let py = mouthY + sin(u * 2.0 * .pi * 1.5 + wavePhase) * amp
                if i == 0 {
                    wavy.move(to: CGPoint(x: px, y: py))
                } else {
                    wavy.addLine(to: CGPoint(x: px, y: py))
                }
            }
            body.stroke(
                wavy,
                with: .color(ink.opacity(min(1.0, pose.dizzy * 1.4))),
                style: StrokeStyle(lineWidth: 1.5, lineCap: .round, lineJoin: .round)
            )
        } else if pose.smile > 0.08, pose.mouthOpen < 0.15 {
            var smile = Path()
            smile.addArc(
                center: CGPoint(x: mouthX, y: mouthY - 1.5),
                radius: 3.0,
                startAngle: .degrees(90.0 - 58.0 * pose.smile),
                endAngle: .degrees(90.0 + 58.0 * pose.smile),
                clockwise: false
            )
            body.stroke(smile, with: .color(ink.opacity(min(1.0, pose.smile * 1.6))), style: line)
        } else if pose.mouthOpen > 0.03 {
            let halfWidth = 1.9 + pose.mouthWide * 1.8 + pose.mouthOpen * 0.5
            let halfHeight = 0.5 + pose.mouthOpen * 3.8
            body.fill(
                Path(ellipseIn: CGRect(x: mouthX - halfWidth, y: mouthY - halfHeight, width: halfWidth * 2.0, height: halfHeight * 2.0)),
                with: .color(ink.opacity(min(1.0, pose.mouthOpen * 8.0)))
            )
        }
    }

    /// Only Bip's fur, no shadow and no face: the crimson (or blue) baked coat and the live guard hairs,
    /// drawn into `rect` (stretched to its aspect). The notch-eyes mascot wears it on a block, behind the band.
    static func drawFur(_ pose: DotPose, in graphics: inout GraphicsContext, rect: CGRect) {
        let atlas = DotFurAtlas.shared
        let r = DotFurAtlas.radius
        var body = graphics
        body.translateBy(x: rect.midX, y: rect.midY)
        // The design ball is 2r across; the hairs reach about 1.4r, so the coat plus spikes fill `rect`.
        body.scaleBy(x: rect.width / (r * 2.6), y: rect.height / (r * 2.6))
        furLayers(pose, in: &body, atlas: atlas, radius: r, pressHairsToGround: false)
    }

    /// Steps 2 and 3 of `draw`: the baked coat (blue under crimson by `pose.red`) and the guard hairs,
    /// in a context already centred on the ball.
    private static func furLayers(
        _ pose: DotPose,
        in body: inout GraphicsContext,
        atlas: DotFurAtlas,
        radius r: Double,
        pressHairsToGround: Bool
    ) {
        let sprite = CGRect(x: -50.0, y: -50.0, width: 100.0, height: 100.0)
        if let blue = atlas.blue, let crimson = atlas.crimson {
            if pose.red < 0.995 { body.draw(blue, in: sprite) }
            if pose.red > 0.005 {
                var layer = body
                layer.opacity = min(1.0, pose.red)
                layer.draw(crimson, in: sprite)
            }
        } else {
            let tint = DotRGB.sky.mixed(.crimson, pose.red)
            body.fill(Path(ellipseIn: CGRect(x: -r, y: -r, width: r * 2.0, height: r * 2.0)), with: .color(tint.color()))
        }

        // 3. Live guard hairs: they carry the follow-through, the ripple and the bristle
        let bristle = min(max(pose.bristle, 0.0), 1.3)
        let turn = min(bristle, 1.0)
        let shrink = pose.bristle < 0.0 ? max(0.5, 1.0 + pose.bristle * 2.5) : 1.0
        let amplitude = 0.9 * pose.furRipple.amplitude
        let phase = pose.furRipple.phase
        // The wind is given in screen space; the hairs are drawn in the rolled body.
        let cosRoll = cos(-pose.roll - pose.lean)
        let sinRoll = sin(-pose.roll - pose.lean)
        let windX = (Double(pose.furWind.dx) * cosRoll - Double(pose.furWind.dy) * sinRoll) * 0.45
        let windY = (Double(pose.furWind.dx) * sinRoll + Double(pose.furWind.dy) * cosRoll) * 0.45
        // Hairs that point at the ground are pressed short, so the spikes stay inside the square.
        let floor = pressHairsToGround && abs(pose.roll) < 0.02 ? r + 7.5 / max(0.5, pose.grow * pose.scaleY) : Double.infinity
        var paths = [Path](repeating: Path(), count: DotFurAtlas.buckets)
        for hair in atlas.hairs {
            let direction = hair.angle + hair.softOffset + (hair.spikyOffset - hair.softOffset) * turn
            var length = hair.softLength + (hair.spikyLength - hair.softLength) * bristle
            length *= (1.0 + amplitude * sin(3.0 * hair.angle - phase)) * shrink
            let sway = hair.flex * (0.6 + length * 0.13)
            var reachX = cos(direction) * length + windX * sway
            var reachY = sin(direction) * length + windY * sway
            if hair.rootY + reachY > floor, reachY > 0.0 {
                let keep = max(0.0, floor - hair.rootY) / reachY
                reachX *= keep
                reachY *= keep
            }
            paths[hair.bucket].move(to: CGPoint(x: hair.rootX, y: hair.rootY))
            paths[hair.bucket].addLine(to: CGPoint(x: hair.rootX + reachX, y: hair.rootY + reachY))
        }
        let hairStyle = StrokeStyle(lineWidth: 0.65 + 0.2 * turn, lineCap: .round)
        for index in 0..<DotFurAtlas.buckets {
            let tint = atlas.blueBuckets[index].mixed(atlas.crimsonBuckets[index], pose.red)
            body.stroke(paths[index], with: .color(tint.color(0.88)), style: hairStyle)
        }
    }

    private static func eye(
        _ graphics: inout GraphicsContext,
        x: Double,
        y: Double,
        rx: Double,
        ry: Double,
        lid: Double,
        side: Double,
        pose: DotPose,
        brow: Color
    ) {
        // Animated spinning cartoon spiral eyes when dizzy / shaken rapidly.
        if pose.dizzy > 0.35 {
            let scleraRx = rx * 1.12
            let scleraRy = ry * 1.05
            let scleraRect = CGRect(x: x - scleraRx, y: y - scleraRy, width: scleraRx * 2.0, height: scleraRy * 2.0)
            let scleraPath = Path(ellipseIn: scleraRect)
            graphics.fill(scleraPath, with: .color(Color.white.opacity(0.96)))
            graphics.stroke(scleraPath, with: .color(ink), style: StrokeStyle(lineWidth: 1.1, lineCap: .round))

            // Opposite spin directions per eye for maximum cartoon wooziness.
            let spinDirection = side < 0.0 ? 1.0 : -1.0
            let spinOffset = pose.furRipple.phase * 0.85 * spinDirection
            let turns = 2.25
            let segments = 36
            let maxRx = scleraRx * 0.82
            let maxRy = scleraRy * 0.82
            var spiral = Path()
            for step in 0...segments {
                let u = Double(step) / Double(segments)
                let theta = u * turns * 2.0 * .pi * spinDirection + spinOffset
                let px = x + cos(theta) * (maxRx * u)
                let py = y + sin(theta) * (maxRy * u)
                if step == 0 {
                    spiral.move(to: CGPoint(x: px, y: py))
                } else {
                    spiral.addLine(to: CGPoint(x: px, y: py))
                }
            }
            graphics.stroke(
                spiral,
                with: .color(ink),
                style: StrokeStyle(lineWidth: 1.05, lineCap: .round, lineJoin: .round)
            )
            return
        }

        if pose.happy > 0.5 {
            var arc = Path()
            arc.addArc(center: CGPoint(x: x, y: y + 1.5), radius: rx, startAngle: .degrees(205.0), endAngle: .degrees(335.0), clockwise: false)
            graphics.stroke(arc, with: .color(ink), style: StrokeStyle(lineWidth: 1.7, lineCap: .round))
            return
        }

        let squash = (1.0 - pose.squint * 0.62) * (1.0 - 1.2 * min(pose.happy, 0.5))
        let heavyLids = pose.sleepy > 0.05
        let height = heavyLids ? ry * squash : ry * lid * squash
        if lid < 0.12 || height < 0.65 {
            var closed = Path()
            if pose.sleepy > 0.5 {
                // Asleep: a closed lid curving down
                closed.addArc(center: CGPoint(x: x, y: y - 1.2), radius: rx, startAngle: .degrees(28.0), endAngle: .degrees(152.0), clockwise: false)
            } else {
                closed.move(to: CGPoint(x: x - rx, y: y))
                closed.addLine(to: CGPoint(x: x + rx, y: y))
            }
            graphics.stroke(closed, with: .color(ink), style: StrokeStyle(lineWidth: 1.4, lineCap: .round))
            return
        }

        // On guard a slanted lid cuts the top of the eye, lower toward the nose.
        let left = x - rx - 2.0
        let right = x + rx + 2.0
        let top = y - ry - 1.5
        let outerY = top + pose.angry * ry * 0.55
        let innerY = top + pose.angry * ry * 1.3
        let leftY = side < 0.0 ? outerY : innerY
        let rightY = side < 0.0 ? innerY : outerY

        var eye = graphics
        if pose.angry > 0.01 {
            var cut = Path()
            cut.move(to: CGPoint(x: left, y: leftY))
            cut.addLine(to: CGPoint(x: right, y: rightY))
            cut.addLine(to: CGPoint(x: right, y: y + ry + 3.0))
            cut.addLine(to: CGPoint(x: left, y: y + ry + 3.0))
            cut.closeSubpath()
            eye.clip(to: cut)
        }
        // Drowsy: a flat upper lid comes down over a full-size eye.
        let lidY = y - height + 2.0 * height * (1.0 - lid)
        if heavyLids, lid < 0.995 {
            eye.clip(to: Path(CGRect(x: left, y: lidY, width: right - left, height: 2.0 * height + 4.0)))
        }
        eye.fill(Path(ellipseIn: CGRect(x: x - rx, y: y - height, width: rx * 2.0, height: height * 2.0)), with: .color(ink))
        if height > ry * 0.45 {
            let glint = max(0.8, rx * 0.3)
            eye.fill(
                Path(ellipseIn: CGRect(x: x - rx * 0.3 - glint, y: y - height * 0.38 - glint, width: glint * 2.0, height: glint * 2.0)),
                with: .color(Color.white)
            )
        }
        if heavyLids, lid < 0.9 {
            let k = (lidY - y) / height
            let half = rx * max(0.0, 1.0 - k * k).squareRoot()
            var edge = Path()
            edge.move(to: CGPoint(x: x - half, y: lidY))
            edge.addLine(to: CGPoint(x: x + half, y: lidY))
            graphics.stroke(edge, with: .color(ink), style: StrokeStyle(lineWidth: 1.0, lineCap: .round))
        }
        if pose.angry > 0.3 {
            var line = Path()
            line.move(to: CGPoint(x: left + 0.5, y: leftY - 1.0))
            line.addLine(to: CGPoint(x: right - 0.5, y: rightY - 1.0))
            graphics.stroke(line, with: .color(brow), style: StrokeStyle(lineWidth: 2.0, lineCap: .round))
        }
    }
}
