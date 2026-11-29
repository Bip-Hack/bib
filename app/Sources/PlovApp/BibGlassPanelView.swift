import AppKit
import Observation
import PlovCore
import SwiftUI

/// Visibility of the glass panel, owned by whoever hosts it (the floating panel controller
/// today, the notch tomorrow). Changing `isVisible` inside `withAnimation` materializes or
/// dematerializes the panel; the change is interruptible at any frame.
@MainActor
@Observable
final class BibPanelPresentation {
    var isVisible: Bool = false
    /// Bumped to ask the input field to take focus (type-to-Bib).
    var focusRequest: Int = 0
    /// Text in the type-to-Bib field (owned here so the host can prefill or clear it).
    var draft: String = ""
    /// The panel hangs from the notch (top edge): no gap, concave top corners, no second eyes.
    var isAttachedToNotch: Bool = false
    /// The notch is on screen and already shows BIP's eyes, so the panel never draws a second pair.
    var notchCarriesEyes: Bool = false
}

/// Actions the panel can trigger. The host wires these to the engine.
struct BibGlassPanelActions {
    var close: @MainActor () -> Void
    var submit: @MainActor (String) -> Void
    var approve: @MainActor () -> Void
    var declineApproval: @MainActor () -> Void
    var toggleMute: @MainActor () -> Void
    var toggleCompare: @MainActor () -> Void
    var tapMic: @MainActor () -> Void
    var panelFrameChanged: @MainActor (CGRect) -> Void
    /// Takes away what BIP is showing on screen or saying (the notch's Clear, moved inside).
    var clear: @MainActor () -> Void = {}
}

/// Motion tokens for the glass panel, measured from the Apple Intelligence reference and tuned
/// to stay critically damped for anything the user reads.
enum BibPanelMotion {
    /// Panel materialization (open). Slight life without overshooting text.
    static let open: Animation = .spring(response: 0.42, dampingFraction: 0.86)
    /// Dismiss along the same path, quicker.
    static let close: Animation = .spring(response: 0.28, dampingFraction: 1.0)
    /// Height / width morphs as content arrives or the panel expands.
    static let morph: Animation = .spring(response: 0.44, dampingFraction: 0.92)
    /// Small controls (press, hover, swap).
    static let control: Animation = .spring(response: 0.24, dampingFraction: 0.82)
    static let reduced: Animation = .easeOut(duration: 0.18)
}

/// BIP's answer panel in the BIP language: one liquid black body (the same black as the notch)
/// with a hairline rim, BIP's lidded eyes as the one light, the question as an ink bubble, the
/// answer as large porcelain text, a quiet source line, and an eye-colored waveform along the
/// bottom edge while BIP listens, thinks or speaks. Before the first question it is a compact
/// "Ask BIP" pill that morphs into the conversation panel in place.
///
/// Reusable: the view fills its container and hangs the panel from the top center, so any
/// transparent host (floating panel, notch expansion) can embed it.
struct BibGlassPanelView: View {
    let state: PlovAppState
    let session: BibPanelSession
    let presentation: BibPanelPresentation
    let metrics: BibGlassPanelMetrics
    let visibleScreenHeight: CGFloat
    let actions: BibGlassPanelActions

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    /// Offscreen snapshots: AppKit-backed scroll views and text fields cannot render there.
    @Environment(\.bipSnapshotTime) private var snapshotTime
    @State private var contentHeight: CGFloat = 0
    @FocusState private var isInputFocused: Bool

    var body: some View {
        let width = isBarMode ? metrics.compactWidth : metrics.width(isExpanded: session.isExpanded)
        let height = isBarMode ? metrics.barHeight : panelHeight
        let radius = isBarMode ? metrics.barHeight / 2 : metrics.cornerRadius
        let visible = presentation.isVisible

        panelBody(radius: radius)
            .frame(width: width, height: snapshotTime == nil || isBarMode ? height : nil)
            .frame(minHeight: snapshotTime != nil && !isBarMode ? metrics.minConversationHeight : nil)
            .fixedSize(horizontal: false, vertical: snapshotTime != nil && !isBarMode)
            .animation(reduceMotion ? BibPanelMotion.reduced : BibPanelMotion.morph, value: height)
            .animation(reduceMotion ? BibPanelMotion.reduced : BibPanelMotion.morph, value: width)
            .animation(reduceMotion ? BibPanelMotion.reduced : BibPanelMotion.morph, value: isBarMode)
            .onGeometryChange(for: CGRect.self, of: { $0.frame(in: .global) }) { frame in
                actions.panelFrameChanged(frame)
            }
            // Attached to the notch, the black flows down out of it (a growing reveal from the
            // top seam); floating, it materializes. Keep the open mask wide and tall enough so
            // neither tall answers nor the soft drop shadow are ever clipped into a rectangle.
            .mask(alignment: .top) {
                Rectangle()
                    .frame(
                        width: width + 220,
                        height: isAttached && !visible && !reduceMotion ? 18 : max(height + 420, 2200)
                    )
                    .offset(y: -80)
            }
            .scaleEffect(visible || reduceMotion || isAttached ? 1 : 0.92, anchor: .top)
            .offset(y: visible || reduceMotion || isAttached ? 0 : -10)
            .opacity(visible ? 1 : 0)
            .padding(.top, metrics.windowMargin)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
            .onChange(of: presentation.focusRequest) { _, _ in
                isInputFocused = true
            }
            .onAppear {
                isInputFocused = true
            }
            .environment(\.bipEyeTheme, state.eyeTheme)
    }

    // MARK: - Derived state

    private var phase: BibPanelPhase {
        BibPanelPhase.resolve(
            isListening: state.isVoiceListening,
            isAwaitingAnswer: session.isAwaitingAnswer,
            isSpeaking: state.isVoiceSpeaking,
            hasPendingApproval: state.pendingApproval != nil,
            hasError: session.lastTurnIsError,
            isRevealing: false,
            hasTurns: session.hasTurns
        )
    }

    /// Before anything is asked the panel is a slim type-to-Bib bar.
    private var isBarMode: Bool {
        !session.hasTurns && !session.isAwaitingAnswer && !state.isVoiceListening && !state.drawingOverlay.isVisible
    }

    private var showsFollowUpBar: Bool {
        session.isKeyboardActive && state.pendingApproval == nil
    }

    private var currentFooterHeight: CGFloat {
        metrics.effectiveFooterHeight(
            showsFollowUpBar: showsFollowUpBar,
            showsWaveform: phase.showsWaveform
        )
    }

