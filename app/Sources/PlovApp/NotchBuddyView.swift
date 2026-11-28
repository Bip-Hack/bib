import AppKit
import PlovCore
import SwiftUI

/// Custom notch housing silhouette with concave top ears that merge seamlessly into
/// a MacBook Pro display bezel, or a continuous capsule/rounded pill on non-notch screens.
struct NotchContainerShape: Shape {
    var topEarRadius: CGFloat
    var bottomCornerRadius: CGFloat
    var isNotchShaped: Bool

    var animatableData: AnimatablePair<CGFloat, CGFloat> {
        get { AnimatablePair(topEarRadius, bottomCornerRadius) }
        set {
            topEarRadius = newValue.first
            bottomCornerRadius = newValue.second
        }
    }

    func path(in rect: CGRect) -> Path {
        guard isNotchShaped else {
            return RoundedRectangle(cornerRadius: bottomCornerRadius, style: .continuous).path(in: rect)
        }

        let ear = min(max(0, topEarRadius), rect.width * 0.25, rect.height * 0.5)
        let bottomRadius = min(max(0, bottomCornerRadius), (rect.width - ear * 2) * 0.5, max(0, rect.height - ear))

        var path = Path()
        // Start at top-left outer ear tip.
        path.move(to: CGPoint(x: rect.minX, y: rect.minY))

        // Concave top-left ear flaring downward into the left body edge.
        path.addQuadCurve(
            to: CGPoint(x: rect.minX + ear, y: rect.minY + ear),
            control: CGPoint(x: rect.minX + ear, y: rect.minY)
        )

        // Left vertical edge.
        path.addLine(to: CGPoint(x: rect.minX + ear, y: rect.maxY - bottomRadius))

        // Convex bottom-left corner.
        path.addQuadCurve(
            to: CGPoint(x: rect.minX + ear + bottomRadius, y: rect.maxY),
            control: CGPoint(x: rect.minX + ear, y: rect.maxY)
        )

        // Bottom horizontal edge.
        path.addLine(to: CGPoint(x: rect.maxX - ear - bottomRadius, y: rect.maxY))

        // Convex bottom-right corner.
        path.addQuadCurve(
            to: CGPoint(x: rect.maxX - ear, y: rect.maxY - bottomRadius),
            control: CGPoint(x: rect.maxX - ear, y: rect.maxY)
        )

        // Right vertical edge.
        path.addLine(to: CGPoint(x: rect.maxX - ear, y: rect.minY + ear))

        // Concave top-right ear flaring outward to the bezel.
        path.addQuadCurve(
            to: CGPoint(x: rect.maxX, y: rect.minY),
            control: CGPoint(x: rect.maxX - ear, y: rect.minY)
        )

        path.closeSubpath()
        return path
    }
}

