import BipOverlayCore
import SwiftUI

// MARK: - Render Context (everything a mascot needs to draw one frame)

/// Smoothed share of each accent family; renderers crossfade their palette with it.
struct MascotAccentWeights: Equatable {
    var local: Double = 1.0
    var cloud: Double = 0.0
    var blocked: Double = 0.0
}

struct MascotRGB: Equatable {
    var r: Double
    var g: Double
    var b: Double

    var color: Color { Color(red: r, green: g, blue: b) }

    func opacity(_ alpha: Double) -> Color {
        Color(red: r, green: g, blue: b).opacity(min(max(alpha, 0.0), 1.0))
    }

    func mixed(with other: MascotRGB, amount: Double) -> MascotRGB {
        let t = min(max(amount, 0.0), 1.0)
        return MascotRGB(r: r + (other.r - r) * t, g: g + (other.g - g) * t, b: b + (other.b - b) * t)
    }
}

/// One frame of mascot input. A renderer is a pure function of this value: no engine, no AppKit, no timers.
struct MascotRenderContext: Equatable {
    /// Current live state, one of the six.
    let mood: MascotMood
    /// State the mascot is coming from.
    let previousMood: MascotMood
    /// Seconds since `mood` began (entrance beats, one-shot flourishes).
    let moodAge: TimeInterval
    /// Eased `0 -> 1` blend from the `previousMood` pose to the `mood` pose (about a third of a second).
    let transition: Double
    /// Smoothed eye-tracking vector toward the glowing AI cursor: `dx` right, `dy` down, length `0...1`.
    let look: CGVector
    /// Smoothed microphone level `0...1` (drive listening waveforms with it).
    let audioLevel: Double
    /// Color family shared with the cursor: local cyan, cloud purple/gold, blocked crimson.
    let accent: MascotAccent
    /// Smoothed crossfade weights for `accent`.
    let accentWeights: MascotAccentWeights
    /// Remaining share of the Crimson Lock countdown (`1 -> 0`); `nil` outside a lock.
    let blockedFraction: Double?
    /// Continuous clock in seconds for procedural motion (breathing, blinking, waveforms).
    let time: TimeInterval
    /// Side of the square the mascot must fit, in points.
    let size: CGFloat
    /// High-level desktop pet behavior driven by `MascotBehaviorEngine`.
    public var behavior: MascotBehavior = .none
    /// Elapsed seconds inside the current `behavior`.
    public var behaviorAge: TimeInterval = 0
    /// Smoothed horizontal facing in `-1.0 ... +1.0` (`-1` left, `+1` right).
    public var facing: Double = 0
    /// Mascot window velocity in pt/s (`dx` right, `dy` down).
    public var velocity: CGVector = .zero
    /// Rapid drag-shake intensity in `0...1`.
    public var shakeIntensity: Double = 0.0
    /// Decaying screen-edge bonk impact pulse in `0...1`.
    public var bonkImpulse: Double = 0.0
    /// Silent action-success micro-cue envelope in `0...1` (G38, settles in `< 300 ms`).
    public var silentAckPulse: Double = 0.0

    init(
        mood: MascotMood,
        previousMood: MascotMood,
        moodAge: TimeInterval,
        transition: Double,
        look: CGVector,
        audioLevel: Double,
        accent: MascotAccent,
        accentWeights: MascotAccentWeights,
        blockedFraction: Double?,
        time: TimeInterval,
        size: CGFloat,
        behavior: MascotBehavior = .none,
        behaviorAge: TimeInterval = 0,
        facing: Double = 0,
        velocity: CGVector = .zero,
        shakeIntensity: Double = 0.0,
        bonkImpulse: Double = 0.0,
        silentAckPulse: Double = 0.0
    ) {
        self.mood = mood
        self.previousMood = previousMood
        self.moodAge = moodAge
        self.transition = transition
        self.look = look
        self.audioLevel = audioLevel
        self.accent = accent
        self.accentWeights = accentWeights
        self.blockedFraction = blockedFraction
        self.time = time
        self.size = size
        self.behavior = behavior
        self.behaviorAge = behaviorAge
        self.facing = facing
        self.velocity = velocity
        self.shakeIntensity = shakeIntensity
        self.bonkImpulse = bonkImpulse
        self.silentAckPulse = silentAckPulse
    }