    private var isContentOverflowing: Bool {
        let chrome = metrics.headerHeight + currentFooterHeight
        return contentHeight + chrome > metrics.maxHeight(isExpanded: session.isExpanded, visibleScreenHeight: visibleScreenHeight)
    }

    private var panelHeight: CGFloat {
        metrics.conversationHeight(
            contentHeight: contentHeight,
            isExpanded: session.isExpanded,
            visibleScreenHeight: visibleScreenHeight,
            extraChrome: currentFooterHeight - metrics.footerHeight
        )
    }

    /// BIP's eyes for the current phase (eye vocabulary from `design/BIP_DESIGN.md`).
    private var eyeMood: BipMood {
        switch phase {
        case .ready: .idle
        case .answering: state.isSpicyMode ? .smug : .idle
        case .listening: .listening
        case .thinking: .thinking
        case .speaking: .speaking
        case .approval: isDangerApproval ? .danger : .approval
        case .error: .sleeping
        }
    }

    /// A risky step held for confirmation: crimson rim, red bars, nothing moves.
    private var isDangerApproval: Bool {
        state.pendingApproval?.requiresConfirmation == true
    }

    // MARK: - Panel shell

    private var isAttached: Bool { presentation.isAttachedToNotch }
    private var hidesEyes: Bool { presentation.notchCarriesEyes }

    private var adaptiveGlassParams: BipAdaptiveGlassParameters {
        BipAdaptiveGlassParameters.resolve(
            backdropLuminance: state.backdropLuminance,
            isWeldedToBezel: isAttached,
            reduceTransparency: reduceTransparency
        )
    }

    @ViewBuilder
    private func panelBody(radius: CGFloat) -> some View {
        let shape = BipPanelShape(cornerRadius: radius, ear: 0, flatTop: isAttached)
        ZStack {
            BipNotchToGlassBackground(
                edge: .top,
                isWeldedToBezel: isAttached,
                solidNotchFraction: isAttached ? 0.08 : 0.0,
                backdropLuminance: state.backdropLuminance,
                backdropTint: state.backdropTint,
                reduceTransparency: reduceTransparency,
                blurInsets: EdgeInsets(top: isAttached ? 16 : 0, leading: 0, bottom: 0, trailing: 0),
                cornerRadius: radius
            )

            if isBarMode {
                typeBar
                    .transition(.opacity)
            } else {
                conversation
                    .transition(.opacity)
            }
        }
        .clipShape(shape)
        .overlay(
            BipIridescentRim(
                shape: shape,
                weldedEdge: isAttached ? .top : nil,
                isFlowing: phase.showsWaveform || session.isStreamingBibTurn,
                isDanger: isDangerApproval,
                lineWidth: 1.25,
                innerGlowWidth: 6.5
            )
        )
        .compositingGroup()
        .shadow(color: .black.opacity(0.32), radius: 26, y: 12)
        .shadow(color: .black.opacity(0.18), radius: 3, y: 1)
        .animation(reduceMotion ? BibPanelMotion.reduced : .easeInOut(duration: 0.35), value: phase.showsWaveform)
    }

    // MARK: - Type-to-Bib bar

    private var typeBar: some View {
        HStack(spacing: 12) {
            if hidesEyes {
                // The notch carries BIP's eyes; the bar's own mic button sits on the right.
                Color.clear.frame(width: 10, height: 1)
            } else {
                Button(action: actions.tapMic) {
                    BibPanelAvatar(mood: eyeMood, size: 30, reduceMotion: reduceMotion)
                }
                .buttonStyle(.plain)
                .help("Talk to BIP (or hold ⌥Space)")
            }

            inputField(placeholder: state.isTeachModeEnabled ? "Ask BIP how to do something" : "Ask BIP", fontSize: 18)

            compareToggle

            teachToggle

            micOrSendButton(diameter: 36)

            // Escape closes the bar.
            Button("", action: actions.close)
                .keyboardShortcut(.cancelAction)
                .frame(width: 0, height: 0)
                .opacity(0)
        }
        .padding(.leading, 6)
        .padding(.trailing, 11)
    }

    /// Base vs Bib compare mode (⌥⌘C): the next answer races both models.
    private var compareToggle: some View {
        Button(action: actions.toggleCompare) {
            Image(systemName: "arrow.left.arrow.right")
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(state.isCompareModeEnabled ? state.eyeTheme.accent : BipInk.mute)
                .frame(width: 28, height: 28)
                .background(Circle().fill(state.isCompareModeEnabled ? state.eyeTheme.accent.opacity(0.14) : Color.clear))
                .contentShape(Circle())
        }
        .buttonStyle(BipPressStyle())
        .help(state.isCompareModeEnabled ? "Compare mode on: Base vs BIP (⌥⌘C)" : "Compare Base vs BIP (⌥⌘C)")
    }

    private var teachToggle: some View {
        Button {
            state.isTeachModeEnabled.toggle()
        } label: {
            Image(systemName: state.isTeachModeEnabled ? "pencil.and.outline" : "cursorarrow.rays")
                .font(.system(size: 13, weight: .semibold))
                .foregroundStyle(state.isTeachModeEnabled ? state.eyeTheme.accent : BipInk.mute)
                .frame(width: 28, height: 28)
                .background(Circle().fill(state.isTeachModeEnabled ? state.eyeTheme.accent.opacity(0.14) : Color.clear))
                .contentShape(Circle())
        }
        .buttonStyle(BipPressStyle())
        .help(state.isTeachModeEnabled ? "Teach mode: BIP draws steps on screen" : "Ask mode: BIP answers or points")
    }

    // MARK: - Conversation layout

    private var conversation: some View {
        VStack(spacing: 0) {
            header
                .frame(height: metrics.headerHeight)

            if snapshotTime != nil {
                conversationContent
                    .frame(minHeight: metrics.minConversationHeight - metrics.headerHeight - currentFooterHeight, alignment: .top)
            } else {
                ScrollView(.vertical) {
                    conversationContent
                        .onGeometryChange(for: CGFloat.self, of: { $0.size.height }) { height in
                            contentHeight = height
                        }
                }
                .scrollIndicators(.never)
                // Pin to the newest line only once the panel stops growing; while it can still
                // grow, a bottom anchor would make earlier lines bob up and down.
                .defaultScrollAnchor(isContentOverflowing ? .bottom : .top)
                .mask(
                    LinearGradient(
                        stops: [
                            .init(color: .clear, location: 0),
                            .init(color: .black, location: 0.05),
                            .init(color: .black, location: 0.93),
                            .init(color: .clear, location: 1)
                        ],
                        startPoint: .top,
                        endPoint: .bottom
                    )
                )
            }

            footer
                .frame(height: currentFooterHeight)
        }
    }

