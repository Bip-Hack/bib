import PlovCore
import SwiftUI

/// Renders Base (grey ghost marker) and Bib (luminous boreal aurora glow) predicted targets
/// side-by-side on the transparent click-through macOS overlay, plus the running scoreboard HUD.
struct CompareOverlayLayerView: View {
    let comparison: CompareResult
    let scoreboard: CompareScoreboard
    let trainedAvailable: Bool
    let screenFrame: CGRect
    let primaryScreenHeight: CGFloat
    let topSafeInset: CGFloat
    let isPrimaryScreen: Bool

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
                .padding(.top, max(44, topSafeInset + 14))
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
        let verdictColor = side.correct
            ? Color(red: 0.56, green: 0.88, blue: 0.68)
            : Color(red: 1.0, green: 0.42, blue: 0.40)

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
                Text("BASE")
                    .font(.system(size: 9.5, weight: .heavy, design: .monospaced))
                    .foregroundStyle(Color(white: 0.84))
                    .padding(.horizontal, 5.5)
                    .padding(.vertical, 2)
                    .background(Color.white.opacity(0.11), in: Capsule())

                Image(systemName: side.correct ? "checkmark.circle.fill" : "xmark.circle.fill")
                    .font(.system(size: 11.5, weight: .bold))
                    .foregroundStyle(verdictColor)

                if !side.targetLabel.isEmpty {
                    Text(side.targetLabel)
                        .font(.system(size: 11.5, weight: .semibold, design: .rounded))
                        .foregroundStyle(Color(white: 0.88))
                        .lineLimit(1)
                }

                Text("\(side.latencyMs) ms")
                    .font(.system(size: 10.5, weight: .semibold, design: .monospaced))
                    .monospacedDigit()
                    .foregroundStyle(Color(white: 0.68))
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 5)
            .background(
                Capsule(style: .continuous)
                    .fill(Color(red: 0.08, green: 0.09, blue: 0.12).opacity(0.88))
                    .overlay(
                        Capsule(style: .continuous)
                            .strokeBorder(
                                slateStroke.opacity(0.45),
                                style: StrokeStyle(lineWidth: 1.0, dash: [4, 3])
                            )
                    )
            )
            .shadow(color: .black.opacity(0.42), radius: 10, y: 4)
            .position(x: badgeX, y: badgeY)
        }
    }
}

/// Luminous Bib Boreal Aurora marker + gliding Ghost buddy for Bib's trained model prediction.
private struct BibGlowTargetMarkerView: View {
    let rect: CGRect
    let screenSize: CGSize
    let side: CompareSideResult
    let baseLatencyMs: Int
    let preferBottomBadge: Bool
    let horizontalShift: CGFloat

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        let beamMode: BeamMode = side.correct ? .active : .alert
        let palette = BeamPalette.forMode(beamMode)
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
        let verdictColor = side.correct
            ? Color(red: 0.28, green: 0.94, blue: 0.56)
            : Color(red: 1.0, green: 0.36, blue: 0.34)
        let speedupText: String? = {
            guard side.latencyMs > 0, baseLatencyMs > side.latencyMs else { return nil }
            let ratio = Double(baseLatencyMs) / Double(side.latencyMs)
            guard ratio >= 1.15 else { return nil }
            return String(format: "%.1f×", ratio)
        }()

        ZStack(alignment: .topLeading) {
            // Luminous Bib Boreal Aurora frame
            BorderBeamView(
                mode: beamMode,
                cornerRadius: 12,
                strokeWidth: 2.5,
                glowWidth: 8,
                glowBlur: 11,
                inwardWashOpacity: 0.16
            )
            .frame(width: expanded.width, height: expanded.height)
            .background(
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .fill(palette.secondary.opacity(0.11))
            )
            .position(x: expanded.midX, y: expanded.midY)

            // Gliding Bib Ghost buddy pointing directly at Bib's target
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

            // Bib Aurora Pill: BIB | ✓ / ✗ | Target | Latency | Speedup
            HStack(spacing: 6) {
                Text("BIB")
                    .font(.system(size: 9.5, weight: .heavy, design: .monospaced))
                    .foregroundStyle(Color(red: 0.04, green: 0.10, blue: 0.14))
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(
                        LinearGradient(
                            colors: [palette.highlight, palette.secondary],
                            startPoint: .leading,
                            endPoint: .trailing
                        ),
                        in: Capsule()
                    )

                Image(systemName: side.correct ? "checkmark.circle.fill" : "xmark.circle.fill")
                    .font(.system(size: 12, weight: .bold))
                    .foregroundStyle(verdictColor)

                if !side.targetLabel.isEmpty {
                    Text(side.targetLabel)
                        .font(.system(size: 12, weight: .bold, design: .rounded))
                        .foregroundStyle(.white)
                        .lineLimit(1)
                }

                Text("\(side.latencyMs) ms")
                    .font(.system(size: 10.5, weight: .bold, design: .monospaced))
                    .monospacedDigit()
                    .foregroundStyle(palette.highlight)

                if let speedupText {
                    Text(speedupText)
                        .font(.system(size: 9.5, weight: .heavy, design: .monospaced))
                        .foregroundStyle(Color(red: 0.54, green: 0.96, blue: 0.65))
                        .padding(.horizontal, 5)
                        .padding(.vertical, 1.5)
                        .background(Color(red: 0.13, green: 0.77, blue: 0.37).opacity(0.24), in: Capsule())
                }
            }
            .padding(.horizontal, 11)
            .padding(.vertical, 5.5)
            .background(
                Capsule(style: .continuous)
                    .fill(PlovGlass.obsidianTint.opacity(0.92))
                    .overlay(
                        Capsule(style: .continuous)
                            .strokeBorder(
                                PlovGlass.specularStroke(accent: palette.secondary, opacity: 1.0),
                                lineWidth: 1.15
                            )
                    )
            )
            .shadow(color: .black.opacity(0.46), radius: 14, y: 5)
            .shadow(color: palette.secondary.opacity(0.28), radius: 14, y: 2)
            .position(x: badgeX, y: badgeY)
        }
    }
}

