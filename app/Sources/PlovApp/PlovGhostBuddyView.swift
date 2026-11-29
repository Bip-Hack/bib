import AppKit
import PlovCore
import SwiftUI

/// Native SwiftUI mirror of Plovik's fluffy white furry Ghost buddy, aligned with the
/// three-scallop Ghost character from `bot-avatars` (https://libraries.dev/bots, MIT License,
/// Copyright (c) 2026 Jakub Antalik).
///
/// Renders a plush 3D-shaded white furry ghost with tactile radial fur strands, warm/cool studio
/// rim lighting, two dark oval eyes with subtle specular catchlights, natural blinking,
/// cursor/AX-target tracking, and semantic state postures.
struct PlovGhostSilhouetteShape: Shape {
    func path(in rect: CGRect) -> Path {
        // Maps normalized ghost box [14...86] x [13...91] cleanly into `rect`.
        func pt(_ nx: CGFloat, _ ny: CGFloat) -> CGPoint {
            let u = (nx - 14.0) / 72.0
            let v = (ny - 13.0) / 78.0
            return CGPoint(
                x: rect.minX + u * rect.width,
                y: rect.minY + v * rect.height
            )
        }

        var path = Path()
        path.move(to: pt(17, 50))
        path.addCurve(
            to: pt(50, 17),
            control1: pt(17, 31.78),
            control2: pt(31.78, 17)
        )
        path.addCurve(
            to: pt(83, 50),
            control1: pt(68.22, 17),
            control2: pt(83, 31.78)
        )
        path.addLine(to: pt(83, 81.5))
        path.addQuadCurve(to: pt(61, 81.5), control: pt(72, 93.5))
        path.addQuadCurve(to: pt(39, 81.5), control: pt(50, 93.5))
        path.addQuadCurve(to: pt(17, 81.5), control: pt(28, 93.5))
        path.closeSubpath()
        return path
    }
}

private struct GhostFurStrand: Sendable {
    let x0: CGFloat
    let y0: CGFloat
    let x1: CGFloat
    let y1: CGFloat
    let isKeyLit: Bool
}

/// Precomputed deterministic ring of fine plush fur fibres around the Ghost silhouette
/// so rendering takes a single lightweight vector pass with zero per-frame allocations.
private enum GhostFurCrownGeometry {
    static let strands: [GhostFurStrand] = buildStrands()

    private static func buildStrands() -> [GhostFurStrand] {
        var list: [GhostFurStrand] = []
        list.reserveCapacity(68)

        func add(nx: CGFloat, ny: CGFloat, dx: CGFloat, dy: CGFloat, index: Int) {
            let jitter = CGFloat(((index * 37) % 11) - 5) * 0.22
            let lengthScale: CGFloat = 1.0 + CGFloat((index * 19) % 7) * 0.08
            // Slight downward gravity comb like plush faux-fur pile.
            let tx = nx + (dx + jitter * 0.35) * lengthScale
            let ty = ny + (dy + 0.85) * lengthScale
            let u0 = (nx - 14.0) / 72.0
            let v0 = (ny - 13.0) / 78.0
            let u1 = (tx - 14.0) / 72.0
            let v1 = (ty - 13.0) / 78.0
            let isLit = (dx * -0.65 + dy * -0.75) > -0.15
            list.append(GhostFurStrand(x0: u0, y0: v0, x1: u1, y1: v1, isKeyLit: isLit))
        }

        // Dome crown & upper cheeks (angles pi ... 2*pi).
        let domeCount = 28
        for i in 0..<domeCount {
            let frac = CGFloat(i) / CGFloat(domeCount - 1)
            let angle = .pi + frac * .pi
            let cx = 50.0 + cos(angle) * 32.5
            let cy = 50.0 + sin(angle) * 32.5
            add(nx: cx, ny: cy, dx: cos(angle) * 3.4, dy: sin(angle) * 3.4, index: i)
        }

        // Left & right plush flanks.
        for i in 0..<10 {
            let y = 51.0 + CGFloat(i) * 3.1
            add(nx: 17.5, ny: y, dx: -3.2, dy: 0.7, index: 40 + i)
            add(nx: 82.5, ny: y, dx: 3.2, dy: 0.7, index: 60 + i)
        }

        // Three scalloped bottom ghost lobes.
        let lobeCenters: [CGFloat] = [28.0, 50.0, 72.0]
        for (lobeIdx, center) in lobeCenters.enumerated() {
            for j in 0..<6 {
                let t = (CGFloat(j) / 5.0) - 0.5
                let x = center + t * 18.0
                let y = 84.5 + (1.0 - 4.0 * t * t) * 2.6
                add(nx: x, ny: y, dx: t * 2.2, dy: 3.4, index: 80 + lobeIdx * 10 + j)
            }
        }

        return list
    }
}

