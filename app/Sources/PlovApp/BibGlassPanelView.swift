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

/// Bib's Apple-Intelligence-style glass answer panel: a tall frosted panel with round glass
/// controls, the question as a dark bubble, the answer as large white text directly on the
/// glass, a source chip, and a luminous waveform along the bottom edge while Bib listens,
/// thinks or speaks. Before the first question it is a compact type-to-Bib bar and morphs
/// into the conversation panel in place.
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
    @State private var contentHeight: CGFloat = 0
    @FocusState private var isInputFocused: Bool

    var body: some View {
        let width = isBarMode ? metrics.compactWidth : metrics.width(isExpanded: session.isExpanded)
        let height = isBarMode ? metrics.barHeight : panelHeight
        let radius = isBarMode ? metrics.barHeight / 2 : metrics.cornerRadius
        let visible = presentation.isVisible

        panelBody(radius: radius)
            .frame(width: width, height: height)
            .animation(reduceMotion ? BibPanelMotion.reduced : BibPanelMotion.morph, value: height)
            .animation(reduceMotion ? BibPanelMotion.reduced : BibPanelMotion.morph, value: width)
            .animation(reduceMotion ? BibPanelMotion.reduced : BibPanelMotion.morph, value: isBarMode)
            .onGeometryChange(for: CGRect.self, of: { $0.frame(in: .global) }) { frame in
                actions.panelFrameChanged(frame)
            }
            .scaleEffect(visible || reduceMotion ? 1 : 0.92, anchor: .top)
            .offset(y: visible || reduceMotion ? 0 : -10)
            .opacity(visible ? 1 : 0)
            .padding(.top, metrics.windowMargin)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
            .onChange(of: presentation.focusRequest) { _, _ in
                isInputFocused = true
            }
            .onAppear {
                isInputFocused = true
            }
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
        !session.hasTurns && !session.isAwaitingAnswer && !state.isVoiceListening
    }

    private var isContentOverflowing: Bool {
        let chrome = metrics.headerHeight + metrics.footerHeight
        return contentHeight + chrome > metrics.maxHeight(isExpanded: session.isExpanded, visibleScreenHeight: visibleScreenHeight)
    }

    private var panelHeight: CGFloat {
        metrics.conversationHeight(
            contentHeight: contentHeight,
            isExpanded: session.isExpanded,
            visibleScreenHeight: visibleScreenHeight
        )
    }

    private var ghostPosture: PlovGhostPosture {
        switch phase {
        case .ready, .answering: .idle
        case .listening: .listening
        case .thinking: .thinking
        case .speaking: .speaking
        case .approval: .point
        case .error: .alert
        }
    }

    // MARK: - Panel shell

    @ViewBuilder
    private func panelBody(radius: CGFloat) -> some View {
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        ZStack {
            BibGlassBackground(reduceTransparency: reduceTransparency)

            if phase.showsWaveform && !isBarMode {
                BibEdgeWaveformView(phase: phase, reduceMotion: reduceMotion)
                    .frame(maxHeight: .infinity, alignment: .bottom)
                    .transition(.opacity)
            }

            if isBarMode {
                typeBar
                    .transition(.opacity)
            } else {
                conversation
                    .transition(.opacity)
            }
        }
        .clipShape(shape)
        .overlay(BibGlassRim(shape: shape))
        .compositingGroup()
        .shadow(color: .black.opacity(0.32), radius: 28, y: 16)
        .shadow(color: .black.opacity(0.18), radius: 3, y: 1)
        .animation(reduceMotion ? BibPanelMotion.reduced : .easeInOut(duration: 0.35), value: phase.showsWaveform)
    }

    // MARK: - Type-to-Bib bar

    private var typeBar: some View {
        HStack(spacing: 12) {
            Button(action: actions.tapMic) {
                BibPanelAvatar(posture: ghostPosture, size: 34, reduceMotion: reduceMotion)
            }
            .buttonStyle(.plain)
            .help("Talk to Bib (or hold ⌥Space)")

            inputField(placeholder: state.isTeachModeEnabled ? "Ask Bib how to do something" : "Ask Bib anything", fontSize: 17)

            compareToggle

            teachToggle

            micOrSendButton(diameter: 36)

            // Escape closes the bar.
            Button("", action: actions.close)
                .keyboardShortcut(.cancelAction)
                .frame(width: 0, height: 0)
                .opacity(0)
        }
        .padding(.leading, 12)
        .padding(.trailing, 11)
    }

    /// Base vs Bib compare mode (⌥⌘C): the next answer races both models.
    private var compareToggle: some View {
        Button(action: actions.toggleCompare) {
            Image(systemName: "arrow.left.arrow.right")
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(.white.opacity(state.isCompareModeEnabled ? 0.95 : 0.55))
                .frame(width: 28, height: 28)
                .background(Circle().fill(.white.opacity(state.isCompareModeEnabled ? 0.16 : 0.0)))
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .help(state.isCompareModeEnabled ? "Compare mode on: Base vs Bib (⌥⌘C)" : "Compare Base vs Bib (⌥⌘C)")
    }

    private var teachToggle: some View {
        Button {
            state.isTeachModeEnabled.toggle()
        } label: {
            Image(systemName: state.isTeachModeEnabled ? "pencil.and.outline" : "cursorarrow.rays")
                .font(.system(size: 13, weight: .semibold))
                .foregroundStyle(.white.opacity(state.isTeachModeEnabled ? 0.95 : 0.55))
                .frame(width: 28, height: 28)
                .background(Circle().fill(.white.opacity(state.isTeachModeEnabled ? 0.16 : 0.0)))
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .help(state.isTeachModeEnabled ? "Teach mode: Bib draws steps on screen" : "Ask mode: Bib answers or points")
    }

    // MARK: - Conversation layout

    private var conversation: some View {
        VStack(spacing: 0) {
            header
                .frame(height: metrics.headerHeight)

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

            footer
                .frame(height: metrics.footerHeight)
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

            Button(action: actions.tapMic) {
                BibPanelAvatar(posture: ghostPosture, size: 36, reduceMotion: reduceMotion)
            }
            .buttonStyle(.plain)
            .help(state.isVoiceListening ? "Stop listening" : "Talk to Bib")
            .padding(.top, 1)

            Spacer(minLength: 0)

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

            if session.isAwaitingAnswer {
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
                    isLive: turn.text.isEmpty && state.isVoiceListening && turn.id == session.turns.last?.id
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
                fontSize: session.isExpanded ? 17.5 : 16.5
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
        let tintColor: Color = isOnline
            ? Color(red: 0.56, green: 0.84, blue: 1.0)
            : (isOfflineFallback ? Color(red: 1.0, green: 0.72, blue: 0.30) : .white.opacity(0.50))
        let bgColor: Color = isOnline
            ? Color(red: 0.25, green: 0.58, blue: 1.0).opacity(0.22)
            : (isOfflineFallback ? Color(red: 1.0, green: 0.62, blue: 0.14).opacity(0.18) : .white.opacity(0.075))

        return HStack(spacing: 6) {
            Image(systemName: iconName)
                .font(.system(size: 9.5, weight: .bold))
            Text(verbatim: labelText)
                .font(.system(size: 12.5, weight: .semibold))
                .lineLimit(1)
            if let latency = state.latencyMs {
                Text(verbatim: BibAnswerText.latencyLabel(milliseconds: latency))
                    .font(.system(size: 12.5, weight: .semibold))
                    .monospacedDigit()
                    .foregroundStyle(.white.opacity(0.38))
            }
        }
        .foregroundStyle(tintColor)
        .padding(.horizontal, 11)
        .frame(height: 26)
        .background(Capsule(style: .continuous).fill(bgColor))
    }

    private static func shortModelName(_ raw: String) -> String {
        let base = raw.split(separator: "/").last.map(String.init) ?? raw
        let stripped = base
            .replacingOccurrences(of: ".gguf", with: "")
            .replacingOccurrences(of: "-Q4_K_M", with: "")
        return stripped.count > 26 ? String(stripped.prefix(26)) : stripped
    }

    private func approvalActions(_ approval: PendingApproval) -> some View {
        HStack(spacing: 10) {
            Button(action: actions.declineApproval) {
                Text("Nah")
                    .frame(minWidth: 64)
            }
            .buttonStyle(BibGlassCapsuleButtonStyle(isPrimary: false))
            .keyboardShortcut(.cancelAction)

            Button(action: actions.approve) {
                HStack(spacing: 6) {
                    if state.isApprovalExecuting {
                        ProgressView()
                            .controlSize(.mini)
                            .tint(.black)
                    }
                    Text(approval.requiresConfirmation ? "Confirm" : "Do it")
                }
                .frame(minWidth: 72)
            }
            .buttonStyle(BibGlassCapsuleButtonStyle(isPrimary: true))
            .keyboardShortcut(.defaultAction)
            .disabled(state.isApprovalExecuting)

            Spacer(minLength: 0)
        }
    }

    // MARK: - Footer

    private var footer: some View {
        HStack(alignment: .bottom, spacing: 10) {
            Button(action: actions.toggleMute) {
                Image(systemName: state.isVoiceEnabled ? "speaker.wave.2.fill" : "speaker.slash.fill")
                    .contentTransition(.symbolEffect(.replace))
            }
            .buttonStyle(BibGlassCircleButtonStyle(diameter: metrics.controlDiameter, isDimmed: !state.isVoiceEnabled))
            .help(state.isVoiceEnabled ? "Mute Bib's voice" : "Unmute Bib's voice")

            if session.isKeyboardActive && state.pendingApproval == nil {
                HStack(spacing: 6) {
                    inputField(placeholder: "Ask a follow-up", fontSize: 15)
                    micOrSendButton(diameter: 28)
                }
                .padding(.leading, 14)
                .padding(.trailing, 4)
                .frame(height: metrics.controlDiameter)
                .background(
                    Capsule(style: .continuous)
                        .fill(.black.opacity(0.22))
                        .overlay(Capsule(style: .continuous).strokeBorder(.white.opacity(0.10), lineWidth: 0.8))
                )
                .transition(.opacity.combined(with: .scale(scale: 0.96, anchor: .trailing)))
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
            .help(session.isKeyboardActive ? "Hide keyboard" : "Type to Bib")
        }
        .padding(.horizontal, metrics.controlInset)
        .padding(.bottom, metrics.controlInset)
        .frame(maxHeight: .infinity, alignment: .bottom)
    }

    // MARK: - Shared input

    private func inputField(placeholder: String, fontSize: CGFloat) -> some View {
        TextField(
            "",
            text: Binding(get: { presentation.draft }, set: { presentation.draft = $0 }),
            prompt: Text(placeholder).foregroundStyle(.white.opacity(0.42))
        )
        .textFieldStyle(.plain)
        .font(.system(size: fontSize, weight: .regular))
        .foregroundStyle(.white)
        .tint(.white)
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
            Image(systemName: hasDraft ? "arrow.up" : (state.isVoiceListening ? "waveform" : "mic.fill"))
                .font(.system(size: diameter * 0.40, weight: .bold))
                .foregroundStyle(hasDraft ? Color.black : Color.white.opacity(0.9))
                .frame(width: diameter, height: diameter)
                .background(Circle().fill(hasDraft ? Color.white : Color.white.opacity(0.12)))
                .contentShape(Circle())
                .contentTransition(.symbolEffect(.replace))
                .animation(BibPanelMotion.control, value: hasDraft)
        }
        .buttonStyle(.plain)
        .disabled(state.isCommandSubmitting)
        .help(hasDraft ? "Send" : "Talk to Bib")
    }

    private func submitDraft() {
        let prompt = presentation.draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !prompt.isEmpty, !state.isCommandSubmitting else { return }
        presentation.draft = ""
        actions.submit(prompt)
    }
}

// MARK: - Glass material

/// Behind-window blur for the panel body (deep frosted glass with light bleeding through).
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

/// Layered glass: blur, a top-heavy smoke tint so white text stays legible while the lower
/// half lets the desktop glow through, and a soft inner light bleed along the edges.
struct BibGlassBackground: View {
    var reduceTransparency: Bool = false

    var body: some View {
        ZStack {
            if reduceTransparency {
                Color(red: 0.11, green: 0.11, blue: 0.12)
            } else {
                BibGlassMaterialView()
                LinearGradient(
                    stops: [
                        .init(color: .black.opacity(0.46), location: 0),
                        .init(color: .black.opacity(0.30), location: 0.45),
                        .init(color: .black.opacity(0.12), location: 1)
                    ],
                    startPoint: .top,
                    endPoint: .bottom
                )
            }
        }
    }
}

/// Directional specular rim: bright where overhead light catches the top edge, faint on the
/// sides, a soft bounce at the bottom, plus a blurred inner bleed.
struct BibGlassRim<S: InsettableShape>: View {
    let shape: S

    var body: some View {
        ZStack {
            shape
                .strokeBorder(.white.opacity(0.07), lineWidth: 6)
                .blur(radius: 6)
                .clipShape(shape)
            shape
                .strokeBorder(
                    LinearGradient(
                        stops: [
                            .init(color: .white.opacity(0.32), location: 0),
                            .init(color: .white.opacity(0.08), location: 0.35),
                            .init(color: .white.opacity(0.06), location: 0.7),
                            .init(color: .white.opacity(0.18), location: 1)
                        ],
                        startPoint: .top,
                        endPoint: .bottom
                    ),
                    lineWidth: 1
                )
        }
        .allowsHitTesting(false)
    }
}

// MARK: - Controls

/// Round frosted glass control (close, expand, mute, keyboard).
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

    var body: some View {
        let fill: Double = isPressed ? 0.24 : (isActive ? 0.20 : (isHovered ? 0.17 : 0.115))
        label
            .font(.system(size: diameter * 0.40, weight: .semibold))
            .foregroundStyle(.white.opacity(isDimmed ? 0.55 : 0.92))
            .frame(width: diameter, height: diameter)
            .background(
                Circle()
                    .fill(.white.opacity(fill))
                    .overlay(
                        Circle().strokeBorder(
                            LinearGradient(
                                colors: [.white.opacity(0.30), .white.opacity(0.05), .white.opacity(0.12)],
                                startPoint: .top,
                                endPoint: .bottom
                            ),
                            lineWidth: 0.8
                        )
                    )
                    .shadow(color: .black.opacity(0.22), radius: 6, y: 2)
            )
            .contentShape(Circle())
            .scaleEffect(isPressed && !reduceMotion ? 0.90 : 1)
            .animation(BibPanelMotion.control, value: isPressed)
            .animation(.easeOut(duration: 0.15), value: isHovered)
            .onHover { isHovered = $0 }
    }
}

/// Capsule action button for approvals: primary is solid white with dark text.
struct BibGlassCapsuleButtonStyle: ButtonStyle {
    var isPrimary: Bool

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 14, weight: .semibold))
            .foregroundStyle(isPrimary ? Color.black.opacity(0.88) : Color.white.opacity(0.92))
            .padding(.horizontal, 16)
            .frame(height: 34)
            .background(
                Capsule(style: .continuous)
                    .fill(isPrimary ? Color.white.opacity(configuration.isPressed ? 0.78 : 0.94) : Color.white.opacity(configuration.isPressed ? 0.22 : 0.12))
                    .overlay(
                        Capsule(style: .continuous)
                            .strokeBorder(.white.opacity(isPrimary ? 0 : 0.14), lineWidth: 0.8)
                    )
            )
            .scaleEffect(configuration.isPressed ? 0.96 : 1)
            .animation(BibPanelMotion.control, value: configuration.isPressed)
    }
}

