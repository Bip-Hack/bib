import BipOverlayCore
import SwiftUI

// MARK: - Bip, the funny dot

/// One fuzzy blue ball with two bead eyes and nothing else. One eye is a little bigger than the
/// other, idle plays a random gag every few seconds (wink, cross-eyed, jelly squish, hop, sideways
/// peek), the mouth exists only while he speaks, and on a block he turns crimson, bristles and frowns.
struct DotMascotRenderer: BipMascotRenderer {
    static let id = "dot"
    static let displayName = "Bip (blue dot)"

    init() {}

    func body(context: MascotRenderContext) -> some View {
        Canvas { graphics, canvasSize in
            DotMascotPainter(context: context, fur: DotFur.shared).draw(in: &graphics, size: canvasSize)
        }
    }
}

// MARK: - Fur (generated once, stroked as a handful of paths per frame)

private struct DotRandom {
    private var state: UInt64

    init(seed: UInt64) { state = seed }

    /// SplitMix64, uniform in `0..<1`. Seeded, so the fur is identical on every launch.
    mutating func next() -> Double {
        state &+= 0x9E37_79B9_7F4A_7C15
        var z = state
        z = (z ^ (z >> 30)) &* 0xBF58_476D_1CE4_E5B9
        z = (z ^ (z >> 27)) &* 0x94D0_49BB_1331_11EB
        z ^= z >> 31
        return Double(z >> 11) / 9_007_199_254_740_992.0
    }
}

/// Fur strands around the origin in design units, grouped into light buckets (0 = shadow side,
/// last = lit side) so a frame strokes `3 x buckets` paths instead of thousands of strands.
private struct DotFur: Sendable {
    static let radius = 30.0
    static let buckets = 6
    static let shared = DotFur()

    let inner: [Path]
    let soft: [Path]
    let spiky: [Path]

    private init() {
        var rng = DotRandom(seed: 11)
        let r = Self.radius
        var inner = [Path](repeating: Path(), count: Self.buckets)
        var soft = inner
        var spiky = inner

        for _ in 0..<1300 {
            let angle = rng.next() * 2.0 * .pi
            let distance = rng.next().squareRoot() * (r - 0.5)
            let x = cos(angle) * distance
            let y = sin(angle) * distance
            let index = Self.bucket(x: x, y: y, jitter: (rng.next() - 0.5) * 0.4)
            let direction = angle + (rng.next() - 0.5) * 1.3
            let length = 1.5 + rng.next() * 2.0
            inner[index].move(to: CGPoint(x: x, y: y))
            inner[index].addLine(to: CGPoint(x: x + cos(direction) * length, y: y + sin(direction) * length + 0.5))
        }
        for _ in 0..<620 {
            let angle = rng.next() * 2.0 * .pi
            let distance = r - 2.5 + rng.next() * 1.5
            let x = cos(angle) * distance
            let y = sin(angle) * distance
            let index = Self.bucket(x: x, y: y, jitter: (rng.next() - 0.5) * 0.3)
            let direction = angle + (rng.next() - 0.5) * 1.1
            let length = 1.3 + rng.next() * 1.8
            soft[index].move(to: CGPoint(x: x, y: y))
            soft[index].addLine(to: CGPoint(x: x + cos(direction) * length, y: y + sin(direction) * length))
        }
        for _ in 0..<420 {
            let angle = rng.next() * 2.0 * .pi
            let distance = r - 2.5 + rng.next() * 1.5
            let x = cos(angle) * distance
            let y = sin(angle) * distance
            let index = Self.bucket(x: x, y: y, jitter: (rng.next() - 0.5) * 0.3)
            let direction = angle + (rng.next() - 0.5) * 0.22
            let length = 4.0 + rng.next() * 4.5
            spiky[index].move(to: CGPoint(x: x, y: y))
            spiky[index].addLine(to: CGPoint(x: x + cos(direction) * length, y: y + sin(direction) * length))
        }

        self.inner = inner
        self.soft = soft
        self.spiky = spiky
    }

