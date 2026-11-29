import AppKit
import PlovCore
import SwiftUI

/// The right-hand rail: engine status, settings as quiet rows with hairlines (the same rows as
/// the notch's settings), and what running locally actually bought you. Deeper settings live in
/// the native Settings window; rows link there instead of duplicating it.
struct BipControlRoomRail: View {
    let state: PlovAppState
    let settings: BibSettings
    let model: BipControlRoomModel
    let actions: BipControlRoomActions

    var body: some View {
        BipRoomScroll {
            VStack(alignment: .leading, spacing: 0) {
                settingsSection
                localSection
                    .padding(.top, 30)
            }
            .padding(.horizontal, 24)
            .padding(.top, 6)
            .padding(.bottom, 28)
        }
    }

    // MARK: Settings

    private var settingsSection: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                BipRoomSectionTitle(text: "Settings")
                Spacer()
                BipLinkButton(title: "All settings", systemImage: "arrow.up.right") {
                    actions.openSettings(nil)
                }
                .help("Open the Settings window")
            }
            .padding(.bottom, 4)

            BipEngineRow(state: state, model: model, actions: actions)

            BipRoomRow(title: "Voice replies", detail: voiceDetail) {
                BipRoomSwitch(isOn: state.isVoiceEnabled, label: "Voice replies") { actions.setVoiceReplies($0) }
            }

            if state.isVoiceOnlineConfigured {
                BipRoomRow(title: "Voice engine", detail: "Online sounds better. This Mac keeps it private.") {
                    BipRoomSegmented(
                        options: [(false, "This Mac"), (true, "Online")],
                        selection: state.voiceProvider == "online_gradium",
                        label: "Voice engine"
                    ) { actions.setVoiceOnline($0) }
                }
            }

            BipRoomRow(title: "Personality", detail: state.isSpicyMode ? "Playful, a little rude" : "Polite. Safe for a jury.") {
                BipRoomSegmented(
                    options: [(true, "Spicy"), (false, "Clean")],
                    selection: state.isSpicyMode,
                    label: "Personality"
                ) { actions.setSpicy($0) }
            }

            BipRoomRow(title: "Online research", detail: researchDetail) {
                BipRoomSwitch(
                    isOn: settings.tavilyEnabled && !settings.offlineOnly,
                    label: "Online research",
                    isEnabled: !settings.offlineOnly
                ) { actions.setResearch($0) }
            }

            BipRoomRow(title: "Compare", keyHint: "⌥⌘C", detail: "Runs Base next to BIP on every command") {
                BipRoomSwitch(isOn: state.isCompareModeEnabled, label: "Compare Base vs BIP") { actions.setCompare($0) }
            }

            BipRoomRow(title: "Actions", detail: settings.dryRun ? "Plans and points. Presses nothing." : "Presses after you approve") {
                BipRoomSegmented(
                    options: [(true, "Dry run"), (false, "Execute")],
                    selection: settings.dryRun,
                    label: "Actions"
                ) { actions.setDryRun($0) }
            }

            BipRoomRow(title: "Model", detail: modelDetail) {
                Button {
                    actions.openSettings(.models)
                } label: {
                    HStack(spacing: 6) {
                        Text(verbatim: state.activeModelTier)
                            .font(.system(size: 12.5, weight: .semibold, design: .monospaced))
                            .foregroundStyle(BipInk.bone)
                        Image(systemName: "chevron.right")
                            .font(.system(size: 9, weight: .bold))
                            .foregroundStyle(BipInk.faint)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .help("Local models in Settings")
            }

            BipRoomRow(title: "Eye color", detail: state.eyeTheme.displayName) {
                HStack(spacing: 9) {
                    ForEach(BipEyeTheme.allCases, id: \.self) { theme in
                        BipEyeSwatch(theme: theme, isSelected: theme == state.eyeTheme) {
                            actions.setTheme(theme)
                        }
                    }
                }
            }

            BipRoomRow(
                title: "Nap",
                detail: state.isPaused ? "Asleep. Ask anything to wake it." : "Rests until you ask",
                showsHairline: false
            ) {
                BipRoomSwitch(isOn: state.isPaused, label: "Nap") { actions.setNap($0) }
            }
        }
    }

    private var voiceDetail: String {
        if !state.isVoiceEnabled { return "Off. BIP answers in text." }
        return state.voiceProvider == "online_gradium" ? "Gradium, online" : "Phonon, on this Mac"
    }

    private var researchDetail: String {
        if let notice = model.researchNotice { return notice }
        if settings.offlineOnly { return "Off. Offline-only is on in Settings." }
        if !settings.tavilyEnabled { return "Off. Nothing leaves this Mac." }
        if state.connectionState == .connected && !state.isTavilyConfigured {
            return "On, but no TAVILY_API_KEY in .env yet"
        }
        return "Tavily, for factual questions only"
    }

    private var modelDetail: String {
        let name = BipModelName.display(state.modelName)
        let base = name.isEmpty ? "Qwen3.5-\(state.activeModelTier)" : name
        return "\(base), steps up to Distil 4B when it needs to"
    }

    // MARK: On this Mac

    private var localSection: some View {
        let stats = model.stats
        return VStack(alignment: .leading, spacing: 0) {
            BipRoomSectionTitle(text: "On this Mac")
                .padding(.bottom, 12)

            Text(stats.savedSummary)
                .font(.system(size: 18, weight: .semibold))
                .tracking(-0.3)
                .foregroundStyle(BipInk.bone)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 0) {
                Text(verbatim: "\(stats.actionsToday)").monospacedDigit().foregroundStyle(BipInk.bone.opacity(0.85))
                Text(" actions today")
                Text("  ·  ").foregroundStyle(BipInk.faint)
                Text(verbatim: "\(stats.offlineActions)").monospacedDigit().foregroundStyle(BipInk.bone.opacity(0.85))
                Text(" offline, ")
                Text(verbatim: "\(stats.onlineActions)").monospacedDigit().foregroundStyle(BipInk.bone.opacity(0.85))
                Text(" online")
            }
            .font(.system(size: 12))
            .foregroundStyle(BipInk.mute)
            .padding(.top, 5)

            Button("Ask BIP about today") { actions.ask(BipTryPrompt.memoryPrompt) }
                .buttonStyle(BipQuietSmallButtonStyle())
                .disabled(state.isCommandSubmitting || state.activeSafetyHold != nil)
                .padding(.top, 12)

            VStack(spacing: 12) {
                BipLatencyBar(label: "BIP, median", value: BipLocalStats.millisecondsLabel(stats.p50Ms), fraction: stats.localBarFraction, isLocal: true)
                BipLatencyBar(label: "Cloud agent", value: BipLocalStats.millisecondsLabel(stats.cloudMs), fraction: 1, isLocal: false)
            }
            .padding(.top, 20)

            VStack(spacing: 0) {
                factRow("Faster than the cloud", stats.speedupLabel)
                factRow("Sent to the cloud", BipLocalStats.formatBytes(stats.cloudBytes))
                factRow("Risky actions held", "\(stats.blockedHighRisk)")
                factRow("Runs logged", "\(stats.totalRuns)", hairline: false)
            }
            .padding(.top, 16)

            subheading("Apps you ask about")
            if stats.topApps.isEmpty {
                emptyNote("Ask BIP something in any app and it shows up here.")
            } else {
                VStack(spacing: 10) {
                    ForEach(stats.topApps.prefix(4)) { app in
                        BipAppUsageRow(app: app)
                    }
                }
            }

            subheading("Recent")
            if stats.recentActions.isEmpty {
                emptyNote("Nothing yet. Every action BIP takes is logged here, on this Mac only.")
            } else {
                VStack(spacing: 0) {
                    ForEach(Array(stats.recentActions.prefix(5).enumerated()), id: \.offset) { index, item in
                        BipRecentRow(item: item, showsHairline: index < min(5, stats.recentActions.count) - 1)
                    }
                }
            }

            Text(stats.isLive
                 ? "Live from \(stats.engineLabel) on this Mac."
                 : "Estimated in this window. Start the engine for the live log.")
                .font(.system(size: 11))
                .foregroundStyle(BipInk.faint)
                .padding(.top, 18)
        }
    }

    private func factRow(_ name: String, _ value: String, hairline: Bool = true) -> some View {
        VStack(spacing: 0) {
            HStack {
                Text(name).font(.system(size: 12.5)).foregroundStyle(BipInk.mute)
                Spacer()
                Text(verbatim: value)
                    .font(.system(size: 12.5, weight: .medium, design: .monospaced))
                    .foregroundStyle(BipInk.bone)
            }
            .padding(.vertical, 8)
            if hairline { BipHairline() }
        }
    }

    private func subheading(_ text: String) -> some View {
        Text(text)
            .font(.system(size: 12.5, weight: .semibold))
            .foregroundStyle(BipInk.bone.opacity(0.85))
            .padding(.top, 22)
            .padding(.bottom, 10)
    }

    private func emptyNote(_ text: String) -> some View {
        Text(text)
            .font(.system(size: 12))
            .foregroundStyle(BipInk.faint)
            .fixedSize(horizontal: false, vertical: true)
    }
}