struct PlovGhostBuddyView: View {
    var size: CGFloat = 32
    var posture: PlovGhostPosture = .idle
    var explicitEyeOffset: GhostEyeOffset? = nil
    var tracksGlobalCursor: Bool = false
    var animateContinuously: Bool = true
    var blinkSeed: Double = 0.37
    /// The exact eye state to show (the control room passes the resolved app mood, so smug,
    /// approval and danger read precisely). `nil` derives it from `posture`.
    var moodOverride: BipMood? = nil
    /// Live voice level for the listening eyes (lock-protected meter, read once per frame).
    var levelProvider: (() -> Double)? = nil
    /// AppKit global point the eyes sit at, so idle eyes drift toward the cursor.
    var cursorAnchor: CGPoint? = nil

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    @Environment(\.bipEyeTheme) private var theme

    /// The full buddy: the founder's "Loaf" cat, the same fur as the website's live cat, carrying
    /// BIP's lidded warm eyes. Every caller keeps this API.
    var body: some View {
        let mood = moodOverride ?? Self.mood(for: posture)
        let offset = explicitEyeOffset ?? .zero
        // The real Loaf (the website cat's fur plate) with BIP's live eyes on it.
        BipLoafPortrait(
            size: size,
            mood: mood,
            eyeOffset: CGVector(dx: CGFloat(offset.dx), dy: CGFloat(offset.dy)),
            tracksCursor: tracksGlobalCursor,
            cursorAnchor: cursorAnchor,
            levelProvider: levelProvider,
            isLive: animateContinuously && !reduceMotion
        )
        .frame(width: size, height: size)
        .accessibilityElement()
        .accessibilityLabel("BIP, \((moodOverride?.rawValue) ?? posture.rawValue)")
    }

    static func mood(for posture: PlovGhostPosture) -> BipMood {
        switch posture {
        case .idle: .idle
        case .listening: .listening
        case .thinking: .thinking
        case .speaking: .speaking
        case .point: .pointing
        case .happy: .happy
        case .alert: .danger
        case .sleeping: .sleeping
        }
    }

    @ViewBuilder
    private var legacyGhost: some View {
        if shouldRunTimeline {
            TimelineView(.animation(minimumInterval: timelineInterval)) { timeline in
                let elapsed = timeline.date.timeIntervalSinceReferenceDate
                let resolvedEye = explicitEyeOffset
                    ?? (tracksGlobalCursor
                        ? globalCursorEyeOffset()
                        : (posture == .thinking ? GhostEyeOffset.thinkingWander(at: elapsed) : .zero))
                let sample = GhostAnimationSample.evaluate(
                    posture: posture,
                    elapsed: elapsed,
                    eyeOffset: resolvedEye,
                    reduceMotion: reduceMotion,
                    blinkSeed: blinkSeed
                )
                ghostCanvas(sample: sample, eyeOffset: resolvedEye)
            }
        } else {
            let resolvedEye = explicitEyeOffset ?? .zero
            let sample = GhostAnimationSample.evaluate(
                posture: posture,
                elapsed: 0,
                eyeOffset: resolvedEye,
                reduceMotion: true,
                blinkSeed: blinkSeed
            )
            ghostCanvas(sample: sample, eyeOffset: resolvedEye)
        }
    }

    private var shouldRunTimeline: Bool {
        guard animateContinuously, !reduceMotion else { return false }
        if posture == .sleeping {
            return false
        }
        // Collapsed tiny menu-bar icons stay static during idle to keep 0% idle GPU overhead.
        if size <= 20 && posture == .idle {
            return false
        }
        return true
    }

    /// `nil` follows the display refresh (60-120 Hz). Only the tiny idle menu-bar sizes stay at
    /// 30 fps; anything large enough to read motion runs at full rate so the float never steps.
    private var timelineInterval: Double? {
        if size < 26 && posture == .idle && !tracksGlobalCursor {
            return 1.0 / 30.0
        }
        return nil
    }

    private func globalCursorEyeOffset() -> GhostEyeOffset {
        guard let screen = NSScreen.main ?? NSScreen.screens.first else {
            return .zero
        }
        let mouseAppKit = NSEvent.mouseLocation
        let primaryHeight = NSScreen.screens.first?.frame.height ?? screen.frame.height
        let mouseTopLeft = CGPoint(x: mouseAppKit.x, y: primaryHeight - mouseAppKit.y)
        // Approximate notch/top-center buddy origin on active screen in top-left space.
        let screenTopY = primaryHeight - screen.frame.maxY
        let origin = CGPoint(x: screen.frame.midX, y: screenTopY + 48)
        return GhostEyeOffset.clamped(
            from: origin,
            to: mouseTopLeft,
            trackingRadius: max(220, screen.frame.width * 0.28),
            maxMagnitude: 1.0
        )
    }

