import PlovCore
import SwiftUI

/// Shared Plov Obsidian Aurora motion curves & glass tokens distilled from fluid physical motion
/// (critically damped springs by default, zero overshoot on functional overlays).
enum PlovMotion {
    /// Critically damped settle for floating glass cards, approval sheets, and Ask bar.
    static let glassSettle: Animation = .spring(response: 0.34, dampingFraction: 0.92)
    /// Snappy, non-bouncing acquisition lock for onscreen AX targets.
    static let targetSnap: Animation = .spring(response: 0.24, dampingFraction: 0.88)
    /// Responsive physical spring for interactive notch and panel state shifts.
    static let interactive: Animation = .spring(response: 0.30, dampingFraction: 0.84)
    /// Instant-feel tactile press response (~110ms ease-out).
    static let press: Animation = .easeOut(duration: 0.11)
    /// Gentle non-vestibular crossfade used whenever Accessibility Reduce Motion is enabled.
    static let reducedFade: Animation = .easeOut(duration: 0.16)
}

/// Shared Plov Liquid Obsidian glass tokens (directional specular borders & ambient tints).
enum PlovGlass {
    static let obsidianTint = Color(red: 0.047, green: 0.059, blue: 0.090)
    static let elevatedTint = Color(red: 0.071, green: 0.090, blue: 0.141)

    /// Directional 1px specular border simulating overhead refraction with an aurora bottom bounce.
    static func specularStroke(accent: Color? = nil, opacity: Double = 1.0) -> LinearGradient {
        let bottomBounce = (accent ?? Color(red: 0.77, green: 0.96, blue: 1.0)).opacity(0.20 * opacity)
        return LinearGradient(
            colors: [
                Color.white.opacity(0.28 * opacity),
                Color.white.opacity(0.07 * opacity),
                bottomBounce
            ],
            startPoint: .top,
            endPoint: .bottom
        )
    }
}

/// Plov's own Obsidian Aurora semantic color tokens (distinct boreal cyan/cobalt/teal spectrum —
/// intentionally separate from Apple's magenta/orange/violet Siri rainbow).
struct BeamPalette: Sendable {
    let primary: Color
    let secondary: Color
    let tertiary: Color
    let highlight: Color
    let cycleSeconds: Double
    let harmonicSeconds: Double
    let isPulsing: Bool

    static func forMode(_ mode: BeamMode) -> BeamPalette {
        switch mode {
        case .idle:
            BeamPalette(
                primary: .clear,
                secondary: .clear,
                tertiary: .clear,
                highlight: .clear,
                cycleSeconds: 4.0,
                harmonicSeconds: 6.2,
                isPulsing: false
            )
        case .active:
            // BIP's one light (Porcelain eye colour): warm glow -> warm white -> soft amber -> near white.
            // Used by Teach rings/arrows/badges and the flying cursor trail.
            BeamPalette(
                primary: Color(bipHex: 0xFFC98F),
                secondary: Color(bipHex: 0xFFE7C8),
                tertiary: Color(bipHex: 0xF5B47A),
                highlight: Color(bipHex: 0xFFF6EC),
                cycleSeconds: 3.2,
                harmonicSeconds: 5.1,
                isPulsing: false
            )
        case .base:
            // Solar Amber (Base Model A/B Comparison)
            BeamPalette(
                primary: Color(red: 0.96, green: 0.62, blue: 0.04),
                secondary: Color(red: 0.98, green: 0.80, blue: 0.08),
                tertiary: Color(red: 0.96, green: 0.45, blue: 0.09),
                highlight: Color(red: 1.0, green: 0.95, blue: 0.78),
                cycleSeconds: 4.2,
                harmonicSeconds: 6.4,
                isPulsing: false
            )
        case .alert:
            // Crimson Lock (2FA / Safety Freeze)
            BeamPalette(
                primary: Color(red: 1.0, green: 0.23, blue: 0.19),
                secondary: Color(red: 1.0, green: 0.18, blue: 0.33),
                tertiary: Color(red: 0.92, green: 0.28, blue: 0.36),
                highlight: Color(red: 1.0, green: 0.76, blue: 0.75),
                cycleSeconds: 1.65,
                harmonicSeconds: 2.8,
                isPulsing: true
            )
        case .done:
            // Emerald Seal (Action Complete)
            BeamPalette(
                primary: Color(red: 0.13, green: 0.77, blue: 0.37),
                secondary: Color(red: 0.20, green: 0.83, blue: 0.60),
                tertiary: Color(red: 0.18, green: 0.88, blue: 0.78),
                highlight: Color(red: 0.78, green: 0.99, blue: 0.90),
                cycleSeconds: 1.45,
                harmonicSeconds: 2.5,
                isPulsing: true
            )
        }
    }
}