// MARK: - Rows

/// Engine status. Offline, it carries the one command that fixes it, ready to copy.
struct BipEngineRow: View {
    let state: PlovAppState
    let model: BipControlRoomModel
    let actions: BipControlRoomActions

    static let startCommand = "./start-sample.sh"

    var body: some View {
        let connected = state.connectionState == .connected
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 14) {
                VStack(alignment: .leading, spacing: 3) {
                    Text("Engine").font(.system(size: 13, weight: .medium)).foregroundStyle(BipInk.bone)
                    Text(connected ? "Running on this Mac" : (state.connectionState == .connecting ? "Looking for it on this Mac…" : "Not running. BIP waits in preview."))
                        .font(.system(size: 11.5))
                        .foregroundStyle(BipInk.mute)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                HStack(spacing: 6) {
                    Circle()
                        .fill(connected ? BipInk.ok : BipInk.faint)
                        .frame(width: 6, height: 6)
                        .shadow(color: connected ? BipInk.ok.opacity(0.7) : .clear, radius: 3)
                    Text(verbatim: connected ? ":\(state.engineBaseURL.port ?? 8765)" : "Offline")
                        .font(.system(size: 11.5, weight: .medium, design: connected ? .monospaced : .default))
                        .foregroundStyle(connected ? BipInk.bone : BipInk.mute)
                }
                .padding(.horizontal, 10)
                .frame(height: 24)
                .background(Capsule(style: .continuous).fill(BipInk.ink2).overlay(Capsule().strokeBorder(BipInk.line, lineWidth: 0.5)))
            }
            if !connected {
                Button(action: actions.copyStartCommand) {
                    HStack {
                        Text(verbatim: Self.startCommand)
                            .font(.system(size: 12.5, weight: .medium, design: .monospaced))
                            .foregroundStyle(BipInk.bone)
                        Spacer()
                        Image(systemName: model.copiedStartCommand ? "checkmark" : "doc.on.doc")
                            .font(.system(size: 11, weight: .semibold))
                            .foregroundStyle(model.copiedStartCommand ? BipInk.ok : BipInk.mute)
                            .contentTransition(.symbolEffect(.replace))
                    }
                    .padding(.horizontal, 12)
                    .frame(height: 34)
                    .background(
                        RoundedRectangle(cornerRadius: 10, style: .continuous)
                            .fill(BipInk.ink2)
                            .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).strokeBorder(BipInk.lineStrong, lineWidth: 0.5))
                    )
                    .contentShape(Rectangle())
                }
                .buttonStyle(BipPressStyle())
                .help(model.copiedStartCommand ? "Copied" : "Copy the start command, then run it in the repo")
                .padding(.top, 10)
            }
        }
        .padding(.vertical, 11)
        .overlay(alignment: .bottom) { BipHairline() }
    }
}

