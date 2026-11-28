import PlovCore
import SwiftUI

/// Per-screen click-through overlay canvas rendering at most two simultaneous beams:
/// 1) Screen perimeter or active controlled window `BorderBeamView`, and
/// 2) Target `AXFrame` highlight box with a luminous pointer indicator & speech pill.
struct OverlayCanvasView: View {
    let screenFrame: CGRect
    let primaryScreenHeight: CGFloat
    let topSafeInset: CGFloat
    let isPrimaryScreen: Bool
    let state: PlovAppState

    var body: some View {
        ZStack(alignment: .topLeading) {
            Color.clear

            if state.beamMode.isVisible {
                perimeterOrWindowBeam
                    .transition(.opacity)

                if !state.hasActiveAnnotations, let targetLocalRect = mappedTargetRect {
                    TargetAXHighlightView(
                        rect: targetLocalRect,
                        screenSize: screenFrame.size,
                        mode: state.beamMode,
                        label: state.actionLabel,
                        speech: state.speech,
                        delivery: state.lastDelivery
                    )
                    .transition(.opacity.combined(with: .scale(scale: 0.96)))
                }

                if !state.hasActiveAnnotations && isPrimaryScreen && !(state.dockMode == .notch && state.isBuddyVisible) {
                    stageStatusPill
                        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
                        .padding(.top, max(38, topSafeInset + 10))
                        .transition(.opacity.combined(with: .move(edge: .top)))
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
                        .transition(.opacity.combined(with: .move(edge: .top)))
                }
            }
        }
        .frame(width: screenFrame.width, height: screenFrame.height)
        .animation(.spring(response: 0.28, dampingFraction: 0.84), value: state.beamMode)
        .animation(.spring(response: 0.22, dampingFraction: 0.82), value: state.targetRect)
        .animation(.spring(response: 0.28, dampingFraction: 0.84), value: state.teachSession?.activeStepIndex)
        .animation(.easeOut(duration: 0.2), value: state.hasActiveAnnotations)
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
        if let windowRect = mappedWindowRect {
            BorderBeamView(
                mode: state.beamMode,
                cornerRadius: 14,
                strokeWidth: 2.8,
                glowWidth: 10,
                glowBlur: 14,
                inwardWashOpacity: 0.24
            )
            .frame(width: windowRect.width, height: windowRect.height)
            .position(x: windowRect.midX, y: windowRect.midY)
        } else if state.windowRect == nil && (isPrimaryScreen || mappedTargetRect != nil) {
            BorderBeamView(
                mode: state.beamMode,
                cornerRadius: 18,
                strokeWidth: 3.0,
                glowWidth: 12,
                glowBlur: 16,
                inwardWashOpacity: state.beamMode == .alert ? 0.34 : 0.22
            )
            .padding(3)
        }
    }

    private var stageStatusPill: some View {
        let palette = BeamPalette.forMode(state.beamMode)
        return HStack(spacing: 8) {
            Circle()
                .fill(palette.secondary)
                .frame(width: 8, height: 8)
                .shadow(color: palette.primary, radius: 6)

            Text(state.beamMode.label)
                .font(.system(size: 12, weight: .semibold, design: .rounded))
                .foregroundStyle(.white)

            if let latency = state.latencyMs {
                Text("·")
                    .foregroundStyle(.white.opacity(0.45))
                Text("\(latency) ms")
                    .font(.system(size: 11.5, weight: .medium, design: .monospaced))
                    .monospacedDigit()
                    .foregroundStyle(palette.highlight)
            }

            if let action = state.actionLabel, !action.isEmpty {
                Text("·")
                    .foregroundStyle(.white.opacity(0.45))
                Text(action)
                    .font(.system(size: 12, weight: .medium, design: .rounded))
                    .foregroundStyle(.white.opacity(0.85))
                    .lineLimit(1)
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 7)
        .background(
            Capsule(style: .continuous)
                .fill(.black.opacity(0.72))
                .overlay(
                    Capsule(style: .continuous)
                        .strokeBorder(palette.primary.opacity(0.55), lineWidth: 1)
                )
        )
        .shadow(color: palette.primary.opacity(0.32), radius: 14, y: 4)
    }
}

/// Outward bloom ring + gliding Plovik pointer badge anchored around an exact `AXFrame`.
private struct TargetAXHighlightView: View {
    let rect: CGRect
    let screenSize: CGSize
    let mode: BeamMode
    let label: String?
    let speech: String?
    let delivery: String?