    private var header: some View {
        HStack(alignment: .top) {
            Button(action: actions.close) {
                Image(systemName: "xmark")
            }
            .buttonStyle(BibGlassCircleButtonStyle(diameter: metrics.controlDiameter))
            .keyboardShortcut(state.pendingApproval == nil ? .cancelAction : nil)
            .help("Close")

            Spacer(minLength: 0)

            if BibNotchScene.hasClearable(state: state) {
                // Clear lives inside the panel (never half over its edge).
                Button(action: actions.clear) {
                    HStack(spacing: 5) {
                        Image(systemName: "xmark")
                            .font(.system(size: 9, weight: .bold))
                        Text("Clear")
                            .font(.system(size: 12, weight: .semibold))
                    }
                    .foregroundStyle(BipInk.bone.opacity(0.9))
                    .padding(.horizontal, 12)
                    .frame(height: metrics.controlDiameter - 8)
                    .background(
                        Capsule(style: .continuous)
                            .fill(BipInk.ink2)
                            .overlay(Capsule(style: .continuous).strokeBorder(BipInk.line, lineWidth: 0.5))
                    )
                    .contentShape(Capsule())
                }
                .buttonStyle(BipPressStyle())
                .padding(.top, 4)
                .padding(.trailing, 8)
                .help("Clear what BIP is showing")
            }

            Button {
                withAnimation(reduceMotion ? BibPanelMotion.reduced : BibPanelMotion.morph) {
                    session.isExpanded.toggle()
                }
            } label: {
                Image(systemName: session.isExpanded
                    ? "arrow.down.right.and.arrow.up.left"
                    : "arrow.up.left.and.arrow.down.right")
            }
            .buttonStyle(BibGlassCircleButtonStyle(diameter: metrics.controlDiameter))
            .help(session.isExpanded ? "Shrink" : "Expand")
        }
        .overlay(alignment: .top) {
            // Keep BIP's Loaf avatar dead-center at the crown of the glass panel.
            Button(action: actions.tapMic) {
                BibPanelAvatar(mood: eyeMood, size: 38, reduceMotion: reduceMotion)
            }
            .buttonStyle(.plain)
            .help(state.isVoiceListening ? "Stop listening" : "Talk to BIP")
        }
        .padding(.horizontal, metrics.controlInset)
        .padding(.top, metrics.controlInset)
        .frame(maxHeight: .infinity, alignment: .top)
    }

