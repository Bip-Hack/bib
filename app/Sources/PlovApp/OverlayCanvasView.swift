import PlovCore
import SwiftUI

/// Per-screen click-through overlay canvas rendering at most two simultaneous beams
/// (preserving Metal GPU headroom for `llama-server`):
/// 1) Screen perimeter or active controlled window `BorderBeamView` (including calm ambient listening glow), and
/// 2) Target `AXFrame` onscreen-awareness focus ripple, acquisition brackets, pointer indicator & smoked-glass caption.
struct OverlayCanvasView: View {
    let screenFrame: CGRect
    let primaryScreenHeight: CGFloat
    let topSafeInset: CGFloat
    let isPrimaryScreen: Bool
    let state: PlovAppState

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var shouldRenderOverlay: Bool {
        state.beamMode.isVisible || state.isVoiceListening
    }

    private var effectiveBeamMode: BeamMode {
        state.beamMode.isVisible ? state.beamMode : (state.isVoiceListening ? .active : .idle)
    }

    var body: some View {
        ZStack(alignment: .topLeading) {
            Color.clear

            if shouldRenderOverlay {
                perimeterOrWindowBeam
                    .transition(.opacity)

                if !state.hasActiveAnnotations, let targetLocalRect = mappedTargetRect {
                    TargetAXHighlightView(
                        rect: targetLocalRect,
                        screenSize: screenFrame.size,
                        mode: effectiveBeamMode,
                        label: state.actionLabel,
                        speech: state.speech,
                        delivery: state.lastDelivery
                    )
                    .transition(
                        reduceMotion
                            ? .opacity
                            : .opacity.combined(with: .scale(scale: 0.95))
                    )
                }

                if !state.hasActiveAnnotations && isPrimaryScreen && !(state.dockMode == .notch && state.isBuddyVisible) {
                    stageStatusPill
                        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
                        .padding(.top, max(38, topSafeInset + 10))
                        .transition(
                            reduceMotion
                                ? .opacity
                                : .opacity.combined(with: .scale(scale: 0.96, anchor: .top))
                        )
                }
            }

            if state.hasActiveAnnotations {
                TeachOverlayLayerView(
                    annotations: state.activeAnnotations,
                    screenFrame: screenFrame,
                    primaryScreenHeight: primaryScreenHeight,
                    topSafeInset: topSafeInset,
                    isPrimaryScreen: isPrimaryScreen
                )
                .transition(.opacity)

                if isPrimaryScreen, let session = state.teachSession {
                    TeachProgressBannerView(session: session)
                        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
                        .padding(.top, max(44, topSafeInset + 14))
                        .transition(
                            reduceMotion
                                ? .opacity
                                : .opacity.combined(with: .scale(scale: 0.96, anchor: .top))
                        )
                }
            }
        }
        .frame(width: screenFrame.width, height: screenFrame.height)
        .animation(reduceMotion ? PlovMotion.reducedFade : PlovMotion.glassSettle, value: state.beamMode)
        .animation(reduceMotion ? PlovMotion.reducedFade : PlovMotion.glassSettle, value: state.isVoiceListening)
        .animation(reduceMotion ? PlovMotion.reducedFade : PlovMotion.targetSnap, value: state.targetRect)
        .animation(reduceMotion ? PlovMotion.reducedFade : PlovMotion.glassSettle, value: state.teachSession?.activeStepIndex)
        .animation(reduceMotion ? PlovMotion.reducedFade : PlovMotion.reducedFade, value: state.hasActiveAnnotations)
        .allowsHitTesting(false)
    }

    private var mappedTargetRect: CGRect? {
        guard let target = state.targetRect else { return nil }
        return ScreenCoordinateMapper.cgRectToOverlayLocal(
            target.cgRect,
            screenFrame: screenFrame,
            primaryScreenHeight: primaryScreenHeight
        )
    }

    private var mappedWindowRect: CGRect? {
        guard let window = state.windowRect else { return nil }
        return ScreenCoordinateMapper.cgRectToOverlayLocal(
            window.cgRect,
            screenFrame: screenFrame,
            primaryScreenHeight: primaryScreenHeight
        )
    }

