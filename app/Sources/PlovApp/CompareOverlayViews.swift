import PlovCore
import SwiftUI

/// Renders Base (grey dashed marker) and BIP (eye-color light) predicted targets
/// side-by-side on the transparent click-through macOS overlay, plus the running scoreboard HUD.
struct CompareOverlayLayerView: View {
    let comparison: CompareResult
    let scoreboard: CompareScoreboard
    let trainedAvailable: Bool
    let screenFrame: CGRect
    let primaryScreenHeight: CGFloat
    let topSafeInset: CGFloat
    let isPrimaryScreen: Bool
    /// Where the score pill sits: below the notch, its cards and an attached panel.
    var hudTop: CGFloat? = nil

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var mappedBaseRect: CGRect? {
        guard let rect = comparison.base.targetRect else { return nil }
        return ScreenCoordinateMapper.cgRectToOverlayLocal(
            rect.cgRect,
            screenFrame: screenFrame,
            primaryScreenHeight: primaryScreenHeight
        )
    }

    private var mappedBibRect: CGRect? {
        guard let rect = comparison.bib.targetRect else { return nil }
        return ScreenCoordinateMapper.cgRectToOverlayLocal(
            rect.cgRect,
            screenFrame: screenFrame,
            primaryScreenHeight: primaryScreenHeight
        )
    }

    private var targetsOverlap: Bool {
        guard let baseRect = mappedBaseRect, let bibRect = mappedBibRect else { return false }
        return baseRect.insetBy(dx: -20, dy: -20).intersects(bibRect)
    }

    var body: some View {
        ZStack(alignment: .topLeading) {
            if let baseRect = mappedBaseRect {
                BaseGhostTargetMarkerView(
                    rect: targetsOverlap ? baseRect.insetBy(dx: 4, dy: 4) : baseRect,
                    screenSize: screenFrame.size,
                    side: comparison.base,
                    preferTopBadge: true,
                    horizontalShift: targetsOverlap ? -64 : 0
                )
                .transition(.opacity)
            }

            if let bibRect = mappedBibRect {
                BibGlowTargetMarkerView(
                    rect: bibRect,
                    screenSize: screenFrame.size,
                    side: comparison.bib,
                    baseLatencyMs: comparison.base.latencyMs,
                    preferBottomBadge: targetsOverlap,
                    horizontalShift: targetsOverlap ? 64 : 0
                )
                .transition(reduceMotion ? .opacity : .opacity.combined(with: .scale(scale: 0.96)))
            }

            if isPrimaryScreen {
                CompareScoreboardHUDView(
                    comparison: comparison,
                    scoreboard: scoreboard,
                    trainedAvailable: trainedAvailable
                )
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
                .padding(.top, hudTop ?? max(44, topSafeInset + 14))
                .transition(.opacity)
            }
        }
        .frame(width: screenFrame.width, height: screenFrame.height)
        .allowsHitTesting(false)
    }
}

/// Muted grey ghost dashed marker for Base Qwen3.5-2B's prediction (zero shader overhead).
private struct BaseGhostTargetMarkerView: View {
    let rect: CGRect
    let screenSize: CGSize
    let side: CompareSideResult
    let preferTopBadge: Bool
    let horizontalShift: CGFloat

