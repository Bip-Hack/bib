// Ported from Bip-Hack/bib (team repo), app/Sources/PlovApp/BipEyes.swift
// Original eye rig by the Bip-Hack team. Port changes: PlovCore types replaced by the small local
// equivalents below, and `BipEyesCanvas` made internal so `LoafMascotRenderer` can drive it from the
// overlay's own frame clock.
import AppKit
import SwiftUI

// MARK: - Local stand-ins for the PlovCore / BipTheme types the rig uses

enum BipMood: String, Sendable, Equatable, CaseIterable {
    case idle, listening, thinking, pointing, speaking, approval, danger, happy, smug, sleeping
}

struct BipRGB: Sendable, Equatable {
    var red: Double
    var green: Double
    var blue: Double

    init(hex: UInt32) {
        red = Double((hex >> 16) & 0xFF) / 255.0
        green = Double((hex >> 8) & 0xFF) / 255.0
        blue = Double(hex & 0xFF) / 255.0
    }
}

enum BipEyeTheme: String, Sendable, Equatable, CaseIterable {
    case porcelain, ice, ember

    var coreRGB: BipRGB {
        switch self {
        case .porcelain: BipRGB(hex: 0xFFF4E6)
        case .ice: BipRGB(hex: 0xE6FAFF)
        case .ember: BipRGB(hex: 0xFFE2C7)
        }
    }

    var glowRGB: BipRGB {
        switch self {
        case .porcelain: BipRGB(hex: 0xFFD9AE)
        case .ice: BipRGB(hex: 0x4FD8FF)
        case .ember: BipRGB(hex: 0xFF7A3D)
        }
    }
}

enum BipInk {
    static let dangerRGB = BipRGB(hex: 0xFF3B4A)
    static let dangerCoreRGB = BipRGB(hex: 0xFF6A74)
}

enum BipMotion {
    static let morph: Animation = .spring(response: 0.42, dampingFraction: 0.8)
    static let reduced: Animation = .easeInOut(duration: 0.15)
}

private struct BipEyeThemeKey: EnvironmentKey {
    static let defaultValue: BipEyeTheme = .porcelain
}

private struct BipSnapshotTimeKey: EnvironmentKey {
    static let defaultValue: Double? = nil
}

extension EnvironmentValues {
    var bipEyeTheme: BipEyeTheme {
        get { self[BipEyeThemeKey.self] }
        set { self[BipEyeThemeKey.self] = newValue }
    }

    var bipSnapshotTime: Double? {
        get { self[BipSnapshotTimeKey.self] }
        set { self[BipSnapshotTimeKey.self] = newValue }
    }
}

/// Every number that shapes BIP's eyes, as one vector so a mood change can spring
/// from any pose to any other (half-lidded -> tall capsule -> flat bar -> arc) instead of
/// swapping drawings.
struct BipEyePose: VectorArithmetic, Sendable {
    enum Slot: Int, CaseIterable {
        case height, width, gap, dx, dy, arc, glow
        case coreR, coreG, coreB, glowR, glowG, glowB
        /// Heavy flat upper lids: fraction of each eye hidden from the top (0 open ... 1 shut).
        case lidLeft, lidRight
        /// Lid slope in radians (positive = lower on the right).
        case lidTilt
        /// Idle liveliness: blink, saccade, breathing, cursor drift.
        case life
        /// Thinking: both eyes slide left/right together.
        case slide
        /// Speaking: eyes pulse with syllables.
        case pulse
        /// Listening: eyes follow the voice level.
        case listen
        /// Listening: waveform between the eyes.
        case wave
        case opacity
    }

    var values: [Double]

    subscript(_ slot: Slot) -> Double {
        get { values[slot.rawValue] }
        set { values[slot.rawValue] = newValue }
    }

    static var zero: BipEyePose {
        BipEyePose(values: Array(repeating: 0, count: Slot.allCases.count))
    }

    static func + (lhs: BipEyePose, rhs: BipEyePose) -> BipEyePose {
        BipEyePose(values: zip(lhs.values, rhs.values).map(+))
    }

    static func - (lhs: BipEyePose, rhs: BipEyePose) -> BipEyePose {
        BipEyePose(values: zip(lhs.values, rhs.values).map(-))
    }

