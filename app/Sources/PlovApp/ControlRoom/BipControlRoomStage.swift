import AppKit
import PlovCore
import SwiftUI

/// What the voice surface under the mascot is right now. One surface changes shape for every
/// state: a spoken line, an approval card, a safety hold. It morphs; it never swaps.
enum BipVoiceVariant: Equatable {
    case line
    case card
    case hold
}

/// The answer the stage shows: the latest question, BIP's line for it, and how it got there.
struct BipStageLine: Equatable {
    enum Kind: Equatable {
        case listening
        case thinking
        case answer
        case greeting
    }

    var kind: Kind
    var asked: String?
    var text: String
    var isError: Bool = false
    var reveal: BibTextReveal = BibTextReveal()

    /// Short lines read as a headline; longer answers drop to body size and align left.
    var isLong: Bool { text.count > 90 || text.contains("\n") }
}

// MARK: - Stage

struct BipControlRoomStage: View {
    let state: PlovAppState
    let model: BipControlRoomModel
    let phase: BipRoomPhase
    let line: BipStageLine
    let actions: BipControlRoomActions
    let compact: Bool

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.bipEyeTheme) private var theme

    private var hold: BipSafetyHold? { state.activeSafetyHold }

    private var variant: BipVoiceVariant {
        if hold != nil { return .hold }
        if state.pendingApproval != nil { return .card }
        return .line
    }

    private var mascotSize: CGFloat {
        if variant == .hold { return 92 }
        return compact ? 124 : 156
    }

    private var mood: BipMood {
        if phase == .danger { return .danger }
        if phase == .idle && state.isSpicyMode && state.connectionState == .connected { return .smug }
        if phase == .idle && state.connectionState != .connected { return .sleeping }
        return state.bipMood
    }

    var body: some View {
        VStack(spacing: variant == .hold ? 10 : 6) {
            mascot
            voiceSurface
            if state.drawingOverlay.isVisible, variant != .hold {
                DrawingOverlayCardView(drawingState: state.drawingOverlay, embeddedInPanel: true)
                    .frame(maxWidth: 560)
                    .padding(.top, 12)
                    .transition(.opacity.combined(with: .offset(y: 6)))
            }
            if let teach = state.teachSession, !teach.steps.isEmpty, variant != .hold {
                BipTeachSteps(session: teach)
                    .padding(.top, 14)
                    .transition(.opacity.combined(with: .offset(y: 6)))
            }
        }
        .frame(maxWidth: .infinity)
        .animation(reduceMotion ? BipMotion.reduced : BipMotion.morph, value: variant)
        .animation(reduceMotion ? BipMotion.reduced : BipMotion.morph, value: compact)
    }

    private var mascot: some View {
        PlovGhostBuddyView(
            size: mascotSize,
            moodOverride: mood,
            levelProvider: { [voiceLevel = state.voiceInputLevel] in Double(voiceLevel.current) }
        )
        .frame(width: mascotSize, height: mascotSize)
        .scaleEffect(phase == .listening && !reduceMotion ? 1.03 : 1)
        .animation(BipMotion.morph, value: phase)
        .contentShape(Rectangle())
        .onTapGesture {
            // Poking a napping BIP wakes it.
            if state.isPaused { actions.setNap(false) }
        }
        .help(state.isPaused ? "Wake BIP" : "BIP, \(phase.label.lowercased())")
    }

    // MARK: Voice surface

    private var voiceSurface: some View {
        ZStack {
            switch variant {
            case .line:
                BipStageLineView(state: state, line: line, phase: phase, openURL: actions.openURL)
                    .transition(.opacity.combined(with: .scale(scale: 0.98, anchor: .top)))
            case .card:
                if let approval = state.pendingApproval {
                    BipApprovalCard(state: state, approval: approval, actions: actions)
                        .transition(.opacity.combined(with: .scale(scale: 0.96, anchor: .top)))
                }
            case .hold:
                if let hold {
                    BipSafetyHoldCard(hold: hold, session: model.hold, actions: actions)
                        .transition(.opacity.combined(with: .scale(scale: 0.96, anchor: .top)))
                }
            }
        }
        .padding(variant == .line ? EdgeInsets(top: 4, leading: 0, bottom: 4, trailing: 0) : EdgeInsets(top: 22, leading: 26, bottom: 20, trailing: 26))
        .frame(maxWidth: variant == .hold ? 520 : 600)
        .background(
            RoundedRectangle(cornerRadius: 26, style: .continuous)
                .fill(variant == .line ? Color.clear : BipInk.ink1)
                .overlay(
                    RoundedRectangle(cornerRadius: 26, style: .continuous)
                        .strokeBorder(borderColor, lineWidth: 1)
                )
                .shadow(color: shadowColor, radius: variant == .line ? 0 : 30, y: 18)
        )
    }

    private var borderColor: Color {
        switch variant {
        case .line: .clear
        case .card: BipInk.lineStrong
        case .hold: BipInk.danger.opacity(0.55)
        }
    }

    private var shadowColor: Color {
        switch variant {
        case .line: .clear
        case .card: .black.opacity(0.7)
        case .hold: BipInk.danger.opacity(0.22)
        }
    }
}

