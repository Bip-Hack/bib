import PlovCore
import SwiftUI

/// Activation light: a luminous ring surges along the screen edges, then contracts onto the
/// glass panel and fades as the panel's own waveform takes over. Runs once per activation
/// (about 0.9 s) and renders nothing otherwise, so it costs no GPU while idle.
struct BibActivationGlowView: View {
    let activationCount: Int
    /// Panel rect in this overlay's local (top-left) coordinates.
    let panelRect: CGRect?
    let screenSize: CGSize

    @State private var startUptime: TimeInterval?
    @State private var playedCount: Int = 0
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    static let duration: TimeInterval = 0.95

    var body: some View {
        ZStack {
            if let startUptime, !reduceMotion {
                TimelineView(.animation) { _ in
                    let elapsed = ProcessInfo.processInfo.systemUptime - startUptime
                    Canvas { context, size in
                        draw(in: &context, size: size, elapsed: elapsed)
                    }
                }
                .task(id: playedCount) {
                    try? await Task.sleep(for: .seconds(Self.duration + 0.05))
                    guard !Task.isCancelled else { return }
                    self.startUptime = nil
                }
            }
        }
        .frame(width: screenSize.width, height: screenSize.height)
        .allowsHitTesting(false)
        .onChange(of: activationCount) { _, newValue in
            guard newValue != playedCount else { return }
            playedCount = newValue
            startUptime = ProcessInfo.processInfo.systemUptime
        }
    }

    private func draw(in context: inout GraphicsContext, size: CGSize, elapsed: TimeInterval) {
        guard elapsed >= 0, elapsed < Self.duration else { return }
        let screenRect = CGRect(origin: .zero, size: size).insetBy(dx: 1.5, dy: 1.5)
        let target = panelRect ?? CGRect(x: size.width / 2 - 220, y: 40, width: 440, height: 58)

        // Surge: 0 -> 1 over the first 140 ms (measured edge-glow attack is near-instant).
        let surge = min(1, elapsed / 0.14)
        // Contraction: critically damped approach to the panel starting at 120 ms.
        let contractTime = max(0, elapsed - 0.12)
        let omega = 8.5
        let contraction = 1 - (1 + omega * contractTime) * exp(-omega * contractTime)
        // Fade once the ring has mostly landed on the panel.
        let fade = elapsed < 0.62 ? 1 : max(0, 1 - (elapsed - 0.62) / (Self.duration - 0.62))
        let intensity = surge * fade
        guard intensity > 0.001 else { return }

        let k = CGFloat(contraction)
        let rect = CGRect(
            x: screenRect.minX + (target.minX - screenRect.minX) * k,
            y: screenRect.minY + (target.minY - screenRect.minY) * k,
            width: screenRect.width + (target.width - screenRect.width) * k,
            height: screenRect.height + (target.height - screenRect.height) * k
        )
        let targetRadius = min(34, target.height / 2)
        let radius = 14 + (targetRadius - 14) * k
        let ring = Path(roundedRect: rect, cornerRadius: radius, style: .continuous)

        let spin = Angle.degrees(elapsed * 140)
        let gradient = Gradient(colors: [
            Color(red: 0.78, green: 0.88, blue: 1.0),
            Color(red: 0.62, green: 0.70, blue: 1.0),
            Color(red: 0.86, green: 0.72, blue: 1.0),
            Color.white,
            Color(red: 0.56, green: 0.86, blue: 1.0),
            Color(red: 0.78, green: 0.88, blue: 1.0)
        ])
        let shading = GraphicsContext.Shading.conicGradient(
            gradient,
            center: CGPoint(x: rect.midX, y: rect.midY),
            angle: spin
        )

        context.blendMode = .plusLighter

        // Broad bloom at the screen edge that tightens as it lands on the panel.
        let glowWidth = 64 - 46 * k
        var wide = context
        wide.opacity = 0.80 * intensity
        wide.addFilter(.blur(radius: glowWidth * 0.55))
        wide.stroke(ring, with: shading, lineWidth: glowWidth)

        var mid = context
        mid.opacity = 0.95 * intensity
        mid.addFilter(.blur(radius: 6 - 3 * k))
        mid.stroke(ring, with: shading, lineWidth: 10 - 6 * k)

        var core = context
        core.opacity = intensity
        core.stroke(ring, with: .color(.white), lineWidth: 2.2 - 0.8 * k)
    }
}