    @ViewBuilder
    private var perimeterOrWindowBeam: some View {
        let listeningOnly = state.isVoiceListening && !state.beamMode.isVisible
        if let windowRect = mappedWindowRect {
            BorderBeamView(
                mode: state.beamMode,
                cornerRadius: 16,
                strokeWidth: 2.6,
                glowWidth: 10,
                glowBlur: 14,
                inwardWashOpacity: 0.22,
                isAmbientListening: listeningOnly
            )
            .frame(width: windowRect.width, height: windowRect.height)
            .position(x: windowRect.midX, y: windowRect.midY)
        } else if state.windowRect == nil && (isPrimaryScreen || mappedTargetRect != nil) {
            BorderBeamView(
                mode: state.beamMode,
                cornerRadius: 20,
                strokeWidth: listeningOnly ? 2.2 : 2.8,
                glowWidth: listeningOnly ? 9 : 12,
                glowBlur: listeningOnly ? 14 : 16,
                inwardWashOpacity: state.beamMode == .alert ? 0.30 : (listeningOnly ? 0.16 : 0.20),
                isAmbientListening: listeningOnly
            )
            .padding(3)
        }
    }

    private var stageStatusPill: some View {
        let palette = BeamPalette.forMode(effectiveBeamMode)
        let titleText = state.beamMode.isVisible ? state.beamMode.label : "Plovik Listening"

        return HStack(spacing: 8) {
            Circle()
                .fill(palette.secondary)
                .frame(width: 7.5, height: 7.5)
                .shadow(color: palette.secondary.opacity(0.8), radius: 5)

            Text(titleText)
                .font(.system(size: 12, weight: .semibold, design: .rounded))
                .foregroundStyle(.white)

            if let latency = state.latencyMs {
                Text("·")
                    .foregroundStyle(.white.opacity(0.42))
                Text("\(latency) ms")
                    .font(.system(size: 11.5, weight: .medium, design: .monospaced))
                    .monospacedDigit()
                    .foregroundStyle(palette.highlight)
            }

            if let action = state.actionLabel, !action.isEmpty {
                Text("·")
                    .foregroundStyle(.white.opacity(0.42))
                Text(action)
                    .font(.system(size: 12, weight: .medium, design: .rounded))
                    .foregroundStyle(.white.opacity(0.86))
                    .lineLimit(1)
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 7)
        .background(
            Capsule(style: .continuous)
                .fill(PlovGlass.obsidianTint.opacity(0.82))
                .overlay(
                    Capsule(style: .continuous)
                        .strokeBorder(PlovGlass.specularStroke(accent: palette.secondary, opacity: 0.9), lineWidth: 1)
                )
        )
        .shadow(color: .black.opacity(0.45), radius: 16, y: 6)
        .shadow(color: palette.primary.opacity(0.22), radius: 18, y: 2)
    }
}

/// Onscreen-awareness target focus ripple + precision corner acquisition brackets + gliding Plovik pointer
/// anchored around an exact `AXFrame`.
private struct TargetAXHighlightView: View {
    let rect: CGRect
    let screenSize: CGSize
    let mode: BeamMode
    let label: String?
    let speech: String?
    let delivery: String?

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var captionRevealed = false