// MARK: - Avatar

/// Bib's ghost living at the top of the panel with a soft phase-tinted halo.
/// While listening it swells gently with the live microphone level.
struct BibPanelAvatar: View {
    let posture: PlovGhostPosture
    let size: CGFloat
    let reduceMotion: Bool

    var body: some View {
        ZStack {
            Circle()
                .fill(
                    RadialGradient(
                        colors: [haloColor.opacity(0.34), haloColor.opacity(0)],
                        center: .center,
                        startRadius: 2,
                        endRadius: size * 0.85
                    )
                )
                .frame(width: size * 1.7, height: size * 1.7)
                .animation(.easeInOut(duration: 0.4), value: posture)

            if posture == .listening && !reduceMotion {
                TimelineView(.animation) { _ in
                    let level = BibAudioLevelMeter.shared.level()
                    ghost
                        .scaleEffect(1 + level * 0.14)
                }
            } else {
                ghost
            }
        }
        .frame(width: size, height: size)
        .contentShape(Circle())
    }

    private var ghost: some View {
        PlovGhostBuddyView(
            size: size,
            posture: posture,
            explicitEyeOffset: posture == .listening ? GhostEyeOffset(dx: 0.35, dy: 0.45) : nil,
            tracksGlobalCursor: false,
            animateContinuously: !reduceMotion
        )
    }