    private var conversationContent: some View {
        // One snapshot of the turns: the row closures run later, after a close
        // can have reset `session.turns`, and indexing the live array crashed.
        let turns = session.turns
        return VStack(alignment: .leading, spacing: 0) {
            ForEach(Array(turns.enumerated()), id: \.element.id) { index, turn in
                turnView(turn, previous: index > 0 ? turns[index - 1] : nil)
            }

            if state.drawingOverlay.isVisible {
                DrawingOverlayCardView(drawingState: state.drawingOverlay, embeddedInPanel: true)
                    .padding(.top, 18)
                    .transition(.opacity.combined(with: .offset(y: 6)))
            }

            if session.isAwaitingAnswer && !state.drawingOverlay.isVisible {
                BibThinkingLabel(reduceMotion: reduceMotion)
                    .padding(.top, 26)
                    .transition(.opacity)
            }

            if let approval = state.pendingApproval {
                approvalActions(approval)
                    .padding(.top, 16)
                    .transition(.opacity.combined(with: .offset(y: 6)))
            }

            if showsSourceChip, let last = session.turns.last {
                BibAppearAfter(time: last.reveal.completionTime) {
                    sourceChip
                }
                .padding(.top, 18)
                .transition(.opacity)
            }
        }
        .padding(.horizontal, metrics.contentInsetX)
        .padding(.top, 6)
        .padding(.bottom, 14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .animation(reduceMotion ? BibPanelMotion.reduced : BibPanelMotion.morph, value: session.isAwaitingAnswer)
        .animation(reduceMotion ? BibPanelMotion.reduced : BibPanelMotion.morph, value: state.drawingOverlay.isVisible)
        .animation(reduceMotion ? BibPanelMotion.reduced : BibPanelMotion.morph, value: state.pendingApproval?.actionId)
    }

    @ViewBuilder
    private func turnView(_ turn: BibPanelTurn, previous: BibPanelTurn?) -> some View {
        switch turn.role {
        case .user:
            HStack(spacing: 0) {
                Spacer(minLength: 64)
                BibUserBubble(
                    text: turn.text,
                    isLive: turn.text.isEmpty && state.isVoiceListening && turn.id == session.turns.last?.id,
                    level: state.voiceInputLevel,
                    isSilent: state.isVoiceInputSilent,
                    micName: state.voiceInputDeviceName
                )
            }
            .padding(.top, previous == nil ? 4 : 30)
            .padding(.trailing, -6)
            .transition(.opacity.combined(with: .offset(y: 8)))

        case .bib:
            BibRevealingText(
                text: turn.text,
                reveal: turn.reveal,
                isError: turn.isError,
                fontSize: session.isExpanded ? 17.5 : 16.5,
                textShadowOpacity: adaptiveGlassParams.textShadowOpacity
            )
            .padding(.top, previous?.role == .user ? 34 : 14)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private var showsSourceChip: Bool {
        guard let last = session.turns.last, last.role == .bib, !last.isError else { return false }
        return !session.isStreamingBibTurn
            && !session.isAwaitingAnswer && !state.isVoiceListening && state.pendingApproval == nil
    }

    private var sourceChip: some View {
        let model = state.modelName.flatMap { $0.isEmpty ? nil : Self.shortModelName($0) } ?? "Qwen3.5-\(state.activeModelTier)"
        let isOnline = state.lastAnswerWasOnline
        let isOfflineFallback = !isOnline && state.lastCloudFallback
        let labelText: String = {
            if isOnline {
                if let custom = state.lastSourceLabel, !custom.isEmpty {
                    return custom
                }
                return "Online · \(model)"
            }
            if isOfflineFallback {
                return "On this Mac · \(model) · Offline fallback"
            }
            return "On this Mac · \(model)"
        }()
        let iconName = isOnline ? "cloud.fill" : (isOfflineFallback ? "wifi.slash" : "lock.fill")
        // BIP language: local answers stay quiet, online ones read brighter, an offline fallback is amber.
        let tintColor: Color = isOnline ? Color.white.opacity(0.95) : (isOfflineFallback ? BipInk.think : Color.white.opacity(0.82))
        let bgColor: Color = isOfflineFallback ? BipInk.think.opacity(0.16) : Color.black.opacity(0.30)

        return HStack(spacing: 6) {
            Image(systemName: iconName)
                .font(.system(size: 9, weight: .bold))
            Text(verbatim: labelText)
                .font(.system(size: 12))
                .lineLimit(1)
            if let latency = state.latencyMs {
                Text(verbatim: BibAnswerText.latencyLabel(milliseconds: latency))
                    .font(.system(size: 11.5, weight: .medium, design: .monospaced))
                    .foregroundStyle(Color.white.opacity(0.56))
            }
        }
        .foregroundStyle(tintColor)
        .padding(.horizontal, 11)
        .frame(height: 26)
        .background(
            Capsule(style: .continuous)
                .fill(bgColor)
                .overlay(Capsule(style: .continuous).strokeBorder(Color.white.opacity(0.15), lineWidth: 0.6))
        )
    }

    private static func shortModelName(_ raw: String) -> String {
        let base = raw.split(separator: "/").last.map(String.init) ?? raw
        let lower = base.lowercased()
        if lower.contains("distil") && lower.contains("2b") {
            return "BIP 2B · Distil"
        }
        if lower.contains("distil") && lower.contains("8b") {
            return "BIP 8B · Distil"
        }
        if lower.contains("distil") && lower.contains("4b") {
            return "BIP 4B · Distil"
        }
        if lower.contains("distil") && lower.contains("0.8b") {
            return "BIP 0.8B · Distil"
        }
        let stripped = base
            .replacingOccurrences(of: ".gguf", with: "")
            .replacingOccurrences(of: "-Q4_K_M", with: "")
        return stripped.count > 26 ? String(stripped.prefix(26)) : stripped
    }

    private func approvalActions(_ approval: PendingApproval) -> some View {
        HStack(spacing: 10) {
            Button(action: actions.declineApproval) {
                Text(approval.requiresConfirmation ? "Cancel" : "Nah")
                    .frame(minWidth: 64)
            }
            .buttonStyle(BibGlassCapsuleButtonStyle(isPrimary: false))
            .keyboardShortcut(.cancelAction)

            Button(action: actions.approve) {
                HStack(spacing: 6) {
                    if state.isApprovalExecuting {
                        ProgressView()
                            .controlSize(.mini)
                            .tint(approval.requiresConfirmation ? .white : .black)
                    }
                    Text(approval.requiresConfirmation ? "Confirm" : "Do it")
                }
                .frame(minWidth: 72)
            }
            .buttonStyle(BibGlassCapsuleButtonStyle(isPrimary: true, isDanger: approval.requiresConfirmation))
            .keyboardShortcut(.defaultAction)
            .disabled(state.isApprovalExecuting)

            Spacer(minLength: 0)
        }
    }

    // MARK: - Footer

    private var footer: some View {
        VStack(spacing: 6) {
            if showsFollowUpBar && phase.showsWaveform {
                waveformLane(height: 22)
                    .padding(.horizontal, metrics.controlDiameter + 10)
                    .transition(.opacity)
            }

            HStack(alignment: .center, spacing: 10) {
                Button(action: actions.toggleMute) {
                    Image(systemName: state.isVoiceEnabled ? "speaker.wave.2.fill" : "speaker.slash.fill")
                        .contentTransition(.symbolEffect(.replace))
                }
                .buttonStyle(BibGlassCircleButtonStyle(diameter: metrics.controlDiameter, isDimmed: !state.isVoiceEnabled))
                .help(state.isVoiceEnabled ? "Mute BIP's voice" : "Unmute BIP's voice")

                if showsFollowUpBar {
                    HStack(spacing: 6) {
                        inputField(placeholder: "Ask a follow-up", fontSize: 15)
                        micOrSendButton(diameter: 28)
                    }
                    .padding(.leading, 14)
                    .padding(.trailing, 4)
                    .frame(height: metrics.controlDiameter)
                    .background(
                        Capsule(style: .continuous)
                            .fill(Color(red: 0.08, green: 0.09, blue: 0.12).opacity(0.92))
                            .overlay(Capsule(style: .continuous).strokeBorder(Color.white.opacity(0.16), lineWidth: 0.7))
                    )
                    .transition(.opacity.combined(with: .scale(scale: 0.96, anchor: .trailing)))
                } else if phase.showsWaveform {
                    waveformLane(height: 28)
                        .padding(.horizontal, 4)
                        .transition(.opacity)
                } else {
                    Spacer(minLength: 0)
                }

                Button {
                    withAnimation(reduceMotion ? BibPanelMotion.reduced : BibPanelMotion.control) {
                        session.isKeyboardActive.toggle()
                    }
                    if session.isKeyboardActive {
                        presentation.focusRequest &+= 1
                    }
                } label: {
                    Image(systemName: "keyboard")
                }
                .buttonStyle(BibGlassCircleButtonStyle(diameter: metrics.controlDiameter, isActive: session.isKeyboardActive))
                .help(session.isKeyboardActive ? "Hide keyboard" : "Type to BIP")
            }
        }
        .padding(.horizontal, metrics.controlInset)
        .padding(.bottom, metrics.controlInset)
        .frame(maxHeight: .infinity, alignment: .bottom)
    }

    private func waveformLane(height: CGFloat) -> some View {
        BibEdgeWaveformView(phase: phase, reduceMotion: reduceMotion)
            .frame(height: height)
            .mask(
                LinearGradient(
                    stops: [
                        .init(color: .clear, location: 0.0),
                        .init(color: .black, location: 0.12),
                        .init(color: .black, location: 0.88),
                        .init(color: .clear, location: 1.0)
                    ],
                    startPoint: .leading,
                    endPoint: .trailing
                )
            )
    }

    // MARK: - Shared input

    @ViewBuilder
    private func inputField(placeholder: String, fontSize: CGFloat) -> some View {
        if snapshotTime != nil {
            Text(presentation.draft.isEmpty ? placeholder : presentation.draft)
                .font(.system(size: fontSize, weight: .regular))
                .tracking(-0.2)
                .foregroundStyle(presentation.draft.isEmpty ? BipInk.mute : BipInk.bone)
                .lineLimit(1)
                .frame(maxWidth: .infinity, alignment: .leading)
        } else {
            liveInputField(placeholder: placeholder, fontSize: fontSize)
        }
    }

    private func liveInputField(placeholder: String, fontSize: CGFloat) -> some View {
        TextField(
            "",
            text: Binding(get: { presentation.draft }, set: { presentation.draft = $0 }),
            prompt: Text(placeholder).foregroundStyle(BipInk.mute)
        )
        .textFieldStyle(.plain)
        .font(.system(size: fontSize, weight: .regular))
        .tracking(-0.2)
        .foregroundStyle(BipInk.bone)
        .tint(state.eyeTheme.accent)
        .focused($isInputFocused)
        .onSubmit(submitDraft)
    }

    private func micOrSendButton(diameter: CGFloat) -> some View {
        let hasDraft = !presentation.draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        return Button {
            if hasDraft {
                submitDraft()
            } else {
                actions.tapMic()
            }
        } label: {
            Image(systemName: hasDraft ? "arrow.up" : (state.isVoiceListening ? "waveform" : "mic"))
                .font(.system(size: diameter * 0.40, weight: .bold))
                .foregroundStyle(hasDraft ? state.eyeTheme.onAccent : (state.isVoiceListening ? state.eyeTheme.accent : BipInk.bone.opacity(0.85)))
                .frame(width: diameter, height: diameter)
                .background(Circle().fill(hasDraft ? state.eyeTheme.accent : BipInk.ink3))
                .contentShape(Circle())
                .contentTransition(.symbolEffect(.replace))
                .animation(BibPanelMotion.control, value: hasDraft)
        }
        .buttonStyle(.plain)
        .disabled(state.isCommandSubmitting)
        .help(hasDraft ? "Send" : "Talk to BIP")
    }

    private func submitDraft() {
        let prompt = presentation.draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !prompt.isEmpty, !state.isCommandSubmitting else { return }
        presentation.draft = ""
        actions.submit(prompt)
    }
}

// MARK: - Panel shape

/// The panel body: a continuous rounded rectangle, or, when it hangs from the notch, a flat top
/// whose corners flare outward (concave, like the notch's own) so notch and panel are one shape.
struct BipPanelShape: InsettableShape {
    var cornerRadius: CGFloat
    /// Concave flare at the top corners; 0 means an ordinary rounded rectangle.
    var ear: CGFloat = 0
    /// True when aligned flush under the top notch bridge (sharp top corners, rounded bottom).
    var flatTop: Bool = false
    var insetAmount: CGFloat = 0

    var animatableData: AnimatablePair<CGFloat, CGFloat> {
        get { AnimatablePair(cornerRadius, ear) }
        set {
            cornerRadius = newValue.first
            ear = newValue.second
        }
    }

    func path(in rect: CGRect) -> Path {
        let r = rect.insetBy(dx: insetAmount, dy: insetAmount)
        let corner = max(0, min(cornerRadius, r.width / 2, r.height / 2))
        if flatTop && ear <= 0.5 {
            return UnevenRoundedRectangle(
                topLeadingRadius: 0,
                bottomLeadingRadius: corner,
                bottomTrailingRadius: corner,
                topTrailingRadius: 0,
                style: .continuous
            ).path(in: r)
        }
        guard ear > 0.5 else {
            return RoundedRectangle(cornerRadius: corner, style: .continuous).path(in: r)
        }
        let flare = min(ear, r.height / 3)
        let handle = corner * 0.45
        var path = Path()
        path.move(to: CGPoint(x: r.minX - flare, y: r.minY))
        path.addLine(to: CGPoint(x: r.maxX + flare, y: r.minY))
        path.addCurve(
            to: CGPoint(x: r.maxX, y: r.minY + flare),
            control1: CGPoint(x: r.maxX + flare * 0.38, y: r.minY),
            control2: CGPoint(x: r.maxX, y: r.minY + flare * 0.62)
        )
        path.addLine(to: CGPoint(x: r.maxX, y: r.maxY - corner))
        path.addCurve(
            to: CGPoint(x: r.maxX - corner, y: r.maxY),
            control1: CGPoint(x: r.maxX, y: r.maxY - handle),
            control2: CGPoint(x: r.maxX - handle, y: r.maxY)
        )
        path.addLine(to: CGPoint(x: r.minX + corner, y: r.maxY))
        path.addCurve(
            to: CGPoint(x: r.minX, y: r.maxY - corner),
            control1: CGPoint(x: r.minX + handle, y: r.maxY),
            control2: CGPoint(x: r.minX, y: r.maxY - handle)
        )
        path.addLine(to: CGPoint(x: r.minX, y: r.minY + flare))
        path.addCurve(
            to: CGPoint(x: r.minX - flare, y: r.minY),
            control1: CGPoint(x: r.minX, y: r.minY + flare * 0.62),
            control2: CGPoint(x: r.minX - flare * 0.38, y: r.minY)
        )
        path.closeSubpath()
        return path
    }

    func inset(by amount: CGFloat) -> BipPanelShape {
        var shape = self
        shape.insetAmount += amount
        return shape
    }
}

// MARK: - Liquid black material

/// Kept for hosts that still want a behind-window blur; the BIP panel itself is solid black.
struct BibGlassMaterialView: NSViewRepresentable {
    func makeNSView(context: Context) -> NSVisualEffectView {
        let view = NSVisualEffectView()
        view.material = .hudWindow
        view.blendingMode = .behindWindow
        view.state = .active
        view.appearance = NSAppearance(named: .darkAqua)
        return view
    }

    func updateNSView(_ nsView: NSVisualEffectView, context: Context) {}
}

/// Frosted dark glass background for standalone settings and floating glass surfaces.
struct BibGlassBackground: View {
    var reduceTransparency: Bool = false

    var body: some View {
        BipNotchToGlassBackground(
            edge: .top,
            isWeldedToBezel: false,
            solidNotchFraction: 0,
            backdropLuminance: 0.25,
            reduceTransparency: reduceTransparency
        )
    }
}

/// Hairline light rim: a touch brighter at the top edge, almost gone at the bottom.
/// A held risky step turns it crimson and still.
struct BibGlassRim<S: InsettableShape>: View {
    let shape: S
    var isDanger: Bool = false
    /// Attached to the notch: no rim along the top seam, so notch and panel read as one shape.
    var fadesTop: Bool = false

    var body: some View {
        shape
            .strokeBorder(
                LinearGradient(
                    colors: isDanger
                        ? [BipInk.danger.opacity(fadesTop ? 0 : 0.9), BipInk.danger.opacity(0.75)]
                        : (fadesTop
                            ? [Color.white.opacity(0), Color.white.opacity(0.10)]
                            : [Color.white.opacity(0.15), Color.white.opacity(0.05)]),
                    startPoint: .top,
                    endPoint: .bottom
                ),
                lineWidth: isDanger ? 1 : 0.75
            )
            .allowsHitTesting(false)
    }
}

// MARK: - Controls

/// Quiet round control (close, expand, mute, keyboard): ink fill, hairline, porcelain glyph;
/// lit in BIP's eye color when active.
struct BibGlassCircleButtonStyle: ButtonStyle {
    var diameter: CGFloat = 36
    var isActive: Bool = false
    var isDimmed: Bool = false

    func makeBody(configuration: Configuration) -> some View {
        BibGlassCircleBody(
            label: configuration.label,
            diameter: diameter,
            isPressed: configuration.isPressed,
            isActive: isActive,
            isDimmed: isDimmed
        )
    }
}

private struct BibGlassCircleBody<Label: View>: View {
    let label: Label
    let diameter: CGFloat
    let isPressed: Bool
    let isActive: Bool
    let isDimmed: Bool

    @State private var isHovered = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.bipEyeTheme) private var theme

    var body: some View {
        label
            .font(.system(size: diameter * 0.36, weight: .semibold))
            .foregroundStyle(glyphColor)
            .frame(width: diameter, height: diameter)
            .background(
                Circle()
                    .fill(fillColor)
                    .overlay(Circle().strokeBorder(isActive ? theme.accent.opacity(0.45) : BipInk.line, lineWidth: 0.5))
            )
            .contentShape(Circle())
            .scaleEffect(isPressed && !reduceMotion ? 0.92 : 1)
            .animation(BipMotion.micro, value: isPressed)
            .animation(.easeOut(duration: 0.15), value: isHovered)
            .onHover { isHovered = $0 }
    }

    private var glyphColor: Color {
        if isActive { return theme.accent }
        if isDimmed { return Color.white.opacity(0.55) }
        return Color.white.opacity(isHovered ? 0.98 : 0.88)
    }

    private var fillColor: Color {
        if isActive { return theme.accent.opacity(0.20) }
        if isPressed { return Color.white.opacity(0.22) }
        return Color.white.opacity(isHovered ? 0.16 : 0.11)
    }
}

/// Capsule action button for approvals: primary is the one light (eye color, dark text),
/// a confirmed risky step is crimson, secondary is quiet ink.
struct BibGlassCapsuleButtonStyle: ButtonStyle {
    var isPrimary: Bool
    var isDanger: Bool = false

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .modifier(BibCapsuleLook(isPrimary: isPrimary, isDanger: isDanger, isPressed: configuration.isPressed))
    }
}

private struct BibCapsuleLook: ViewModifier {
    let isPrimary: Bool
    let isDanger: Bool
    let isPressed: Bool