/// Semantic notch border rim using `BeamPalette` tokens.
/// Stays completely static (zero 60fps TimelineView) when `mode == .idle` or `reduceMotion == true`
/// to preserve Metal GPU headroom for local `llama-server` inference.
private struct NotchSemanticRimView: View {
    let shape: NotchContainerShape
    let mode: BeamMode
    let isVoiceListening: Bool
    let isNotchShaped: Bool
    let dockState: NotchDockState

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        if mode.isVisible {
            let palette = BeamPalette.forMode(mode)
            if reduceMotion {
                staticActiveRim(palette: palette)
            } else {
                TimelineView(.animation(minimumInterval: 1.0 / 60.0)) { timeline in
                    let elapsed = timeline.date.timeIntervalSinceReferenceDate
                    let phase = (elapsed / palette.cycleSeconds).truncatingRemainder(dividingBy: 1.0)
                    let angle = Angle.degrees(phase * 360.0)
                    let pulse = palette.isPulsing
                        ? 0.65 + 0.35 * (0.5 + 0.5 * sin(elapsed * .pi * 2.0 / palette.cycleSeconds))
                        : 1.0

                    animatedActiveRim(palette: palette, angle: angle, pulse: pulse)
                }
            }
        } else if isVoiceListening {
            let aurora = BeamPalette.forMode(.active)
            if reduceMotion {
                staticActiveRim(palette: aurora)
            } else {
                TimelineView(.animation(minimumInterval: 1.0 / 60.0)) { timeline in
                    let elapsed = timeline.date.timeIntervalSinceReferenceDate
                    let phase = (elapsed / (aurora.cycleSeconds * 1.15)).truncatingRemainder(dividingBy: 1.0)
                    let angle = Angle.degrees(phase * 360.0)
                    let wave = 0.70 + 0.30 * (0.5 + 0.5 * sin(elapsed * .pi * 2.0 / 2.6))
                    animatedActiveRim(palette: aurora, angle: angle, pulse: wave)
                }
            }
        } else {
            let hairlineOpacity: Double = switch dockState {
            case .collapsed: isNotchShaped ? 0.08 : 0.18
            case .peek: 0.16
            case .expanded: 0.20
            }
            shape
                .stroke(
                    LinearGradient(
                        colors: [.white.opacity(hairlineOpacity * 0.5), .white.opacity(hairlineOpacity)],
                        startPoint: .top,
                        endPoint: .bottom
                    ),
                    lineWidth: 0.9
                )
                .allowsHitTesting(false)
        }
    }

    @ViewBuilder
    private func animatedActiveRim(palette: BeamPalette, angle: Angle, pulse: Double) -> some View {
        let gradient = AngularGradient(
            gradient: Gradient(stops: [
                .init(color: palette.primary.opacity(0.10), location: 0.00),
                .init(color: palette.secondary.opacity(0.95), location: 0.20),
                .init(color: palette.highlight, location: 0.27),
                .init(color: palette.tertiary.opacity(0.86), location: 0.37),
                .init(color: palette.primary.opacity(0.10), location: 0.55),
                .init(color: palette.tertiary.opacity(0.50), location: 0.74),
                .init(color: palette.secondary.opacity(0.88), location: 0.82),
                .init(color: palette.highlight.opacity(0.92), location: 0.87),
                .init(color: palette.primary.opacity(0.10), location: 1.00)
            ]),
            center: .center,
            angle: angle
        )

        ZStack {
            shape
                .stroke(gradient, lineWidth: dockState == .collapsed ? 5 : 7)
                .blur(radius: dockState == .collapsed ? 6 : 9)
                .opacity(0.75 * pulse)

            shape
                .stroke(gradient, lineWidth: dockState == .collapsed ? 1.6 : 2.1)
                .opacity(pulse)
        }
        .allowsHitTesting(false)
    }

    @ViewBuilder
    private func staticActiveRim(palette: BeamPalette) -> some View {
        ZStack {
            shape
                .stroke(palette.primary.opacity(0.42), lineWidth: 5)
                .blur(radius: 6)
            shape
                .stroke(palette.secondary.opacity(0.92), lineWidth: 1.8)
        }
        .allowsHitTesting(false)
    }
}

/// Notch-docked Plov buddy view supporting smooth spring transitions between
/// `collapsed`, `peek`, and `expanded` states, with full reduced-motion support.
struct NotchBuddyView: View {
    let state: PlovAppState
    let bridge: BuddyWebViewBridge
    let onExpand: @MainActor () -> Void
    let onCollapse: @MainActor () -> Void
    let onToggleVoice: @MainActor () -> Void
    let onTalkMicTapped: @MainActor () -> Void
    let onTogglePauseOrStop: @MainActor () -> Void
    let onAdvanceTeachStep: @MainActor () -> Void
    let onClearAnnotations: @MainActor () -> Void
    let onToggleDemo: @MainActor () -> Void
    let onOpenFullHUD: @MainActor () -> Void
    let onSwitchToFloating: @MainActor () -> Void

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        let geometry = state.notchGeometry
        let dockState = state.notchState
        let targetSize = geometry.surfaceSize(for: dockState)
        let shape = NotchContainerShape(
            topEarRadius: geometry.topEarRadius,
            bottomCornerRadius: bottomCornerRadius(for: dockState, isNotchShaped: geometry.isNotchShaped),
            isNotchShaped: geometry.isNotchShaped
        )