// MARK: - The line

struct BipStageLineView: View {
    let state: PlovAppState
    let line: BipStageLine
    let phase: BipRoomPhase
    var openURL: @MainActor (URL) -> Void = { _ in }

    static let longAnswerMaxHeight: CGFloat = 232

    @State private var longAnswerHeight: CGFloat = 0
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.bipSnapshotTime) private var snapshotTime

    var body: some View {
        VStack(spacing: 0) {
            if let asked = line.asked, !asked.isEmpty, line.kind != .listening {
                Text(verbatim: "“\(asked)”")
                    .font(.system(size: 13.5))
                    .foregroundStyle(BipInk.mute)
                    .lineLimit(1)
                    .truncationMode(.tail)
                    .frame(maxWidth: 520)
                    .padding(.bottom, 10)
                    .help(asked)
            }

            lineText
                .id(line.kind == .answer ? "answer-\(line.asked ?? "")" : "\(line.kind)")
                .transition(.opacity.combined(with: .offset(y: 5)))

            BipLineWaveform(mode: waveMode)
                .frame(width: 220, height: waveMode == nil ? 0 : 26)
                .opacity(waveMode == nil ? 0 : 1)
                .padding(.top, waveMode == nil ? 0 : 14)

            if line.kind == .answer || line.kind == .greeting {
                BipSourceLine(state: state, isGreeting: line.kind == .greeting, openURL: openURL)
                    .padding(.top, 12)
            }
        }
        .frame(maxWidth: .infinity)
        .animation(reduceMotion ? BipMotion.reduced : BipMotion.morph, value: line.kind)
    }

    private var waveMode: BibWaveform.Mode? {
        switch phase {
        case .listening: .listening
        case .speaking: .speaking
        case .thinking: .thinking
        default: nil
        }
    }

    @ViewBuilder
    private var lineText: some View {
        switch line.kind {
        case .thinking:
            BipRoomThinking(size: 26)
        case .listening:
            Text(line.text)
                .font(.system(size: 26, weight: .semibold))
                .tracking(-0.5)
                .foregroundStyle(line.text == "Listening." ? BipInk.mute : BipInk.bone)
                .multilineTextAlignment(.center)
                .lineLimit(3)
                .frame(maxWidth: 540)
        case .greeting:
            Text(line.text)
                .font(.system(size: 28, weight: .semibold))
                .tracking(-0.6)
                .foregroundStyle(phase == .sleep ? BipInk.mute : BipInk.bone)
                .multilineTextAlignment(.center)
                .frame(maxWidth: 520)
        case .answer:
            if line.isLong {
                longAnswer
            } else {
                BipRoomRevealText(
                    text: line.text,
                    reveal: line.reveal,
                    isError: line.isError,
                    fontSize: 28,
                    weight: .semibold,
                    alignment: .center
                )
                .frame(maxWidth: 540)
            }
        }
    }

    /// Long answers drop to body size and scroll inside a capped height, so the conversation
    /// below keeps its place. The scroll view is sized to the measured text, never greedier.
    @ViewBuilder
    private var longAnswer: some View {
        let text = BipRoomRevealText(
            text: line.text,
            reveal: line.reveal,
            isError: line.isError,
            fontSize: 18,
            weight: .regular,
            alignment: .leading
        )
        if snapshotTime != nil {
            text
                .frame(maxWidth: 560)
                .frame(maxHeight: Self.longAnswerMaxHeight, alignment: .top)
                .clipped()
        } else {
            let overflows = longAnswerHeight > Self.longAnswerMaxHeight
            ScrollView(.vertical) {
                text
                    .padding(.vertical, 2)
                    .onGeometryChange(for: CGFloat.self, of: { $0.size.height }) { height in
                        longAnswerHeight = height
                    }
            }
            .scrollIndicators(.automatic)
            .frame(maxWidth: 560)
            .frame(height: min(max(longAnswerHeight, 24), Self.longAnswerMaxHeight))
            .mask(
                LinearGradient(
                    stops: [
                        .init(color: .black, location: 0),
                        .init(color: .black, location: overflows ? 0.9 : 1),
                        .init(color: overflows ? .clear : .black, location: 1)
                    ],
                    startPoint: .top,
                    endPoint: .bottom
                )
            )
        }
    }
}