    @Environment(\.bipEyeTheme) private var theme

    func body(content: Content) -> some View {
        content
            .font(.system(size: 14, weight: .semibold))
            .foregroundStyle(foreground)
            .padding(.horizontal, 16)
            .frame(height: 34)
            .background(
                Capsule(style: .continuous)
                    .fill(fill.opacity(isPressed ? 0.82 : 1))
                    .overlay(
                        Capsule(style: .continuous)
                            .strokeBorder(isPrimary ? Color.white.opacity(0.16) : BipInk.lineStrong, lineWidth: 0.5)
                    )
            )
            .scaleEffect(isPressed ? 0.96 : 1)
            .animation(BipMotion.micro, value: isPressed)
    }

    private var fill: Color {
        if !isPrimary { return BipInk.ink2 }
        return isDanger ? BipInk.danger : theme.accent
    }

    private var foreground: Color {
        if !isPrimary { return BipInk.bone.opacity(0.9) }
        return isDanger ? .white : theme.onAccent
    }
}

// MARK: - Avatar

/// BIP's Loaf avatar at the crown of the glass panel, cradled in a soft Apple-Intelligence-style
/// iridescent aura orb that swells gently with the live microphone level while listening.
struct BibPanelAvatar: View {
    let mood: BipMood
    let size: CGFloat
    let reduceMotion: Bool