        ZStack(alignment: .top) {
            Color.clear

            notchContainer(
                geometry: geometry,
                dockState: dockState,
                targetSize: targetSize,
                shape: shape
            )
            .frame(width: targetSize.width, height: targetSize.height, alignment: .top)
            .padding(.top, geometry.topGlowPadding)
            .animation(stateTransitionAnimation(for: dockState), value: dockState)
            .animation(stateTransitionAnimation(for: dockState), value: geometry)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .background(Color.clear)
    }

    @ViewBuilder
    private func notchContainer(
        geometry: NotchGeometry,
        dockState: NotchDockState,
        targetSize: CGSize,
        shape: NotchContainerShape
    ) -> some View {
        ZStack(alignment: .top) {
            notchBackground(geometry: geometry, dockState: dockState)
                .clipShape(shape)

            Group {
                switch dockState {
                case .collapsed:
                    collapsedContent(geometry: geometry)
                        .transition(contentTransition)
                case .peek:
                    peekContent(geometry: geometry)
                        .transition(contentTransition)
                case .expanded:
                    expandedContent(geometry: geometry)
                        .transition(contentTransition)
                }
            }
            .clipShape(shape)

            NotchSemanticRimView(
                shape: shape,
                mode: state.beamMode,
                isVoiceListening: state.isVoiceListening,
                isNotchShaped: geometry.isNotchShaped,
                dockState: dockState
            )
        }
        .shadow(
            color: shadowColor(for: dockState),
            radius: shadowRadius(for: dockState),
            y: dockState == .collapsed ? 2 : 10
        )
    }

    @ViewBuilder
    private func notchBackground(geometry: NotchGeometry, dockState: NotchDockState) -> some View {
        if geometry.isNotchShaped {
            // Pure obsidian top bezel merge transitioning to subtle translucent depth in expanded state.
            ZStack {
                Color.black
                if dockState == .expanded {
                    LinearGradient(
                        colors: [
                            Color.black,
                            Color(red: 0.05, green: 0.06, blue: 0.09).opacity(0.96)
                        ],
                        startPoint: .top,
                        endPoint: .bottom
                    )
                }
            }
        } else {
            ZStack {
                VisualEffectBlurView(material: .hudWindow)
                Color.black.opacity(dockState == .collapsed ? 0.68 : 0.78)
            }
        }
    }

    // MARK: - Collapsed State

    @ViewBuilder
    private func collapsedContent(geometry: NotchGeometry) -> some View {
        if geometry.isNotchShaped {
            HStack(spacing: 0) {
                // Left wing: mini Plov emblem visible beside the physical MacBook camera housing.
                HStack {
                    miniPlovOrb(size: 16)
                }
                .frame(width: 34, height: geometry.notchRect.height)

                // Center region aligned with physical camera cutout (pure black; lens hint in simulated preview).
                ZStack {
                    Color.clear
                    if geometry.kind == .simulated {
                        simulatedCameraLens
                    }
                }
                .frame(width: geometry.notchRect.width, height: geometry.notchRect.height)

                // Right wing: compact semantic status / mic / pause indicator.
                HStack {
                    collapsedRightIndicator
                }
                .frame(width: 34, height: geometry.notchRect.height)
            }
            .padding(.horizontal, geometry.topEarRadius)
            .contentShape(Rectangle())
            .onTapGesture { onExpand() }
        } else {
            // Graceful non-notch top-edge pill.
            HStack(spacing: 8) {
                miniPlovOrb(size: 16)

                Text(compactPillTitle)
                    .font(.system(size: 11.5, weight: .semibold, design: .rounded))
                    .foregroundStyle(.white.opacity(0.92))
                    .lineLimit(1)

                Spacer(minLength: 2)

                collapsedRightIndicator
            }
            .padding(.horizontal, 12)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .contentShape(Rectangle())
            .onTapGesture { onExpand() }
        }
    }