    /// Light comes from the upper left.
    private static func bucket(x: Double, y: Double, jitter: Double) -> Int {
        let light = -(x * 0.6 + y * 0.75) / radius * 0.5 + 0.5 + jitter
        return min(buckets - 1, max(0, Int(light * Double(buckets))))
    }
}

// MARK: - Painter

private struct DotMascotPainter {
    let context: MascotRenderContext
    let fur: DotFur

    private static let sky = MascotRGB(r: 0.231, g: 0.608, b: 1.0)
    private static let crimson = MascotRGB(r: 0.937, g: 0.267, b: 0.267)
    private static let white = MascotRGB(r: 1.0, g: 1.0, b: 1.0)
    private static let navy = MascotRGB(r: 0.04, g: 0.03, b: 0.13)
    private static let ink = Color(red: 0.043, green: 0.051, blue: 0.078)
    private static let ground = 91.0

    private struct EyePose {
        let happy: Bool
        let squint: Double
        let angry: Double
        let brow: Color
    }

    private static func smooth(_ value: Double) -> Double {
        let x = min(max(value, 0.0), 1.0)
        return x * x * (3.0 - 2.0 * x)
    }

    /// `0 -> 1 -> 0` over `duration` seconds with soft edges.
    private static func bump(_ u: Double, _ duration: Double) -> Double {
        guard u >= 0.0, u < duration else { return 0.0 }
        return smooth(u / 0.15) * smooth((duration - u) / 0.15)
    }

    /// Deterministic pseudo-random `0..<1` for a slot index: the gags need no stored state.
    private static func hash(_ value: Double) -> Double {
        let raw = sin(value * 12.9898 + 78.233) * 43758.5453
        return raw - raw.rounded(.down)
    }

    private static func blinkCurve(_ phase: Double) -> Double {
        guard phase >= 0.0, phase < 0.16 else { return 1.0 }
        return abs(phase - 0.08) / 0.08
    }