/// Answer words fading in on the same cascade as the glass panel, centered for headlines.
struct BipRoomRevealText: View {
    let text: String
    let reveal: BibTextReveal
    let isError: Bool
    let fontSize: CGFloat
    let weight: Font.Weight
    let alignment: TextAlignment

    @State private var settledCompletion: TimeInterval = -.infinity
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.bipSnapshotTime) private var snapshotTime

    var body: some View {
        let completion = reveal.completionTime
        let animating = !reduceMotion && snapshotTime == nil
            && settledCompletion != completion
            && ProcessInfo.processInfo.systemUptime < completion

        Group {
            if animating {
                TimelineView(.animation) { _ in
                    styled(Text(attributed(at: ProcessInfo.processInfo.systemUptime)))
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
                styled(Text(text).foregroundStyle(textColor))
            }
        }
        .textSelection(.enabled)
    }

    private func styled(_ base: Text) -> some View {
        base
            .font(.system(size: fontSize, weight: weight))
            .tracking(fontSize > 22 ? -0.6 : -0.2)
            .lineSpacing(fontSize * (fontSize > 22 ? 0.06 : 0.18))
            .multilineTextAlignment(alignment)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: alignment == .center ? .center : .leading)
    }

    private var textColor: Color {
        isError ? Color(bipHex: 0xFF8A93) : BipInk.bone
    }

    private func attributed(at now: TimeInterval) -> AttributedString {
        var result = AttributedString()
        for (index, token) in BibTextReveal.tokens(of: text).enumerated() {
            var run = AttributedString(token)
            run.foregroundColor = textColor.opacity(reveal.opacity(forToken: index, at: now))
            result.append(run)
        }
        return result
    }
}