    private var simulatedCameraLens: some View {
        ZStack {
            Circle()
                .fill(Color(white: 0.08))
                .frame(width: 11, height: 11)
            Circle()
                .strokeBorder(Color(white: 0.22), lineWidth: 0.7)
                .frame(width: 11, height: 11)
            Circle()
                .fill(Color(red: 0.10, green: 0.18, blue: 0.34).opacity(0.65))
                .frame(width: 4.5, height: 4.5)
        }
        .accessibilityHidden(true)
    }

    @ViewBuilder
    private var collapsedRightIndicator: some View {
        if state.isVoiceListening {
            ListeningLevelBars(
                level: state.voiceInputLevel,
                barWidth: 2,
                spacing: 1.5,
                height: 11,
                color: BeamPalette.forMode(.active).highlight
            )
        } else if state.isVoiceSpeaking {
            Image(systemName: "waveform")
                .font(.system(size: 10.5, weight: .bold))
                .foregroundStyle(Color(red: 0.30, green: 0.90, blue: 0.50))
        } else if !state.isVoiceEnabled {
            Image(systemName: "speaker.slash.fill")
                .font(.system(size: 9.5, weight: .bold))
                .foregroundStyle(Color(red: 1.0, green: 0.52, blue: 0.48))
        } else if state.isPaused {
            Image(systemName: "pause.fill")
                .font(.system(size: 9, weight: .bold))
                .foregroundStyle(.white.opacity(0.55))
        } else {
            Circle()
                .fill(activeAccentColor)
                .frame(width: 7.5, height: 7.5)
                .shadow(color: activeAccentColor.opacity(0.8), radius: 4)
        }
    }

    // MARK: - Peek / Hover State

