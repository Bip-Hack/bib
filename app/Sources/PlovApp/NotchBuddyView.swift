import AppKit
import PlovCore
import SwiftUI

// Unified Bib Notch Home combining vinzdg/codenotch (MIT, Copyright (c) 2026 Vinz) multi-edge
// silhouette, spring motion, and hover tooltip geometry with Bib's live voice stage,
// notch-docked Plan-Preview Approval Card, and Apple-Intelligence glass chat panel.

/// Semantic notch border rim using `BeamPalette` tokens.
/// Stays completely static (zero 60fps TimelineView) when idle or when Reduce Motion is active
/// so Metal GPU stays free for local `llama-server` inference.
private struct NotchSemanticRimView: View {
    let shape: CodenotchShape
    let mode: BeamMode
    let liveStage: BibNotchLiveStage
    let isHighRiskApproval: Bool
    let dockState: NotchDockState

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var activePalette: BeamPalette? {
        if liveStage == .waitingForApproval {
            return BeamPalette.forMode(isHighRiskApproval ? .alert : .base)
        }
        if mode.isVisible {
            return BeamPalette.forMode(mode)
        }
        switch liveStage {
        case .listening, .thinking:
            return BeamPalette.forMode(.active)
        case .speaking:
            return BeamPalette.forMode(.base)
        case .idle, .waitingForApproval:
            return nil
        }
    }

    var body: some View {
        if let palette = activePalette {
            if reduceMotion {
                staticActiveRim(palette: palette)
            } else {
                TimelineView(.animation(minimumInterval: 1.0 / 60.0)) { timeline in
                    let elapsed = timeline.date.timeIntervalSinceReferenceDate
                    let cycle = liveStage == .thinking ? palette.cycleSeconds * 0.78 : palette.cycleSeconds
                    let phase = (elapsed / cycle).truncatingRemainder(dividingBy: 1.0)
                    let angle = Angle.degrees(phase * 360.0)
                    let shouldPulse = palette.isPulsing || liveStage == .waitingForApproval || liveStage == .thinking
                    let pulse = shouldPulse
                        ? 0.64 + 0.36 * (0.5 + 0.5 * sin(elapsed * .pi * 2.0 / max(1.1, cycle)))
                        : 1.0

                    animatedActiveRim(palette: palette, angle: angle, pulse: pulse)
                }
            }
        } else {
            let hairlineOpacity: Double = switch dockState {
            case .collapsed: 0.08
            case .peek: 0.14
            case .planPreview: 0.22
            case .expanded: 0.22
            }
            shape
                .stroke(
                    LinearGradient(
                        colors: [.white.opacity(hairlineOpacity * 0.45), .white.opacity(hairlineOpacity)],
                        startPoint: .top,
                        endPoint: .bottom
                    ),
                    lineWidth: 0.85
                )
                .allowsHitTesting(false)
        }
    }

    @ViewBuilder
    private func animatedActiveRim(palette: BeamPalette, angle: Angle, pulse: Double) -> some View {
        let gradient = AngularGradient(
            gradient: Gradient(stops: [
                .init(color: palette.primary.opacity(0.08), location: 0.00),
                .init(color: palette.secondary.opacity(0.95), location: 0.20),
                .init(color: palette.highlight, location: 0.27),
                .init(color: palette.tertiary.opacity(0.86), location: 0.37),
                .init(color: palette.primary.opacity(0.08), location: 0.55),
                .init(color: palette.tertiary.opacity(0.50), location: 0.74),
                .init(color: palette.secondary.opacity(0.88), location: 0.82),
                .init(color: palette.highlight.opacity(0.92), location: 0.87),
                .init(color: palette.primary.opacity(0.08), location: 1.00)
            ]),
            center: .center,
            angle: angle
        )

        ZStack {
            shape
                .stroke(gradient, lineWidth: dockState == .collapsed ? 4.5 : 6.5)
                .blur(radius: dockState == .collapsed ? 5 : 8)
                .opacity(0.72 * pulse)

            shape
                .stroke(gradient, lineWidth: dockState == .collapsed ? 1.5 : 2.0)
                .opacity(pulse)
        }
        .allowsHitTesting(false)
    }

    @ViewBuilder
    private func staticActiveRim(palette: BeamPalette) -> some View {
        ZStack {
            shape
                .stroke(palette.primary.opacity(0.40), lineWidth: 4.5)
                .blur(radius: 5)
            shape
                .stroke(palette.secondary.opacity(0.92), lineWidth: 1.75)
        }
        .allowsHitTesting(false)
    }
}

/// Live 5-bar audio waveform rendered inside Bib's notch for `listening` (cyan/mint reactive to mic RMS)
/// and `speaking` (warm amber-gold modulation), with crisp static fallback under Reduce Motion.
struct BibLiveWaveformView: View {
    enum Tone {
        case listening
        case speaking
    }

    let tone: Tone
    let level: Double
    var barCount: Int = 5
    var maxHeight: CGFloat = 16
    var barWidth: CGFloat = 2.6

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var colors: [Color] {
        switch tone {
        case .listening:
            [
                Color(red: 0.22, green: 0.88, blue: 0.98),
                Color(red: 0.26, green: 0.94, blue: 0.78)
            ]
        case .speaking:
            [
                Color(red: 1.0, green: 0.72, blue: 0.24),
                Color(red: 0.98, green: 0.46, blue: 0.22)
            ]
        }
    }

    var body: some View {
        if reduceMotion {
            bars(at: 0, animated: false)
        } else {
            TimelineView(.animation(minimumInterval: 1.0 / 30.0)) { timeline in
                bars(at: timeline.date.timeIntervalSinceReferenceDate, animated: true)
            }
        }
    }

    private func barHeightRatio(
        index: Int,
        elapsed: TimeInterval,
        animated: Bool,
        clampedLevel: Double
    ) -> Double {
        let staticWeights: [Double] = [0.42, 0.82, 1.0, 0.72, 0.48]
        let centerBias = 1.0 - abs(Double(index) - Double(barCount - 1) / 2.0) * 0.22
        if !animated {
            return staticWeights[index % staticWeights.count] * (0.45 + 0.55 * clampedLevel)
        }
        let speed = tone == .listening ? 7.6 : 5.8
        let waveA = 0.5 + 0.5 * sin(elapsed * speed + Double(index) * 1.15)
        let waveB = 0.5 + 0.5 * cos(elapsed * (speed * 0.62) - Double(index) * 0.85)
        let energy = tone == .listening ? max(0.24, clampedLevel * 1.15) : 0.62
        return min(1.0, max(0.22, (0.26 + 0.74 * (0.65 * waveA + 0.35 * waveB)) * energy * centerBias))
    }

    private func bars(at elapsed: TimeInterval, animated: Bool) -> some View {
        let clampedLevel = min(1.0, max(0.08, level))

        return HStack(spacing: 2.4) {
            ForEach(0..<barCount, id: \.self) { index in
                let heightRatio = barHeightRatio(
                    index: index,
                    elapsed: elapsed,
                    animated: animated,
                    clampedLevel: clampedLevel
                )

                Capsule(style: .continuous)
                    .fill(
                        LinearGradient(
                            colors: colors,
                            startPoint: .top,
                            endPoint: .bottom
                        )
                    )
                    .frame(width: barWidth, height: max(4, maxHeight * heightRatio))
            }
        }
        .frame(height: maxHeight)
        .accessibilityHidden(true)
    }
}