/// "Thinking" with a soft light sweep in the eye color, at headline size.
struct BipRoomThinking: View {
    let size: CGFloat
    @Environment(\.bipEyeTheme) private var theme
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.bipSnapshotTime) private var snapshotTime

    var body: some View {
        let label = Text("Thinking")
            .font(.system(size: size, weight: .semibold))
            .tracking(-0.5)
        TimelineView(.animation(minimumInterval: nil, paused: reduceMotion || snapshotTime != nil)) { context in
            let time = snapshotTime ?? context.date.timeIntervalSinceReferenceDate
            let sweep = CGFloat((time * 0.7).truncatingRemainder(dividingBy: 1.0))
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

/// A thin mirrored waveform in the eye light while BIP listens, thinks or speaks.
struct BipLineWaveform: View {
    let mode: BibWaveform.Mode?
    @Environment(\.bipEyeTheme) private var theme
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.bipSnapshotTime) private var snapshotTime

    var body: some View {
        TimelineView(.animation(minimumInterval: nil, paused: mode == nil || reduceMotion || snapshotTime != nil)) { context in
            let time = snapshotTime ?? context.date.timeIntervalSinceReferenceDate
            Canvas { canvas, size in
                guard let mode else { return }
                let energy: Double = switch mode {
                case .listening: max(0.18, BibAudioLevelMeter.shared.level())
                case .speaking: BibWaveform.speechEnvelope(at: time)
                case .thinking: 0.4
                }
                let samples = BibWaveform.samples(
                    count: 56,
                    time: reduceMotion ? 0 : time,
                    energy: reduceMotion ? 0.3 : energy,
                    mode: mode
                )
                let mid = size.height / 2
                let amplitude = size.height / 2 - 2
                var path = Path()
                for (index, value) in samples.enumerated() {
                    let x = size.width * CGFloat(index) / CGFloat(samples.count - 1)
                    let point = CGPoint(x: x, y: mid - CGFloat(value) * amplitude)
                    if index == 0 { path.move(to: point) } else { path.addLine(to: point) }
                }
                for (index, value) in samples.enumerated().reversed() {
                    let x = size.width * CGFloat(index) / CGFloat(samples.count - 1)
                    path.addLine(to: CGPoint(x: x, y: mid + CGFloat(value) * amplitude))
                }
                path.closeSubpath()
                let fade = Gradient(colors: [theme.glow.opacity(0), theme.core, theme.glow.opacity(0)])
                var glow = canvas
                glow.addFilter(.blur(radius: 6))
                glow.fill(path, with: .linearGradient(fade, startPoint: .zero, endPoint: CGPoint(x: size.width, y: 0)))
                canvas.fill(path, with: .linearGradient(fade, startPoint: .zero, endPoint: CGPoint(x: size.width, y: 0)))
            }
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
}

// MARK: - Source line

/// Where the answer came from: this Mac, local chDB memory, or the web via Tavily.
struct BipSourceLine: View {
    let state: PlovAppState
    let isGreeting: Bool
    var openURL: @MainActor (URL) -> Void = { _ in }
    @State private var isHoveringLink = false

    var body: some View {
        HStack(spacing: 6) {
            content
        }
        .font(.system(size: 12))
        .foregroundStyle(BipInk.mute)
        .lineLimit(1)
    }

    @ViewBuilder
    private var content: some View {
        let sources = state.lastSearchSources
        if isGreeting {
            Image(systemName: state.connectionState == .connected ? "lock.fill" : "moon.zzz.fill")
                .font(.system(size: 9.5, weight: .bold))
            Text(state.connectionState == .connected ? "Runs on this Mac" : "Engine off · preview")
        } else if let first = sources.first {
            Image(systemName: "globe")
                .font(.system(size: 10.5, weight: .semibold))
            if let url = first.safeURL {
                Button {
                    openURL(url)
                } label: {
                    Text(first.domain.isEmpty ? first.title : first.domain)
                        .underline(isHoveringLink)
                        .foregroundStyle(BipInk.bone.opacity(0.9))
                }
                .buttonStyle(.plain)
                .onHover { isHoveringLink = $0 }
                .help("\(first.title)\n\(url.absoluteString)")
            } else {
                Text(first.domain.isEmpty ? first.title : first.domain)
            }
            if sources.count > 1 {
                Text(verbatim: "+\(sources.count - 1)")
            }
            Text(verbatim: "· \(BipLocalStats.formatBytes(state.lastCloudBytes)) sent to Tavily")
                .foregroundStyle(BipInk.faint)
        } else if state.lastAnswerWasOnline {
            Image(systemName: "cloud.fill")
                .font(.system(size: 9.5, weight: .bold))
                .foregroundStyle(Color(red: 0.56, green: 0.84, blue: 1.0))
            Text(verbatim: state.lastSourceLabel?.isEmpty == false ? (state.lastSourceLabel ?? "Online") : "Online")
                .font(.system(size: 11.5, weight: .semibold))
                .foregroundStyle(Color(red: 0.64, green: 0.88, blue: 1.0))
            if let latency = state.latencyMs, latency > 0 {
                Text(verbatim: "· \(BibAnswerText.latencyLabel(milliseconds: latency))")
                    .font(.system(size: 11.5, weight: .medium, design: .monospaced))
                    .foregroundStyle(BipInk.faint)
            }
        } else if state.lastCloudFallback {
            Image(systemName: "wifi.slash")
                .font(.system(size: 9.5, weight: .bold))
                .foregroundStyle(BipInk.think)
            Text("On this Mac · Offline fallback")
                .foregroundStyle(BipInk.think)
        } else if state.lastEventAction == "memory" {
            Image(systemName: "cylinder.split.1x2")
                .font(.system(size: 10.5, weight: .semibold))
            Text("From memory on this Mac")
            Text("· chDB").foregroundStyle(BipInk.faint)
        } else {
            Image(systemName: "lock.fill")
                .font(.system(size: 9.5, weight: .bold))
            Text(verbatim: localLabel)
                .font(.system(size: 11.5, weight: .medium, design: .monospaced))
            if state.connectionState != .connected {
                Text("· preview").foregroundStyle(BipInk.faint)
            }
        }
    }

    private var localLabel: String {
        let model = BipModelName.display(state.modelName).isEmpty
            ? "Qwen3.5-\(state.activeModelTier)"
            : BipModelName.display(state.modelName)
        if let latency = state.latencyMs, latency > 0 {
            return "\(BibAnswerText.latencyLabel(milliseconds: latency)) · \(model)"
        }
        return model
    }
}

// MARK: - Approval card

struct BipApprovalCard: View {
    let state: PlovAppState
    let approval: PendingApproval
    let actions: BipControlRoomActions

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(BipApprovalCopy.title(targetLabel: approval.targetLabel))
                .font(.system(size: 21, weight: .semibold))
                .tracking(-0.4)
                .foregroundStyle(BipInk.bone)
                .fixedSize(horizontal: false, vertical: true)
            Text(BipApprovalCopy.subtitle(
                appName: approval.appName,
                action: approval.action,
                targetLabel: approval.targetLabel,
                speech: approval.speech
            ))
            .font(.system(size: 13.5))
            .foregroundStyle(BipInk.mute)
            .lineSpacing(2)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.top, 8)

            HStack(spacing: 10) {
                Text(verbatim: meta)
                    .font(.system(size: 11.5, weight: .medium, design: .monospaced))
                    .foregroundStyle(BipInk.faint)
                    .lineLimit(1)
                Spacer(minLength: 12)
                Button(action: actions.decline) {
                    HStack(spacing: 7) {
                        Text("Cancel")
                        BipKeycap(text: "esc")
                    }
                }
                .buttonStyle(BipCapsuleButtonStyle(kind: .secondary))
                .disabled(state.isApprovalExecuting)
                Button(action: actions.approve) {
                    HStack(spacing: 7) {
                        Text(state.isApprovalExecuting ? "Pressing…" : "Approve")
                        if !state.isApprovalExecuting {
                            Image(systemName: "return")
                                .font(.system(size: 10.5, weight: .bold))
                                .opacity(0.7)
                        }
                    }
                }
                .buttonStyle(BipCapsuleButtonStyle(kind: .primary))
                .disabled(state.isApprovalExecuting)
            }
            .padding(.top, 18)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var meta: String {
        let model = BipModelName.display(approval.modelName ?? state.modelName)
        let latency = approval.latencyMs ?? state.latencyMs
        let parts = [latency.map { BibAnswerText.latencyLabel(milliseconds: $0) }, model.isEmpty ? nil : model]
        return parts.compactMap { $0 }.joined(separator: " · ")
    }
}

// MARK: - Teach steps

struct BipTeachSteps: View {
    let session: TeachSessionState
    @Environment(\.bipEyeTheme) private var theme

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(Array(session.steps.enumerated()), id: \.element.id) { index, step in
                HStack(alignment: .top, spacing: 12) {
                    ZStack {
                        Circle()
                            .fill(step.status == .active ? theme.accent.opacity(0.16) : BipInk.ink2)
                            .overlay(Circle().strokeBorder(step.status == .active ? theme.accent.opacity(0.7) : BipInk.line, lineWidth: 1))
                        if step.status == .completed {
                            Image(systemName: "checkmark")
                                .font(.system(size: 9.5, weight: .bold))
                                .foregroundStyle(BipInk.ok)
                        } else {
                            Text(verbatim: "\(step.step)")
                                .font(.system(size: 11, weight: .semibold, design: .monospaced))
                                .foregroundStyle(step.status == .active ? theme.accent : BipInk.mute)
                        }
                    }
                    .frame(width: 22, height: 22)

                    VStack(alignment: .leading, spacing: 2) {
                        Text(step.title)
                            .font(.system(size: 13.5, weight: step.status == .active ? .semibold : .regular))
                            .foregroundStyle(step.status == .active ? BipInk.bone : BipInk.mute)
                        if let hint = step.instruction, !hint.isEmpty, step.status == .active {
                            Text(hint)
                                .font(.system(size: 12))
                                .foregroundStyle(BipInk.mute)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    Spacer(minLength: 0)
                }
                .padding(.vertical, 7)
                if index < session.steps.count - 1 {
                    BipHairline().padding(.leading, 34)
                }
            }
        }
        .frame(maxWidth: 460)
        .animation(BipMotion.micro, value: session.activeStepIndex)
        .accessibilityElement(children: .contain)
        .accessibilityLabel(session.goal)
    }
}