    var body: some View {
        let palette = BeamPalette.forMode(mode)
        let expanded = rect.insetBy(dx: -4, dy: -4)
        let showCaptionAbove = expanded.minY > 74
        let captionY = showCaptionAbove
            ? max(32, expanded.minY - 26)
            : min(screenSize.height - 32, expanded.maxY + 26)
        let captionX = min(max(expanded.midX, 150), max(150, screenSize.width - 150))

        ZStack(alignment: .topLeading) {
            // Glowing Border Beam lock tightly framing the AXUIElement.
            BorderBeamView(
                mode: mode,
                cornerRadius: 10,
                strokeWidth: 2.4,
                glowWidth: 8,
                glowBlur: 10,
                inwardWashOpacity: 0.18
            )
            .frame(width: expanded.width, height: expanded.height)
            .background(
                RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .fill(palette.primary.opacity(0.10))
            )
            .position(x: expanded.midX, y: expanded.midY)

            // Gliding Plovik pointer orb + directional arrow aimed right at the target's bottom-right corner.
            HStack(spacing: 4) {
                PointerTriangleShape()
                    .fill(
                        LinearGradient(
                            colors: [palette.highlight, palette.primary],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        )
                    )
                    .overlay(
                        PointerTriangleShape()
                            .stroke(.white.opacity(0.88), lineWidth: 1.2)
                    )
                    .frame(width: 18, height: 18)
                    .rotationEffect(.degrees(-35))
                    .shadow(color: palette.primary.opacity(0.85), radius: 8)

                ZStack {
                    Circle()
                        .fill(
                            RadialGradient(
                                colors: [palette.highlight, palette.primary],
                                center: .topLeading,
                                startRadius: 2,
                                endRadius: 16
                            )
                        )
                        .frame(width: 24, height: 24)
                        .overlay(Circle().stroke(.white.opacity(0.7), lineWidth: 1))
                        .shadow(color: palette.primary.opacity(0.8), radius: 10)

                    Image(systemName: mode == .alert ? "lock.fill" : "sparkle")
                        .font(.system(size: 10, weight: .bold))
                        .foregroundStyle(.white)
                }
            }
            .position(
                x: min(screenSize.width - 32, expanded.maxX + 22),
                y: min(screenSize.height - 20, expanded.maxY + 14)
            )

            // Crisp floating caption pill anchored next to the target without clipping.
            if let text = captionText {
                HStack(spacing: 6) {
                    Text(text)
                        .font(.system(size: 12, weight: .semibold, design: .rounded))
                        .foregroundStyle(.white)
                        .lineLimit(1)

                    if let delivery, !delivery.isEmpty {
                        Text(delivery == "ax_press" ? "AXPress" : delivery)
                            .font(.system(size: 10, weight: .bold, design: .monospaced))
                            .foregroundStyle(palette.highlight)
                            .padding(.horizontal, 6)
                            .padding(.vertical, 2)
                            .background(.white.opacity(0.12), in: Capsule())
                    }
                }
                .padding(.horizontal, 11)
                .padding(.vertical, 5)
                .background(
                    Capsule(style: .continuous)
                        .fill(.black.opacity(0.78))
                        .overlay(
                            Capsule(style: .continuous)
                                .strokeBorder(palette.secondary.opacity(0.65), lineWidth: 1)
                        )
                )
                .shadow(color: .black.opacity(0.35), radius: 10, y: 4)
                .position(x: captionX, y: captionY)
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
