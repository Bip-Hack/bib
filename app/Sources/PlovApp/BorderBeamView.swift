import PlovCore
import SwiftUI

/// Color tokens matching `libraries.dev/beam` ocean / amber / crimson / emerald semantics.
struct BeamPalette: Sendable {
    let primary: Color
    let secondary: Color
    let highlight: Color
    let cycleSeconds: Double
    let isPulsing: Bool

    static func forMode(_ mode: BeamMode) -> BeamPalette {
        switch mode {
        case .idle:
            BeamPalette(
                primary: .clear,
                secondary: .clear,
                highlight: .clear,
                cycleSeconds: 4.0,
                isPulsing: false
            )
        case .active:
            // Ocean / Cobalt-Indigo (Local Distil AI Active)
            BeamPalette(
                primary: Color(red: 0.31, green: 0.49, blue: 1.0),
                secondary: Color(red: 0.22, green: 0.74, blue: 0.97),
                highlight: Color(red: 0.65, green: 0.91, blue: 1.0),
                cycleSeconds: 3.2,
                isPulsing: false
            )
        case .base:
            // Amber / Sunset (Base Model Comparison)
            BeamPalette(
                primary: Color(red: 1.0, green: 0.62, blue: 0.04),
                secondary: Color(red: 1.0, green: 0.84, blue: 0.04),
                highlight: Color(red: 1.0, green: 0.94, blue: 0.72),
                cycleSeconds: 4.5,
                isPulsing: false
            )
        case .alert:
            // Crimson (2FA / Safety Freeze)
            BeamPalette(
                primary: Color(red: 1.0, green: 0.27, blue: 0.23),
                secondary: Color(red: 1.0, green: 0.18, blue: 0.33),
                highlight: Color(red: 1.0, green: 0.72, blue: 0.70),
                cycleSeconds: 1.6,
                isPulsing: true
            )
        case .done:
            // Emerald (Action Complete)
            BeamPalette(
                primary: Color(red: 0.19, green: 0.82, blue: 0.35),
                secondary: Color(red: 0.20, green: 0.83, blue: 0.60),
                highlight: Color(red: 0.78, green: 1.0, blue: 0.86),
                cycleSeconds: 1.4,
                isPulsing: true
            )
        }
    }
}

/// Shader-free 60fps SwiftUI Border Beam (`TimelineView + AngularGradient`)
/// inspired by `libraries.dev/beam`. Compiles cleanly with `swift build`
/// without requiring Xcode `.metallib` compilation.
struct BorderBeamView: View {
    let mode: BeamMode
    let cornerRadius: CGFloat
    let strokeWidth: CGFloat
    let glowWidth: CGFloat
    let glowBlur: CGFloat
    let inwardWashOpacity: Double

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    init(
        mode: BeamMode,
        cornerRadius: CGFloat = 18,
        strokeWidth: CGFloat = 2.6,
        glowWidth: CGFloat = 10,
        glowBlur: CGFloat = 14,
        inwardWashOpacity: Double = 0.22
    ) {
        self.mode = mode
        self.cornerRadius = cornerRadius
        self.strokeWidth = strokeWidth
        self.glowWidth = glowWidth
        self.glowBlur = glowBlur
        self.inwardWashOpacity = inwardWashOpacity
    }

    var body: some View {
        let palette = BeamPalette.forMode(mode)
        if mode.isVisible {
            if reduceMotion {
                staticBeam(palette: palette)
            } else {
                TimelineView(.animation(minimumInterval: 1.0 / 60.0)) { timeline in
                    let elapsed = timeline.date.timeIntervalSinceReferenceDate
                    let phase = (elapsed / palette.cycleSeconds).truncatingRemainder(dividingBy: 1.0)
                    let angle = Angle.degrees(phase * 360.0)
                    let pulse = palette.isPulsing
                        ? 0.62 + 0.38 * (0.5 + 0.5 * sin(elapsed * .pi * 2.0 / palette.cycleSeconds))
                        : 1.0

                    animatedBeam(palette: palette, angle: angle, pulse: pulse)
                }
            }
        }
    }

    @ViewBuilder
    private func animatedBeam(palette: BeamPalette, angle: Angle, pulse: Double) -> some View {
        let shape = RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)

        let gradient = AngularGradient(
            gradient: Gradient(stops: [
                .init(color: palette.primary.opacity(0.06), location: 0.00),
                .init(color: palette.primary.opacity(0.45), location: 0.14),
                .init(color: palette.secondary.opacity(0.95), location: 0.24),
                .init(color: palette.highlight, location: 0.29),
                .init(color: palette.primary.opacity(0.85), location: 0.36),
                .init(color: palette.primary.opacity(0.08), location: 0.50),
                .init(color: palette.secondary.opacity(0.28), location: 0.72),
                .init(color: palette.highlight.opacity(0.92), location: 0.79),
                .init(color: palette.primary.opacity(0.55), location: 0.88),
                .init(color: palette.primary.opacity(0.06), location: 1.00)
            ]),
            center: .center,
            angle: angle
        )

        ZStack {
            // Subtle inward ambient edge wash for high-contrast stage visibility.
            shape
                .strokeBorder(palette.primary.opacity(inwardWashOpacity * pulse), lineWidth: glowWidth * 1.4)
                .blur(radius: glowBlur * 1.5)

            // Soft travelling outer/inner bloom.
            shape
                .stroke(gradient, lineWidth: glowWidth)
                .blur(radius: glowBlur)
                .opacity(0.92 * pulse)

            // Razor-crisp travelling specular rim.
            shape
                .stroke(gradient, lineWidth: strokeWidth)
                .opacity(pulse)
        }
        .allowsHitTesting(false)
    }

    @ViewBuilder
    private func staticBeam(palette: BeamPalette) -> some View {
        let shape = RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)
        ZStack {
            shape
                .stroke(palette.primary.opacity(0.45), lineWidth: glowWidth * 0.7)
                .blur(radius: glowBlur * 0.75)
            shape
                .stroke(palette.secondary.opacity(0.9), lineWidth: strokeWidth)
        }
        .allowsHitTesting(false)
    }
}