struct BipEyeSwatch: View {
    let theme: BipEyeTheme
    let isSelected: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Circle()
                .fill(theme.swatchFill)
                .frame(width: 18, height: 18)
                .padding(3)
                .overlay(Circle().strokeBorder(isSelected ? theme.accent.opacity(0.85) : Color.clear, lineWidth: 1.25))
                .shadow(color: theme.glow.opacity(isSelected ? 0.45 : 0), radius: 5)
                .contentShape(Circle())
        }
        .buttonStyle(BipPressStyle())
        .help(theme.displayName)
        .accessibilityLabel(theme.displayName)
        .accessibilityAddTraits(isSelected ? [.isSelected] : [])
        .animation(BipMotion.micro, value: isSelected)
    }
}

struct BipLatencyBar: View {
    let label: String
    let value: String
    let fraction: Double
    let isLocal: Bool

    @Environment(\.bipEyeTheme) private var theme

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(label).font(.system(size: 12)).foregroundStyle(BipInk.mute)
                Spacer()
                Text(verbatim: value)
                    .font(.system(size: 12, weight: .medium, design: .monospaced))
                    .foregroundStyle(isLocal ? BipInk.bone : BipInk.mute)
            }
            GeometryReader { proxy in
                ZStack(alignment: .leading) {
                    Capsule().fill(BipInk.ink2)
                    Capsule()
                        .fill(isLocal ? AnyShapeStyle(theme.accent) : AnyShapeStyle(BipInk.faint.opacity(0.7)))
                        .frame(width: max(5, proxy.size.width * fraction))
                        .shadow(color: isLocal ? theme.glow.opacity(0.5) : .clear, radius: 4)
                }
            }
            .frame(height: 5)
            .animation(BipMotion.morph, value: fraction)
        }
    }
}