/// Luminous animated shimmer text used while Bib is thinking (`"Bib thinking..."` or `"8B · One sec..."`).
private struct BibThinkingShimmerText: View {
    let text: String
    let is8BTier: Bool
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        let baseTint: Color = is8BTier
            ? Color(red: 0.76, green: 0.82, blue: 1.0)
            : Color(red: 0.74, green: 0.94, blue: 1.0)

        if reduceMotion {
            Text(text)
                .font(.system(size: 12, weight: .semibold, design: .rounded))
                .foregroundStyle(baseTint)
                .lineLimit(1)
        } else {
            TimelineView(.animation(minimumInterval: 1.0 / 30.0)) { timeline in
                let t = (timeline.date.timeIntervalSinceReferenceDate * 0.72)
                    .truncatingRemainder(dividingBy: 1.0)
                let start = UnitPoint(x: t * 2.2 - 0.8, y: 0.5)
                let end = UnitPoint(x: t * 2.2 + 0.2, y: 0.5)

                Text(text)
                    .font(.system(size: 12, weight: .semibold, design: .rounded))
                    .foregroundStyle(
                        LinearGradient(
                            colors: [
                                baseTint.opacity(0.55),
                                Color.white,
                                baseTint.opacity(0.60)
                            ],
                            startPoint: start,
                            endPoint: end
                        )
                    )
                    .lineLimit(1)
            }
        }
    }
}

/// Bib's ONE unified `codenotch`-based Notch Home:
/// - Sleek pitch-black notch welded to the MacBook hardware notch OR any screen edge (`top`/`right`/`bottom`/`left`)
/// - Live voice stage inside the notch (`idle` / `listening` / `thinking` / `speaking` / `waitingForApproval`)
/// - Pointed `codenotch` hover tooltip bubble on idle hover
/// - Notch-docked Plan-Preview Approval Card (`THE PLAN` / `YOU'LL GET` / `Do it` · `Adjust` · `Nah`)
/// - Expanded Apple-Intelligence glass chat panel + activation beam
struct NotchBuddyView: View {
    let state: PlovAppState
    let bridge: BuddyWebViewBridge
    let onExpand: @MainActor () -> Void
    let onCollapse: @MainActor () -> Void
    let onSelectEdge: @MainActor (NotchEdge) -> Void
    let onRecentreEdge: @MainActor () -> Void
    let onStartEdgeDrag: @MainActor () -> Void
    let onToggleVoice: @MainActor () -> Void
    let onTalkMicTapped: @MainActor () -> Void
    let onToggleSpicyMode: @MainActor () -> Void
    let onTogglePauseOrStop: @MainActor () -> Void
    let onAdvanceTeachStep: @MainActor () -> Void
    let onClearAnnotations: @MainActor () -> Void
    let onClearVoiceOrOverlay: @MainActor () -> Void
    let onToggleDemo: @MainActor () -> Void
    let onOpenFullHUD: @MainActor () -> Void
    let onSwitchToFloating: @MainActor () -> Void
    let onSubmitChatPrompt: @MainActor (String) -> Void
    let onApprovePlan: @MainActor () -> Void
    let onSubmitAdjustedPlan: @MainActor (String) -> Void
    let onDismissPlan: @MainActor () -> Void

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var chatInputText: String = ""
    @FocusState private var isChatInputFocused: Bool
    @FocusState private var isAdjustInputFocused: Bool

    var body: some View {
        let geometry = state.notchGeometry
        let dockState = state.notchState
        let livePresentation = state.liveNotchPresentation
        let targetSize = geometry.surfaceSize(for: dockState)
        let shape = CodenotchShape(
            edge: geometry.edge,
            curlRadius: geometry.earCurlRadius,
            cornerRadius: innerCornerRadius(for: dockState, edge: geometry.edge)
        )
        let showsHoverTooltip = dockState == .peek
            && state.notchStateMachine.isHovering
            && livePresentation.stage == .idle
            && !state.isDraggingNotch

        GeometryReader { proxy in
            let stageRect = geometry.panelStageFrame()
            let surfaceLocal = geometry.panelLocalRect(
                fromAppKitGlobal: geometry.interactiveRect(for: dockState),
                stageFrame: stageRect
            )
            let tooltipLocal = geometry.panelLocalRect(
                fromAppKitGlobal: geometry.hoverTooltipAppKitRect(),
                stageFrame: stageRect
            )

            ZStack(alignment: .topLeading) {
                Color.clear

                notchContainer(
                    geometry: geometry,
                    dockState: dockState,
                    livePresentation: livePresentation,
                    shape: shape
                )
                .frame(width: targetSize.width, height: targetSize.height)
                .position(x: surfaceLocal.midX, y: surfaceLocal.midY)
                .animation(stateTransitionAnimation(for: dockState), value: dockState)
                .animation(
                    CodenotchMotion.respectingReduceMotion(CodenotchMotion.edgeSnap, reduceMotion: reduceMotion),
                    value: geometry
                )

                if showsHoverTooltip {
                    hoverTooltipCard(geometry: geometry, livePresentation: livePresentation)
                        .frame(width: tooltipLocal.width, height: tooltipLocal.height)
                        .position(x: tooltipLocal.midX, y: tooltipLocal.midY)
                        .transition(
                            reduceMotion
                                ? .opacity
                                : .opacity.combined(
                                    with: .offset(
                                        x: geometry.edge.outward.x * 10,
                                        y: geometry.edge.outward.y * 10
                                    )
                                )
                        )
                        .animation(
                            CodenotchMotion.respectingReduceMotion(CodenotchMotion.glide, reduceMotion: reduceMotion),
                            value: showsHoverTooltip
                        )
                }
            }
            .frame(width: proxy.size.width, height: proxy.size.height)
        }
        .background(Color.clear)
        .onChange(of: state.shouldFocusNotchChatInput) { _, shouldFocus in
            if shouldFocus && state.notchState == .expanded {
                Task { @MainActor in
                    isChatInputFocused = true
                    state.shouldFocusNotchChatInput = false
                }
            }
        }
        .onChange(of: state.planPreviewState.isAdjusting) { _, adjusting in
            if adjusting {
                Task { @MainActor in
                    isAdjustInputFocused = true
                }
            }
        }
    }

    // MARK: - Unified Notch Container

