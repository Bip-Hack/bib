import AppKit
import PlovCore
import SwiftUI

/// BIP's control room: a calm native window. BIP in the middle, what it's saying right under
/// it, the conversation below, settings and local memory in a quiet rail. One surface under the
/// mascot changes shape for every state: a line, an approval card, a safety hold.
struct BipControlRoomView: View {
    let state: PlovAppState
    let session: BibPanelSession
    /// Read inside `body`, so changes made in the Settings window show up live.
    let settings: @MainActor () -> BibSettings
    let model: BipControlRoomModel
    let actions: BipControlRoomActions

    static let railWidth: CGFloat = 372
    static let barHeight: CGFloat = 52

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.bipSnapshotTime) private var snapshotTime

    var body: some View {
        let phase = self.phase
        GeometryReader { proxy in
            HStack(spacing: 0) {
                mainColumn(phase: phase, height: proxy.size.height)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                rail(phase: phase)
                    .frame(width: Self.railWidth)
                    .frame(maxHeight: .infinity)
            }
        }
        .background(BipInk.ink0)
        .environment(\.bipEyeTheme, state.eyeTheme)
        .preferredColorScheme(.dark)
        .onChange(of: holdKey) { _, newKey in
            model.syncHold(key: newKey, approval: state.pendingApproval)
        }
        .onAppear {
            model.syncHold(key: holdKey, approval: state.pendingApproval)
        }
    }

    private var holdKey: String? {
        guard let hold = state.activeSafetyHold else { return nil }
        return hold.actionId ?? "prompt:\(hold.prompt)"
    }

    // MARK: Phase & line

    private var phase: BipRoomPhase {
        BipRoomPhase.resolve(
            hasSafetyHold: state.activeSafetyHold != nil,
            hasPendingApproval: state.pendingApproval != nil,
            beamMode: state.beamMode,
            isError: model.log.last?.isError == true,
            isListening: state.isVoiceListening,
            isWorking: state.isCommandSubmitting || state.isApprovalExecuting || session.isAwaitingAnswer,
            isSpeaking: state.isVoiceSpeaking,
            isPaused: state.isPaused
        )
    }

    private var stageLine: BipStageLine {
        let log = model.log
        let question = BipConversationLog.latestQuestion(log)
        // BIP's line for the latest question is simply the newest turn, when it's BIP's.
        let answer = log.last.flatMap { $0.speaker == .bip ? $0 : nil }

        if state.isVoiceListening {
            let live = state.liveTranscript.trimmingCharacters(in: .whitespacesAndNewlines)
            return BipStageLine(kind: .listening, asked: nil, text: live.isEmpty ? "Listening." : live)
        }
        if let answer {
            let reveal = session.turns.first(where: { $0.id == answer.id })?.reveal ?? Self.instantReveal(answer.text)
            return BipStageLine(kind: .answer, asked: question?.text, text: answer.text, isError: answer.isError, reveal: reveal)
        }
        if question != nil && (state.isCommandSubmitting || session.isAwaitingAnswer || state.isApprovalExecuting) {
            return BipStageLine(kind: .thinking, asked: question?.text, text: "Thinking")
        }
        return BipStageLine(kind: .greeting, asked: nil, text: greeting)
    }

    private var greeting: String {
        if state.connectionState != .connected {
            return "My engine is off. I'm still here."
        }
        if state.isPaused { return "Napping. Ask anything to wake me." }
        return state.isSpicyMode ? "Go on. Ask me something." : "Hi. What should we do?"
    }

    private static func instantReveal(_ text: String) -> BibTextReveal {
        var reveal = BibTextReveal()
        reveal.revealImmediately(tokenCount: BibTextReveal.tokens(of: text).count)
        return reveal
    }

    // MARK: Main column

    private func mainColumn(phase: BipRoomPhase, height: CGFloat) -> some View {
        let isHeld = state.activeSafetyHold != nil
        let compact = height < 700
        let earlier = BipConversationLog.earlier(model.log)
        return VStack(spacing: 0) {
            BipControlRoomHeader(phase: phase, isEngineOff: state.connectionState != .connected)
                .frame(height: Self.barHeight)

            // With nothing below it, BIP and its line sit in the optical middle; as a
            // conversation arrives the stage glides up to make room (same spring as the morph).
            let centered = threadIsEmpty(earlier: earlier, isHeld: isHeld)
            Spacer(minLength: compact ? 0 : 8)
                .frame(maxHeight: centered ? .infinity : (compact ? 0 : 8))

            BipControlRoomStage(
                state: state,
                model: model,
                phase: phase,
                line: stageLine,
                actions: actions,
                compact: compact
            )
            .padding(.horizontal, 40)

            thread(earlier: earlier, isHeld: isHeld)
                .frame(maxWidth: 640)
                .frame(maxHeight: .infinity, alignment: .top)
                .padding(.horizontal, 40)
                .padding(.top, 22)
                .padding(.bottom, 18)
                .opacity(isHeld ? 0.18 : 1)
                .allowsHitTesting(!isHeld)

            BipAskDock(state: state, model: model, actions: actions, showsChips: !model.log.isEmpty || state.isCompareModeEnabled)
                .frame(maxWidth: 640)
                .padding(.horizontal, 40)
                .padding(.bottom, 24)
        }
        .animation(reduceMotion ? BipMotion.reduced : BipMotion.morph, value: isHeld)
    }

    /// Nothing to show under the stage (a lone answer, an approval, a hold).
    private func threadIsEmpty(earlier: [BipRoomTurn], isHeld: Bool) -> Bool {
        if state.isCompareModeEnabled && !isHeld { return false }
        if !earlier.isEmpty { return false }
        if model.log.isEmpty && state.teachSession == nil && !isHeld { return false }
        return true
    }

    @ViewBuilder
    private func thread(earlier: [BipRoomTurn], isHeld: Bool) -> some View {
        if state.isCompareModeEnabled && !isHeld {
            BipCompareSection(state: state, actions: actions)
                .transition(.opacity)
        } else if !earlier.isEmpty {
            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    BipRoomSectionTitle(text: "Earlier")
                    Spacer()
                    BipLinkButton(title: "Clear", action: actions.clearLog)
                }
                BipThreadList(turns: earlier)
                .mask(
                    LinearGradient(
                        stops: [.init(color: .clear, location: 0), .init(color: .black, location: 0.12), .init(color: .black, location: 1)],
                        startPoint: .top,
                        endPoint: .bottom
                    )
                )
            }
            .transition(.opacity)
        } else if model.log.isEmpty && state.teachSession == nil && state.activeSafetyHold == nil {
            BipTryList(state: state, actions: actions)
                .transition(.opacity)
        } else {
            Color.clear
        }
    }

    // MARK: Rail

    private func rail(phase: BipRoomPhase) -> some View {
        let isHeld = state.activeSafetyHold != nil
        return VStack(spacing: 0) {
            Color.clear.frame(height: Self.barHeight)
            BipControlRoomRail(state: state, settings: settings(), model: model, actions: actions)
        }
        .background(BipInk.ink1)
        .overlay(alignment: .leading) {
            Rectangle().fill(BipInk.line).frame(width: 0.5)
        }
        .opacity(isHeld ? 0.35 : 1)
        .allowsHitTesting(!isHeld)
        .animation(reduceMotion ? BipMotion.reduced : BipMotion.morph, value: isHeld)
    }
}