    @ViewBuilder
    private func ghostCanvas(sample: GhostAnimationSample, eyeOffset: GhostEyeOffset) -> some View {
        let bodyInset = size * 0.08
        let ghostSize = max(8, size - bodyInset * 2)
        let shape = PlovGhostSilhouetteShape()
        let auraColor = semanticAuraColor

        ZStack {
            // Warm/cool studio rim + semantic posture aura.
            Circle()
                .fill(
                    RadialGradient(
                        colors: [auraColor.opacity(auraPeakOpacity), auraColor.opacity(0.0)],
                        center: .center,
                        startRadius: size * 0.06,
                        endRadius: size * 0.56
                    )
                )
                .frame(width: size * 1.16, height: size * 1.16)

            ZStack {
                // Soft outer faux-fur fuzz halo.
                shape
                    .stroke(Color.white.opacity(0.45), lineWidth: max(1.0, ghostSize * 0.065))
                    .blur(radius: max(0.8, ghostSize * 0.035))
                    .frame(width: ghostSize, height: ghostSize)

                // Tactile individual faux-fur strands for medium/large buddy views.
                if size >= 22 {
                    Canvas { context, canvasSize in
                        var litPath = Path()
                        var shadedPath = Path()
                        for strand in GhostFurCrownGeometry.strands {
                            let start = CGPoint(
                                x: strand.x0 * canvasSize.width,
                                y: strand.y0 * canvasSize.height
                            )
                            let end = CGPoint(
                                x: strand.x1 * canvasSize.width,
                                y: strand.y1 * canvasSize.height
                            )
                            if strand.isKeyLit {
                                litPath.move(to: start)
                                litPath.addLine(to: end)
                            } else {
                                shadedPath.move(to: start)
                                shadedPath.addLine(to: end)
                            }
                        }
                        let strandWidth = max(0.75, canvasSize.width * 0.022)
                        context.stroke(
                            shadedPath,
                            with: .color(Color(red: 0.84, green: 0.83, blue: 0.93).opacity(0.78)),
                            style: StrokeStyle(lineWidth: strandWidth, lineCap: .round)
                        )
                        context.stroke(
                            litPath,
                            with: .color(Color.white.opacity(0.92)),
                            style: StrokeStyle(lineWidth: strandWidth, lineCap: .round)
                        )
                    }
                    .frame(width: ghostSize, height: ghostSize)
                    .allowsHitTesting(false)
                }

                // Plush 3D white cushion body with studio key light & cool lavender-grey crease shading.
                shape
                    .fill(
                        LinearGradient(
                            colors: [
                                Color.white,
                                Color(red: 0.96, green: 0.95, blue: 0.99),
                                Color(red: 0.85, green: 0.84, blue: 0.92)
                            ],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        )
                    )
                    .overlay(
                        shape.fill(
                            RadialGradient(
                                colors: [
                                    Color.white.opacity(0.75),
                                    Color.clear
                                ],
                                center: UnitPoint(x: 0.36, y: 0.28),
                                startRadius: 0,
                                endRadius: ghostSize * 0.55
                            )
                        )
                    )
                    .overlay(
                        shape.stroke(
                            LinearGradient(
                                colors: [
                                    Color.white.opacity(0.95),
                                    Color(red: 0.82, green: 0.86, blue: 1.0).opacity(0.35),
                                    Color(red: 1.0, green: 0.93, blue: 0.84).opacity(0.32)
                                ],
                                startPoint: .topLeading,
                                endPoint: .bottomTrailing
                            ),
                            lineWidth: max(0.8, ghostSize * 0.028)
                        )
                    )
                    .frame(width: ghostSize, height: ghostSize)
                    .shadow(color: Color.black.opacity(0.32), radius: max(1.5, size * 0.09), y: size * 0.04)

                // Two expressive dark oval eyes (#1C1930) + subtle specular catchlights.
                ghostEyes(ghostSize: ghostSize, sample: sample, eyeOffset: eyeOffset)
            }
            .scaleEffect(x: sample.scaleX, y: sample.scaleY)
            .rotationEffect(.degrees(sample.tiltDegrees))
            .offset(y: sample.floatOffsetY * (size / 44.0))
        }
        .frame(width: size, height: size)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("BIP ghost buddy, \(posture.rawValue)")
    }