    @Environment(\.bipEyeTheme) private var theme
    @Environment(\.bipSnapshotTime) private var snapshotTime

    var body: some View {
        ZStack {
            if mood == .danger {
                Circle()
                    .fill(
                        RadialGradient(
                            colors: [BipInk.danger.opacity(0.45), .clear],
                            center: .center,
                            startRadius: 2,
                            endRadius: size * 0.85
                        )
                    )
                    .frame(width: size * 1.65, height: size * 1.65)
            } else if !reduceMotion && snapshotTime == nil && mood.isActive {
                TimelineView(.animation(minimumInterval: 1.0 / 60.0)) { timeline in
                    let t = timeline.date.timeIntervalSinceReferenceDate
                    let mic = mood == .listening ? BibAudioLevelMeter.shared.level() : 0.15
                    iridescentOrb(time: t, boost: mic)
                }
            } else {
                iridescentOrb(time: snapshotTime ?? 1.4, boost: mood == .listening ? 0.35 : 0.08)
            }

            if mood == .listening && !reduceMotion && snapshotTime == nil {
                TimelineView(.animation(minimumInterval: 1.0 / 60.0)) { _ in
                    let mic = BibAudioLevelMeter.shared.level()
                    loafBuddy
                        .scaleEffect(1.0 + mic * 0.11)
                }
            } else {
                loafBuddy
            }
        }
        .frame(width: size * 1.25, height: size)
        .contentShape(Rectangle())
    }

    private func iridescentOrb(time: Double, boost: Double) -> some View {
        let spin = Angle.degrees((time * 42.0).truncatingRemainder(dividingBy: 360.0))
        let scale = 1.0 + boost * 0.22
        return ZStack {
            Circle()
                .fill(
                    AngularGradient(
                        gradient: Gradient(stops: BipIridescentPalette.stops(theme: theme, intensity: 0.85)),
                        center: .center,
                        angle: spin
                    )
                )
                .frame(width: size * 1.18 * scale, height: size * 1.18 * scale)
                .blur(radius: size * 0.26)
                .opacity(0.42 + boost * 0.28)

            Circle()
                .strokeBorder(
                    AngularGradient(
                        gradient: Gradient(stops: BipIridescentPalette.stops(theme: theme, intensity: 0.9)),
                        center: .center,
                        angle: spin
                    ),
                    lineWidth: 1.1
                )
                .frame(width: size * 1.04 * scale, height: size * 1.04 * scale)
                .opacity(0.48 + boost * 0.25)
        }
    }