private extension Array where Element == BipRoomTurn {
    func before(_ turn: BipRoomTurn) -> BipRoomTurn? {
        guard let index = firstIndex(where: { $0.id == turn.id }), index > 0 else { return nil }
        return self[index - 1]
    }
}

/// The earlier turns. Short threads hang from the heading; long ones keep the newest line in
/// view (scrolled to the bottom on every new turn).
struct BipThreadList: View {
    let turns: [BipRoomTurn]
    @Environment(\.bipSnapshotTime) private var snapshotTime

    private var list: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(turns) { turn in
                BipThreadTurn(turn: turn, previous: turns.before(turn))
                    .id(turn.id)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.top, 4)
    }

    var body: some View {
        if snapshotTime != nil {
            ViewThatFits(in: .vertical) {
                list.frame(maxHeight: .infinity, alignment: .top)
                Color.clear.overlay(alignment: .bottom) { list.fixedSize(horizontal: false, vertical: true) }.clipped()
            }
        } else {
            ScrollViewReader { proxy in
                ScrollView(.vertical) { list }
                    .scrollIndicators(.never)
                    .onAppear { proxy.scrollTo(turns.last?.id, anchor: .bottom) }
                    .onChange(of: turns.last?.id) { _, last in
                        withAnimation(BipMotion.morph) { proxy.scrollTo(last, anchor: .bottom) }
                    }
            }
        }
    }
}

