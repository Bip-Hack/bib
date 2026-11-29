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

    private var isSafetyFreeze: Bool {
        state.beamMode == .alert
            || state.activeSafetyHold != nil
            || state.pendingApproval?.requiresConfirmation == true
    }

    private var shouldRenderOverlay: Bool {
        isSafetyFreeze
            || state.beamMode.isVisible
            || state.isVoiceListening
            || state.lassoSession.isVisible
            || state.activeComparison != nil
            || state.drawingOverlay.isVisible
    }

    private var effectiveBeamMode: BeamMode {
        if isSafetyFreeze { return .alert }
        return state.beamMode.isVisible
            ? state.beamMode
            : ((state.isVoiceListening || state.lassoSession.isVisible || state.activeComparison != nil) ? .active : .idle)
    }

    private var flyingTargetLocalRect: CGRect? {
        if let teach = state.teachSession, !teach.isCompleted {
            let activeStepRect = teach.narratedStep?.rect ?? teach.currentStep?.rect
            if let rect = activeStepRect {
                return ScreenCoordinateMapper.cgRectToOverlayLocal(
                    rect.cgRect,
                    screenFrame: screenFrame,
                    primaryScreenHeight: primaryScreenHeight
                )
            }
        }
        return mappedTargetRect
    }

    private var flyingTriggerID: String {
        let rectPart = flyingTargetLocalRect.map {
            "\(Int($0.origin.x.rounded()))x\(Int($0.origin.y.rounded()))x\(Int($0.size.width.rounded()))x\(Int($0.size.height.rounded()))"
        } ?? "none"
        let beatPart = state.teachSession.map { "\($0.sessionId)-\($0.currentNarrationBeat)-\($0.activeStepIndex)" } ?? "single"
        return "\(state.flightNonce)-\(beatPart)-\(rectPart)"
    }

    /// While the glass panel shows a plain conversation, its activation glow and bottom-edge
    /// waveform carry the light; a lingering perimeter beam would compete with it. Real
    /// pointing targets, window beams and drawings still render.
    private var panelOwnsGlow: Bool {
        state.isGlassPanelOpen && state.targetRect == nil && state.windowRect == nil
            && !state.hasActiveAnnotations && !state.lassoSession.isVisible
    }

    /// The glass panel rect in this screen's local coordinates, when the panel is on it.
    private var localPanelRect: CGRect? {
        guard state.isGlassPanelOpen,
              let rect = state.panelSession.panelScreenRect,
              let local = ScreenCoordinateMapper.cgRectToOverlayLocal(
            rect,
            screenFrame: screenFrame,
            primaryScreenHeight: primaryScreenHeight
        ) else { return nil }
        let bounds = CGRect(origin: .zero, size: screenFrame.size)
        return bounds.contains(CGPoint(x: local.midX, y: local.midY)) ? local : nil
    }

    /// BIP's notch/dock body rect in this screen's local coordinates, when docked on this display.
    private var localNotchRect: CGRect? {
        guard state.dockMode == .notch && state.isBuddyVisible,
              let rect = state.notchScreenRect,
              let local = ScreenCoordinateMapper.cgRectToOverlayLocal(
            rect,
            screenFrame: screenFrame,
            primaryScreenHeight: primaryScreenHeight
        ) else { return nil }
        let bounds = CGRect(origin: .zero, size: screenFrame.size)
        return bounds.intersects(local) ? local : nil
    }

    private var isGlowHostScreen: Bool {
        localNotchRect != nil
            || localPanelRect != nil
            || (state.notchScreenRect == nil && isPrimaryScreen)
    }

    private var isThinkingForEdgeGlow: Bool {
        state.isCommandSubmitting
            || state.panelSession.isAwaitingAnswer
            || (state.buddyState == .working
                && !state.isVoiceSpeaking
                && !state.isNotchAnswerVisible
                && state.commandAnswer == nil
                && state.pendingApproval == nil
                && state.targetRect == nil
                && !state.hasActiveAnnotations)
    }

    private var hasAnswerOrPanelForEdgeGlow: Bool {
        state.isNotchAnswerVisible
            || state.commandAnswer != nil
            || state.panelSession.isStreamingBibTurn
            || state.isVoiceSpeaking
            || (state.isGlassPanelOpen && state.panelSession.hasTurns)
            || state.beamMode == .done
            || (state.pendingApproval != nil && !isSafetyFreeze)
            || (state.targetRect != nil && state.beamMode == .active)
    }

    var body: some View {
        ZStack(alignment: .topLeading) {
            Color.clear

            if isGlowHostScreen {
                BipScreenEdgeGlowView(
                    screenSize: screenFrame.size,
                    isEnabled: state.isScreenEdgeGlowEnabled,
                    isVoiceListening: state.isVoiceListening,
                    isLassoVisible: state.lassoSession.isVisible,
                    isThinking: isThinkingForEdgeGlow,
                    hasAnswerOrPanel: hasAnswerOrPanelForEdgeGlow,
                    isSafetyFreeze: isSafetyFreeze,
                    notchLocalRect: localNotchRect,
                    notchSilhouette: state.notchSilhouette,
                    panelLocalRect: localPanelRect,
                    edge: state.dockMode == .notch ? state.notchEdge : .top,
                    isFloatingFreely: state.dockMode == .notch && state.isNotchFloating,
                    theme: state.eyeTheme,
                    voiceLevel: state.voiceInputLevel
                )
            }

            if shouldRenderOverlay {
                // Red safety freeze keeps its own crimson perimeter lock, and explicit controlled-window
                // or Base-vs-BIP beams render on their window/screen frame.
                if isSafetyFreeze || (!panelOwnsGlow && (mappedWindowRect != nil || state.beamMode == .base)) {
                    perimeterOrWindowBeam
                        .mask { notchCutoutMask }
                        .transition(.opacity)
                }

                if !state.hasActiveAnnotations, let comparison = state.activeComparison {
                    CompareOverlayLayerView(
                        comparison: comparison,
                        scoreboard: state.compareScoreboard,
                        trainedAvailable: state.isTrainedModelAvailable,
                        screenFrame: screenFrame,
                        primaryScreenHeight: primaryScreenHeight,
                        topSafeInset: topSafeInset,
                        isPrimaryScreen: isPrimaryScreen,
                        hudTop: compareHUDTop
                    )
                    .transition(.opacity)
                } else if !state.hasActiveAnnotations, let targetLocalRect = mappedTargetRect {
                    let targetKey = "\(Int(targetLocalRect.origin.x.rounded()))-\(Int(targetLocalRect.origin.y.rounded()))-\(Int(targetLocalRect.width.rounded()))-\(Int(targetLocalRect.height.rounded()))"
                    TargetAXHighlightView(
                        rect: targetLocalRect,
                        screenSize: screenFrame.size,
                        topSafeInset: topSafeInset,
                        mode: effectiveBeamMode,
                        label: state.actionLabel,
                        speech: state.speech,
                        delivery: state.lastDelivery,
                        preferCaptionBelow: state.lassoSession.isVisible
                    )
                    .id(targetKey)
                    .transition(
                        reduceMotion
                            ? .opacity
                            : .opacity.combined(with: .scale(scale: 0.96))
                    )
                }

                if !state.hasActiveAnnotations && !state.lassoSession.isVisible && state.activeComparison == nil
                    && isPrimaryScreen && !state.isGlassPanelOpen
                    && !(state.dockMode == .notch && state.isBuddyVisible) {
                    stageStatusPill
                        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
                        .padding(.top, max(38, topSafeInset + 10))
                        .transition(
                            reduceMotion
                                ? .opacity
                                : .opacity.combined(with: .scale(scale: 0.96, anchor: .top))
                        )
                }
            } else if isPrimaryScreen && state.isCompareModeEnabled && state.compareScoreboard.rounds > 0 && !state.hasActiveAnnotations {
                CompareScoreboardHUDView(
                    comparison: nil,
                    scoreboard: state.compareScoreboard,
                    trainedAvailable: state.isTrainedModelAvailable
                )
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
                .padding(.top, compareHUDTop)
                .transition(.opacity)
            }

            if state.hasActiveAnnotations {
                TeachOverlayLayerView(
                    annotations: state.activeAnnotations,
                    screenFrame: screenFrame,
                    primaryScreenHeight: primaryScreenHeight,
                    topSafeInset: topSafeInset,
                    isPrimaryScreen: isPrimaryScreen,
                    activeNarrationBeat: state.teachSession?.currentNarrationBeat,
                    isVoiceSpeaking: state.isVoiceSpeaking
                )
                .transition(.opacity)

                if isPrimaryScreen, let session = state.teachSession {
                    TeachProgressBannerView(
                        session: session,
                        isVoiceSpeaking: state.isVoiceSpeaking
                    )
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
                    .padding(.top, max(44, topSafeInset + 14))
                    .transition(
                        reduceMotion
                            ? .opacity
                            : .opacity.combined(with: .scale(scale: 0.96, anchor: .top))
                    )
                }
            }

            // Rank #1: Flying BIP cursor buddy along quadratic Bezier arc + Boreal Aurora glow trail,
            // seamlessly shared across single-target pointing, lasso match, and progressive Teach Mode.
            if let flightTarget = flyingTargetLocalRect,
               (state.beamMode.isVisible || state.hasActiveAnnotations) {
                FlyingCursorBuddyView(
                    targetLocalRect: flightTarget,
                    screenFrame: screenFrame,
                    primaryScreenHeight: primaryScreenHeight,
                    topSafeInset: topSafeInset,
                    mode: effectiveBeamMode,
                    isVoiceSpeaking: state.isVoiceSpeaking,
                    isTeachMode: state.hasActiveAnnotations,
                    flightTriggerID: flyingTriggerID
                )
                .transition(.opacity)
            }

            // Rank #4: User-to-AI Spatial Lasso luminous ink layer (hold ⌃⌥ or ⌥Space and circle).
            if state.lassoSession.isVisible {
                LassoOverlayView(
                    session: state.lassoSession,
                    screenFrame: screenFrame,
                    primaryScreenHeight: primaryScreenHeight,
                    topSafeInset: topSafeInset,
                    liveTranscript: state.liveTranscript
                )
                .transition(.opacity)
            }

            if isPrimaryScreen && state.drawingOverlay.isVisible && !state.isGlassPanelOpen {
                DrawingOverlayCardView(drawingState: state.drawingOverlay)
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topTrailing)
                    .padding(.top, max(54, topSafeInset + 22))
                    .padding(.trailing, 24)
                    .transition(.opacity.combined(with: .scale(scale: 0.96, anchor: .topTrailing)))
            }
        }
        .frame(width: screenFrame.width, height: screenFrame.height)
        .environment(\.bipEyeTheme, state.eyeTheme)
        .animation(reduceMotion ? PlovMotion.reducedFade : PlovMotion.glassSettle, value: state.beamMode)
        .animation(reduceMotion ? PlovMotion.reducedFade : PlovMotion.glassSettle, value: state.isVoiceListening)
        .animation(reduceMotion ? PlovMotion.reducedFade : PlovMotion.glassSettle, value: state.teachSession?.activeStepIndex)
        .animation(reduceMotion ? PlovMotion.reducedFade : PlovMotion.glassSettle, value: state.teachSession?.revealedBeatCount)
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

    /// Top of the Base vs BIP pill: under the notch and every card docked to it, and under a
    /// glass panel hanging from it, so the score never lands on top of an answer.
    private var compareHUDTop: CGFloat {
        let gap: CGFloat = 10
        let centerBand = CGRect(x: screenFrame.width / 2 - 240, y: 0, width: 480, height: 160)
        var top = max(44, topSafeInset + 14)
        let occupied = state.notchOccupiedScreenRect.flatMap {
            ScreenCoordinateMapper.cgRectToOverlayLocal($0, screenFrame: screenFrame, primaryScreenHeight: primaryScreenHeight)
        }
        for rect in [occupied, localPanelRect].compactMap({ $0 }) where rect.intersects(centerBand) {
            top = max(top, rect.maxY + gap)
        }
        return top
    }

    /// The whole screen except BIP's docked body. This window sits above the notch, so
    /// perimeter light would otherwise paint a line across the black band that the
    /// camera housing next to it can never show.
    @ViewBuilder
    private var notchCutoutMask: some View {
        if let rect = localNotchRect, let silhouette = state.notchSilhouette, !state.isNotchFloating {
            ZStack(alignment: .topLeading) {
                Rectangle()
                silhouette.shape
                    .frame(width: rect.width, height: rect.height)
                    .offset(x: rect.minX, y: rect.minY)
                    .blendMode(.destinationOut)
            }
            .compositingGroup()
        } else {
            Rectangle()
        }
    }

    @ViewBuilder
    private var perimeterOrWindowBeam: some View {
        let resolvedMode: BeamMode = isSafetyFreeze ? .alert : state.beamMode
        let listeningOnly = state.isVoiceListening && !resolvedMode.isVisible
        if let windowRect = mappedWindowRect {
            BorderBeamView(
                mode: resolvedMode,
                cornerRadius: 16,
                strokeWidth: 2.6,
                glowWidth: 10,
                glowBlur: 14,
                inwardWashOpacity: resolvedMode == .alert ? 0.30 : 0.22,
                isAmbientListening: listeningOnly
            )
            .frame(width: windowRect.width, height: windowRect.height)
            .position(x: windowRect.midX, y: windowRect.midY)
        } else if state.windowRect == nil && (isPrimaryScreen || mappedTargetRect != nil || isGlowHostScreen) {
            BorderBeamView(
                mode: resolvedMode,
                cornerRadius: 20,
                strokeWidth: listeningOnly ? 2.2 : 2.8,
                glowWidth: listeningOnly ? 9 : 12,
                glowBlur: listeningOnly ? 14 : 16,
                inwardWashOpacity: resolvedMode == .alert ? 0.32 : (listeningOnly ? 0.16 : 0.20),
                isAmbientListening: listeningOnly
            )
            .padding(3)
        }
    }

    private var stageStatusPill: some View {
        let palette = BeamPalette.forMode(effectiveBeamMode)
        let titleText = state.beamMode.isVisible ? state.beamMode.label : "BIP Listening"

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
    let topSafeInset: CGFloat
    let mode: BeamMode
    let label: String?
    let speech: String?
    let delivery: String?
    var preferCaptionBelow: Bool = false

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var captionRevealed = false

    var body: some View {
        let palette = BeamPalette.forMode(mode)
        let expanded = rect.insetBy(dx: -5, dy: -5)
        let showCaptionAbove = !preferCaptionBelow && expanded.minY > max(108, topSafeInset + 72)
        let captionY = showCaptionAbove
            ? max(topSafeInset + 36, expanded.minY - 32)
            : min(screenSize.height - 34, expanded.maxY + (preferCaptionBelow ? 56 : 36))
        let captionX = min(max(expanded.midX, 210), max(210, screenSize.width - 210))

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