    /// Crossfades three palette entries by the smoothed accent weights.
    func tint(local: MascotRGB, cloud: MascotRGB, blocked: MascotRGB) -> MascotRGB {
        let w = accentWeights
        let total = max(0.0001, w.local + w.cloud + w.blocked)
        return MascotRGB(
            r: (local.r * w.local + cloud.r * w.cloud + blocked.r * w.blocked) / total,
            g: (local.g * w.local + cloud.g * w.cloud + blocked.g * w.blocked) / total,
            b: (local.b * w.local + cloud.b * w.cloud + blocked.b * w.blocked) / total
        )
    }

    /// Blends a per-mood pose parameter from the previous mood to the current one.
    func blend(_ value: (MascotMood) -> Double) -> Double {
        let from = value(previousMood)
        return from + (value(mood) - from) * transition
    }
}

// MARK: - Pluggable Renderer Protocol

/// A Bip mascot character. Conform, register the type in `BipMascotCatalog.entries`, point
/// `BipMascotCatalog.defaultID` at it, and the corner dock and its speech bubble anchor draw the
/// new character.
///
/// Contract:
/// - draw inside a `context.size` square, feet near the bottom edge (the bubble tail points at the top center);
/// - cover all six `MascotMood` states and follow `context.look` with the eyes;
/// - stay a pure function of `context` (use `context.time` for motion; the host already smooths
///   `look`, `audioLevel`, `accentWeights` and `transition`);
/// - vector primitives only: no images, no network, no timers.
@MainActor
protocol BipMascotRenderer: Sendable {
    associatedtype Body: View

    /// Stable id for `--mascot <id>` / `BIP_OVERLAY_MASCOT_ID`.
    static var id: String { get }
    static var displayName: String { get }

    init()

    @ViewBuilder func body(context: MascotRenderContext) -> Body
}

@MainActor
struct MascotCatalogEntry: Identifiable {
    let id: String
    let displayName: String
    let render: @MainActor (MascotRenderContext) -> AnyView

    init<Renderer: BipMascotRenderer>(_ type: Renderer.Type) {
        let renderer = Renderer()
        self.id = Renderer.id
        self.displayName = Renderer.displayName
        self.render = { context in AnyView(renderer.body(context: context)) }
    }
}

@MainActor
extension BipMascotCatalog {
    /// Registered SwiftUI renderers in catalog order (`defaultID` stays `DotMascotRenderer.id` = `"dot"`).
    static let entries: [MascotCatalogEntry] = [
        MascotCatalogEntry(DotMascotRenderer.self),
        MascotCatalogEntry(SwitchbackMascotRenderer.self),
        MascotCatalogEntry(PlaceholderMascotRenderer.self),
        MascotCatalogEntry(LoafMascotRenderer.self),
        MascotCatalogEntry(NotchEyesMascotRenderer.self),
    ]

    static func entry(id: String?) -> MascotCatalogEntry {
        let wanted = id?.lowercased()
        return entries.first { $0.id == wanted }
            ?? entries.first { $0.id == defaultID }
            ?? entries[0]
    }
}

// MARK: - Host View (frame clock + input smoothing shared by every renderer)

@MainActor
final class MascotMotionSmoother {
    private let epoch = Date()
    private var lastDate: Date?
    private var look = CGVector.zero
    private var audio = 0.0
    private var weights = MascotAccentWeights()