    var body: some View {
        let palette = BeamPalette.forMode(mode)
        let expanded = rect.insetBy(dx: -5, dy: -5)
        let showCaptionAbove = expanded.minY > 74
        let captionY = showCaptionAbove
            ? max(32, expanded.minY - 28)
            : min(screenSize.height - 32, expanded.maxY + 28)
        let captionX = min(max(expanded.midX, 150), max(150, screenSize.width - 150))

        ZStack(alignment: .topLeading) {
            // Animation 3: Calm outward luminous focus ripple before/while Plovik points or acts.
            TargetFocusRippleView(
                size: expanded.size,
                cornerRadius: 12,
                palette: palette,
                reduceMotion: reduceMotion
            )
            .position(x: expanded.midX, y: expanded.midY)

            // Crisp luminous lock tightly framing the AXUIElement.
            BorderBeamView(
                mode: mode,
                cornerRadius: 12,
                strokeWidth: 2.2,
                glowWidth: 7,
                glowBlur: 9,
                inwardWashOpacity: 0.14
            )
            .frame(width: expanded.width, height: expanded.height)
            .background(
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .fill(palette.primary.opacity(0.08))
            )
            .overlay(
                TargetCornerBracketsShape(cornerRadius: 12, armLength: min(14, min(expanded.width, expanded.height) * 0.28))
                    .stroke(palette.highlight.opacity(0.92), style: StrokeStyle(lineWidth: 2.0, lineCap: .round))
                    .shadow(color: palette.secondary.opacity(0.7), radius: 4)
            )
            .position(x: expanded.midX, y: expanded.midY)

            // Gliding Plovik pointer badge aimed at the target's bottom-right corner.
            HStack(spacing: 4) {
                PointerTriangleShape()
                    .fill(
                        LinearGradient(
                            colors: [palette.highlight, palette.secondary, palette.primary],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        )
                    )
                    .overlay(
                        PointerTriangleShape()
                            .stroke(.white.opacity(0.88), lineWidth: 1.1)
                    )
                    .frame(width: 17, height: 17)
                    .rotationEffect(.degrees(-35))
                    .shadow(color: palette.primary.opacity(0.75), radius: 7)

                ZStack {
                    Circle()
                        .fill(
                            RadialGradient(
                                colors: [palette.highlight, palette.secondary, palette.primary],
                                center: .topLeading,
                                startRadius: 2,
                                endRadius: 15
                            )
                        )
                        .frame(width: 24, height: 24)
                        .overlay(Circle().stroke(.white.opacity(0.75), lineWidth: 1))
                        .shadow(color: palette.primary.opacity(0.72), radius: 9)

                    Image(systemName: mode == .alert ? "lock.fill" : "sparkle")
                        .font(.system(size: 10, weight: .bold))
                        .foregroundStyle(.white)
                }
            }
            .position(
                x: min(screenSize.width - 32, expanded.maxX + 22),
                y: min(screenSize.height - 20, expanded.maxY + 14)
            )

            // Floating smoked-glass caption pill with non-blocking clarity reveal.
            if let text = captionText {
                HStack(spacing: 6) {
                    Text(text)
                        .font(.system(size: 12, weight: .semibold, design: .rounded))
                        .foregroundStyle(.white)
                        .lineLimit(1)

                    if let delivery, !delivery.isEmpty {
                        Text(delivery == "ax_press" ? "AXPress" : delivery)
                            .font(.system(size: 10, weight: .bold, design: .monospaced))
                            .monospacedDigit()
                            .foregroundStyle(palette.highlight)
                            .padding(.horizontal, 6)
                            .padding(.vertical, 2)
                            .background(.white.opacity(0.12), in: Capsule())
                    }
                }
                .padding(.horizontal, 12)
                .padding(.vertical, 6)
                .background(
                    Capsule(style: .continuous)
                        .fill(PlovGlass.obsidianTint.opacity(0.86))
                        .overlay(
                            Capsule(style: .continuous)
                                .strokeBorder(PlovGlass.specularStroke(accent: palette.secondary, opacity: 0.95), lineWidth: 1)
                        )
                )
                .shadow(color: .black.opacity(0.42), radius: 12, y: 5)
                .opacity(captionRevealed || reduceMotion ? 1 : 0)
                .scaleEffect(captionRevealed || reduceMotion ? 1 : 0.95)
                .blur(radius: captionRevealed || reduceMotion ? 0 : 4)
                .position(x: captionX, y: captionY)
            }
        }
        .onAppear {
            if reduceMotion {
                captionRevealed = true
            } else {
                withAnimation(PlovMotion.targetSnap.delay(0.04)) {
                    captionRevealed = true
                }
            }
        }
    }

    private var captionText: String? {
        if let speech, !speech.isEmpty {
            return speech
        }
        if let label, !label.isEmpty {
            return label
        }
        return nil
    }
}

/// Calm dual-ring luminous focus ripple radiating outward from an acquired AXUIElement frame.
/// Completely freezes to a subtle static aura when `accessibilityReduceMotion` is active.
private struct TargetFocusRippleView: View {
    let size: CGSize
    let cornerRadius: CGFloat
    let palette: BeamPalette
    let reduceMotion: Bool