    /// All geometry is authored in a 100 x 100 design square and scaled to the canvas.
    func draw(in graphics: inout GraphicsContext, size: CGSize) {
        let unit = min(size.width, size.height) / 100.0
        graphics.translateBy(x: (size.width - 100.0 * unit) / 2.0, y: (size.height - 100.0 * unit) / 2.0)
        graphics.scaleBy(x: unit, y: unit)

        let t = context.time
        let age = context.moodAge
        let mood = context.mood
        let r = DotFur.radius

        // He stays blue while the cursor shows a cloud escalation: only a block changes his colour.
        let tint = context.tint(local: Self.sky, cloud: Self.sky, blocked: Self.crimson)
        let light = tint.mixed(with: Self.white, amount: 0.42)
        let dark = tint.mixed(with: Self.navy, amount: 0.45)
        let deep = tint.mixed(with: Self.navy, amount: 0.70)

        // Pose weights blended from the previous mood to the current one.
        let stern = context.blend { $0 == .blocked ? 1.0 : 0.0 }
        let talk = context.blend { $0 == .speaking ? 1.0 : 0.0 }
        let focus = context.blend { $0 == .thinking ? 1.0 : 0.0 }
        let wave = context.blend { $0 == .listening ? 1.0 : 0.0 }
        let act = context.blend { $0 == .acting ? 1.0 : 0.0 }
        let rest = context.blend { $0 == .idle ? 1.0 : 0.0 }
        let stretch = context.blend { [.listening: 1.06, .thinking: 0.95, .acting: 1.02][$0] ?? 1.0 }
        let eyeScale = context.blend { [.listening: 1.22, .acting: 1.08, .blocked: 0.95][$0] ?? 1.0 }

        // Idle gags: one per 4.2 s slot, chosen by a hash of the slot index.
        var wink = false
        var crossEyes = 0.0
        var peek = 0.0
        var squash = 0.0
        var hop = 0.0
        if mood == .idle {
            let slotLength = 4.2
            let slot = (t / slotLength).rounded(.down)
            let u = t - slot * slotLength - 1.4
            if u >= 0.0, age - 0.2 > u {
                switch min(4, Int(Self.hash(slot) * 5.0)) {
                case 0:
                    wink = u < 0.38
                case 1:
                    crossEyes = Self.bump(u, 1.2)
                case 2:
                    squash = u < 1.6 ? -0.13 * exp(-4.5 * u) * cos(17.0 * u) : 0.0
                case 3:
                    if u < 0.44 {
                        hop = 11.0 * sin(.pi * u / 0.44)
                    } else if u < 1.5 {
                        squash = -0.09 * exp(-7.0 * (u - 0.44)) * cos(20.0 * (u - 0.44))
                    }
                default:
                    peek = (Self.hash(slot + 0.5) < 0.5 ? -1.0 : 1.0) * Self.bump(u, 1.3)
                }
            }
        }

        // Entrance beats keyed to the age of the mood.
        var happy = false
        var shake = 0.0
        var puff = stern
        switch mood {
        case .listening:
            if age < 0.36 { hop += 9.0 * sin(.pi * age / 0.36) }
            squash += 0.07 * exp(-6.0 * age) * cos(16.0 * age)
        case .thinking:
            squash += -0.05 * exp(-9.0 * age) * cos(20.0 * age)
        case .blocked:
            puff = stern * (1.0 + 0.3 * exp(-10.0 * age) * cos(24.0 * age))
            if age < 0.3 { shake = sin(age * 90.0) * 0.02 * (1.0 - age / 0.3) }
        case .idle:
            if context.previousMood == .acting || context.previousMood == .speaking {
                happy = age < 0.9
                if age < 0.3 { hop += 6.0 * sin(.pi * age / 0.3) }
            }
        case .acting, .speaking:
            break
        }

        let breath = sin(t * 2.0 * .pi / 4.0)
        let speech = abs(sin(t * 10.5)) * (0.55 + 0.45 * sin(t * 2.1 + 1.0))
        let beatClock = mood == .thinking ? age : t
        let beat = (beatClock / 0.15).rounded(.down)
        let beatSide = beat.truncatingRemainder(dividingBy: 2.0) == 0.0 ? -1.0 : 1.0

        // Where he looks.
        var lookX = Double(context.look.dx) + rest * sin(t * 0.5) * 0.2
        var lookY = Double(context.look.dy) + rest * sin(t * 0.37) * 0.12 - wave * 0.3
        let dartEase = Self.smooth((beatClock / 0.15 - beat) / 0.35)
        let dartX = (-beatSide + 2.0 * beatSide * dartEase) * 0.85
        lookX = lookX * (1.0 - focus) + dartX * focus
        lookY = lookY * (1.0 - focus) - 0.55 * focus
        if (lookX * lookX + lookY * lookY).squareRoot() < 0.15 {
            lookX -= stern * 0.7
            lookY -= stern * 0.3
        }
        lookX += peek * 0.95
        let lookLength = (lookX * lookX + lookY * lookY).squareRoot()
        if lookLength > 1.0 {
            lookX /= lookLength
            lookY /= lookLength
        }

        // Body transform.
        var scaleY = stretch + squash + 0.02 * breath * (1.0 - stern)
        scaleY += wave * (0.05 * context.audioLevel + 0.012 * sin(t * 7.3))
        scaleY += talk * 0.035 * speech + focus * 0.018 * beatSide
        let scaleX = 1.0 + (1.0 - scaleY) * 0.75
        let grow = 1.0 + puff * 0.09
        var lean = act * lookX * 0.17 + wave * (0.05 + 0.04 * sin(t * 1.1))
        lean += talk * sin(t * 1.7) * 0.035 + peek * 0.14 + shake
        hop += act * abs(sin(t * 5.2)) * 1.6

        // 1. Ground shadow (a squashed radial gradient, shrinking as he leaves the ground)
        var shadow = graphics
        shadow.translateBy(x: 50.0, y: Self.ground + 2.0)
        shadow.scaleBy(x: 1.0, y: 0.18)
        let shadowRadius = r * 1.1 * (1.0 - hop / 45.0)
        shadow.fill(
            Path(ellipseIn: CGRect(x: -shadowRadius, y: -shadowRadius, width: shadowRadius * 2.0, height: shadowRadius * 2.0)),
            with: .radialGradient(
                Gradient(colors: [Color.black.opacity(0.45), Color.black.opacity(0.0)]),
                center: .zero,
                startRadius: 0.0,
                endRadius: shadowRadius
            )
        )

        // 2. Body: everything below leans, squashes and hops together
        var body = graphics
        body.translateBy(x: 50.0, y: Self.ground - hop)
        body.rotate(by: .radians(lean))
        body.scaleBy(x: scaleX * grow, y: scaleY * grow)
        body.translateBy(x: 0.0, y: -r)

        let core = Path(ellipseIn: CGRect(x: -(r - 1.0), y: -(r - 1.0), width: (r - 1.0) * 2.0, height: (r - 1.0) * 2.0))
        body.fill(
            core,
            with: .radialGradient(
                Gradient(stops: [
                    .init(color: light.color, location: 0.0),
                    .init(color: tint.color, location: 0.5),
                    .init(color: dark.color, location: 1.0),
                ]),
                center: CGPoint(x: -r * 0.35, y: -r * 0.42),
                startRadius: r * 0.1,
                endRadius: r * 1.5
            )
        )

        let fine = StrokeStyle(lineWidth: 0.55, lineCap: .round)
        let edge = StrokeStyle(lineWidth: 0.65, lineCap: .round)
        let bristle = StrokeStyle(lineWidth: 0.85, lineCap: .round)
        for index in 0..<DotFur.buckets {
            let level = (Double(index) + 0.5) / Double(DotFur.buckets)
            let strand = level > 0.5
                ? tint.mixed(with: light, amount: (level - 0.5) * 2.0)
                : dark.mixed(with: tint, amount: level * 2.0)
            body.stroke(fur.inner[index], with: .color(strand.opacity(0.5)), style: fine)
            if stern < 0.98 {
                body.stroke(fur.soft[index], with: .color(strand.opacity(0.85 * (1.0 - stern))), style: edge)
            }
            if stern > 0.02 {
                body.stroke(fur.spiky[index], with: .color(strand.opacity(0.9 * stern)), style: bristle)
            }
        }

        // Soft shade toward the lower right gives the ball its volume.
        body.fill(
            core,
            with: .linearGradient(
                Gradient(stops: [
                    .init(color: deep.opacity(0.0), location: 0.0),
                    .init(color: deep.opacity(0.04), location: 0.55),
                    .init(color: deep.opacity(0.42), location: 1.0),
                ]),
                startPoint: CGPoint(x: -r * 0.4, y: -r * 0.5),
                endPoint: CGPoint(x: r * 0.75, y: r * 0.9)
            )
        )

        // 3. Eyes: the left one is a little bigger, which is half the joke
        let period = 4.3
        let blinkSlot = (t / period).rounded(.down)
        let blinkPhase = t - blinkSlot * period
        var blink = Self.blinkCurve(blinkPhase)
        if Self.hash(blinkSlot + 7.0) < 0.25 {
            blink = min(blink, Self.blinkCurve(blinkPhase - 0.26))
        }
        blink += (1.0 - blink) * stern

        let pose = EyePose(happy: happy, squint: focus * 0.5, angry: stern, brow: deep.color)
        let eyeX = lookX * 4.0
        let eyeY = -2.5 + lookY * 3.5
        drawEye(
            &body,
            center: CGPoint(x: -9.5 + eyeX + crossEyes * 3.0, y: eyeY),
            radius: CGSize(width: 3.8 * eyeScale, height: 4.9 * eyeScale),
            open: blink,
            side: -1.0,
            pose: pose
        )
        drawEye(
            &body,
            center: CGPoint(x: 9.5 + eyeX - crossEyes * 3.0, y: eyeY + 0.5),
            radius: CGSize(width: 3.1 * eyeScale, height: 4.0 * eyeScale),
            open: wink ? 0.0 : blink,
            side: 1.0,
            pose: pose
        )

        // 4. Mouth: a frown on guard, a smile when pleased, an "o" while talking, otherwise none
        let mouthX = lookX * 2.5
        let mouthY = 7.5 + lookY * 2.0
        let line = StrokeStyle(lineWidth: 1.6, lineCap: .round)
        if stern > 0.5 {
            var frown = Path()
            frown.move(to: CGPoint(x: mouthX - 3.0, y: mouthY + 1.0))
            frown.addQuadCurve(to: CGPoint(x: mouthX + 3.0, y: mouthY + 1.0), control: CGPoint(x: mouthX, y: mouthY - 0.9))
            body.stroke(frown, with: .color(Self.ink.opacity(stern)), style: line)
        } else if happy {
            var smile = Path()
            smile.addArc(
                center: CGPoint(x: mouthX, y: mouthY - 1.5),
                radius: 3.0,
                startAngle: .degrees(32.0),
                endAngle: .degrees(148.0),
                clockwise: false
            )
            body.stroke(smile, with: .color(Self.ink), style: line)
        } else if talk > 0.03 {
            let open = talk * (0.12 + speech)
            let halfWidth = 2.0 + open * 0.75
            let halfHeight = 0.5 + open * 3.0
            body.fill(
                Path(ellipseIn: CGRect(x: mouthX - halfWidth, y: mouthY - halfHeight, width: halfWidth * 2.0, height: halfHeight * 2.0)),
                with: .color(Self.ink.opacity(min(1.0, talk * 1.5)))
            )
        }
    }