    func context(
        for state: MascotStateMachine,
        date: Date,
        size: CGFloat,
        userPointer: PointPayload?,
        behavior: MascotBehavior = .none,
        behaviorAge: TimeInterval = 0,
        facing: Double = 0,
        velocity: CGVector = .zero,
        shakeIntensity: Double = 0.0,
        bonkImpulse: Double = 0.0
    ) -> MascotRenderContext {
        let isFirstFrame = lastDate == nil
        let dt = lastDate.map { min(max(date.timeIntervalSince($0), 0.0), 0.1) } ?? 0.0
        lastDate = date

        func gain(_ timeConstant: Double) -> Double {
            isFirstFrame ? 1.0 : 1.0 - exp(-dt / timeConstant)
        }

        let target = state.isWatchingCursor
            ? state.look
            : (userPointer.map { state.pointerLook(toward: $0) } ?? .neutral)
        let lookGain = gain(0.085)
        look.dx += (target.dx - look.dx) * lookGain
        look.dy += (target.dy - look.dy) * lookGain

        audio += (state.audioLevel - audio) * gain(0.06)

        let accentGain = gain(0.14)
        weights.local += ((state.accent == .local ? 1.0 : 0.0) - weights.local) * accentGain
        weights.cloud += ((state.accent == .cloud ? 1.0 : 0.0) - weights.cloud) * accentGain
        weights.blocked += ((state.accent == .blocked ? 1.0 : 0.0) - weights.blocked) * accentGain

        let moodAge = max(0.0, date.timeIntervalSince(state.moodChangedAt))
        let linear = min(1.0, moodAge / 0.34)
        let eased = 1.0 - pow(1.0 - linear, 3.0)

        let silentAckPulse: Double
        if let startedAt = state.silentAckStartedAt {
            silentAckPulse = state.silentAckPulse(at: max(date, startedAt))
        } else {
            silentAckPulse = state.silentAckPulse
        }

        return MascotRenderContext(
            mood: state.mood,
            previousMood: state.previousMood,
            moodAge: moodAge,
            transition: eased,
            look: look,
            audioLevel: audio,
            accent: state.accent,
            accentWeights: weights,
            blockedFraction: state.blockedFraction,
            time: date.timeIntervalSince(epoch),
            size: size,
            behavior: behavior,
            behaviorAge: behaviorAge,
            facing: facing,
            velocity: velocity,
            shakeIntensity: shakeIntensity,
            bonkImpulse: bonkImpulse,
            silentAckPulse: silentAckPulse
        )
    }
}

/// Draws the active mascot renderer at `size`, driving it with a display-linked frame clock.
struct BipMascotView: View {
    let state: MascotStateMachine
    let size: CGFloat
    var rendererID: String?
    var isAnimating = true
    var behavior: MascotBehavior = .none
    var behaviorAge: TimeInterval = 0
    var facing: Double = 0
    var velocity: CGVector = .zero
    var shakeIntensity: Double = 0.0
    var bonkImpulse: Double = 0.0
    /// The user's own pointer in overlay-local coordinates; an idle mascot glances at it.
    var pointerProvider: (@MainActor () -> PointPayload?)?

    @State private var motion = MascotMotionSmoother()

    private var frameInterval: TimeInterval {
        if state.isSilentAckActive {
            return 1.0 / 60.0
        }
        switch behavior {
        case .walking, .lookingAround, .celebrating, .yawning, .dragged, .flung, .dizzy, .landing, .spinning:
            return 1.0 / 60.0
        case .none, .dozing:
            return state.mood == .idle ? 1.0 / 15.0 : 1.0 / 30.0
        }
    }

    var body: some View {
        let entry = BipMascotCatalog.entry(id: rendererID)

        TimelineView(.animation(minimumInterval: frameInterval, paused: !isAnimating)) { timeline in
            entry.render(
                motion.context(
                    for: state,
                    date: timeline.date,
                    size: size,
                    userPointer: pointerProvider?(),
                    behavior: behavior,
                    behaviorAge: behaviorAge,
                    facing: facing,
                    velocity: velocity,
                    shakeIntensity: shakeIntensity,
                    bonkImpulse: bonkImpulse
                )
            )
        }
        .frame(width: size, height: size)
        .accessibilityLabel("Bip is \(state.mood.rawValue)")
    }
}

// MARK: - Placeholder Character (replaced by the bakeoff winner)

/// Crisp stand-in so the whole runtime is demo-ready today: a dark-glass desk robot with a visor face,
/// one antenna and two glowing eyes. All six states, eye tracking and the crimson defense stance.
struct PlaceholderMascotRenderer: BipMascotRenderer {
    static let id = "placeholder"
    static let displayName = "Bip (placeholder)"

    init() {}

    func body(context: MascotRenderContext) -> some View {
        Canvas { graphics, canvasSize in
            PlaceholderMascotPainter(context: context).draw(in: &graphics, size: canvasSize)
        }
    }
}

private struct PlaceholderMascotPainter {
    let context: MascotRenderContext