    mutating func scale(by rhs: Double) {
        values = values.map { $0 * rhs }
    }

    var magnitudeSquared: Double {
        values.reduce(0) { $0 + $1 * $1 }
    }

    var core: Color { Color(red: self[.coreR], green: self[.coreG], blue: self[.coreB]) }
    var glowColor: Color { Color(red: self[.glowR], green: self[.glowG], blue: self[.glowB]) }

    mutating func setColors(core: BipRGB, glow: BipRGB) {
        self[.coreR] = core.red
        self[.coreG] = core.green
        self[.coreB] = core.blue
        self[.glowR] = glow.red
        self[.glowG] = glow.green
        self[.glowB] = glow.blue
    }

    mutating func setLids(_ amount: Double) {
        self[.lidLeft] = amount
        self[.lidRight] = amount
    }

    /// Target pose per mood: the mascot's warm eyes behind black glass, with heavy flat lids.
    static func target(for mood: BipMood, theme: BipEyeTheme) -> BipEyePose {
        var pose = BipEyePose.zero
        pose[.height] = 1
        pose[.width] = 1
        pose[.gap] = 1
        pose[.glow] = 0.7
        pose[.opacity] = 1
        pose.setColors(core: theme.coreRGB, glow: theme.glowRGB)

        switch mood {
        case .idle:
            // Deadpan: wide eyes, the lid cuts the top ~45%.
            pose[.height] = 0.98
            pose[.width] = 1.55
            pose.setLids(0.45)
            pose[.life] = 1
        case .smug:
            pose[.height] = 1.0
            pose[.width] = 1.6
            pose[.lidLeft] = 0.3
            pose[.lidRight] = 0.56
            pose[.lidTilt] = 4 * .pi / 180
            pose[.dx] = 0.05
            pose[.life] = 0.6
        case .listening:
            // Fully open, taller, brighter capsules that breathe with the mic level. The eyes
            // alone say "listening"; the live waveform lives in the notch's right wing.
            pose[.height] = 1.18
            pose[.width] = 1.0
            pose[.gap] = 1.15
            pose[.glow] = 1.0
            pose[.life] = 0.4
            pose[.listen] = 1
        case .thinking:
            // Narrow and sliding sideways together.
            pose[.height] = 0.66
            pose[.width] = 1.45
            pose.setLids(0.38)
            pose[.slide] = 1
            pose[.glow] = 0.65
        case .pointing:
            pose[.height] = 1.0
            pose[.width] = 1.3
            pose.setLids(0.28)
            pose[.dx] = 0.3
            pose[.dy] = 0.22
            pose[.life] = 0.35
            pose[.glow] = 0.8
        case .speaking:
            pose[.width] = 1.35
            pose.setLids(0.22)
            pose[.pulse] = 1
            pose[.life] = 0.6
            pose[.glow] = 0.8
        case .approval:
            pose[.height] = 0.95
            pose[.width] = 1.4
            pose.setLids(0.3)
            pose[.dy] = 0.3
            pose[.life] = 0.5
        case .danger:
            // Thin flat red bars, zero idle motion: stillness is the alarm.
            pose[.height] = 0.13
            pose[.width] = 2.6
            pose[.gap] = 0.85
            pose[.glow] = 0.55
            pose.setColors(core: BipInk.dangerCoreRGB, glow: BipInk.dangerRGB)
        case .happy:
            pose[.arc] = 1
            pose[.height] = 0.7
            pose[.width] = 1.6
            pose[.gap] = 1.05
            pose[.glow] = 0.85
        case .sleeping:
            pose[.height] = 0.98
            pose[.width] = 1.55
            pose.setLids(0.9)
            pose[.dy] = 0.1
            pose[.glow] = 0.3
            pose[.opacity] = 0.6
        }
        return pose
    }
}

/// BIP: two eyes of warm light behind black glass, driven by `BipMood`, with heavy flat lids.
/// Lid blinks every 3-6 s, saccades, breathes, drifts toward the cursor; every mood change springs
/// (response 0.42, damping 0.8). Danger freezes everything.
struct BipEyes: View {
    let mood: BipMood
    var theme: BipEyeTheme? = nil
    let eyeHeight: CGFloat
    /// Fixed voice level 0...1 (snapshots). Live callers pass `levelProvider` instead.
    var level: Double? = nil
    /// Reads the live microphone level once per frame (lock-protected meters, never @Observable).
    var levelProvider: (() -> Double)? = nil
    /// AppKit global point where the eyes sit; enables the idle drift toward the cursor.
    var cursorAnchor: CGPoint? = nil
    /// False pauses the timeline (eyes hidden or offscreen) so idle BIP costs nothing.
    var isLive: Bool = true