/// Shader-free 60fps SwiftUI Edge-Light & Border Beam (`TimelineView + AngularGradient`).
/// Renders a 3-layer optical stack (inward ambient wash + dual-harmonic aurora ribbon +
/// crisp specular rim) while compiling cleanly with `swift build` and respecting Metal headroom.
struct BorderBeamView: View {
    let mode: BeamMode
    let cornerRadius: CGFloat
    let strokeWidth: CGFloat
    let glowWidth: CGFloat
    let glowBlur: CGFloat
    let inwardWashOpacity: Double
    let isAmbientListening: Bool

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    init(
        mode: BeamMode,
        cornerRadius: CGFloat = 20,
        strokeWidth: CGFloat = 2.6,
        glowWidth: CGFloat = 10,
        glowBlur: CGFloat = 14,
        inwardWashOpacity: Double = 0.20,
        isAmbientListening: Bool = false
    ) {
        self.mode = mode
        self.cornerRadius = cornerRadius
        self.strokeWidth = strokeWidth
        self.glowWidth = glowWidth
        self.glowBlur = glowBlur
        self.inwardWashOpacity = inwardWashOpacity
        self.isAmbientListening = isAmbientListening
    }

    private var effectiveMode: BeamMode {
        if mode.isVisible {
            return mode
        }
        return isAmbientListening ? .active : .idle
    }

    var body: some View {
        let resolvedMode = effectiveMode
        let palette = BeamPalette.forMode(resolvedMode)
        if resolvedMode.isVisible {
            if reduceMotion {
                staticBeam(palette: palette)
            } else {
                TimelineView(.animation(minimumInterval: 1.0 / 60.0)) { timeline in
                    let elapsed = timeline.date.timeIntervalSinceReferenceDate
                    let cycle = isAmbientListening && !mode.isVisible
                        ? palette.cycleSeconds * 1.25
                        : palette.cycleSeconds
                    let primaryPhase = (elapsed / cycle).truncatingRemainder(dividingBy: 1.0)
                    let counterPhase = (elapsed / palette.harmonicSeconds).truncatingRemainder(dividingBy: 1.0)
                    let primaryAngle = Angle.degrees(primaryPhase * 360.0)
                    let counterAngle = Angle.degrees(-counterPhase * 360.0)

                    // Calm dual-harmonic breathing stays well away from vestibular 0.2Hz oscillation.
                    let waveA = 0.5 + 0.5 * sin(elapsed * .pi * 2.0 / cycle)
                    let waveB = 0.5 + 0.5 * sin(elapsed * .pi * 2.0 / palette.harmonicSeconds + 1.1)
                    let organicBreath = 0.84 + 0.16 * (0.65 * waveA + 0.35 * waveB)
                    let pulse = palette.isPulsing
                        ? 0.66 + 0.34 * waveA
                        : (isAmbientListening && !mode.isVisible ? 0.68 + 0.22 * waveA : organicBreath)

                    animatedBeam(
                        palette: palette,
                        primaryAngle: primaryAngle,
                        counterAngle: counterAngle,
                        pulse: pulse,
                        washScale: 0.92 + 0.16 * waveB
                    )
                }
                // Rasterised on the GPU: as plain SwiftUI layers the conic
                // gradients were shaded by CoreGraphics on the CPU every frame,
                // ~80-100% of a core for a full-screen beam while listening.
                // The padding keeps the outward glow inside the offscreen layer.
                .padding(glowBlur * 3)
                .drawingGroup()
                .padding(-glowBlur * 3)
            }
        }
    }