/// Compact floating Liquid Obsidian scoreboard shown at top-center while Base vs Bib Compare Mode is active.
struct CompareScoreboardHUDView: View {
    let comparison: CompareResult?
    let scoreboard: CompareScoreboard
    let trainedAvailable: Bool

    var body: some View {
        let aurora = BeamPalette.forMode(.active)
        let fallbackActive = !trainedAvailable || (comparison?.trainedFallbackToBase ?? false)

        VStack(spacing: 5) {
            HStack(spacing: 10) {
                HStack(spacing: 5) {
                    Image(systemName: "arrow.left.arrow.right.circle.fill")
                        .font(.system(size: 12, weight: .bold))
                        .foregroundStyle(aurora.secondary)
                    Text("BASE vs BIB")
                        .font(.system(size: 11, weight: .heavy, design: .rounded))
                        .foregroundStyle(.white)
                }

                Text(fallbackActive ? "FALLBACK" : "TRAINED")
                    .font(.system(size: 9, weight: .heavy, design: .monospaced))
                    .foregroundStyle(
                        fallbackActive
                            ? Color(red: 1.0, green: 0.85, blue: 0.45)
                            : Color(red: 0.56, green: 0.97, blue: 0.68)
                    )
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(
                        (fallbackActive
                            ? Color(red: 0.96, green: 0.62, blue: 0.04)
                            : Color(red: 0.13, green: 0.77, blue: 0.37)
                        ).opacity(0.20),
                        in: Capsule()
                    )

                Rectangle()
                    .fill(.white.opacity(0.16))
                    .frame(width: 1, height: 13)

                // Base running tally
                HStack(spacing: 4) {
                    Circle()
                        .stroke(Color(white: 0.72), style: StrokeStyle(lineWidth: 1.4, dash: [2, 2]))
                        .frame(width: 7, height: 7)
                    Text("Base \(scoreboard.baseCorrect)/\(scoreboard.rounds)")
                        .font(.system(size: 11.5, weight: .semibold, design: .monospaced))
                        .monospacedDigit()
                        .foregroundStyle(Color(white: 0.78))
                    if scoreboard.baseAvgMs > 0 {
                        Text("\(scoreboard.baseAvgMs)ms")
                            .font(.system(size: 10.5, weight: .medium, design: .monospaced))
                            .monospacedDigit()
                            .foregroundStyle(Color(white: 0.58))
                    }
                }

                // Bib running tally
                HStack(spacing: 4) {
                    Circle()
                        .fill(aurora.secondary)
                        .frame(width: 7, height: 7)
                        .shadow(color: aurora.secondary.opacity(0.85), radius: 4)
                    Text("Bib \(scoreboard.bibCorrect)/\(scoreboard.rounds)")
                        .font(.system(size: 11.5, weight: .bold, design: .monospaced))
                        .monospacedDigit()
                        .foregroundStyle(aurora.highlight)
                    if scoreboard.bibAvgMs > 0 {
                        Text("\(scoreboard.bibAvgMs)ms")
                            .font(.system(size: 10.5, weight: .semibold, design: .monospaced))
                            .monospacedDigit()
                            .foregroundStyle(aurora.secondary)
                    }
                }

                if scoreboard.bibWins > 0 {
                    Text("Bib +\(scoreboard.bibWins)")
                        .font(.system(size: 10, weight: .heavy, design: .monospaced))
                        .monospacedDigit()
                        .foregroundStyle(Color(red: 0.56, green: 0.98, blue: 0.68))
                        .padding(.horizontal, 6.5)
                        .padding(.vertical, 2)
                        .background(Color(red: 0.13, green: 0.77, blue: 0.37).opacity(0.24), in: Capsule())
                }
            }

            if let comparison {
                HStack(spacing: 8) {
                    Text("Base \(comparison.base.correct ? "✓" : "✗") \(comparison.base.targetLabel.isEmpty ? comparison.base.action : comparison.base.targetLabel) (\(comparison.base.latencyMs)ms)")
                        .foregroundStyle(
                            comparison.base.correct
                                ? Color(white: 0.78)
                                : Color(red: 1.0, green: 0.62, blue: 0.60)
                        )
                    Text("·")
                        .foregroundStyle(.white.opacity(0.35))
                    Text("Bib \(comparison.bib.correct ? "✓" : "✗") \(comparison.bib.targetLabel.isEmpty ? comparison.bib.action : comparison.bib.targetLabel) (\(comparison.bib.latencyMs)ms)")
                        .foregroundStyle(
                            comparison.bib.correct
                                ? Color(red: 0.62, green: 0.98, blue: 0.76)
                                : Color(red: 1.0, green: 0.62, blue: 0.60)
                        )
                }
                .font(.system(size: 10.5, weight: .medium, design: .rounded))
                .lineLimit(1)
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .background(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(PlovGlass.obsidianTint.opacity(0.88))
                .overlay(
                    RoundedRectangle(cornerRadius: 16, style: .continuous)
                        .strokeBorder(PlovGlass.specularStroke(accent: aurora.secondary, opacity: 0.95), lineWidth: 1)
                )
        )
        .shadow(color: .black.opacity(0.46), radius: 18, y: 7)
        .shadow(color: aurora.primary.opacity(0.18), radius: 18, y: 2)
    }
}