    static let widthRatio: CGFloat = 3.8
    static let heightRatio: CGFloat = 2.1

    @Environment(\.bipEyeTheme) private var environmentTheme
    @Environment(\.bipSnapshotTime) private var snapshotTime
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var moodStart: Double?

    var body: some View {
        let resolvedTheme = theme ?? environmentTheme
        let pose = BipEyePose.target(for: mood, theme: resolvedTheme)
        let frozen = !isLive || reduceMotion || mood == .danger || snapshotTime != nil
        let allowsLife = !reduceMotion && mood != .danger

        // Calm moods only need blinks and saccades: 30 fps keeps idle BIP nearly free.
        let frameInterval = (mood == .idle || mood == .sleeping || mood == .approval) ? 1.0 / 30.0 : 1.0 / 60.0
        TimelineView(.animation(minimumInterval: frameInterval, paused: frozen)) { context in
            let time = snapshotTime ?? context.date.timeIntervalSinceReferenceDate
            BipEyesCanvas(
                pose: pose,
                time: time,
                level: level ?? levelProvider?(),
                moodStart: moodStart,
                drift: allowsLife ? cursorDrift() : .zero,
                allowsLife: allowsLife
            )
        }
        .frame(width: eyeHeight * Self.widthRatio, height: eyeHeight * Self.heightRatio)
        .animation(reduceMotion ? BipMotion.reduced : BipMotion.morph, value: mood)
        .animation(BipMotion.morph, value: resolvedTheme)
        .onChange(of: mood) { _, newMood in
            moodStart = newMood == .happy ? Date().timeIntervalSinceReferenceDate : nil
        }
        .allowsHitTesting(false)
        .accessibilityElement()
        .accessibilityLabel("BIP, \(mood.rawValue)")
    }

    private func cursorDrift() -> CGVector {
        guard let anchor = cursorAnchor else { return .zero }
        let mouse = NSEvent.mouseLocation
        let dx = max(-1, min(1, (mouse.x - anchor.x) / 520)) * 0.2
        let dy = max(0, min(1, (anchor.y - mouse.y) / 760)) * 0.16
        return CGVector(dx: dx, dy: dy)
    }
}

/// The actual drawing. Animatable so SwiftUI springs `pose` between moods while the
/// timeline keeps feeding fresh `time` values for blinks and saccades.
struct BipEyesCanvas: View, Animatable {
    var pose: BipEyePose
    let time: Double
    let level: Double?
    let moodStart: Double?
    let drift: CGVector
    let allowsLife: Bool

    nonisolated var animatableData: BipEyePose {
        get { pose }
        set { pose = newValue }
    }

    var body: some View {
        Canvas(rendersAsynchronously: false) { context, size in
            draw(in: &context, size: size)
        }
    }