    private var loafBuddy: some View {
        PlovGhostBuddyView(
            size: size,
            tracksGlobalCursor: false,
            animateContinuously: !reduceMotion,
            moodOverride: mood,
            levelProvider: mood == .listening ? { BibAudioLevelMeter.shared.level() } : nil
        )
        .clipShape(Circle())
    }
}

// MARK: - Conversation pieces

/// The question as a dark smoked-glass bubble with a small tail at the bottom right.
struct BibUserBubble: View {
    let text: String
    let isLive: Bool
    /// Live mic loudness, drawn as a meter beside "Listening…" so it's obvious BIP hears.
    var level: VoiceInputLevel? = nil
    /// No voice for a few seconds on an open mic.
    var isSilent: Bool = false
    var micName: String? = nil

    var body: some View {
        Group {
            if isLive && isSilent {
                VStack(alignment: .leading, spacing: 3) {
                    HStack(spacing: 7) {
                        Image(systemName: "mic.slash")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(BipInk.think)
                        Text("I can't hear you")
                            .foregroundStyle(Color.white.opacity(0.96))
                    }
                    Text(micName.map { "Listening on \($0). Check it's unmuted, or pick another mic in Settings > Voice." }
                         ?? "Check your mic is unmuted, or pick another one in Settings > Voice.")
                        .font(.system(size: 12))
                        .foregroundStyle(Color.white.opacity(0.58))
                }
                .accessibilityElement(children: .combine)
            } else if isLive {
                HStack(spacing: 8) {
                    if let level {
                        ListeningLevelBars(level: level, barCount: 5, barWidth: 2.4, spacing: 2, height: 14, color: .white.opacity(0.9))
                    }
                    Text("Listening…")
                        .foregroundStyle(Color.white.opacity(0.58))
                }
            } else {
                Text(text)
                    .foregroundStyle(Color.white.opacity(0.96))
            }
        }
        .font(.system(size: 15, weight: .medium))
        .lineSpacing(1.5)
        .multilineTextAlignment(.leading)
        .fixedSize(horizontal: false, vertical: true)
        .padding(.horizontal, 15)
        .padding(.vertical, 10)
        .background(
            BibBubbleShape()
                .fill(Color.black.opacity(0.38))
                .overlay(
                    BibBubbleShape()
                        .stroke(Color.white.opacity(0.14), lineWidth: 0.6)
                )
        )
        .contentTransition(.opacity)
        .animation(.easeOut(duration: 0.16), value: text)
        .animation(.easeOut(duration: 0.2), value: isSilent)
    }
}

/// Rounded rectangle with a short curled tail at the bottom-right corner.
struct BibBubbleShape: Shape {
    var radius: CGFloat = 17

    func path(in rect: CGRect) -> Path {
        let body = Path(roundedRect: rect, cornerRadius: radius, style: .continuous)
        var tail = Path()
        tail.move(to: CGPoint(x: rect.maxX - 26, y: rect.maxY - 8))
        tail.addQuadCurve(
            to: CGPoint(x: rect.maxX + 5, y: rect.maxY + 7),
            control: CGPoint(x: rect.maxX - 8, y: rect.maxY + 4)
        )
        tail.addQuadCurve(
            to: CGPoint(x: rect.maxX - 7, y: rect.maxY - 18),
            control: CGPoint(x: rect.maxX - 3, y: rect.maxY - 3)
        )
        tail.closeSubpath()
        return body.union(tail)
    }
}

/// Answer text on the glass. New words fade in on a calm cascade; once fully revealed it is a
/// plain `Text` again (identical layout, so nothing shifts when the cascade ends). Blank lines
/// become paragraph gaps of about half a line, like the reference.
struct BibRevealingText: View {
    let text: String
    let reveal: BibTextReveal
    let isError: Bool
    let fontSize: CGFloat
    var textShadowOpacity: Double = 0.28

    @State private var settledCompletion: TimeInterval = -.infinity
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    /// Paragraphs as token ranges into the reveal schedule.
    private struct Paragraph: Identifiable {
        let id: Int
        let tokens: [String]
        let firstTokenIndex: Int
    }

    private var paragraphs: [Paragraph] {
        var result: [Paragraph] = []
        var current: [String] = []
        var firstIndex = 0
        for (index, token) in BibTextReveal.tokens(of: text).enumerated() {
            if current.isEmpty { firstIndex = index }
            let breaksParagraph = token.contains("\n")
            current.append(breaksParagraph ? token.trimmingCharacters(in: .whitespacesAndNewlines) : token)
            if breaksParagraph {
                result.append(Paragraph(id: result.count, tokens: current, firstTokenIndex: firstIndex))
                current = []
            }
        }
        if !current.isEmpty {
            result.append(Paragraph(id: result.count, tokens: current, firstTokenIndex: firstIndex))
        }
        return result
    }

    var body: some View {
        let completion = reveal.completionTime
        let animating = !reduceMotion
            && settledCompletion != completion
            && ProcessInfo.processInfo.systemUptime < completion
        let blocks = paragraphs

        Group {
            if animating {
                TimelineView(.animation) { _ in
                    let now = ProcessInfo.processInfo.systemUptime
                    paragraphStack(blocks) { paragraph in
                        Text(attributed(paragraph, at: now))
                    }
                }
                .task(id: completion) {
                    let remaining = completion - ProcessInfo.processInfo.systemUptime
                    if remaining > 0 {
                        try? await Task.sleep(for: .seconds(remaining + 0.02))
                    }
                    guard !Task.isCancelled else { return }
                    settledCompletion = completion
                }
            } else {
                paragraphStack(blocks) { paragraph in
                    Text(paragraph.tokens.joined())
                        .foregroundStyle(textColor)
                }
            }
        }
        .textSelection(.enabled)
    }