// MARK: - Header

/// The title bar band: wordmark, live status, keyboard hints. Nothing here is clickable, so
/// the whole band drags the window like a real title bar.
struct BipControlRoomHeader: View {
    let phase: BipRoomPhase
    var isEngineOff: Bool = false

    @Environment(\.bipEyeTheme) private var theme
    @Environment(\.bipSnapshotTime) private var snapshotTime

    var body: some View {
        HStack(spacing: 16) {
            if snapshotTime != nil {
                // Offscreen frames have no real window: draw where the traffic lights sit.
                HStack(spacing: 8) {
                    ForEach([0xFF5F57, 0xFEBC2E, 0x28C840], id: \.self) { hex in
                        Circle().fill(Color(bipHex: UInt32(hex))).frame(width: 12, height: 12)
                    }
                }
                .padding(.leading, 20)
            }
            HStack(alignment: .center, spacing: 14) {
                Text("BIP")
                    .font(.system(size: 15, weight: .bold))
                    .tracking(1.2)
                    .foregroundStyle(BipInk.bone)
                HStack(spacing: 7) {
                    Circle()
                        .fill(statusColor)
                        .frame(width: 6, height: 6)
                        .shadow(color: phase == .sleep || showsEngineOff ? .clear : statusColor.opacity(0.7), radius: 4)
                    Text(showsEngineOff ? "Engine off" : phase.label)
                        .font(.system(size: 13))
                        .foregroundStyle(BipInk.mute)
                        .contentTransition(.opacity)
                }
            }
            .padding(.leading, snapshotTime != nil ? 12 : 84)
            .animation(BipMotion.micro, value: phase)

            Spacer()

            HStack(spacing: 6) {
                BipKeycap(text: "⌘K")
                Text("to ask").foregroundStyle(BipInk.mute)
                Color.clear.frame(width: 10, height: 1)
                BipKeycap(text: "⌥ Space")
                Text("to talk").foregroundStyle(BipInk.mute)
            }
            .font(.system(size: 12.5))
            .padding(.trailing, 28)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .allowsHitTesting(false)
    }

    /// Idle without an engine reads as what it is, not "Ready".
    private var showsEngineOff: Bool { isEngineOff && (phase == .idle || phase == .done) }

    private var statusColor: Color {
        if showsEngineOff { return BipInk.faint }
        switch phase {
        case .thinking: return BipInk.think
        case .danger, .error: return BipInk.danger
        case .done: return BipInk.ok
        case .sleep: return BipInk.faint
        default: return theme.accent
        }
    }
}

// MARK: - Thread

struct BipThreadTurn: View {
    let turn: BipRoomTurn
    let previous: BipRoomTurn?

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 14) {
            Text(turn.speaker == .you ? "You" : "BIP")
                .font(.system(size: 11, weight: .semibold))
                .tracking(0.4)
                .foregroundStyle(BipInk.faint)
                .frame(width: 30, alignment: .leading)
            Text(turn.text)
                .font(.system(size: 13.5))
                .foregroundStyle(textColor)
                .lineSpacing(2)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .textSelection(.enabled)
        }
        .padding(.top, previous == nil ? 0 : (turn.speaker == .you ? 16 : 6))
    }

    private var textColor: Color {
        if turn.isError { return Color(bipHex: 0xFF8A93) }
        return turn.speaker == .you ? BipInk.mute : BipInk.bone.opacity(0.92)
    }
}