    private func draw(in context: inout GraphicsContext, size: CGSize) {
        let unit = size.height / BipEyes.heightRatio
        guard unit > 0.5 else { return }
        let baseWidth = unit * 0.6
        let baseGap = unit * 0.55
        let tau = Double.pi * 2

        let life = allowsLife ? max(0, pose[.life]) : 0
        // Blinks close the lid fully (from wherever it rests).
        let blink = life > 0.05 ? BipEyeClock.blinkClosure(at: time) * min(1, life * 2) : 0
        let saccade = BipEyeClock.saccade(at: time)
        let breath = 1 + 0.018 * sin(time * tau / 4.2) * life
        let slide = allowsLife ? 0.42 * sin(time * tau / 1.9) * pose[.slide] : 0
        let syllable = pow(max(0, sin(time * tau * 3.1)), 0.7) * (0.55 + 0.45 * sin(time * tau * 0.63))
        let pulse = allowsLife ? pose[.pulse] : 0
        let pulseScale = 1 - 0.22 * pulse + 0.34 * pulse * syllable
        let voiceLevel = max(0, min(1, level ?? (0.45 + 0.35 * sin(time * tau * 1.3) * sin(time * tau * 0.37))))
        // A subtle swell with the voice: a few percent of height, a little more light.
        let listenScale = 1 + 0.09 * pose[.listen] * voiceLevel

        var hop = 0.0
        if let moodStart, allowsLife {
            let progress = (time - moodStart) / 0.34
            if progress > 0 && progress < 1 {
                hop = -0.34 * sin(.pi * progress) * pose[.arc]
            }
        }

        let eyeHeight = max(unit * 0.06, unit * pose[.height] * breath * pulseScale * listenScale)
        let eyeWidth = baseWidth * pose[.width]
        let gap = baseGap * pose[.gap]
        let centerX = size.width / 2 + (pose[.dx] + (saccade.dx * life * 0.6) + drift.dx * life + slide) * unit
        let centerY = size.height / 2 + (pose[.dy] + (saccade.dy * life * 0.6) + drift.dy * life + hop) * unit

        let leftCenter = CGPoint(x: centerX - gap / 2 - eyeWidth / 2, y: centerY)
        let rightCenter = CGPoint(x: centerX + gap / 2 + eyeWidth / 2, y: centerY)
        let lidTilt = pose[.lidTilt]

        // Eyes: rounded capsules / ovals cut by a flat (optionally tilted) upper lid.
        var eyes = Path()
        for (eyeCenter, restingLid) in [(leftCenter, pose[.lidLeft]), (rightCenter, pose[.lidRight])] {
            let rect = CGRect(
                x: eyeCenter.x - eyeWidth / 2,
                y: eyeCenter.y - eyeHeight / 2,
                width: eyeWidth,
                height: eyeHeight
            )
            let radius = min(eyeWidth, eyeHeight) / 2
            let eye = Path(roundedRect: rect, cornerRadius: radius, style: .continuous)
            let lid = max(0, min(0.96, restingLid + (0.96 - restingLid) * blink))
            if lid < 0.005 && abs(lidTilt) < 0.001 {
                eyes.addPath(eye)
                continue
            }
            let slope = tan(lidTilt)
            let lidY = rect.minY + lid * rect.height
            func lineY(_ x: CGFloat) -> CGFloat { lidY + slope * (x - eyeCenter.x) }
            let left = rect.minX - rect.width
            let right = rect.maxX + rect.width
            var below = Path()
            below.move(to: CGPoint(x: left, y: lineY(left)))
            below.addLine(to: CGPoint(x: right, y: lineY(right)))
            below.addLine(to: CGPoint(x: right, y: rect.maxY + rect.height))
            below.addLine(to: CGPoint(x: left, y: rect.maxY + rect.height))
            below.closeSubpath()
            eyes.addPath(eye.intersection(below))
        }

        // Happy upward arcs as filled stroke outlines so they get the same light treatment.
        var arcs = Path()
        let arcAmount = pose[.arc]
        if arcAmount > 0.01 {
            for eyeCenter in [leftCenter, rightCenter] {
                let halfSpan = eyeWidth * 0.5
                let rise = unit * 0.34
                var arc = Path()
                arc.move(to: CGPoint(x: eyeCenter.x - halfSpan, y: eyeCenter.y + rise * 0.55))
                arc.addQuadCurve(
                    to: CGPoint(x: eyeCenter.x + halfSpan, y: eyeCenter.y + rise * 0.55),
                    control: CGPoint(x: eyeCenter.x, y: eyeCenter.y - rise * 1.25)
                )
                arcs.addPath(
                    arc.strokedPath(StrokeStyle(lineWidth: unit * 0.2, lineCap: .round, lineJoin: .round))
                )
            }
        }

        // Listening waveform between the eyes.
        var wave = Path()
        let waveAmount = pose[.wave]
        if waveAmount > 0.01 {
            let barCount = 5
            let barWidth = unit * 0.14
            let span = max(barWidth * Double(barCount), gap - unit * 0.42)
            let step = span / Double(barCount)
            for index in 0..<barCount {
                let indexValue = Double(index)
                let envelope = 0.5 + 0.5 * sin(time * tau * (1.7 + 0.37 * indexValue) + indexValue * 1.3)
                let centerWeight = 1 - abs(indexValue - 2) * 0.18
                let barHeight = unit * (0.2 + 0.85 * voiceLevel * (0.35 + 0.65 * envelope) * centerWeight) * waveAmount
                let x = centerX - span / 2 + step * (indexValue + 0.5)
                let rect = CGRect(x: x - barWidth / 2, y: centerY - barHeight / 2, width: barWidth, height: barHeight)
                wave.addRoundedRect(in: rect, cornerSize: CGSize(width: barWidth / 2, height: barWidth / 2))
            }
        }

        context.opacity = max(0, min(1, pose[.opacity]))
        let glow = max(0, pose[.glow]) * (1 + 0.35 * pose[.listen] * voiceLevel)
        let eyeAmount = 1 - min(1, arcAmount)

        func fillLight(_ path: Path, amount: Double, coreOpacity: Double) {
            guard amount > 0.01, !path.isEmpty else { return }
            // Soft bloom: light seen through black smoked glass.
            context.drawLayer { layer in
                layer.addFilter(.blur(radius: unit * 0.4))
                layer.opacity = glow * 0.62 * amount
                layer.fill(path, with: .color(pose.glowColor))
            }
            // Tight halo.
            context.drawLayer { layer in
                layer.addFilter(.blur(radius: unit * 0.08))
                layer.opacity = glow * 0.75 * amount
                layer.fill(path, with: .color(pose.glowColor))
            }
            // Core: flat warm light, a touch deeper at the bottom edge.
            var coreLayer = context
            coreLayer.opacity = context.opacity * amount * coreOpacity
            let bounds = path.boundingRect
            coreLayer.fill(
                path,
                with: .linearGradient(
                    Gradient(colors: [pose.core, pose.core, pose.glowColor.opacity(0.85)]),
                    startPoint: CGPoint(x: bounds.midX, y: bounds.minY),
                    endPoint: CGPoint(x: bounds.midX, y: bounds.maxY + unit * 0.35)
                )
            )
        }

        fillLight(eyes, amount: eyeAmount, coreOpacity: 1)
        fillLight(arcs, amount: arcAmount, coreOpacity: 1)
        fillLight(wave, amount: waveAmount, coreOpacity: 0.95)
    }
}