    var body: some View {
        let expanded = rect.insetBy(dx: -5, dy: -5)
        let showAbove = preferTopBadge ? (expanded.minY > 64) : (expanded.maxY + 56 > screenSize.height)
        let badgeY = showAbove
            ? max(32, expanded.minY - 26)
            : min(screenSize.height - 32, expanded.maxY + 26)
        let badgeX = min(
            max(expanded.midX + horizontalShift, 150),
            max(150, screenSize.width - 150)
        )
        let slateStroke = Color(red: 0.72, green: 0.76, blue: 0.83)
        let verdictColor = side.correct ? BipInk.ok : BipInk.danger

        ZStack(alignment: .topLeading) {
            // Subtle smoked grey ghost outline + dashed border
            RoundedRectangle(cornerRadius: 11, style: .continuous)
                .fill(Color(white: 0.55).opacity(0.10))
                .overlay(
                    RoundedRectangle(cornerRadius: 11, style: .continuous)
                        .stroke(
                            slateStroke.opacity(0.84),
                            style: StrokeStyle(lineWidth: 2.0, lineCap: .round, dash: [7, 5])
                        )
                )
                .frame(width: expanded.width, height: expanded.height)
                .shadow(color: .black.opacity(0.35), radius: 8, y: 2)
                .position(x: expanded.midX, y: expanded.midY)

            // Faint ghost reticle at the predicted click center
            ZStack {
                Circle()
                    .stroke(slateStroke.opacity(0.65), style: StrokeStyle(lineWidth: 1.2, dash: [3, 3]))
                    .frame(width: 16, height: 16)
                Circle()
                    .fill(verdictColor.opacity(0.85))
                    .frame(width: 5, height: 5)
            }
            .position(x: expanded.midX, y: expanded.midY)

            // Base Ghost Pill: BASE | ✗ / ✓ | Target | Latency
            HStack(spacing: 6) {
                Text("Base")
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(BipInk.mute)

                Image(systemName: side.correct ? "checkmark.circle.fill" : "xmark.circle.fill")
                    .font(.system(size: 11.5, weight: .bold))
                    .foregroundStyle(verdictColor)

                if !side.targetLabel.isEmpty {
                    Text(side.targetLabel)
                        .font(.system(size: 12, weight: .medium))
                        .foregroundStyle(BipInk.bone.opacity(0.8))
                        .lineLimit(1)
                }

                Text("\(side.latencyMs) ms")
                    .font(.system(size: 10.5, weight: .medium, design: .monospaced))
                    .foregroundStyle(BipInk.mute)
            }
            .padding(.horizontal, 12)
            .frame(height: 28)
            .background(
                Capsule(style: .continuous)
                    .fill(BipInk.ink0)
                    .overlay(
                        Capsule(style: .continuous)
                            .strokeBorder(BipInk.lineStrong, style: StrokeStyle(lineWidth: 0.75, dash: [4, 3]))
                    )
            )
            .shadow(color: .black.opacity(0.42), radius: 10, y: 4)
            .position(x: badgeX, y: badgeY)
        }
    }
}

/// BIP's marker: a frame of eye-color light (crimson when wrong) plus BIP itself pointing at it.
private struct BibGlowTargetMarkerView: View {
    let rect: CGRect
    let screenSize: CGSize
    let side: CompareSideResult
    let baseLatencyMs: Int
    let preferBottomBadge: Bool
    let horizontalShift: CGFloat

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.bipEyeTheme) private var theme

    var body: some View {
        let light: Color = side.correct ? theme.glow : BipInk.danger
        let expanded = rect.insetBy(dx: -6, dy: -6)
        let showBelow = preferBottomBadge
            ? (expanded.maxY + 56 <= screenSize.height)
            : (expanded.minY <= 72)
        let badgeY = showBelow
            ? min(screenSize.height - 32, expanded.maxY + 28)
            : max(32, expanded.minY - 28)
        let badgeX = min(
            max(expanded.midX + horizontalShift, 165),
            max(165, screenSize.width - 165)
        )
        let verdictColor = side.correct ? BipInk.ok : BipInk.danger
        let speedupText: String? = {
            guard side.latencyMs > 0, baseLatencyMs > side.latencyMs else { return nil }
            let ratio = Double(baseLatencyMs) / Double(side.latencyMs)
            guard ratio >= 1.15 else { return nil }
            return String(format: "%.1f×", ratio)
        }()

        ZStack(alignment: .topLeading) {
            // A still frame of BIP's light (no animated beam: quieter and cheaper on the GPU).
            ZStack {
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .stroke(light, lineWidth: 6)
                    .blur(radius: 8)
                    .opacity(0.45)
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .fill(light.opacity(0.07))
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .stroke(light.opacity(0.95), lineWidth: 1.5)
            }
            .frame(width: expanded.width, height: expanded.height)
            .position(x: expanded.midX, y: expanded.midY)

            // BIP pointing directly at its target
            let buddyAnchor = CGPoint(
                x: min(screenSize.width - 34, expanded.maxX + 26),
                y: min(screenSize.height - 26, expanded.maxY + 14)
            )
            let lookAtTarget = GhostEyeOffset.clamped(
                from: buddyAnchor,
                to: CGPoint(x: expanded.midX, y: expanded.midY),
                trackingRadius: max(80, hypot(expanded.width, expanded.height)),
                maxMagnitude: 1.0
            )
            PlovGhostBuddyView(
                size: 38,
                posture: side.correct ? .point : .alert,
                explicitEyeOffset: lookAtTarget,
                tracksGlobalCursor: false,
                animateContinuously: !reduceMotion
            )
            .position(x: buddyAnchor.x, y: buddyAnchor.y)

            // BIP pill: BIP | verdict | Target | Latency | Speedup
            HStack(spacing: 6) {
                Text("BIP")
                    .font(.system(size: 10.5, weight: .bold))
                    .tracking(0.6)
                    .foregroundStyle(theme.onAccent)
                    .padding(.horizontal, 7)
                    .frame(height: 18)
                    .background(theme.accent, in: Capsule())

                Image(systemName: side.correct ? "checkmark.circle.fill" : "xmark.circle.fill")
                    .font(.system(size: 12, weight: .bold))
                    .foregroundStyle(verdictColor)

                if !side.targetLabel.isEmpty {
                    Text(side.targetLabel)
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(BipInk.bone)
                        .lineLimit(1)
                }

                Text("\(side.latencyMs) ms")
                    .font(.system(size: 10.5, weight: .medium, design: .monospaced))
                    .foregroundStyle(BipInk.bone.opacity(0.75))

                if let speedupText {
                    Text(speedupText)
                        .font(.system(size: 10.5, weight: .semibold, design: .monospaced))
                        .foregroundStyle(BipInk.ok)
                }
            }
            .padding(.leading, 6)
            .padding(.trailing, 12)
            .frame(height: 30)
            .background(
                Capsule(style: .continuous)
                    .fill(BipInk.ink0)
                    .overlay(
                        Capsule(style: .continuous)
                            .strokeBorder(Color.white.opacity(0.14), lineWidth: 0.75)
                    )
            )
            .shadow(color: .black.opacity(0.45), radius: 12, y: 5)
            .position(x: badgeX, y: badgeY)
        }
    }
}