    @ViewBuilder
    private func ghostEyes(
        ghostSize: CGFloat,
        sample: GhostAnimationSample,
        eyeOffset: GhostEyeOffset
    ) -> some View {
        let alertScale: CGFloat = posture == .alert ? 1.12 : 1.0
        let eyeWidth = max(2.0, ghostSize * 0.135 * alertScale)
        let baseEyeHeight = max(2.6, ghostSize * 0.195 * alertScale)
        let eyeHeight = max(1.2, baseEyeHeight * sample.blinkOpen)
        let eyeSpacing = ghostSize * 0.14
        let maxShiftX = ghostSize * 0.095
        let maxShiftY = ghostSize * 0.075
        let shiftX = eyeOffset.dx * maxShiftX
        let shiftY = eyeOffset.dy * maxShiftY - ghostSize * 0.055
        let eyeInk = Color(red: 0.11, green: 0.10, blue: 0.19)
        let showCatchlight = size >= 20 && sample.blinkOpen > 0.45

        HStack(spacing: eyeSpacing) {
            singleOvalEye(
                width: eyeWidth,
                height: eyeHeight,
                ink: eyeInk,
                showCatchlight: showCatchlight
            )
            singleOvalEye(
                width: eyeWidth,
                height: eyeHeight,
                ink: eyeInk,
                showCatchlight: showCatchlight
            )
        }
        .offset(x: shiftX, y: shiftY)
    }

    @ViewBuilder
    private func singleOvalEye(
        width: CGFloat,
        height: CGFloat,
        ink: Color,
        showCatchlight: Bool
    ) -> some View {
        ZStack(alignment: .topLeading) {
            Capsule(style: .continuous)
                .fill(ink)
                .frame(width: width, height: height)

            if showCatchlight {
                Circle()
                    .fill(Color.white.opacity(0.55))
                    .frame(width: max(1.3, width * 0.26), height: max(1.3, width * 0.26))
                    .offset(x: width * 0.22, y: height * 0.18)
            }
        }
    }

    private var semanticAuraColor: Color {
        switch posture {
        case .idle:
            Color(red: 0.72, green: 0.84, blue: 1.0)
        case .listening, .thinking, .point:
            BeamPalette.forMode(.active).secondary
        case .speaking:
            Color(red: 0.86, green: 0.90, blue: 1.0)
        case .happy:
            BeamPalette.forMode(.done).secondary
        case .alert:
            BeamPalette.forMode(.alert).primary
        case .sleeping:
            Color.white
        }
    }

    private var auraPeakOpacity: Double {
        switch posture {
        case .idle: 0.20
        case .listening, .thinking: 0.44
        case .speaking: 0.40
        case .point: 0.48
        case .happy: 0.46
        case .alert: 0.56
        case .sleeping: 0.08
        }
    }
}

/// Black loaf silhouette: a soft rounded body with two small rounded cat ears.
struct BipLoafShape: Shape {
    func path(in rect: CGRect) -> Path {
        let width = rect.width
        let height = rect.height
        let bodyTop = rect.minY + height * 0.2
        var path = Path()
        // Body: wide bottom, rounded shoulders.
        path.addRoundedRect(
            in: CGRect(x: rect.minX + width * 0.06, y: bodyTop, width: width * 0.88, height: height * 0.76),
            cornerSize: CGSize(width: width * 0.34, height: height * 0.32),
            style: .continuous
        )
        // Ears: rounded triangles sitting on the shoulders.
        for side in [-1.0, 1.0] {
            let centerX = rect.midX + CGFloat(side) * width * 0.25
            var ear = Path()
            ear.move(to: CGPoint(x: centerX - width * 0.16, y: bodyTop + height * 0.12))
            ear.addQuadCurve(
                to: CGPoint(x: centerX + CGFloat(side) * width * 0.05, y: rect.minY + height * 0.08),
                control: CGPoint(x: centerX - width * 0.12 + CGFloat(side) * width * 0.04, y: bodyTop - height * 0.02)
            )
            ear.addQuadCurve(
                to: CGPoint(x: centerX + width * 0.16, y: bodyTop + height * 0.12),
                control: CGPoint(x: centerX + width * 0.12 + CGFloat(side) * width * 0.04, y: bodyTop - height * 0.02)
            )
            ear.closeSubpath()
            // Union so the rim light traces one outer contour, not the ear seams.
            path = path.union(ear)
        }
        return path
    }
}

/// The loaf's black body with a warm backlit rim (the fur catching BIP's own light).
struct BipLoafBody: View {
    let theme: BipEyeTheme
    var isDanger: Bool = false

    var body: some View {
        let shape = BipLoafShape()
        ZStack {
            shape
                .fill(
                    LinearGradient(
                        colors: [Color(bipHex: 0x17130F), Color(bipHex: 0x070605)],
                        startPoint: .top,
                        endPoint: .bottom
                    )
                )
            shape
                .stroke(
                    LinearGradient(
                        colors: [
                            (isDanger ? BipInk.danger : theme.glow).opacity(0.55),
                            (isDanger ? BipInk.danger : theme.glow).opacity(0.08)
                        ],
                        startPoint: .top,
                        endPoint: .bottom
                    ),
                    lineWidth: 1
                )
                .blur(radius: 0.6)
        }
        .shadow(color: .black.opacity(0.45), radius: 5, y: 3)
    }
}