/// Deterministic pseudo-random eye clock: the same time always gives the same blink/saccade,
/// so live frames and offscreen snapshots agree.
enum BipEyeClock {
    private static func hash(_ value: Double) -> Double {
        let scrambled = sin(value * 12.9898 + 78.233) * 43758.5453
        return scrambled - floor(scrambled)
    }

    /// 0 = open, 1 = closed. Blinks land every 3-6 s with an occasional double blink.
    static func blinkClosure(at time: Double) -> Double {
        let spacing = 4.5
        let slot = (time / spacing).rounded()
        let halfDuration = 0.075
        var closure = 0.0
        for candidate in [slot - 1, slot, slot + 1] {
            let blinkTime = candidate * spacing + (hash(candidate) - 0.5) * 3.0
            var moments = [blinkTime]
            if hash(candidate + 0.5) > 0.8 {
                moments.append(blinkTime + 0.26)
            }
            for moment in moments {
                let distance = abs(time - moment)
                if distance < halfDuration {
                    closure = max(closure, 1 - distance / halfDuration)
                }
            }
        }
        return closure * closure * (3 - 2 * closure)
    }

    /// Quick glances: hold a gaze ~2 s, then snap to a new one in ~90 ms.
    static func saccade(at time: Double) -> CGVector {
        let spacing = 2.1
        let slot = floor(time / spacing)
        func gaze(_ index: Double) -> CGVector {
            if hash(index * 3.1 + 2) < 0.3 { return .zero }
            return CGVector(dx: (hash(index * 1.7) - 0.5) * 0.36, dy: (hash(index * 2.3 + 1) - 0.5) * 0.18)
        }
        let previous = gaze(slot - 1)
        let current = gaze(slot)
        let local = time - slot * spacing
        let raw = min(1, max(0, local / 0.09))
        let eased = 1 - pow(1 - raw, 3)
        return CGVector(
            dx: previous.dx + (current.dx - previous.dx) * eased,
            dy: previous.dy + (current.dy - previous.dy) * eased
        )
    }
}