    var body: some View {
        if reduceMotion {
            RoundedRectangle(cornerRadius: cornerRadius + 3, style: .continuous)
                .stroke(palette.secondary.opacity(0.35), lineWidth: 1.5)
                .frame(width: size.width + 10, height: size.height + 10)
                .blur(radius: 3)
                .allowsHitTesting(false)
        } else {
            TimelineView(.animation(minimumInterval: 1.0 / 60.0)) { timeline in
                let elapsed = timeline.date.timeIntervalSinceReferenceDate
                let period = palette.isPulsing ? 1.45 : 1.90
                let p1 = (elapsed / period).truncatingRemainder(dividingBy: 1.0)
                let p2 = ((elapsed / period) + 0.5).truncatingRemainder(dividingBy: 1.0)

                ZStack {
                    rippleRing(progress: p1)
                    rippleRing(progress: p2)
                }
                .allowsHitTesting(false)
            }
        }
    }

    private func rippleRing(progress: Double) -> some View {
        // Strong exponential ease-out expansion with graceful opacity decay.
        let eased = 1.0 - pow(1.0 - progress, 3.0)
        let extraW = CGFloat(eased) * 28.0
        let extraH = CGFloat(eased) * 22.0
        let opacity = (1.0 - eased) * 0.56
        let lineWidth = max(0.8, 2.2 - CGFloat(eased) * 1.4)

        return RoundedRectangle(cornerRadius: cornerRadius + CGFloat(eased) * 6.0, style: .continuous)
            .stroke(
                LinearGradient(
                    colors: [palette.highlight, palette.secondary, palette.tertiary],
                    startPoint: .topLeading,
                    endPoint: .bottomTrailing
                ),
                lineWidth: lineWidth
            )
            .frame(width: size.width + extraW, height: size.height + extraH)
            .blur(radius: 1.5 + CGFloat(eased) * 4.5)
            .opacity(opacity)
    }
}

/// Precision corner acquisition brackets framing a focused onscreen target element.
private struct TargetCornerBracketsShape: Shape {
    let cornerRadius: CGFloat
    let armLength: CGFloat

    func path(in rect: CGRect) -> Path {
        let r = min(cornerRadius, rect.width / 3, rect.height / 3)
        let arm = max(5, armLength)
        var path = Path()

        // Top-left bracket
        path.move(to: CGPoint(x: rect.minX, y: rect.minY + r + arm))
        path.addLine(to: CGPoint(x: rect.minX, y: rect.minY + r))
        path.addQuadCurve(to: CGPoint(x: rect.minX + r, y: rect.minY), control: CGPoint(x: rect.minX, y: rect.minY))
        path.addLine(to: CGPoint(x: rect.minX + r + arm, y: rect.minY))

        // Top-right bracket
        path.move(to: CGPoint(x: rect.maxX - r - arm, y: rect.minY))
        path.addLine(to: CGPoint(x: rect.maxX - r, y: rect.minY))
        path.addQuadCurve(to: CGPoint(x: rect.maxX, y: rect.minY + r), control: CGPoint(x: rect.maxX, y: rect.minY))
        path.addLine(to: CGPoint(x: rect.maxX, y: rect.minY + r + arm))

        // Bottom-right bracket
        path.move(to: CGPoint(x: rect.maxX, y: rect.maxY - r - arm))
        path.addLine(to: CGPoint(x: rect.maxX, y: rect.maxY - r))
        path.addQuadCurve(to: CGPoint(x: rect.maxX - r, y: rect.maxY), control: CGPoint(x: rect.maxX, y: rect.maxY))
        path.addLine(to: CGPoint(x: rect.maxX - r - arm, y: rect.maxY))

        // Bottom-left bracket
        path.move(to: CGPoint(x: rect.minX + r + arm, y: rect.maxY))
        path.addLine(to: CGPoint(x: rect.minX + r, y: rect.maxY))
        path.addQuadCurve(to: CGPoint(x: rect.minX, y: rect.maxY - r), control: CGPoint(x: rect.minX, y: rect.maxY))
        path.addLine(to: CGPoint(x: rect.minX, y: rect.maxY - r - arm))

        return path
    }
}

/// Equilateral cursor triangle modeled after Clicky's clean pointer silhouette.
private struct PointerTriangleShape: Shape {
    func path(in rect: CGRect) -> Path {
        var path = Path()
        let size = min(rect.width, rect.height)
        let height = size * sqrt(3.0) / 2.0
        path.move(to: CGPoint(x: rect.midX, y: rect.midY - height / 1.5))
        path.addLine(to: CGPoint(x: rect.midX - size / 2, y: rect.midY + height / 3))
        path.addLine(to: CGPoint(x: rect.midX + size / 2, y: rect.midY + height / 3))
        path.closeSubpath()
        return path
    }
}