    @ViewBuilder
    private func animatedBeam(
        palette: BeamPalette,
        primaryAngle: Angle,
        counterAngle: Angle,
        pulse: Double,
        washScale: Double
    ) -> some View {
        let shape = RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)

        let primaryAurora = AngularGradient(
            gradient: Gradient(stops: [
                .init(color: palette.primary.opacity(0.05), location: 0.00),
                .init(color: palette.primary.opacity(0.42), location: 0.12),
                .init(color: palette.secondary.opacity(0.94), location: 0.23),
                .init(color: palette.highlight, location: 0.28),
                .init(color: palette.tertiary.opacity(0.86), location: 0.36),
                .init(color: palette.primary.opacity(0.08), location: 0.52),
                .init(color: palette.tertiary.opacity(0.32), location: 0.68),
                .init(color: palette.secondary.opacity(0.88), location: 0.77),
                .init(color: palette.highlight.opacity(0.90), location: 0.83),
                .init(color: palette.primary.opacity(0.45), location: 0.91),
                .init(color: palette.primary.opacity(0.05), location: 1.00)
            ]),
            center: .center,
            angle: primaryAngle
        )

        let counterAurora = AngularGradient(
            gradient: Gradient(stops: [
                .init(color: .clear, location: 0.00),
                .init(color: palette.tertiary.opacity(0.55), location: 0.22),
                .init(color: palette.secondary.opacity(0.45), location: 0.36),
                .init(color: .clear, location: 0.58),
                .init(color: palette.primary.opacity(0.50), location: 0.78),
                .init(color: .clear, location: 1.00)
            ]),
            center: .center,
            angle: counterAngle
        )

        ZStack {
            // Layer 1: Wide soft inward ambient edge wash (~4% screen depth on macOS displays).
            shape
                .strokeBorder(
                    palette.primary.opacity(inwardWashOpacity * pulse),
                    lineWidth: glowWidth * 1.65 * washScale
                )
                .blur(radius: glowBlur * 1.7)

            // Layer 2a: Counter-drifting boreal secondary ribbon for organic fluid depth.
            shape
                .stroke(counterAurora, lineWidth: glowWidth * 1.15)
                .blur(radius: glowBlur * 1.25)
                .opacity(0.62 * pulse)

            // Layer 2b: Primary travelling luminous ribbon.
            shape
                .stroke(primaryAurora, lineWidth: glowWidth)
                .blur(radius: glowBlur)
                .opacity(0.92 * pulse)

            // Layer 3: Crisp core specular hairline hugging the display/window contour.
            shape
                .stroke(primaryAurora, lineWidth: strokeWidth)
                .opacity(pulse)
        }
        .allowsHitTesting(false)
    }

    @ViewBuilder
    private func staticBeam(palette: BeamPalette) -> some View {
        let shape = RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)
        ZStack {
            shape
                .strokeBorder(palette.primary.opacity(inwardWashOpacity * 0.85), lineWidth: glowWidth * 0.9)
                .blur(radius: glowBlur * 0.85)
            shape
                .stroke(
                    LinearGradient(
                        colors: [palette.secondary.opacity(0.88), palette.tertiary.opacity(0.76), palette.primary.opacity(0.85)],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    ),
                    lineWidth: strokeWidth
                )
        }
        .allowsHitTesting(false)
    }
}