    @ViewBuilder
    private func notchContainer(
        geometry: NotchGeometry,
        dockState: NotchDockState,
        livePresentation: BibNotchLiveStage.Presentation,
        shape: CodenotchShape
    ) -> some View {
        ZStack(alignment: contentAlignment(for: geometry.edge)) {
            notchBackground(dockState: dockState, livePresentation: livePresentation)
                .clipShape(shape)

            Group {
                switch dockState {
                case .collapsed:
                    collapsedContent(geometry: geometry, livePresentation: livePresentation)
                        .transition(contentTransition(edge: geometry.edge))
                case .peek:
                    peekVoiceStageContent(geometry: geometry, livePresentation: livePresentation)
                        .transition(contentTransition(edge: geometry.edge))
                case .planPreview:
                    planPreviewContent(geometry: geometry)
                        .transition(contentTransition(edge: geometry.edge))
                case .expanded:
                    expandedChatContent(geometry: geometry, livePresentation: livePresentation)
                        .transition(contentTransition(edge: geometry.edge))
                }
            }
            .clipShape(shape)

            NotchSemanticRimView(
                shape: shape,
                mode: state.beamMode,
                liveStage: livePresentation.stage,
                isHighRiskApproval: state.planPreviewState.plan?.isHighRisk ?? false,
                dockState: dockState
            )
        }
        .shadow(
            color: shadowColor(for: dockState, liveStage: livePresentation.stage),
            radius: shadowRadius(for: dockState),
            y: geometry.edge == .bottom ? -6 : (dockState == .collapsed ? 2 : 10)
        )
    }

    @ViewBuilder
    private func notchBackground(
        dockState: NotchDockState,
        livePresentation: BibNotchLiveStage.Presentation
    ) -> some View {
        switch dockState {
        case .collapsed, .peek:
            // Pure pitch-black codenotch housing that merges directly into the display bezel.
            ZStack {
                Color.black
                if livePresentation.stage == .waitingForApproval {
                    LinearGradient(
                        colors: [
                            Color.black,
                            (livePresentation.isUrgent
                                ? BeamPalette.forMode(.alert).primary
                                : BeamPalette.forMode(.base).primary).opacity(0.18)
                        ],
                        startPoint: .top,
                        endPoint: .bottom
                    )
                }
            }

        case .planPreview, .expanded:
            // Apple-Intelligence Obsidian Liquid Glass emerging seamlessly out of the pitch-black bezel.
            ZStack {
                VisualEffectBlurView(material: .hudWindow)
                LinearGradient(
                    colors: [
                        Color.black.opacity(0.96),
                        PlovGlass.obsidianTint.opacity(0.84),
                        PlovGlass.elevatedTint.opacity(0.78)
                    ],
                    startPoint: .top,
                    endPoint: .bottom
                )
            }
        }
    }

    // MARK: - 1. Collapsed Idle Notch (All 4 Edges + Hardware Cutout)

    @ViewBuilder
    private func collapsedContent(
        geometry: NotchGeometry,
        livePresentation: BibNotchLiveStage.Presentation
    ) -> some View {
        if geometry.edge.isVertical {
            // Codenotch side-edge vertical pill (left or right screen bezel).
            VStack(spacing: 8) {
                miniBibGhost(size: 16, animate: livePresentation.stage != .idle)
                collapsedStatusDot(livePresentation: livePresentation)
                dragGripDots(vertical: true)
            }
            .padding(.vertical, geometry.earCurlRadius + 6)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .contentShape(Rectangle())
            .onTapGesture { handleCollapsedTap() }
        } else if geometry.hasCameraCutout {
            // MacBook hardware / simulated camera notch: left Bib Ghost wing + camera clearance + right live status wing.
            HStack(spacing: 0) {
                HStack {
                    miniBibGhost(size: 16, animate: livePresentation.stage != .idle)
                }
                .frame(width: 34, height: geometry.notchRect.height)

                ZStack {
                    Color.clear
                    if geometry.kind == .simulated {
                        simulatedCameraLens
                    }
                }
                .frame(width: geometry.notchRect.width, height: geometry.notchRect.height)

                HStack {
                    collapsedStatusDot(livePresentation: livePresentation)
                }
                .frame(width: 34, height: geometry.notchRect.height)
            }
            .padding(.horizontal, geometry.earCurlRadius)
            .contentShape(Rectangle())
            .onTapGesture { handleCollapsedTap() }
        } else {
            // Horizontal top/bottom edge-welded black notch on non-notch displays.
            HStack(spacing: 8) {
                miniBibGhost(size: 16, animate: livePresentation.stage != .idle)

                Text(state.isDraggingNotch ? "Drop on edge" : "Bib")
                    .font(.system(size: 11.5, weight: .semibold, design: .rounded))
                    .foregroundStyle(.white.opacity(0.90))
                    .lineLimit(1)

                Spacer(minLength: 2)

                collapsedStatusDot(livePresentation: livePresentation)
            }
            .padding(.horizontal, geometry.earCurlRadius + 10)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .contentShape(Rectangle())
            .onTapGesture { handleCollapsedTap() }
        }
    }

    private func handleCollapsedTap() {
        if state.pendingApproval != nil {
            state.handleNotchEvent(.planPreviewPresented)
        } else {
            onExpand()
        }
    }

    @ViewBuilder
    private func collapsedStatusDot(livePresentation: BibNotchLiveStage.Presentation) -> some View {
        switch livePresentation.stage {
        case .listening:
            BibLiveWaveformView(tone: .listening, level: state.voiceInputLevel, barCount: 3, maxHeight: 11, barWidth: 2.0)
        case .speaking:
            BibLiveWaveformView(tone: .speaking, level: 0.72, barCount: 3, maxHeight: 11, barWidth: 2.0)
        case .thinking:
            Circle()
                .fill(BeamPalette.forMode(.active).secondary)
                .frame(width: 7, height: 7)
                .shadow(color: BeamPalette.forMode(.active).secondary.opacity(0.9), radius: 5)
        case .waitingForApproval:
            let color = livePresentation.isUrgent
                ? BeamPalette.forMode(.alert).primary
                : BeamPalette.forMode(.base).primary
            Circle()
                .fill(color)
                .frame(width: 8, height: 8)
                .shadow(color: color.opacity(0.95), radius: 5)
        case .idle:
            if !state.isVoiceEnabled {
                Image(systemName: "speaker.slash.fill")
                    .font(.system(size: 9, weight: .bold))
                    .foregroundStyle(Color(red: 1.0, green: 0.52, blue: 0.48))
            } else {
                Circle()
                    .fill(activeAccentColor)
                    .frame(width: 7, height: 7)
                    .shadow(color: activeAccentColor.opacity(0.8), radius: 4)
            }
        }
    }

    // MARK: - 2. Live Voice Stage & Hover Peek (HeyClicky RE #2 + codenotch)

    @ViewBuilder
    private func peekVoiceStageContent(
        geometry: NotchGeometry,
        livePresentation: BibNotchLiveStage.Presentation
    ) -> some View {
        if geometry.edge.isVertical {
            verticalPeekContent(geometry: geometry, livePresentation: livePresentation)
        } else {
            horizontalPeekContent(geometry: geometry, livePresentation: livePresentation)
        }
    }