/// "Try" when nothing has been asked yet: four prompts that each show a different side of BIP.
struct BipTryList: View {
    let state: PlovAppState
    let actions: BipControlRoomActions

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            BipRoomSectionTitle(text: "Try")
            VStack(spacing: 0) {
                ForEach(Array(BipTryPrompt.all.enumerated()), id: \.element.id) { index, item in
                    BipTryRow(item: item, isEnabled: !state.isCommandSubmitting) {
                        actions.ask(item.prompt)
                    }
                    if index < BipTryPrompt.all.count - 1 {
                        BipHairline()
                    }
                }
            }
        }
    }
}

struct BipTryRow: View {
    let item: BipTryPrompt
    let isEnabled: Bool
    let action: () -> Void

    @State private var isHovering = false
    @Environment(\.bipEyeTheme) private var theme

    var body: some View {
        Button(action: action) {
            HStack(spacing: 14) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(item.label)
                        .font(.system(size: 13.5, weight: .medium))
                        .foregroundStyle(BipInk.bone)
                    Text(item.prompt)
                        .font(.system(size: 12))
                        .foregroundStyle(BipInk.mute)
                        .lineLimit(1)
                }
                Spacer()
                Image(systemName: "arrow.up")
                    .font(.system(size: 11, weight: .bold))
                    .foregroundStyle(isHovering ? theme.onAccent : BipInk.mute)
                    .frame(width: 26, height: 26)
                    .background(Circle().fill(isHovering ? theme.accent : BipInk.ink2))
            }
            .padding(.vertical, 10)
            .padding(.horizontal, 10)
            .background(
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .fill(isHovering ? BipInk.ink1 : Color.clear)
            )
            .contentShape(Rectangle())
        }
        .buttonStyle(BipPressStyle())
        .disabled(!isEnabled)
        .padding(.horizontal, -10)
        .onHover { hovering in
            withAnimation(BipMotion.micro) { isHovering = hovering }
        }
    }
}

// MARK: - Ask dock

/// The ask input (text and mic), plus quick chips once a conversation is going.
struct BipAskDock: View {
    let state: PlovAppState
    let model: BipControlRoomModel
    let actions: BipControlRoomActions
    let showsChips: Bool

    @FocusState private var isFocused: Bool
    @Environment(\.bipEyeTheme) private var theme
    @Environment(\.bipSnapshotTime) private var snapshotTime

    private var isHeld: Bool { state.activeSafetyHold != nil }

    var body: some View {
        VStack(spacing: 12) {
            HStack(spacing: 10) {
                micButton
                field
                trailingButton
            }
            .padding(.leading, 7)
            .padding(.trailing, 7)
            .frame(height: 50)
            .background(
                Capsule(style: .continuous)
                    .fill(BipInk.ink2)
                    .overlay(
                        Capsule(style: .continuous)
                            .strokeBorder(state.isVoiceListening ? theme.accent.opacity(0.55) : (isFocused ? BipInk.lineStrong : BipInk.line), lineWidth: 1)
                    )
            )
            .opacity(isHeld ? 0.4 : 1)
            .allowsHitTesting(!isHeld)

            if showsChips {
                // As many whole chips as fit; never a truncated label.
                ViewThatFits(in: .horizontal) {
                    chips(BipTryPrompt.all)
                    chips(Array(BipTryPrompt.all.prefix(3)))
                    chips(Array(BipTryPrompt.all.prefix(2)))
                }
                .transition(.opacity.combined(with: .offset(y: 4)))
            }
        }
        .animation(BipMotion.morph, value: showsChips)
        .onChange(of: model.focusRequest) { _, _ in
            isFocused = true
        }
        .onChange(of: isHeld) { _, held in
            if held { isFocused = false }
        }
        .onAppear {
            if snapshotTime == nil { isFocused = true }
        }
    }