    @ViewBuilder
    private func peekContent(geometry: NotchGeometry) -> some View {
        VStack(spacing: 0) {
            if geometry.isNotchShaped {
                notchFlankingHeader(geometry: geometry, showExpandButton: false)
            }

            HStack(spacing: 10) {
                // Status + Action badge (clicking opens expanded Buddy surface).
                Button(action: onExpand) {
                    HStack(spacing: 9) {
                        miniPlovOrb(size: 24)

                        VStack(alignment: .leading, spacing: 2) {
                            Text(liveStatusHeadline)
                                .font(.system(size: 12, weight: .semibold, design: .rounded))
                                .foregroundStyle(.white)
                                .lineLimit(1)

                            HStack(spacing: 6) {
                                actionBadgeChip

                                if !geometry.isNotchShaped, let latency = state.latencyMs {
                                    Text("\(latency) ms")
                                        .font(.system(size: 10, weight: .medium, design: .monospaced))
                                        .monospacedDigit()
                                        .foregroundStyle(activeAccentColor)
                                }
                            }
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)

                // Quick controls: Teach Next/Clear, Voice/Mic, Pause/Stop, Expand.
                HStack(spacing: 6) {
                    if let teach = state.teachSession, !teach.isCompleted {
                        NotchIconButton(
                            systemName: "forward.frame.fill",
                            tint: BeamPalette.forMode(.active).primary,
                            helpText: "Complete Current Step & Advance",
                            action: onAdvanceTeachStep
                        )
                    }

                    if state.hasActiveAnnotations {
                        NotchIconButton(
                            systemName: "xmark",
                            tint: BeamPalette.forMode(.alert).primary,
                            helpText: "Clear Overlay Drawings (Esc)",
                            action: onClearAnnotations
                        )
                    }

                    NotchIconButton(
                        systemName: "mic.fill",
                        tint: state.isVoiceListening
                            ? Color(red: 0.14, green: 0.72, blue: 1.0)
                            : Color(red: 0.31, green: 0.56, blue: 1.0),
                        helpText: state.isVoiceListening
                            ? "Stop Listening & Send to Bib"
                            : "Talk to Bib (Click Mic or Hold ⌥Space)",
                        action: onTalkMicTapped,
                        liveLevel: state.isVoiceListening ? state.voiceInputLevel : nil
                    )

                    NotchIconButton(
                        systemName: state.isVoiceEnabled ? "speaker.wave.2.fill" : "speaker.slash.fill",
                        tint: state.isVoiceEnabled
                            ? (state.isVoiceSpeaking
                                ? Color(red: 0.19, green: 0.88, blue: 0.44)
                                : Color(red: 0.19, green: 0.72, blue: 0.36))
                            : Color(red: 0.92, green: 0.28, blue: 0.28),
                        helpText: state.isVoiceEnabled
                            ? "Voice ON (\(state.voiceProviderShortLabel)) — Click to Mute (⌥⌘V)"
                            : "Voice OFF — Click to Unmute (⌥⌘V)",
                        action: onToggleVoice
                    )

                    NotchIconButton(
                        systemName: stopOrPauseSymbol,
                        tint: isActionStoppable ? BeamPalette.forMode(.alert).primary : nil,
                        helpText: stopOrPauseHelpText,
                        action: onTogglePauseOrStop
                    )

                    NotchIconButton(
                        systemName: "chevron.down",
                        tint: nil,
                        helpText: "Expand Bib Buddy",
                        action: onExpand
                    )
                }
            }
            .padding(.horizontal, geometry.topEarRadius + 14)
            .padding(.vertical, 10)
            .frame(maxHeight: .infinity)
        }
    }

    // MARK: - Expanded State

    @ViewBuilder
    private func expandedContent(geometry: NotchGeometry) -> some View {
        VStack(spacing: 0) {
            if geometry.isNotchShaped {
                notchFlankingHeader(geometry: geometry, showExpandButton: true)
            } else {
                topPillExpandedHeader
            }

            // Compact live telemetry & quick action bar.
            expandedActionStrip
                .padding(.horizontal, geometry.topEarRadius + 12)
                .padding(.top, geometry.isNotchShaped ? 4 : 0)
                .padding(.bottom, 8)

            // Shared Buddy surface (live WKWebView or native Apple Glass fallback) without losing state.
            BuddyContentSurfaceView(
                state: state,
                bridge: bridge,
                onToggleVoiceOutput: onToggleVoice,
                onTalkMicTapped: onTalkMicTapped,
                onToggleDemo: onToggleDemo,
                onOpenFullHUD: onOpenFullHUD
            )
            .padding(.horizontal, geometry.topEarRadius + 8)
            .padding(.bottom, 10)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    private func notchFlankingHeader(geometry: NotchGeometry, showExpandButton: Bool) -> some View {
        HStack(spacing: 0) {
            // Left of camera housing.
            HStack(spacing: 6) {
                Circle()
                    .fill(connectionDotColor)
                    .frame(width: 6.5, height: 6.5)

                Text(geometry.kind == .simulated ? "Bib · Preview" : "Bib")
                    .font(.system(size: 11, weight: .semibold, design: .rounded))
                    .foregroundStyle(.white.opacity(0.88))
                    .lineLimit(1)
            }
            .frame(maxWidth: .infinity, alignment: .leading)

            // Camera clearance zone.
            ZStack {
                Color.clear
                if geometry.kind == .simulated {
                    simulatedCameraLens
                }
            }
            .frame(width: max(120, geometry.notchRect.width - 12))

            // Right of camera housing.
            HStack(spacing: 6) {
                if let latency = state.latencyMs {
                    Text("\(latency) ms")
                        .font(.system(size: 10.5, weight: .semibold, design: .monospaced))
                        .monospacedDigit()
                        .foregroundStyle(activeAccentColor)
                } else {
                    Text(shortConnectionLabel)
                        .font(.system(size: 10.5, weight: .medium, design: .rounded))
                        .foregroundStyle(.white.opacity(0.62))
                        .lineLimit(1)
                }

                if showExpandButton {
                    Button(action: onCollapse) {
                        Image(systemName: "chevron.up")
                            .font(.system(size: 10, weight: .bold))
                            .foregroundStyle(.white.opacity(0.85))
                            .frame(width: 20, height: 20)
                            .background(.white.opacity(0.12), in: Circle())
                    }
                    .buttonStyle(.plain)
                    .help("Collapse to Notch (Esc)")
                }
            }
            .frame(maxWidth: .infinity, alignment: .trailing)
        }
        .padding(.horizontal, geometry.topEarRadius + 14)
        .frame(height: geometry.cameraClearance)
    }

    private var topPillExpandedHeader: some View {
        HStack(spacing: 8) {
            miniPlovOrb(size: 18)

            Text("Bib")
                .font(.system(size: 12.5, weight: .semibold, design: .rounded))
                .foregroundStyle(.white)

            Circle()
                .fill(connectionDotColor)
                .frame(width: 6.5, height: 6.5)

            Text(state.connectionState.rawValue)
                .font(.system(size: 11, weight: .medium, design: .rounded))
                .foregroundStyle(.white.opacity(0.68))

            if let latency = state.latencyMs {
                Text("· \(latency) ms")
                    .font(.system(size: 10.5, weight: .medium, design: .monospaced))
                    .monospacedDigit()
                    .foregroundStyle(activeAccentColor)
            }

            Spacer()

            NotchIconButton(
                systemName: "chevron.up",
                tint: nil,
                helpText: "Collapse to Top Pill (Esc)",
                action: onCollapse
            )
        }
        .padding(.horizontal, 14)
        .padding(.top, 10)
        .padding(.bottom, 6)
    }

    private var expandedActionStrip: some View {
        HStack(spacing: 6) {
            actionBadgeChip

            if let speech = state.speech, !speech.isEmpty {
                Text(speech)
                    .font(.system(size: 11, weight: .regular, design: .rounded))
                    .foregroundStyle(.white.opacity(0.75))
                    .lineLimit(1)
            }

            Spacer(minLength: 4)

            if let teach = state.teachSession, !teach.isCompleted {
                NotchIconButton(
                    systemName: "forward.frame.fill",
                    tint: BeamPalette.forMode(.active).primary,
                    helpText: "Next Teach Step",
                    action: onAdvanceTeachStep
                )
            }

            if state.hasActiveAnnotations {
                NotchIconButton(
                    systemName: "xmark",
                    tint: BeamPalette.forMode(.alert).primary,
                    helpText: "Clear Overlay Drawings (Esc)",
                    action: onClearAnnotations
                )
            }

            NotchIconButton(
                systemName: "mic.fill",
                tint: state.isVoiceListening
                    ? Color(red: 0.14, green: 0.72, blue: 1.0)
                    : Color(red: 0.31, green: 0.56, blue: 1.0),
                helpText: state.isVoiceListening
                    ? "Stop Listening & Send to Bib"
                    : "Talk to Bib (Click Mic or Hold ⌥Space)",
                action: onTalkMicTapped,
                liveLevel: state.isVoiceListening ? state.voiceInputLevel : nil
            )

            NotchIconButton(
                systemName: state.isVoiceEnabled ? "speaker.wave.2.fill" : "speaker.slash.fill",
                tint: state.isVoiceEnabled
                    ? (state.isVoiceSpeaking
                        ? Color(red: 0.19, green: 0.88, blue: 0.44)
                        : Color(red: 0.19, green: 0.72, blue: 0.36))
                    : Color(red: 0.92, green: 0.28, blue: 0.28),
                helpText: state.isVoiceEnabled
                    ? "Voice ON (\(state.voiceProviderShortLabel)) — Click to Mute (⌥⌘V)"
                    : "Voice OFF — Click to Unmute (⌥⌘V)",
                action: onToggleVoice
            )

            NotchIconButton(
                systemName: stopOrPauseSymbol,
                tint: isActionStoppable ? BeamPalette.forMode(.alert).primary : nil,
                helpText: stopOrPauseHelpText,
                action: onTogglePauseOrStop
            )

            NotchIconButton(
                systemName: state.beamMode.isVisible ? "sparkles.rectangle.stack.fill" : "sparkles",
                tint: state.beamMode.isVisible ? activeAccentColor : nil,
                helpText: "Cycle Demo BorderBeam Preview (⌥⌘D)",
                action: onToggleDemo
            )

            NotchIconButton(
                systemName: "macwindow",
                tint: nil,
                helpText: "Switch to Floating Window",
                action: onSwitchToFloating
            )

            NotchIconButton(
                systemName: "arrow.up.right.square",
                tint: nil,
                helpText: "Open Full HUD (⌥⌘H)",
                action: onOpenFullHUD
            )
        }
    }

    // MARK: - Reusable Elements & Derived Tokens

    private var currentGhostPosture: PlovGhostPosture {
        PlovGhostPosture.resolve(
            buddyState: state.buddyState,
            beamMode: state.beamMode,
            isVoiceListening: state.isVoiceListening,
            isPaused: state.isPaused,
            action: state.actionLabel,
            hasTarget: state.targetRect != nil,
            hasPendingApproval: state.pendingApproval != nil
        )
    }

    private func miniPlovOrb(size: CGFloat) -> some View {
        PlovGhostBuddyView(
            size: size + 2,
            posture: currentGhostPosture,
            tracksGlobalCursor: size >= 22 && state.notchState != .collapsed,
            animateContinuously: size >= 22 || state.beamMode.isVisible || state.isVoiceListening
        )
    }

    private var actionBadgeChip: some View {
        let label = badgeText
        return HStack(spacing: 4) {
            Circle()
                .fill(activeAccentColor)
                .frame(width: 5.5, height: 5.5)
            Text(label)
                .font(.system(size: 10.5, weight: .semibold, design: .rounded))
                .foregroundStyle(.white.opacity(0.9))
                .lineLimit(1)
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 3)
        .background(
            Capsule(style: .continuous)
                .fill(activeAccentColor.opacity(0.20))
                .overlay(
                    Capsule(style: .continuous)
                        .strokeBorder(activeAccentColor.opacity(0.45), lineWidth: 0.7)
                )
        )
    }

    private var activeAccentColor: Color {
        if state.beamMode.isVisible {
            return BeamPalette.forMode(state.beamMode).secondary
        }
        if state.isVoiceListening {
            return BeamPalette.forMode(.active).highlight
        }
        if state.isPaused {
            return Color(white: 0.55)
        }
        return connectionDotColor
    }

    private var connectionDotColor: Color {
        switch state.connectionState {
        case .connected: Color(red: 0.19, green: 0.82, blue: 0.35)
        case .connecting: Color(red: 1.0, green: 0.62, blue: 0.04)
        case .disconnected: Color(red: 0.31, green: 0.60, blue: 1.0)
        }
    }

    private var shortConnectionLabel: String {
        switch state.connectionState {
        case .connected: "Local AI"
        case .connecting: "Syncing"
        case .disconnected: "Offline"
        }
    }

    private var compactPillTitle: String {
        if let action = state.actionLabel, !action.isEmpty {
            return action
        }
        if state.beamMode.isVisible {
            return state.beamMode.label
        }
        if state.isVoiceListening {
            if !state.liveTranscript.isEmpty {
                return state.liveTranscript
            }
            return "Bib listening..."
        }
        if state.isPaused {
            return "Bib · Paused"
        }
        return "Bib · Ready"
    }

    private var liveStatusHeadline: String {
        if let speech = state.speech, !speech.isEmpty {
            return speech
        }
        if state.beamMode.isVisible {
            return state.beamMode.label
        }
        if state.isVoiceListening {
            return "Listening for local command..."
        }
        if state.isPaused {
            return "Bib paused"
        }
        return "Bib ready · 100% local"
    }

    private var badgeText: String {
        if let action = state.actionLabel, !action.isEmpty {
            return action
        }
        if state.beamMode.isVisible {
            return state.beamMode.label
        }
        if state.isVoiceListening {
            return "Voice Active"
        }
        if state.isPaused {
            return "Paused"
        }
        return state.connectionState.rawValue
    }

    private var isActionStoppable: Bool {
        state.beamMode.isVisible || state.buddyState == .working
    }

    private var stopOrPauseSymbol: String {
        if isActionStoppable {
            return "stop.fill"
        }
        return state.isPaused ? "play.fill" : "pause.fill"
    }

    private var stopOrPauseHelpText: String {
        if isActionStoppable {
            return "Stop Active Action"
        }
        return state.isPaused ? "Resume Bib" : "Pause Bib"
    }

    private func bottomCornerRadius(for dockState: NotchDockState, isNotchShaped: Bool) -> CGFloat {
        switch dockState {
        case .collapsed: isNotchShaped ? 12 : 15
        case .peek: isNotchShaped ? 18 : 20
        case .expanded: 22
        }
    }

    private func shadowColor(for dockState: NotchDockState) -> Color {
        if state.beamMode.isVisible {
            return BeamPalette.forMode(state.beamMode).primary.opacity(dockState == .collapsed ? 0.35 : 0.42)
        }
        return .black.opacity(dockState == .collapsed ? 0.25 : 0.45)
    }

    private func shadowRadius(for dockState: NotchDockState) -> CGFloat {
        switch dockState {
        case .collapsed: state.beamMode.isVisible ? 8 : 4
        case .peek: 14
        case .expanded: 22
        }
    }

    private func stateTransitionAnimation(for dockState: NotchDockState) -> Animation {
        if reduceMotion {
            return .easeInOut(duration: 0.18)
        }
        switch dockState {
        case .collapsed:
            // Critically damped crisp return into the notch bezel.
            return .spring(response: 0.28, dampingFraction: 0.92)
        case .peek:
            return .spring(response: 0.32, dampingFraction: 0.86)
        case .expanded:
            return .spring(response: 0.36, dampingFraction: 0.84)
        }
    }

    private var contentTransition: AnyTransition {
        if reduceMotion {
            return .opacity
        }
        return .opacity.combined(with: .scale(scale: 0.96, anchor: .top))
    }
}

private struct NotchIconButton: View {
    let systemName: String
    let tint: Color?
    let helpText: String
    let action: @MainActor () -> Void
    /// When set, the glyph is replaced by the live listening meter.
    var liveLevel: VoiceInputLevel?

    var body: some View {
        Button(action: action) {
            ZStack {
                if let liveLevel {
                    ListeningLevelBars(level: liveLevel, barWidth: 2.1, spacing: 1.5, height: 11.5, color: .white)
                        .transition(.opacity.combined(with: .scale(scale: 0.7)))
                } else {
                    Image(systemName: systemName)
                        .font(.system(size: 10.5, weight: .semibold))
                        .foregroundStyle(.white.opacity(0.92))
                        .transition(.opacity.combined(with: .scale(scale: 0.7)))
                }
            }
            .animation(PlovMotion.press, value: liveLevel != nil)
            .frame(width: 24, height: 24)
            .background(
                Circle()
                    .fill((tint ?? .white).opacity(tint == nil ? 0.13 : 0.42))
                    .overlay(
                        Circle()
                            .strokeBorder(.white.opacity(0.18), lineWidth: 0.7)
                    )
            )
        }
        .buttonStyle(NotchPressButtonStyle())
        .help(helpText)
    }
}

private struct NotchPressButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .scaleEffect(configuration.isPressed ? 0.92 : 1.0)
            .opacity(configuration.isPressed ? 0.85 : 1.0)
            .animation(.easeOut(duration: 0.10), value: configuration.isPressed)
    }
}