    private func horizontalPeekContent(
        geometry: NotchGeometry,
        livePresentation: BibNotchLiveStage.Presentation
    ) -> some View {
        VStack(spacing: 0) {
            if geometry.hasCameraCutout {
                cameraFlankingHeader(geometry: geometry, showCollapseButton: false)
            }

            HStack(spacing: 10) {
                // Left: Bib Ghost + Live Stage label / shimmer / transcript (click opens chat or plan).
                Button {
                    if livePresentation.stage == .waitingForApproval {
                        state.handleNotchEvent(.planPreviewPresented)
                    } else {
                        onExpand()
                    }
                } label: {
                    HStack(spacing: 9) {
                        miniBibGhost(size: 24, animate: true)

                        VStack(alignment: .leading, spacing: 2) {
                            if livePresentation.showsThinkingShimmer {
                                BibThinkingShimmerText(
                                    text: livePresentation.headline,
                                    is8BTier: state.activeModelTier.uppercased().contains("8B")
                                )
                            } else {
                                Text(livePresentation.headline)
                                    .font(.system(size: 12, weight: .semibold, design: .rounded))
                                    .foregroundStyle(.white)
                                    .lineLimit(1)
                            }

                            HStack(spacing: 6) {
                                stageBadgePill(livePresentation: livePresentation)

                                if let latency = state.latencyMs, livePresentation.stage == .idle {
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

                // Right: Live waveform + Clear/Stop pill OR quick idle hover controls.
                HStack(spacing: 7) {
                    if livePresentation.showsInputWaveform {
                        BibLiveWaveformView(
                            tone: .listening,
                            level: state.voiceInputLevel,
                            barCount: 5,
                            maxHeight: 16
                        )
                    } else if livePresentation.showsSpeakingWaveform {
                        BibLiveWaveformView(
                            tone: .speaking,
                            level: 0.78,
                            barCount: 5,
                            maxHeight: 16
                        )
                    } else if livePresentation.stage == .waitingForApproval {
                        Button("Review") {
                            state.handleNotchEvent(.planPreviewPresented)
                        }
                        .buttonStyle(NotchPillButtonStyle(
                            tint: livePresentation.isUrgent
                                ? BeamPalette.forMode(.alert).primary
                                : BeamPalette.forMode(.base).primary
                        ))
                    }

                    if livePresentation.showsClearPill {
                        Button(livePresentation.clearPillLabel) {
                            onClearVoiceOrOverlay()
                        }
                        .buttonStyle(NotchPillButtonStyle(tint: .white.opacity(0.18)))
                        .help("Interrupt / Clear")
                    }

                    if livePresentation.stage == .idle {
                        NotchIconButton(
                            systemName: "mic.fill",
                            tint: Color(red: 0.24, green: 0.64, blue: 1.0),
                            helpText: "Talk to Bib (Hold ⌥Space)",
                            action: onTalkMicTapped
                        )

                        NotchIconButton(
                            systemName: state.isVoiceEnabled ? "speaker.wave.2.fill" : "speaker.slash.fill",
                            tint: state.isVoiceEnabled
                                ? Color(red: 0.19, green: 0.76, blue: 0.40)
                                : Color(red: 0.92, green: 0.28, blue: 0.28),
                            helpText: state.isVoiceEnabled ? "Mute Bib Voice (⌥⌘V)" : "Unmute Bib Voice (⌥⌘V)",
                            action: onToggleVoice
                        )

                        NotchIconButton(
                            systemName: "arrow.up.left.and.arrow.down.right",
                            tint: nil,
                            helpText: "Drag Bib to Any Edge (or ⌥-Drag)",
                            action: onStartEdgeDrag
                        )

                        NotchIconButton(
                            systemName: geometry.edge == .bottom ? "chevron.up" : "chevron.down",
                            tint: nil,
                            helpText: "Expand Bib Chat",
                            action: onExpand
                        )
                    }
                }
            }
            .padding(.horizontal, geometry.earCurlRadius + 14)
            .padding(.vertical, 8)
            .frame(maxHeight: .infinity)
        }
    }

    private func verticalPeekContent(
        geometry: NotchGeometry,
        livePresentation: BibNotchLiveStage.Presentation
    ) -> some View {
        // Sleek codenotch vertical stack for left/right docked edges.
        VStack(spacing: 10) {
            Button {
                if livePresentation.stage == .waitingForApproval {
                    state.handleNotchEvent(.planPreviewPresented)
                } else {
                    onExpand()
                }
            } label: {
                VStack(spacing: 5) {
                    miniBibGhost(size: 28, animate: true)

                    Text(verticalShortLabel(for: livePresentation))
                        .font(.system(size: 10, weight: .semibold, design: .rounded))
                        .foregroundStyle(.white.opacity(0.92))
                        .lineLimit(1)
                }
            }
            .buttonStyle(.plain)

            if livePresentation.showsInputWaveform {
                BibLiveWaveformView(tone: .listening, level: state.voiceInputLevel, barCount: 5, maxHeight: 14)
            } else if livePresentation.showsSpeakingWaveform {
                BibLiveWaveformView(tone: .speaking, level: 0.78, barCount: 5, maxHeight: 14)
            } else if livePresentation.showsThinkingShimmer {
                BibThinkingShimmerText(
                    text: state.activeModelTier.uppercased().contains("8B") ? "8B..." : "Thinking",
                    is8BTier: state.activeModelTier.uppercased().contains("8B")
                )
            }

            if livePresentation.showsClearPill {
                Button(livePresentation.clearPillLabel) {
                    onClearVoiceOrOverlay()
                }
                .buttonStyle(NotchPillButtonStyle(tint: .white.opacity(0.18)))
            } else {
                NotchIconButton(
                    systemName: "mic.fill",
                    tint: Color(red: 0.24, green: 0.64, blue: 1.0),
                    helpText: "Talk to Bib (Hold ⌥Space)",
                    action: onTalkMicTapped
                )

                NotchIconButton(
                    systemName: geometry.edge == .right ? "chevron.left" : "chevron.right",
                    tint: nil,
                    helpText: "Expand Bib Chat",
                    action: onExpand
                )

                Button(action: onStartEdgeDrag) {
                    dragGripDots(vertical: false)
                        .padding(6)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .help("Drag Bib to Any Edge (or ⌥-Drag)")
            }
        }
        .padding(.vertical, geometry.earCurlRadius + 10)
        .padding(.horizontal, 8)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func verticalShortLabel(for livePresentation: BibNotchLiveStage.Presentation) -> String {
        switch livePresentation.stage {
        case .idle: "Bib"
        case .listening: "Listen"
        case .thinking: state.activeModelTier.uppercased().contains("8B") ? "8B" : "Think"
        case .speaking: "Speak"
        case .waitingForApproval: livePresentation.isUrgent ? "2FA" : "Plan"
        }
    }

    // MARK: - Codenotch-Style Pointed Hover Tooltip Bubble

    private func hoverTooltipCard(
        geometry: NotchGeometry,
        livePresentation: BibNotchLiveStage.Presentation
    ) -> some View {
        let direction = geometry.edge.tooltipDirection
        let tail = CodenotchTooltipTail.size(for: direction)
        let inset = EdgeInsets(
            top: direction == .down ? tail.height : 0,
            leading: direction == .trailing ? tail.width : 0,
            bottom: direction == .up ? tail.height : 0,
            trailing: direction == .leading ? tail.width : 0
        )

        return VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 6) {
                Circle()
                    .fill(connectionDotColor)
                    .frame(width: 6.5, height: 6.5)

                Text("Bib · \(state.activeModelTier) Local")
                    .font(.system(size: 11.5, weight: .semibold, design: .rounded))
                    .foregroundStyle(.white)

                Spacer()

                Text(geometry.edge.title)
                    .font(.system(size: 9.5, weight: .semibold, design: .monospaced))
                    .foregroundStyle(.white.opacity(0.65))
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(.white.opacity(0.10), in: Capsule())
            }

            Text(
                state.connectionState == .connected
                    ? "100% offline AX & voice ready (\(state.voiceProviderShortLabel))."
                    : "Offline standby — click to chat or hold ⌥Space."
            )
            .font(.system(size: 10.5, weight: .regular, design: .rounded))
            .foregroundStyle(.white.opacity(0.76))
            .lineLimit(2)

            HStack(spacing: 6) {
                Text("Click to chat · ⌥-drag to any edge")
                    .font(.system(size: 9.5, weight: .medium, design: .rounded))
                    .foregroundStyle(BeamPalette.forMode(.active).highlight.opacity(0.85))
                Spacer()
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 10)
        .padding(inset)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(
            CodenotchTooltipSilhouette(direction: direction, cornerRadius: 14)
                .fill(Color.black.opacity(0.95))
                .overlay(
                    CodenotchTooltipSilhouette(direction: direction, cornerRadius: 14)
                        .stroke(.white.opacity(0.14), lineWidth: 0.85)
                )
        )
        .shadow(color: .black.opacity(0.45), radius: 14, y: 6)
        .contentShape(Rectangle())
        .onTapGesture { onExpand() }
    }

    // MARK: - 3. Notch-Docked Plan-Preview Approval Card (HeyClicky RE #3)

    @ViewBuilder
    private func planPreviewContent(geometry: NotchGeometry) -> some View {
        if let plan = state.planPreviewState.plan {
            let palette = plan.isHighRisk
                ? BeamPalette.forMode(.alert)
                : BeamPalette.forMode(.active)

            VStack(alignment: .leading, spacing: 10) {
                if geometry.hasCameraCutout {
                    cameraFlankingHeader(geometry: geometry, showCollapseButton: true)
                }

                VStack(alignment: .leading, spacing: 10) {
                    // Header row: Ghost + Title + App pill + Latency.
                    HStack(spacing: 9) {
                        miniBibGhost(size: 24, animate: true)

                        VStack(alignment: .leading, spacing: 1.5) {
                            Text(plan.title)
                                .font(.system(size: 13, weight: .semibold, design: .rounded))
                                .foregroundStyle(.white)
                                .lineLimit(1)

                            Text("\(plan.appName) · \(plan.metaLine)")
                                .font(.system(size: 10, weight: .medium, design: .monospaced))
                                .monospacedDigit()
                                .foregroundStyle(.white.opacity(0.60))
                                .lineLimit(1)
                        }

                        Spacer(minLength: 4)

                        if let latency = plan.latencyMs {
                            Text("\(latency) ms")
                                .font(.system(size: 10, weight: .semibold, design: .monospaced))
                                .monospacedDigit()
                                .foregroundStyle(palette.highlight)
                                .padding(.horizontal, 7)
                                .padding(.vertical, 2.5)
                                .background(.white.opacity(0.10), in: Capsule())
                        }
                    }

                    // Strict safety confirmation banner for 2FA / destructive actions (no jokes!).
                    if let safetyNotice = plan.safetyNotice {
                        HStack(spacing: 7) {
                            Image(systemName: "lock.shield.fill")
                                .font(.system(size: 12, weight: .bold))
                                .foregroundStyle(BeamPalette.forMode(.alert).secondary)
                            Text(safetyNotice)
                                .font(.system(size: 11, weight: .semibold, design: .rounded))
                                .foregroundStyle(Color(red: 1.0, green: 0.84, blue: 0.84))
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        .padding(.horizontal, 10)
                        .padding(.vertical, 7)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(
                            RoundedRectangle(cornerRadius: 11, style: .continuous)
                                .fill(BeamPalette.forMode(.alert).primary.opacity(0.20))
                                .overlay(
                                    RoundedRectangle(cornerRadius: 11, style: .continuous)
                                        .strokeBorder(BeamPalette.forMode(.alert).primary.opacity(0.55), lineWidth: 0.8)
                                )
                        )
                    }

                    // THE PLAN + YOU'LL GET Apple-Intelligence glass sheet.
                    VStack(alignment: .leading, spacing: 8) {
                        HStack(spacing: 5) {
                            Image(systemName: "sparkles")
                                .font(.system(size: 9.5, weight: .bold))
                                .foregroundStyle(palette.secondary)
                            Text("THE PLAN")
                                .font(.system(size: 9.5, weight: .bold, design: .rounded))
                                .tracking(1.1)
                                .foregroundStyle(palette.highlight.opacity(0.90))
                        }

                        VStack(alignment: .leading, spacing: 6) {
                            ForEach(Array(plan.planSteps.enumerated()), id: \.offset) { idx, step in
                                HStack(alignment: .top, spacing: 8) {
                                    Text("\(idx + 1)")
                                        .font(.system(size: 10, weight: .bold, design: .rounded))
                                        .monospacedDigit()
                                        .foregroundStyle(.white)
                                        .frame(width: 18, height: 18)
                                        .background(palette.primary.opacity(0.35), in: Circle())

                                    Text(step)
                                        .font(.system(size: 12, weight: .medium, design: .rounded))
                                        .foregroundStyle(.white.opacity(0.92))
                                        .fixedSize(horizontal: false, vertical: true)
                                }
                            }
                        }

                        Divider()
                            .overlay(.white.opacity(0.10))

                        VStack(alignment: .leading, spacing: 2.5) {
                            Text("YOU'LL GET")
                                .font(.system(size: 9.5, weight: .bold, design: .rounded))
                                .tracking(1.1)
                                .foregroundStyle(.white.opacity(0.58))

                            Text(plan.expectedOutcome)
                                .font(.system(size: 12, weight: .semibold, design: .rounded))
                                .foregroundStyle(.white)
                                .lineLimit(2)
                        }
                    }
                    .padding(11)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(
                        RoundedRectangle(cornerRadius: 14, style: .continuous)
                            .fill(.white.opacity(0.065))
                            .overlay(
                                RoundedRectangle(cornerRadius: 14, style: .continuous)
                                    .strokeBorder(.white.opacity(0.12), lineWidth: 0.8)
                            )
                    )

                    // Inline Adjust composer (opened cleanly when user clicks "Adjust").
                    if state.planPreviewState.isAdjusting {
                        HStack(spacing: 8) {
                            TextField(
                                "Tell Bib what to adjust...",
                                text: Binding(
                                    get: { state.planPreviewState.adjustText },
                                    set: { state.updatePlanAdjustmentText($0) }
                                )
                            )
                            .textFieldStyle(.plain)
                            .font(.system(size: 12.5, weight: .medium, design: .rounded))
                            .foregroundStyle(.white)
                            .focused($isAdjustInputFocused)
                            .onSubmit { submitInlinePlanAdjustment() }
                            .padding(.horizontal, 10)
                            .padding(.vertical, 6.5)
                            .background(
                                RoundedRectangle(cornerRadius: 10, style: .continuous)
                                    .fill(.white.opacity(0.10))
                                    .overlay(
                                        RoundedRectangle(cornerRadius: 10, style: .continuous)
                                            .strokeBorder(palette.secondary.opacity(0.55), lineWidth: 0.8)
                                    )
                            )

                            NotchIconButton(
                                systemName: state.isVoiceListening ? "waveform" : "mic.fill",
                                tint: Color(red: 0.20, green: 0.72, blue: 1.0),
                                helpText: "Dictate adjustment",
                                action: onTalkMicTapped
                            )

                            Button("Send") {
                                submitInlinePlanAdjustment()
                            }
                            .buttonStyle(NotchPillButtonStyle(tint: palette.primary.opacity(0.85)))
                            .disabled(state.planPreviewState.adjustText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                        }
                        .transition(.opacity.combined(with: .move(edge: .top)))
                    }

                    if let error = state.planPreviewState.errorMessage ?? state.lastErrorMessage {
                        Text(error)
                            .font(.system(size: 10.5, weight: .medium, design: .rounded))
                            .foregroundStyle(Color(red: 1.0, green: 0.52, blue: 0.50))
                            .lineLimit(1)
                    }

                    // Action bar: Do it (primary) · Adjust · Nah.
                    HStack(spacing: 8) {
                        Button {
                            onApprovePlan()
                        } label: {
                            HStack(spacing: 5) {
                                if state.planPreviewState.isExecuting || state.isApprovalExecuting {
                                    ProgressView()
                                        .controlSize(.small)
                                }
                                Text(plan.primaryActionLabel)
                            }
                        }
                        .keyboardShortcut(.defaultAction)
                        .buttonStyle(
                            NotchPlanActionButtonStyle(
                                fill: plan.isHighRisk
                                    ? BeamPalette.forMode(.alert).primary
                                    : BeamPalette.forMode(.active).primary,
                                isPrimary: true
                            )
                        )
                        .disabled(state.planPreviewState.isExecuting || state.isApprovalExecuting)

                        Button(plan.adjustActionLabel) {
                            if state.planPreviewState.isAdjusting {
                                state.cancelPlanAdjustment()
                            } else {
                                state.beginPlanAdjustment()
                            }
                        }
                        .buttonStyle(
                            NotchPlanActionButtonStyle(
                                fill: state.planPreviewState.isAdjusting
                                    ? palette.secondary.opacity(0.32)
                                    : .white.opacity(0.11),
                                isPrimary: false
                            )
                        )

                        Button(plan.dismissActionLabel) {
                            onDismissPlan()
                        }
                        .keyboardShortcut(.cancelAction)
                        .buttonStyle(NotchPlanActionButtonStyle(fill: .clear, isPrimary: false, isGhost: true))

                        Spacer()
                    }
                }
                .padding(.horizontal, geometry.edge.isVertical ? 14 : (geometry.earCurlRadius + 14))
                .padding(.top, geometry.hasCameraCutout ? 2 : 12)
                .padding(.bottom, 12)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        } else {
            // Fallback if plan cleared mid-transition.
            peekVoiceStageContent(geometry: geometry, livePresentation: state.liveNotchPresentation)
        }
    }

    private func submitInlinePlanAdjustment() {
        let adjusted = state.planPreviewState.adjustText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !adjusted.isEmpty else { return }
        onSubmitAdjustedPlan(adjusted)
    }

    // MARK: - 4. Expanded Apple-Intelligence Glass Chat Panel + Activation Beam

    @ViewBuilder
    private func expandedChatContent(
        geometry: NotchGeometry,
        livePresentation: BibNotchLiveStage.Presentation
    ) -> some View {
        VStack(spacing: 0) {
            if geometry.hasCameraCutout {
                cameraFlankingHeader(geometry: geometry, showCollapseButton: true)
            } else {
                expandedEdgeHeader(geometry: geometry)
            }

            // Quick status, edge-dock switcher, and controls strip.
            expandedActionStrip(geometry: geometry, livePresentation: livePresentation)
                .padding(.horizontal, geometry.edge.isVertical ? 12 : (geometry.earCurlRadius + 12))
                .padding(.top, geometry.hasCameraCutout ? 4 : 2)
                .padding(.bottom, 8)

            // Inline Apple-Intelligence "Ask Bib..." glass composer right inside the notch.
            expandedInlineComposer
                .padding(.horizontal, geometry.edge.isVertical ? 12 : (geometry.earCurlRadius + 12))
                .padding(.bottom, 8)

            // Live local reply card when Bib has answered.
            if let answer = state.commandAnswer {
                expandedAnswerCard(answer)
                    .padding(.horizontal, geometry.edge.isVertical ? 12 : (geometry.earCurlRadius + 12))
                    .padding(.bottom, 8)
            }

            // Shared Buddy surface (live WKWebView or native Apple Glass fallback).
            BuddyContentSurfaceView(
                state: state,
                bridge: bridge,
                onToggleVoiceOutput: onToggleVoice,
                onTalkMicTapped: onTalkMicTapped,
                onToggleDemo: onToggleDemo,
                onOpenFullHUD: onOpenFullHUD
            )
            .padding(.horizontal, geometry.edge.isVertical ? 10 : (geometry.earCurlRadius + 8))
            .padding(.bottom, 10)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    private func expandedEdgeHeader(geometry: NotchGeometry) -> some View {
        HStack(spacing: 8) {
            miniBibGhost(size: 18, animate: true)

            Text("Bib")
                .font(.system(size: 12.5, weight: .semibold, design: .rounded))
                .foregroundStyle(.white)

            Circle()
                .fill(connectionDotColor)
                .frame(width: 6.5, height: 6.5)

            Text("\(state.activeModelTier) · \(shortConnectionLabel)")
                .font(.system(size: 10.5, weight: .medium, design: .rounded))
                .foregroundStyle(.white.opacity(0.68))

            if let latency = state.latencyMs {
                Text("· \(latency) ms")
                    .font(.system(size: 10.5, weight: .medium, design: .monospaced))
                    .monospacedDigit()
                    .foregroundStyle(activeAccentColor)
            }

            Spacer()

            // Quick 4-edge dock switcher pills.
            HStack(spacing: 3) {
                ForEach(NotchEdge.allCases) { edge in
                    Button {
                        onSelectEdge(edge)
                    } label: {
                        Image(systemName: edgeSymbol(for: edge))
                            .font(.system(size: 9.5, weight: .semibold))
                            .foregroundStyle(geometry.edge == edge ? .white : .white.opacity(0.50))
                            .frame(width: 20, height: 20)
                            .background(
                                Circle()
                                    .fill(geometry.edge == edge ? BeamPalette.forMode(.active).primary.opacity(0.45) : .white.opacity(0.08))
                            )
                    }
                    .buttonStyle(.plain)
                    .help("Dock Bib on \(edge.title) Edge")
                }
            }

            NotchIconButton(
                systemName: "xmark",
                tint: nil,
                helpText: "Collapse Bib Notch (Esc)",
                action: onCollapse
            )
        }
        .padding(.horizontal, 14)
        .padding(.top, 10)
        .padding(.bottom, 6)
    }

    private func cameraFlankingHeader(geometry: NotchGeometry, showCollapseButton: Bool) -> some View {
        HStack(spacing: 0) {
            // Left of physical MacBook camera housing.
            HStack(spacing: 6) {
                Circle()
                    .fill(connectionDotColor)
                    .frame(width: 6.5, height: 6.5)

                Text(geometry.kind == .simulated ? "Bib · Preview" : "Bib · \(state.activeModelTier)")
                    .font(.system(size: 11, weight: .semibold, design: .rounded))
                    .foregroundStyle(.white.opacity(0.90))
                    .lineLimit(1)
            }
            .frame(maxWidth: .infinity, alignment: .leading)

            // Camera clearance zone (pure black over real hardware cutout).
            ZStack {
                Color.clear
                if geometry.kind == .simulated {
                    simulatedCameraLens
                }
            }
            .frame(width: max(120, geometry.notchRect.width - 12))

            // Right of physical MacBook camera housing.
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

                if showCollapseButton {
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
        .padding(.horizontal, geometry.earCurlRadius + 14)
        .frame(height: geometry.cameraClearance)
    }

    private func expandedActionStrip(
        geometry: NotchGeometry,
        livePresentation: BibNotchLiveStage.Presentation
    ) -> some View {
        HStack(spacing: 6) {
            stageBadgePill(livePresentation: livePresentation)

            Spacer(minLength: 4)

            if geometry.hasCameraCutout {
                // Edge switcher for notched MacBooks too so you can drag/dock Bib to Left/Right/Bottom anytime.
                ForEach(NotchEdge.allCases) { edge in
                    Button {
                        onSelectEdge(edge)
                    } label: {
                        Image(systemName: edgeSymbol(for: edge))
                            .font(.system(size: 9, weight: .semibold))
                            .foregroundStyle(geometry.edge == edge ? .white : .white.opacity(0.48))
                            .frame(width: 20, height: 20)
                            .background(
                                Circle()
                                    .fill(geometry.edge == edge ? BeamPalette.forMode(.active).primary.opacity(0.42) : .white.opacity(0.08))
                            )
                    }
                    .buttonStyle(.plain)
                    .help("Dock Bib on \(edge.title) Edge")
                }
            }

            if let teach = state.teachSession, !teach.isCompleted {
                NotchIconButton(
                    systemName: "forward.frame.fill",
                    tint: BeamPalette.forMode(.active).primary,
                    helpText: "Next Teach Step",
                    action: onAdvanceTeachStep
                )
            }

            if state.hasActiveAnnotations || state.isVoiceSpeaking {
                NotchIconButton(
                    systemName: "xmark",
                    tint: BeamPalette.forMode(.alert).primary,
                    helpText: "Clear Voice / Drawings (Esc)",
                    action: onClearVoiceOrOverlay
                )
            }

            NotchIconButton(
                systemName: state.isVoiceEnabled ? "speaker.wave.2.fill" : "speaker.slash.fill",
                tint: state.isVoiceEnabled
                    ? Color(red: 0.19, green: 0.78, blue: 0.42)
                    : Color(red: 0.92, green: 0.28, blue: 0.28),
                helpText: state.isVoiceEnabled ? "Mute Voice (⌥⌘V)" : "Unmute Voice (⌥⌘V)",
                action: onToggleVoice
            )

            NotchIconButton(
                systemName: state.isSpicyMode ? "flame.fill" : "leaf.fill",
                tint: state.isSpicyMode ? Color(red: 1.0, green: 0.46, blue: 0.22) : Color(red: 0.22, green: 0.80, blue: 0.56),
                helpText: state.isSpicyMode ? "Bib Tone: Spicy (Click for Clean)" : "Bib Tone: Clean",
                action: onToggleSpicyMode
            )

            NotchIconButton(
                systemName: state.beamMode.isVisible ? "sparkles.rectangle.stack.fill" : "sparkles",
                tint: state.beamMode.isVisible ? activeAccentColor : nil,
                helpText: "Cycle Activation Beam Preview (⌥⌘D)",
                action: onToggleDemo
            )

            NotchIconButton(
                systemName: "macwindow",
                tint: nil,
                helpText: "Switch to Floating Window",
                action: onSwitchToFloating
            )
        }
    }

    private var expandedInlineComposer: some View {
        let aurora = BeamPalette.forMode(.active)
        return HStack(spacing: 8) {
            TextField(
                state.isVoiceListening ? "Listening..." : "Ask Bib anything locally...",
                text: $chatInputText
            )
            .textFieldStyle(.plain)
            .font(.system(size: 13, weight: .medium, design: .rounded))
            .foregroundStyle(.white)
            .focused($isChatInputFocused)
            .disabled(state.isCommandSubmitting)
            .onSubmit { submitExpandedChat() }
            .padding(.horizontal, 11)
            .padding(.vertical, 7.5)
            .background(
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .fill(.white.opacity(0.09))
                    .overlay(
                        RoundedRectangle(cornerRadius: 12, style: .continuous)
                            .strokeBorder(.white.opacity(0.14), lineWidth: 0.8)
                    )
            )

            NotchIconButton(
                systemName: state.isVoiceListening ? "waveform" : "mic.fill",
                tint: state.isVoiceListening
                    ? Color(red: 0.14, green: 0.78, blue: 1.0)
                    : Color(red: 0.30, green: 0.56, blue: 1.0),
                helpText: state.isVoiceListening ? "Stop Listening" : "Talk to Bib (Hold ⌥Space)",
                action: onTalkMicTapped
            )

            Button {
                submitExpandedChat()
            } label: {
                if state.isCommandSubmitting {
                    ProgressView()
                        .controlSize(.small)
                        .frame(width: 24, height: 24)
                } else {
                    Image(systemName: "arrow.up.circle.fill")
                        .font(.system(size: 22))
                        .foregroundStyle(
                            LinearGradient(
                                colors: [aurora.secondary, aurora.primary],
                                startPoint: .topLeading,
                                endPoint: .bottomTrailing
                            )
                        )
                }
            }
            .buttonStyle(.plain)
            .disabled(chatInputText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || state.isCommandSubmitting)
        }
    }

    private func submitExpandedChat() {
        let trimmed = chatInputText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, !state.isCommandSubmitting else { return }
        chatInputText = ""
        onSubmitChatPrompt(trimmed)
    }

    private func expandedAnswerCard(_ answer: CommandAnswer) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text(answer.action == "web_search" ? "Sealed Web Answer" : "Bib · Local Reply")
                    .font(.system(size: 10.5, weight: .bold, design: .rounded))
                    .foregroundStyle(BeamPalette.forMode(.done).highlight)
                Spacer()
                Button("Clear") {
                    state.commandAnswer = nil
                }
                .buttonStyle(.plain)
                .font(.system(size: 10, weight: .semibold, design: .rounded))
                .foregroundStyle(.white.opacity(0.65))
            }

            Text(answer.text)
                .font(.system(size: 12, weight: .medium, design: .rounded))
                .foregroundStyle(.white.opacity(0.92))
                .lineLimit(3)
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .fill(.white.opacity(0.07))
                .overlay(
                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                        .strokeBorder(BeamPalette.forMode(.done).secondary.opacity(0.35), lineWidth: 0.75)
                )
        )
    }

    // MARK: - Reusable Components & Tokens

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

    private func miniBibGhost(size: CGFloat, animate: Bool) -> some View {
        PlovGhostBuddyView(
            size: size + 2,
            posture: currentGhostPosture,
            tracksGlobalCursor: size >= 22 && state.notchState != .collapsed,
            animateContinuously: animate && (size >= 22 || state.beamMode.isVisible || state.isVoiceListening)
        )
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

    private func dragGripDots(vertical: Bool) -> some View {
        let dot = Circle()
            .fill(.white.opacity(0.30))
            .frame(width: 2.5, height: 2.5)
        return Group {
            if vertical {
                VStack(spacing: 3) {
                    HStack(spacing: 3) { dot; dot }
                    HStack(spacing: 3) { dot; dot }
                    HStack(spacing: 3) { dot; dot }
                }
            } else {
                HStack(spacing: 3) {
                    VStack(spacing: 3) { dot; dot }
                    VStack(spacing: 3) { dot; dot }
                    VStack(spacing: 3) { dot; dot }
                }
            }
        }
        .accessibilityHidden(true)
    }

    private func stageBadgePill(livePresentation: BibNotchLiveStage.Presentation) -> some View {
        let dotColor: Color = switch livePresentation.stage {
        case .listening: Color(red: 0.22, green: 0.88, blue: 0.98)
        case .thinking: BeamPalette.forMode(.active).primary
        case .speaking: Color(red: 1.0, green: 0.68, blue: 0.22)
        case .waitingForApproval:
            livePresentation.isUrgent
                ? BeamPalette.forMode(.alert).primary
                : BeamPalette.forMode(.base).primary
        case .idle: activeAccentColor
        }

        return HStack(spacing: 4) {
            Circle()
                .fill(dotColor)
                .frame(width: 5.5, height: 5.5)
            Text(livePresentation.badge)
                .font(.system(size: 10, weight: .semibold, design: .rounded))
                .foregroundStyle(.white.opacity(0.92))
                .lineLimit(1)
        }
        .padding(.horizontal, 7.5)
        .padding(.vertical, 2.5)
        .background(
            Capsule(style: .continuous)
                .fill(dotColor.opacity(0.20))
                .overlay(
                    Capsule(style: .continuous)
                        .strokeBorder(dotColor.opacity(0.45), lineWidth: 0.7)
                )
        )
    }

    private func edgeSymbol(for edge: NotchEdge) -> String {
        switch edge {
        case .top: "rectangle.topthird.inset.filled"
        case .right: "rectangle.rightthird.inset.filled"
        case .bottom: "rectangle.bottomthird.inset.filled"
        case .left: "rectangle.leftthird.inset.filled"
        }
    }

    private var activeAccentColor: Color {
        if state.beamMode.isVisible {
            return BeamPalette.forMode(state.beamMode).secondary
        }
        if state.isVoiceListening {
            return BeamPalette.forMode(.active).highlight
        }
        if state.isVoiceSpeaking {
            return BeamPalette.forMode(.base).secondary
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

    private func contentAlignment(for edge: NotchEdge) -> Alignment {
        switch edge {
        case .top: .top
        case .bottom: .bottom
        case .right: .trailing
        case .left: .leading
        }
    }

    private func innerCornerRadius(for dockState: NotchDockState, edge: NotchEdge) -> CGFloat {
        switch dockState {
        case .collapsed: edge.isVertical ? 12 : 12
        case .peek: 18
        case .planPreview: 22
        case .expanded: 22
        }
    }

    private func shadowColor(for dockState: NotchDockState, liveStage: BibNotchLiveStage) -> Color {
        if liveStage == .waitingForApproval {
            let color = (state.planPreviewState.plan?.isHighRisk == true)
                ? BeamPalette.forMode(.alert).primary
                : BeamPalette.forMode(.base).primary
            return color.opacity(0.42)
        }
        if state.beamMode.isVisible {
            return BeamPalette.forMode(state.beamMode).primary.opacity(dockState == .collapsed ? 0.32 : 0.42)
        }
        return .black.opacity(dockState == .collapsed ? 0.25 : 0.46)
    }

    private func shadowRadius(for dockState: NotchDockState) -> CGFloat {
        switch dockState {
        case .collapsed: state.beamMode.isVisible ? 8 : 4
        case .peek: 14
        case .planPreview: 22
        case .expanded: 24
        }
    }

    private func stateTransitionAnimation(for dockState: NotchDockState) -> Animation {
        let base: Animation = switch dockState {
        case .collapsed: CodenotchMotion.collapse
        case .peek, .planPreview, .expanded: CodenotchMotion.unfold
        }
        return CodenotchMotion.respectingReduceMotion(base, reduceMotion: reduceMotion)
    }

    private func contentTransition(edge: NotchEdge) -> AnyTransition {
        if reduceMotion {
            return .opacity
        }
        let anchor: UnitPoint = switch edge {
        case .top: .top
        case .bottom: .bottom
        case .right: .trailing
        case .left: .leading
        }
        return .opacity.combined(with: .scale(scale: 0.96, anchor: anchor))
    }
}

private struct NotchIconButton: View {
    let systemName: String
    let tint: Color?
    let helpText: String
    let action: @MainActor () -> Void

    var body: some View {
        Button(action: action) {
            Image(systemName: systemName)
                .font(.system(size: 10.5, weight: .semibold))
                .foregroundStyle(.white.opacity(0.92))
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

private struct NotchPillButtonStyle: ButtonStyle {
    let tint: Color

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 10.5, weight: .semibold, design: .rounded))
            .foregroundStyle(.white.opacity(0.95))
            .padding(.horizontal, 9)
            .padding(.vertical, 4)
            .background(
                Capsule(style: .continuous)
                    .fill(tint.opacity(configuration.isPressed ? 0.72 : 1.0))
                    .overlay(
                        Capsule(style: .continuous)
                            .strokeBorder(.white.opacity(0.22), lineWidth: 0.7)
                    )
            )
            .scaleEffect(configuration.isPressed ? 0.95 : 1.0)
            .animation(.easeOut(duration: 0.10), value: configuration.isPressed)
    }
}

private struct NotchPlanActionButtonStyle: ButtonStyle {
    let fill: Color
    let isPrimary: Bool
    var isGhost: Bool = false

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 12, weight: isPrimary ? .bold : .semibold, design: .rounded))
            .foregroundStyle(isGhost ? .white.opacity(0.70) : .white)
            .padding(.horizontal, isPrimary ? 15 : 12)
            .padding(.vertical, 6.5)
            .background(
                Capsule(style: .continuous)
                    .fill(
                        isGhost
                            ? Color.white.opacity(configuration.isPressed ? 0.10 : 0.04)
                            : fill.opacity(configuration.isPressed ? 0.76 : 0.92)
                    )
                    .overlay(
                        Capsule(style: .continuous)
                            .strokeBorder(
                                .white.opacity(isPrimary ? 0.28 : (isGhost ? 0.10 : 0.18)),
                                lineWidth: 0.8
                            )
                    )
            )
            .scaleEffect(configuration.isPressed && !reduceMotion ? 0.96 : 1.0)
            .animation(reduceMotion ? nil : .easeOut(duration: 0.10), value: configuration.isPressed)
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