    private var haloColor: Color {
        switch posture {
        case .listening: Color(red: 0.55, green: 0.80, blue: 1.0)
        case .thinking: Color(red: 0.74, green: 0.66, blue: 1.0)
        case .speaking: Color(red: 0.90, green: 0.93, blue: 1.0)
        case .alert: Color(red: 1.0, green: 0.45, blue: 0.42)
        case .point: Color(red: 0.55, green: 0.86, blue: 1.0)
        default: Color.white
        }
    }
}

// MARK: - Conversation pieces

/// The question as a dark rounded bubble with a small tail at the bottom right.
struct BibUserBubble: View {
    let text: String
    let isLive: Bool

    var body: some View {
        Group {
            if isLive {
                Text("Listening…")
                    .foregroundStyle(.white.opacity(0.48))
            } else {
                Text(text)
                    .foregroundStyle(.white.opacity(0.96))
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
                .fill(Color(red: 0.13, green: 0.13, blue: 0.14).opacity(0.82))
        )
        .contentTransition(.opacity)
        .animation(.easeOut(duration: 0.16), value: text)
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
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }

    private var textColor: Color {
        isError ? Color(red: 1.0, green: 0.74, blue: 0.72) : Color.white.opacity(0.97)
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

    var body: some View {
        let label = Text("Thinking")
            .font(.system(size: 16.5, weight: .regular))
            .kerning(-0.15)
        if reduceMotion {
            label.foregroundStyle(.white.opacity(0.5))
        } else {
            TimelineView(.animation) { context in
                let t = context.date.timeIntervalSinceReferenceDate
                let sweep = CGFloat((t * 0.75).truncatingRemainder(dividingBy: 1.0))
                label
                    .foregroundStyle(.white.opacity(0.32))
                    .overlay(
                        LinearGradient(
                            stops: [
                                .init(color: .clear, location: max(0, sweep * 1.6 - 0.5)),
                                .init(color: .white.opacity(0.95), location: max(0.001, min(0.999, sweep * 1.6 - 0.3))),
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

    private let sampleCount = 72

    var body: some View {
        TimelineView(.animation(minimumInterval: nil, paused: reduceMotion)) { context in
            let time = context.date.timeIntervalSinceReferenceDate
            Canvas { canvas, size in
                draw(in: &canvas, size: size, time: time)
            }
        }
        .frame(height: 92)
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
        let maxRise = size.height * 0.80
        let baseY = size.height + 2
        let points: [CGPoint] = heights.enumerated().map { index, value in
            let x = size.width * CGFloat(index) / CGFloat(sampleCount - 1)
            return CGPoint(x: x, y: baseY - CGFloat(value) * maxRise - 3)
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
        fill.addLine(to: CGPoint(x: size.width, y: size.height))
        fill.addLine(to: CGPoint(x: 0, y: size.height))
        fill.closeSubpath()

        let tint = Gradient(colors: [
            Color(red: 0.70, green: 0.82, blue: 1.0),
            Color.white,
            Color(red: 0.86, green: 0.78, blue: 1.0),
            Color.white,
            Color(red: 0.72, green: 0.90, blue: 1.0)
        ])
        let shift = CGFloat((time * 0.06).truncatingRemainder(dividingBy: 1.0)) * size.width

        canvas.blendMode = .plusLighter

        // Light wash rising from the bottom edge.
        canvas.fill(
            fill,
            with: .linearGradient(
                Gradient(colors: [Color.white.opacity(0.42), Color.white.opacity(0.0)]),
                startPoint: CGPoint(x: 0, y: size.height),
                endPoint: CGPoint(x: 0, y: size.height - maxRise)
            )
        )

        // Wide soft glow along the crest.
        var glow = canvas
        glow.addFilter(.blur(radius: 9))
        glow.stroke(
            crest,
            with: .linearGradient(tint, startPoint: CGPoint(x: -shift, y: 0), endPoint: CGPoint(x: size.width * 2 - shift, y: 0)),
            style: StrokeStyle(lineWidth: 7, lineCap: .round, lineJoin: .round)
        )

        // Crisp bright crest line.
        canvas.stroke(
            crest,
            with: .color(.white.opacity(0.95)),
            style: StrokeStyle(lineWidth: 1.6, lineCap: .round, lineJoin: .round)
        )
    }
}

/// Fades its content in once a given uptime is reached (e.g. after an answer finished revealing).
struct BibAppearAfter<Content: View>: View {
    let time: TimeInterval
    @ViewBuilder let content: () -> Content
    @State private var isShown = false

    var body: some View {
        content()
            .opacity(isShown ? 1 : 0)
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