    private func paragraphStack<Content: View>(
        _ blocks: [Paragraph],
        @ViewBuilder content: @escaping (Paragraph) -> Content
    ) -> some View {
        VStack(alignment: .leading, spacing: fontSize * 0.6) {
            ForEach(blocks) { paragraph in
                content(paragraph)
                    .font(.system(size: fontSize, weight: .regular))
                    .kerning(-0.2)
                    .lineSpacing(fontSize * 0.13)
                    .shadow(color: .black.opacity(textShadowOpacity), radius: 3, y: 1)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }

    private var textColor: Color {
        isError ? Color(bipHex: 0xFF8A93) : Color.white.opacity(0.97)
    }

    private func attributed(_ paragraph: Paragraph, at now: TimeInterval) -> AttributedString {
        var result = AttributedString()
        for (offset, token) in paragraph.tokens.enumerated() {
            var run = AttributedString(token)
            run.foregroundColor = textColor.opacity(reveal.opacity(forToken: paragraph.firstTokenIndex + offset, at: now))
            result.append(run)
        }
        return result
    }
}

/// "Thinking" label with a soft light sweep travelling across it.
struct BibThinkingLabel: View {
    let reduceMotion: Bool
    @Environment(\.bipEyeTheme) private var theme

    var body: some View {
        let label = Text("Thinking")
            .font(.system(size: 16.5, weight: .regular))
            .kerning(-0.15)
        if reduceMotion {
            label.foregroundStyle(BipInk.mute)
        } else {
            TimelineView(.animation) { context in
                let t = context.date.timeIntervalSinceReferenceDate
                let sweep = CGFloat((t * 0.75).truncatingRemainder(dividingBy: 1.0))
                label
                    .foregroundStyle(BipInk.faint)
                    .overlay(
                        LinearGradient(
                            stops: [
                                .init(color: .clear, location: max(0, sweep * 1.6 - 0.5)),
                                .init(color: theme.core, location: max(0.001, min(0.999, sweep * 1.6 - 0.3))),
                                .init(color: .clear, location: min(1, max(0.002, sweep * 1.6 - 0.1)))
                            ],
                            startPoint: .leading,
                            endPoint: .trailing
                        )
                        .mask(label)
                    )
            }
        }
    }
}

// MARK: - Bottom-edge waveform

/// Luminous waveform hugging the panel's bottom edge: a bright crest line with a soft glow
/// and a light wash fading upward. Listening follows the real microphone level; speaking
/// follows a syllable-rate envelope; thinking is a low shimmer.
struct BibEdgeWaveformView: View {
    let phase: BibPanelPhase
    let reduceMotion: Bool
    @Environment(\.bipEyeTheme) private var theme

    private let sampleCount = 72

    var body: some View {
        TimelineView(.animation(minimumInterval: nil, paused: reduceMotion)) { context in
            let time = context.date.timeIntervalSinceReferenceDate
            Canvas { canvas, size in
                draw(in: &canvas, size: size, time: time)
            }
        }
        .allowsHitTesting(false)
    }

    private var mode: BibWaveform.Mode {
        switch phase {
        case .listening: .listening
        case .speaking: .speaking
        default: .thinking
        }
    }

    private func energy(at time: TimeInterval) -> Double {
        switch mode {
        case .listening: BibAudioLevelMeter.shared.level()
        case .speaking: BibWaveform.speechEnvelope(at: time)
        case .thinking: 0.4
        }
    }

    private func draw(in canvas: inout GraphicsContext, size: CGSize, time: TimeInterval) {
        let heights = BibWaveform.samples(
            count: sampleCount,
            time: reduceMotion ? 0 : time,
            energy: reduceMotion ? 0.3 : energy(at: time),
            mode: mode
        )
        let verticalPad: CGFloat = min(4.5, size.height * 0.2)
        let maxRise = max(4, size.height - verticalPad * 2 - 2)
        let baseY = size.height - verticalPad
        let points: [CGPoint] = heights.enumerated().map { index, value in
            let x = size.width * CGFloat(index) / CGFloat(sampleCount - 1)
            return CGPoint(x: x, y: baseY - CGFloat(value) * maxRise)
        }

        var crest = Path()
        crest.move(to: points[0])
        for index in 1..<points.count {
            let previous = points[index - 1]
            let current = points[index]
            let mid = CGPoint(x: (previous.x + current.x) / 2, y: (previous.y + current.y) / 2)
            crest.addQuadCurve(to: mid, control: previous)
        }
        crest.addLine(to: points[points.count - 1])

        var fill = crest
        fill.addLine(to: CGPoint(x: size.width, y: baseY + 1))
        fill.addLine(to: CGPoint(x: 0, y: baseY + 1))
        fill.closeSubpath()

        // Iridescent prism gradient harmonized with BIP's eye theme.
        let tint = Gradient(colors: [
            Color(red: 0.42, green: 0.88, blue: 1.00).opacity(0.0),
            Color(red: 0.42, green: 0.88, blue: 1.00),
            Color(red: 0.56, green: 0.58, blue: 1.00),
            Color(red: 0.88, green: 0.56, blue: 1.00),
            theme.glow,
            Color(red: 0.50, green: 0.96, blue: 0.88),
            Color(red: 0.42, green: 0.88, blue: 1.00).opacity(0.0)
        ])
        let shift = CGFloat((time * 0.12).truncatingRemainder(dividingBy: 1.0)) * size.width * 0.35

        canvas.blendMode = .plusLighter

        // Prism light wash rising softly inside the waveform lane.
        canvas.fill(
            fill,
            with: .linearGradient(
                Gradient(colors: [Color(red: 0.62, green: 0.82, blue: 1.00).opacity(0.24), theme.glow.opacity(0.0)]),
                startPoint: CGPoint(x: 0, y: baseY + 1),
                endPoint: CGPoint(x: 0, y: baseY - maxRise)
            )
        )

        // Soft iridescent glow along the crest, sized to stay cleanly inside the lane.
        var glow = canvas
        glow.addFilter(.blur(radius: 3.5))
        glow.stroke(
            crest,
            with: .linearGradient(tint, startPoint: CGPoint(x: -shift, y: 0), endPoint: CGPoint(x: size.width + shift, y: 0)),
            style: StrokeStyle(lineWidth: 4.5, lineCap: .round, lineJoin: .round)
        )

        // Crisp bright pearl crest line.
        canvas.stroke(
            crest,
            with: .linearGradient(
                Gradient(colors: [.white.opacity(0), .white.opacity(0.94), .white.opacity(0)]),
                startPoint: .zero,
                endPoint: CGPoint(x: size.width, y: 0)
            ),
            style: StrokeStyle(lineWidth: 1.4, lineCap: .round, lineJoin: .round)
        )
    }
}

/// Fades its content in once a given uptime is reached (e.g. after an answer finished revealing).
struct BibAppearAfter<Content: View>: View {
    let time: TimeInterval
    @ViewBuilder let content: () -> Content
    @State private var isShown = false
    @Environment(\.bipSnapshotTime) private var snapshotTime

    var body: some View {
        content()
            .opacity(isShown || snapshotTime != nil ? 1 : 0)
            .task(id: time) {
                let delay = time - ProcessInfo.processInfo.systemUptime
                if delay > 0 {
                    try? await Task.sleep(for: .seconds(delay))
                }
                guard !Task.isCancelled else { return }
                withAnimation(.easeOut(duration: 0.3)) { isShown = true }
            }
    }
}