struct BipAppUsageRow: View {
    let app: BipAppUsage

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack {
                Text(app.appName).font(.system(size: 12.5)).foregroundStyle(BipInk.bone).lineLimit(1)
                Spacer()
                Text(verbatim: "\(app.actions)× \(app.topAction)")
                    .font(.system(size: 11.5, weight: .medium, design: .monospaced))
                    .foregroundStyle(BipInk.mute)
            }
            GeometryReader { proxy in
                ZStack(alignment: .leading) {
                    Capsule().fill(BipInk.ink2)
                    Capsule()
                        .fill(BipInk.bone.opacity(0.35))
                        .frame(width: proxy.size.width * max(0.06, min(1, app.sharePct / 100)))
                }
            }
            .frame(height: 3)
        }
    }
}

struct BipRecentRow: View {
    let item: BipRecentAction
    let showsHairline: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: 3) {
                HStack {
                    Text(item.appName).font(.system(size: 12, weight: .medium)).foregroundStyle(BipInk.bone.opacity(0.9))
                    Spacer()
                    HStack(spacing: 4) {
                        if item.online {
                            Image(systemName: "globe").font(.system(size: 9.5, weight: .semibold))
                        }
                        Text(verbatim: "\(item.totalMs) ms")
                            .font(.system(size: 11, weight: .medium, design: .monospaced))
                    }
                    .foregroundStyle(BipInk.faint)
                }
                Text(item.prompt.isEmpty ? item.action : item.prompt)
                    .font(.system(size: 12))
                    .foregroundStyle(BipInk.mute)
                    .lineLimit(1)
                    .truncationMode(.tail)
                    .help(item.prompt)
            }
            .padding(.vertical, 8)
            if showsHairline { BipHairline() }
        }
    }
}

// MARK: - Compare

/// Base vs BIP: every command runs on the stock model and on BIP's distilled one, side by side,
/// with a running score. Verdicts can be flipped by hand on stage. ⌥⌘C toggles it.
struct BipCompareSection: View {
    let state: PlovAppState
    let actions: BipControlRoomActions

    var body: some View {
        let board = state.compareScoreboard
        let fallback = !state.isTrainedModelAvailable || state.isTrainedFallbackToBase
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 12) {
                BipRoomSectionTitle(text: "Base vs BIP")
                Text(verbatim: "\(board.baseCorrect)/\(board.rounds)")
                    .font(.system(size: 12.5, weight: .semibold, design: .monospaced))
                    .foregroundStyle(BipInk.mute)
                + Text("  vs  ").font(.system(size: 11)).foregroundStyle(BipInk.faint)
                + Text(verbatim: "\(board.bibCorrect)/\(board.rounds)")
                    .font(.system(size: 12.5, weight: .semibold, design: .monospaced))
                    .foregroundStyle(BipInk.bone)
                Text(fallback ? "Base fallback" : "Trained model")
                    .font(.system(size: 11, weight: .medium))
                    .foregroundStyle(fallback ? BipInk.think : BipInk.ok)
                    .padding(.horizontal, 8)
                    .frame(height: 20)
                    .background(Capsule().fill((fallback ? BipInk.think : BipInk.ok).opacity(0.1)))
                    .help(fallback
                          ? "No trained model found yet (BIB_TRAINED_MODEL_PATH). BIP falls back to Base."
                          : "The distilled BIP model is loaded locally")
                Spacer()
                Button {
                    actions.runCompareDemo()
                } label: {
                    HStack(spacing: 5) {
                        Image(systemName: "play.fill").font(.system(size: 8.5, weight: .bold))
                        Text("Demo")
                    }
                }
                .buttonStyle(BipQuietSmallButtonStyle())
                .disabled(state.isCommandSubmitting)
                if board.rounds > 0 {
                    Button(action: actions.resetCompare) {
                        Image(systemName: "arrow.counterclockwise").font(.system(size: 11, weight: .semibold))
                    }
                    .buttonStyle(BipQuietSmallButtonStyle())
                    .help("Reset score")
                }
            }