    private func drawEye(
        _ graphics: inout GraphicsContext,
        center: CGPoint,
        radius: CGSize,
        open: Double,
        side: Double,
        pose: EyePose
    ) {
        let x = Double(center.x)
        let y = Double(center.y)
        let rx = Double(radius.width)
        let ry = Double(radius.height)

        if pose.happy {
            var arc = Path()
            arc.addArc(
                center: CGPoint(x: x, y: y + 1.5),
                radius: rx,
                startAngle: .degrees(205.0),
                endAngle: .degrees(335.0),
                clockwise: false
            )
            graphics.stroke(arc, with: .color(Self.ink), style: StrokeStyle(lineWidth: 1.7, lineCap: .round))
            return
        }

        let height = ry * open * (1.0 - pose.squint * 0.62)
        if height < 0.65 {
            var lid = Path()
            lid.move(to: CGPoint(x: x - rx, y: y))
            lid.addLine(to: CGPoint(x: x + rx, y: y))
            graphics.stroke(lid, with: .color(Self.ink), style: StrokeStyle(lineWidth: 1.4, lineCap: .round))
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
            var lid = Path()
            lid.move(to: CGPoint(x: left, y: leftY))
            lid.addLine(to: CGPoint(x: right, y: rightY))
            lid.addLine(to: CGPoint(x: right, y: y + ry + 3.0))
            lid.addLine(to: CGPoint(x: left, y: y + ry + 3.0))
            lid.closeSubpath()
            eye.clip(to: lid)
        }
        eye.fill(
            Path(ellipseIn: CGRect(x: x - rx, y: y - height, width: rx * 2.0, height: height * 2.0)),
            with: .color(Self.ink)
        )
        if height > ry * 0.45 {
            let glint = max(0.8, rx * 0.3)
            eye.fill(
                Path(ellipseIn: CGRect(x: x - rx * 0.3 - glint, y: y - height * 0.38 - glint, width: glint * 2.0, height: glint * 2.0)),
                with: .color(Color.white)
            )
        }
        if pose.angry > 0.3 {
            var brow = Path()
            brow.move(to: CGPoint(x: left + 0.5, y: leftY - 1.0))
            brow.addLine(to: CGPoint(x: right - 0.5, y: rightY - 1.0))
            graphics.stroke(brow, with: .color(pose.brow.opacity(pose.angry)), style: StrokeStyle(lineWidth: 2.0, lineCap: .round))
        }
    }
}