    private func chips(_ items: [BipTryPrompt]) -> some View {
        HStack(spacing: 8) {
            ForEach(items) { item in
                Button(item.label) { actions.ask(item.prompt) }
                    .buttonStyle(BipQuietSmallButtonStyle())
                    .disabled(state.isCommandSubmitting || isHeld)
                    .help(item.prompt)
                    .fixedSize()
            }
        }
    }

    private var placeholder: String {
        if state.isVoiceListening { return "Listening. Click the mic again to send." }
        if state.isPaused { return "BIP is napping. Ask anything to wake it." }
        if state.connectionState != .connected { return "Ask BIP (engine off: preview)" }
        return "Ask BIP"
    }

    @ViewBuilder
    private var field: some View {
        if snapshotTime != nil {
            Text(model.draft.isEmpty ? placeholder : model.draft)
                .font(.system(size: 15))
                .foregroundStyle(model.draft.isEmpty ? BipInk.mute : BipInk.bone)
                .lineLimit(1)
                .frame(maxWidth: .infinity, alignment: .leading)
        } else {
            TextField(
                "",
                text: Binding(get: { model.draft }, set: { model.draft = $0 }),
                prompt: Text(placeholder).foregroundStyle(BipInk.mute)
            )
            .textFieldStyle(.plain)
            .font(.system(size: 15))
            .foregroundStyle(BipInk.bone)
            .tint(theme.accent)
            .focused($isFocused)
            .disabled(isHeld)
            .onSubmit(submit)
        }
    }

    private var micButton: some View {
        Button(action: actions.tapMic) {
            Image(systemName: state.isVoiceListening ? "stop.fill" : "mic")
                .font(.system(size: state.isVoiceListening ? 12 : 15, weight: .semibold))
                .foregroundStyle(state.isVoiceListening ? theme.onAccent : BipInk.bone.opacity(0.85))
                .frame(width: 36, height: 36)
                .background(Circle().fill(state.isVoiceListening ? theme.accent : BipInk.ink3))
                .contentShape(Circle())
                .contentTransition(.symbolEffect(.replace))
        }
        .buttonStyle(BipPressStyle())
        .help(state.isVoiceListening ? "Stop and send" : "Talk (or hold ⌥ Space)")
        .accessibilityLabel(state.isVoiceListening ? "Stop listening and send" : "Talk to BIP")
    }

    @ViewBuilder
    private var trailingButton: some View {
        if state.isVoiceSpeaking && state.isVoiceEnabled {
            Button(action: actions.stopSpeaking) {
                Image(systemName: "xmark")
                    .font(.system(size: 12, weight: .bold))
                    .foregroundStyle(BipInk.bone)
                    .frame(width: 36, height: 36)
                    .background(Circle().fill(BipInk.ink3))
                    .contentShape(Circle())
            }
            .buttonStyle(BipPressStyle())
            .help("Stop speaking")
        } else {
            let hasDraft = !model.draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            Button(action: submit) {
                Image(systemName: "arrow.up")
                    .font(.system(size: 14, weight: .bold))
                    .foregroundStyle(hasDraft ? theme.onAccent : BipInk.faint)
                    .frame(width: 36, height: 36)
                    .background(Circle().fill(hasDraft ? theme.accent : BipInk.ink3))
                    .contentShape(Circle())
            }
            .buttonStyle(BipPressStyle())
            .disabled(!hasDraft || state.isCommandSubmitting)
            .help("Send")
            .animation(BipMotion.micro, value: hasDraft)
        }
    }

    private func submit() {
        let prompt = model.draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !prompt.isEmpty, !state.isCommandSubmitting, !isHeld else { return }
        model.draft = ""
        actions.ask(prompt)
    }
}