            if let comparison = state.activeComparison {
                let faster = BipCompareMath.fasterFactor(baseMs: comparison.base.latencyMs, bipMs: comparison.bib.latencyMs)
                HStack(alignment: .top, spacing: 12) {
                    BipCompareSide(name: "Base", result: comparison.base, faster: nil, isBip: false) {
                        actions.flipVerdict("base")
                    }
                    BipCompareSide(name: "BIP", result: comparison.bib, faster: faster, isBip: true) {
                        actions.flipVerdict("bib")
                    }
                }
            } else {
                HStack(spacing: 6) {
                    Text("Ask anything and both models answer side by side. Or run the demo.")
                    BipKeycap(text: "⌥⌘C")
                    Text("turns this off.")
                }
                .font(.system(size: 12.5))
                .foregroundStyle(BipInk.mute)
            }
        }
    }
}

struct BipCompareSide: View {
    let name: String
    let result: CompareSideResult
    let faster: String?
    let isBip: Bool
    let onFlip: () -> Void

    @Environment(\.bipEyeTheme) private var theme

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                HStack(spacing: 7) {
                    Circle()
                        .fill(isBip ? theme.accent : BipInk.think)
                        .frame(width: 6, height: 6)
                    Text(name).font(.system(size: 13, weight: .semibold)).foregroundStyle(BipInk.bone)
                }
                Spacer()
                Button(action: onFlip) {
                    HStack(spacing: 4) {
                        Image(systemName: result.correct ? "checkmark" : "xmark").font(.system(size: 9.5, weight: .bold))
                        Text(result.correct ? "Right" : "Wrong")
                    }
                    .font(.system(size: 11.5, weight: .semibold))
                    .foregroundStyle(result.correct ? BipInk.ok : Color(bipHex: 0xFF8A93))
                    .padding(.horizontal, 9)
                    .frame(height: 22)
                    .background(Capsule().fill((result.correct ? BipInk.ok : BipInk.danger).opacity(0.1)))
                    .contentShape(Capsule())
                }
                .buttonStyle(BipPressStyle())
                .help("Flip this verdict")
                .accessibilityLabel("\(name): \(result.correct ? "right" : "wrong"). Flip verdict")
            }
            HStack(spacing: 6) {
                Text(verbatim: result.action.lowercased())
                    .font(.system(size: 11.5, weight: .medium, design: .monospaced))
                    .foregroundStyle(BipInk.mute)
                Text(result.targetLabel.isEmpty ? "No valid target" : result.targetLabel)
                    .font(.system(size: 14, weight: .medium))
                    .foregroundStyle(BipInk.bone)
                    .lineLimit(1)
            }
            HStack(spacing: 8) {
                if result.latencyMs > 0 {
                    Text(verbatim: "\(result.latencyMs) ms")
                        .font(.system(size: 11.5, weight: .medium, design: .monospaced))
                        .foregroundStyle(BipInk.mute)
                }
                if let faster {
                    Text(verbatim: "\(faster)× faster")
                        .font(.system(size: 11.5, weight: .semibold))
                        .foregroundStyle(theme.accent)
                }
            }
            if let reason = result.reason, !reason.isEmpty {
                Text(reason)
                    .font(.system(size: 11.5))
                    .foregroundStyle(BipInk.faint)
                    .lineLimit(2)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(BipInk.ink1)
                .overlay(
                    RoundedRectangle(cornerRadius: 16, style: .continuous)
                        .strokeBorder(isBip ? theme.accent.opacity(0.28) : BipInk.line, lineWidth: 0.75)
                )
        )
    }
}