/// Base vs BIP score while Settings > Demo > Compare is on: one black capsule docked under
/// whatever BIP shows at the top of the screen, in the notch's own ink.
struct CompareScoreboardHUDView: View {
    let comparison: CompareResult?
    let scoreboard: CompareScoreboard
    let trainedAvailable: Bool

    @Environment(\.bipEyeTheme) private var theme

    var body: some View {
        let fallbackActive = !trainedAvailable || (comparison?.trainedFallbackToBase ?? false)

        HStack(spacing: 12) {
            Text("Base vs BIP")
                .font(.system(size: 11, weight: .semibold))
                .foregroundStyle(BipInk.mute)

            side(
                name: "BIP",
                correct: scoreboard.bibCorrect,
                averageMs: scoreboard.bibAvgMs,
                lastVerdict: comparison?.bib.correct,
                isBIP: true
            )

            side(
                name: "Base",
                correct: scoreboard.baseCorrect,
                averageMs: scoreboard.baseAvgMs,
                lastVerdict: comparison?.base.correct,
                isBIP: false
            )

            if fallbackActive {
                Text("Base model only")
                    .font(.system(size: 10.5, weight: .medium))
                    .foregroundStyle(BipInk.think)
                    .help("The trained BIP model is not loaded, so both sides run the base model.")
            }
        }
        .padding(.horizontal, 14)
        .frame(height: 30)
        .background(Capsule(style: .continuous).fill(BipInk.notch))
        .overlay(Capsule(style: .continuous).strokeBorder(Color.white.opacity(0.12), lineWidth: 0.75))
        .shadow(color: .black.opacity(0.35), radius: 10, y: 4)
        .fixedSize()
        .accessibilityElement(children: .combine)
    }

    private func side(name: String, correct: Int, averageMs: Int, lastVerdict: Bool?, isBIP: Bool) -> some View {
        HStack(spacing: 6) {
            if isBIP {
                Circle()
                    .fill(theme.glow)
                    .frame(width: 6, height: 6)
                    .shadow(color: theme.glow.opacity(0.7), radius: 3)
            } else {
                Circle()
                    .stroke(BipInk.mute, style: StrokeStyle(lineWidth: 1, dash: [2, 1.6]))
                    .frame(width: 6, height: 6)
            }
            Text(name)
                .font(.system(size: 11.5, weight: .semibold))
                .foregroundStyle(isBIP ? BipInk.bone : BipInk.mute)
            Text("\(correct)/\(scoreboard.rounds)")
                .font(.system(size: 11.5, weight: .medium).monospacedDigit())
                .foregroundStyle(isBIP ? BipInk.bone : BipInk.mute)
            if averageMs > 0 {
                Text("\(averageMs) ms")
                    .font(.system(size: 10.5).monospacedDigit())
                    .foregroundStyle(BipInk.faint)
            }
            if let lastVerdict {
                Image(systemName: lastVerdict ? "checkmark" : "xmark")
                    .font(.system(size: 9, weight: .bold))
                    .foregroundStyle(lastVerdict ? BipInk.ok : BipInk.danger)
                    .accessibilityLabel(lastVerdict ? "last round right" : "last round wrong")
            }
        }
    }
}