    private static let cyan = MascotRGB(r: 0.133, g: 0.827, b: 0.933)
    private static let purple = MascotRGB(r: 0.659, g: 0.333, b: 0.969)
    private static let crimson = MascotRGB(r: 0.937, g: 0.267, b: 0.267)
    private static let white = MascotRGB(r: 1.0, g: 1.0, b: 1.0)

    /// All geometry is authored in a 100 x 100 design square and scaled to the canvas.
    func draw(in graphics: inout GraphicsContext, size: CGSize) {
        let unit = min(size.width, size.height) / 100.0
        graphics.translateBy(x: (size.width - 100.0 * unit) / 2.0, y: (size.height - 100.0 * unit) / 2.0)
        graphics.scaleBy(x: unit, y: unit)

        let t = context.time
        let lookX = Double(context.look.dx)
        let lookY = Double(context.look.dy)
        let tint = context.tint(local: Self.cyan, cloud: Self.purple, blocked: Self.crimson)
        let eyeTint = tint.mixed(with: Self.white, amount: 0.28)

        // Pose parameters blended from the previous mood to the current one.
        let lift = context.blend { [.idle: 0.0, .listening: -4.5, .thinking: -1.0, .acting: -2.5, .speaking: -0.5, .blocked: 3.0][$0] ?? 0.0 }
        let scaleX = context.blend { $0 == .blocked ? 1.07 : ($0 == .listening ? 0.97 : 1.0) }
        let scaleY = context.blend { $0 == .blocked ? 0.93 : ($0 == .listening ? 1.05 : 1.0) }
        let lean = context.blend { $0 == .acting ? 1.0 : ($0 == .blocked ? 0.35 : 0.0) }
        let eyeOpen = context.blend { [.idle: 1.0, .listening: 1.22, .thinking: 0.48, .acting: 1.08, .speaking: 1.0, .blocked: 0.62][$0] ?? 1.0 }
        let stern = context.blend { $0 == .blocked ? 1.0 : 0.0 }
        let perk = context.blend { [.idle: 0.25, .listening: 1.0, .thinking: 0.6, .acting: 0.8, .speaking: 0.5, .blocked: 0.1][$0] ?? 0.3 }
        let glow = context.blend { [.idle: 0.30, .listening: 0.75, .thinking: 0.55, .acting: 0.90, .speaking: 0.65, .blocked: 1.0][$0] ?? 0.3 }
        let wave = context.blend { $0 == .listening ? 1.0 : 0.0 }
        let dots = context.blend { $0 == .thinking ? 1.0 : 0.0 }
        let talk = context.blend { $0 == .speaking ? 1.0 : 0.0 }
        let streaks = context.blend { $0 == .acting ? 1.0 : 0.0 }

        let breath = sin(t * 2.0 * .pi / 3.6)
        let bounce = talk * abs(sin(t * 5.6)) * 1.7
        let bodyY = 60.0 + lift - bounce + (1.0 - glow) * breath * 0.5
        let leanAngle = lean * lookX * 0.16 + dots * sin(t * 3.1) * 0.035
        let bodyCenter = CGPoint(x: 50.0, y: bodyY)

        // Soft glows are radial gradients, not blur/shadow filters: a filter costs an offscreen pass per frame.
        func softGlow(_ target: inout GraphicsContext, at center: CGPoint, radius: Double, color: Color) {
            target.fill(
                Path(ellipseIn: CGRect(x: center.x - radius, y: center.y - radius, width: radius * 2.0, height: radius * 2.0)),
                with: .radialGradient(
                    Gradient(colors: [color, color.opacity(0.0)]),
                    center: center,
                    startRadius: 0.0,
                    endRadius: radius
                )
            )
        }

        // 1. Ground shadow (a squashed radial gradient)
        var shadow = graphics
        shadow.translateBy(x: 50.0, y: 93.4)
        shadow.scaleBy(x: 1.0, y: 0.15)
        softGlow(&shadow, at: .zero, radius: 27.0 - lift * 0.6, color: Color.black.opacity(0.42))

        // 2. Aura in the accent color
        let auraAlpha = 0.10 + 0.30 * glow * (0.86 + 0.14 * sin(t * 3.2))
        graphics.fill(
            Path(ellipseIn: CGRect(x: 4.0, y: bodyY - 46.0, width: 92.0, height: 92.0)),
            with: .radialGradient(
                Gradient(colors: [tint.opacity(auraAlpha), tint.opacity(0.0)]),
                center: bodyCenter,
                startRadius: 14.0,
                endRadius: 46.0
            )
        )

        // 3. Crimson Lock countdown ring + barrier facing the threat
        if stern > 0.02 {
            let ringCenter = CGPoint(x: 50.0, y: 56.0)
            let ring = Path(ellipseIn: CGRect(x: ringCenter.x - 46.0, y: ringCenter.y - 46.0, width: 92.0, height: 92.0))
            graphics.stroke(ring, with: .color(tint.opacity(0.20 * stern)), lineWidth: 2.0)
            let fraction = min(max(context.blockedFraction ?? 1.0, 0.0), 1.0)
            var arc = Path()
            arc.addArc(
                center: ringCenter,
                radius: 46.0,
                startAngle: .degrees(-90.0),
                endAngle: .degrees(-90.0 + 360.0 * fraction),
                clockwise: false
            )
            graphics.stroke(
                arc,
                with: .color(tint.opacity(0.95 * stern)),
                style: StrokeStyle(lineWidth: 2.8, lineCap: .round)
            )
        }

        // 4. Acting speed lines on the side facing away from the screen action
        if streaks > 0.02 {
            let trailSide = lookX <= 0.0 ? 1.0 : -1.0
            for index in 0..<3 {
                let phase = (t * 2.3 + Double(index) * 0.34).truncatingRemainder(dividingBy: 1.0)
                let startX = 50.0 + trailSide * (36.0 + phase * 7.0)
                let startY = bodyY + Double(index - 1) * 9.0 - lookY * 2.0
                var streak = Path()
                streak.move(to: CGPoint(x: startX, y: startY))
                streak.addLine(to: CGPoint(x: startX + trailSide * (4.0 + 3.0 * (1.0 - phase)), y: startY - lookY * 1.5))
                graphics.stroke(
                    streak,
                    with: .color(tint.opacity(streaks * (1.0 - phase) * 0.85)),
                    style: StrokeStyle(lineWidth: 1.8, lineCap: .round)
                )
            }
        }

        // 5. Body group: everything below leans, squashes and breathes together
        var body = graphics
        body.translateBy(x: 50.0, y: bodyY)
        body.rotate(by: .radians(leanAngle))
        body.scaleBy(x: scaleX, y: scaleY * (1.0 + 0.016 * breath))

        // Antenna
        let antennaLength = 8.0 + 8.0 * perk
        let sway = sin(t * 2.2) * 1.1 * (0.6 + perk) + lookX * 2.4
        let tip = CGPoint(x: sway, y: -27.0 - antennaLength)
        var stem = Path()
        stem.move(to: CGPoint(x: 0.0, y: -26.0))
        stem.addQuadCurve(to: tip, control: CGPoint(x: 0.0, y: -27.0 - antennaLength * 0.6))
        body.stroke(
            stem,
            with: .color(Color(red: 0.55, green: 0.62, blue: 0.74)),
            style: StrokeStyle(lineWidth: 2.2, lineCap: .round)
        )

        if wave > 0.02 {
            for index in 0..<3 {
                let radius = 6.5 + Double(index) * 4.6 + context.audioLevel * 5.5 + sin(t * 7.0 - Double(index) * 0.9) * 0.9
                let ringPath = Path(ellipseIn: CGRect(x: tip.x - radius, y: tip.y - radius, width: radius * 2.0, height: radius * 2.0))
                body.stroke(
                    ringPath,
                    with: .color(tint.opacity(wave * (0.78 - 0.22 * Double(index)))),
                    lineWidth: 1.6
                )
            }
        }

        let orbRadius = 3.9 + 0.7 * sin(t * 4.0) * glow
        softGlow(&body, at: tip, radius: orbRadius * (2.2 + 1.2 * glow), color: tint.opacity(0.35 + 0.35 * glow))
        body.fill(
            Path(ellipseIn: CGRect(x: tip.x - orbRadius, y: tip.y - orbRadius, width: orbRadius * 2.0, height: orbRadius * 2.0)),
            with: .color(eyeTint.color)
        )

        if dots > 0.02 {
            let angle = t * 9.0
            let satellite = CGPoint(x: tip.x + cos(angle) * 7.6, y: tip.y + sin(angle) * 7.6)
            body.fill(
                Path(ellipseIn: CGRect(x: satellite.x - 1.6, y: satellite.y - 1.6, width: 3.2, height: 3.2)),
                with: .color(Color.white.opacity(0.9 * dots))
            )
        }

        // Feet
        for side in [-1.0, 1.0] {
            let foot = Path(
                roundedRect: CGRect(x: side * 13.5 - 6.0, y: 23.0, width: 12.0, height: 8.0),
                cornerRadius: 3.6,
                style: .continuous
            )
            body.fill(foot, with: .color(Color(red: 0.05, green: 0.07, blue: 0.12)))
            body.stroke(foot, with: .color(tint.opacity(0.35)), lineWidth: 1.0)
        }

        // Shell
        let shell = Path(
            roundedRect: CGRect(x: -31.0, y: -27.0, width: 62.0, height: 54.0),
            cornerRadius: 21.0,
            style: .continuous
        )
        body.fill(
            shell,
            with: .linearGradient(
                Gradient(colors: [
                    Color(red: 0.16, green: 0.20, blue: 0.29),
                    Color(red: 0.04, green: 0.06, blue: 0.11),
                ]),
                startPoint: CGPoint(x: 0.0, y: -27.0),
                endPoint: CGPoint(x: 0.0, y: 27.0)
            )
        )
        body.stroke(shell, with: .color(tint.opacity(0.42 + 0.5 * glow)), lineWidth: 1.9)
        body.fill(
            Path(ellipseIn: CGRect(x: -22.0, y: -24.5, width: 30.0, height: 6.0)),
            with: .color(Color.white.opacity(0.09))
        )

        // Visor
        let visor = Path(
            roundedRect: CGRect(x: -24.0, y: -17.0, width: 48.0, height: 31.0),
            cornerRadius: 12.0,
            style: .continuous
        )
        body.fill(visor, with: .color(Color(red: 0.015, green: 0.025, blue: 0.05)))
        body.stroke(visor, with: .color(Color.white.opacity(0.10)), lineWidth: 0.8)

        // Eyes (blink, focus squint, stern slant, tracking)
        let blinkPhase = t.truncatingRemainder(dividingBy: 4.3)
        let rawBlink = blinkPhase < 0.07 ? 1.0 - blinkPhase / 0.07 : (blinkPhase < 0.14 ? (blinkPhase - 0.07) / 0.07 : 1.0)
        let blink = rawBlink + (1.0 - rawBlink) * max(stern, dots)
        let scan = dots * sin(t * 7.5) * 3.2
        let eyeWidth = 7.6 + 3.6 * stern
        let eyeHeight = max(1.7, 12.6 * eyeOpen * blink)

        for side in [-1.0, 1.0] {
            var eye = body
            eye.translateBy(x: side * 11.5 + lookX * 4.6 + scan, y: -3.4 + lookY * 3.6)
            eye.rotate(by: .degrees(-side * 19.0 * stern))
            softGlow(&eye, at: .zero, radius: 9.5, color: tint.opacity(0.42))
            eye.fill(
                Path(
                    roundedRect: CGRect(x: -eyeWidth / 2.0, y: -eyeHeight / 2.0, width: eyeWidth, height: eyeHeight),
                    cornerRadius: min(eyeWidth, eyeHeight) / 2.0,
                    style: .continuous
                ),
                with: .color(eyeTint.color)
            )
            if eyeHeight > 6.0 {
                body.fill(
                    Path(ellipseIn: CGRect(
                        x: side * 11.5 + lookX * 4.6 + scan - 2.4,
                        y: -3.4 + lookY * 3.6 - eyeHeight * 0.30,
                        width: 2.6,
                        height: 2.6
                    )),
                    with: .color(Color.white.opacity(0.92 * (1.0 - stern)))
                )
            }
        }

        // Mouth: smile, listening "o", talking, stern line (continuous crossfade)
        let mouthX = lookX * 2.2
        let mouthY = 8.4 + lookY * 1.2
        let smileAlpha = (1.0 - talk) * (1.0 - stern) * (1.0 - wave) * (1.0 - dots * 0.7)
        if smileAlpha > 0.02 {
            var smile = Path()
            smile.move(to: CGPoint(x: mouthX - 3.8, y: mouthY - 0.8))
            smile.addQuadCurve(to: CGPoint(x: mouthX + 3.8, y: mouthY - 0.8), control: CGPoint(x: mouthX, y: mouthY + 2.9))
            body.stroke(smile, with: .color(eyeTint.opacity(smileAlpha)), style: StrokeStyle(lineWidth: 1.5, lineCap: .round))
        }
        if wave > 0.02 {
            body.stroke(
                Path(ellipseIn: CGRect(x: mouthX - 1.8, y: mouthY - 1.6, width: 3.6, height: 3.6)),
                with: .color(eyeTint.opacity(wave)),
                lineWidth: 1.3
            )
        }
        if talk > 0.02 {
            let open = 1.0 + 3.7 * abs(sin(t * 10.5)) * (0.55 + 0.45 * sin(t * 3.3 + 1.0))
            body.fill(
                Path(ellipseIn: CGRect(x: mouthX - 3.5, y: mouthY - open, width: 7.0, height: open * 2.0)),
                with: .color(eyeTint.opacity(talk))
            )
        }
        if stern > 0.02 {
            var line = Path()
            line.move(to: CGPoint(x: mouthX - 3.8, y: mouthY + 0.4))
            line.addLine(to: CGPoint(x: mouthX + 3.8, y: mouthY + 0.4))
            body.stroke(line, with: .color(eyeTint.opacity(stern)), style: StrokeStyle(lineWidth: 1.6, lineCap: .round))
        }

        // 6. Thinking dots
        if dots > 0.02 {
            let centers = [CGPoint(x: 70.0, y: 24.0), CGPoint(x: 78.0, y: 18.0), CGPoint(x: 87.0, y: 13.5)]
            for (index, center) in centers.enumerated() {
                let pulse = max(0.0, sin(t * 6.4 - Double(index) * 1.1))
                let radius = 2.0 + Double(index) * 0.6
                graphics.fill(
                    Path(ellipseIn: CGRect(x: center.x - radius, y: center.y - radius, width: radius * 2.0, height: radius * 2.0)),
                    with: .color(eyeTint.opacity(dots * (0.30 + 0.70 * pulse)))
                )
            }
        }

        // 7. Crimson Lock Shield held out in front, toward the screen
        if stern > 0.02 {
            var shield = graphics
            shield.translateBy(x: 23.0, y: 71.0 + lift)
            let pop = (0.55 + 0.45 * stern) * (1.0 + 0.04 * sin(t * 6.0))
            shield.scaleBy(x: pop, y: pop)
            softGlow(&shield, at: .zero, radius: 21.0, color: Self.crimson.opacity(0.5 * stern))

            var outline = Path()
            outline.move(to: CGPoint(x: 0.0, y: -14.0))
            outline.addQuadCurve(to: CGPoint(x: 12.0, y: -10.5), control: CGPoint(x: 6.5, y: -11.0))
            outline.addQuadCurve(to: CGPoint(x: 0.0, y: 14.5), control: CGPoint(x: 13.0, y: 7.0))
            outline.addQuadCurve(to: CGPoint(x: -12.0, y: -10.5), control: CGPoint(x: -13.0, y: 7.0))
            outline.addQuadCurve(to: CGPoint(x: 0.0, y: -14.0), control: CGPoint(x: -6.5, y: -11.0))
            outline.closeSubpath()

            shield.fill(
                outline,
                with: .linearGradient(
                    Gradient(colors: [
                        Color(red: 0.97, green: 0.44, blue: 0.44).opacity(stern),
                        Color(red: 0.72, green: 0.11, blue: 0.11).opacity(stern),
                    ]),
                    startPoint: CGPoint(x: 0.0, y: -14.0),
                    endPoint: CGPoint(x: 0.0, y: 14.5)
                )
            )
            shield.stroke(outline, with: .color(Color.white.opacity(0.9 * stern)), lineWidth: 1.3)

            // Keyhole
            shield.fill(
                Path(ellipseIn: CGRect(x: -2.7, y: -5.6, width: 5.4, height: 5.4)),
                with: .color(Color.white.opacity(0.95 * stern))
            )
            shield.fill(
                Path(roundedRect: CGRect(x: -1.2, y: -1.6, width: 2.4, height: 6.6), cornerRadius: 1.0),
                with: .color(Color.white.opacity(0.95 * stern))
            )
        }
    }
}
