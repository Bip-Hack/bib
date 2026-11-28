import AppKit
import PlovCore
import SwiftUI

/// Offscreen visual check for the notch, answer panel and buddies:
/// `swift run PlovApp --bip-snapshots <dir>` renders each state with `ImageRenderer` at 2x
/// into PNGs. No window is ever created.
@MainActor
enum BipSnapshotRunner {
    static func runIfRequested(arguments: [String] = CommandLine.arguments) -> Bool {
        guard let flagIndex = arguments.firstIndex(of: "--bip-snapshots") else { return false }
        let outputPath = arguments.count > flagIndex + 1
            ? arguments[flagIndex + 1]
            : FileManager.default.currentDirectoryPath + "/bip-snapshots"
        let directory = URL(fileURLWithPath: outputPath, isDirectory: true)
        try? FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        BipSnapshotRenderer(directory: directory).renderAll()
        return true
    }
}

@MainActor
private struct BipSnapshotRenderer {
    let directory: URL
    let state: PlovAppState
    let snapshotTime: Double
    /// 14-inch MacBook Pro class camera housing.
    let cutout = HardwareCutout(width: 188, height: 32)

    init(directory: URL) {
        self.directory = directory
        let state = PlovAppState(environment: [:])
        state.persistsPreferences = false
        self.state = state

        // Pick a moment with the eyes open and at rest so frames are comparable.
        var time = 1000.0
        while BipEyeClock.blinkClosure(at: time) > 0 || abs(BipEyeClock.saccade(at: time).dx) > 0.05 {
            time += 0.37
        }
        self.snapshotTime = time
    }

    func renderAll() {
        typealias Scene = (String, NotchDockState, NotchEdge, Bool, BipEyeTheme, (PlovAppState, BibNotchModel) -> Void)
        let scenes: [Scene] = [
            ("01-folded", .collapsed, .top, true, .porcelain, { _, _ in }),
            ("02-peek", .peek, .top, true, .porcelain, { _, _ in }),
            ("03-peek-hint", .peek, .top, true, .porcelain, { _, model in model.showsHint = true }),
            ("04-stage-listening", .collapsed, .top, true, .porcelain, { state, _ in
                state.isVoiceListening = true
                state.voiceInputLevel.update(rms: 0.1)
            }),
            ("05-stage-thinking", .collapsed, .top, true, .porcelain, { state, _ in
                state.buddyState = .working
            }),
            ("06-stage-speaking", .collapsed, .top, true, .porcelain, { state, _ in
                state.isVoiceSpeaking = true
            }),
            ("07-stage-pointing", .collapsed, .top, true, .porcelain, { state, _ in
                state.beamMode = .active
                state.targetRect = TargetRect(x: 600, y: 320, width: 180, height: 36)
                state.actionLabel = "Search"
            }),
            ("08-plan-card", .collapsed, .top, true, .porcelain, { state, _ in
                state.pendingApproval = Self.sampleApproval(requiresConfirmation: false)
            }),
            ("09-plan-card-serious", .collapsed, .top, true, .porcelain, { state, _ in
                state.pendingApproval = Self.sampleApproval(requiresConfirmation: true)
            }),
            ("10-open", .expanded, .top, true, .porcelain, { state, _ in
                state.latencyMs = 239
            }),
            ("11-open-settings", .expanded, .top, true, .porcelain, { _, model in
                model.showsSettings = true
            }),
            ("12-open-settings-ice", .expanded, .top, true, .ice, { state, model in
                model.showsSettings = true
                state.isSpicyMode = false
                state.isCompareModeEnabled = true
            }),
            ("13-open-ember-answer", .expanded, .top, true, .ember, { state, _ in
                state.speech = "Found it. The export button is top right."
            }),
            ("14-permission-card", .expanded, .top, true, .porcelain, { state, _ in
                state.voicePermissionIssue = .microphone
            }),
            ("15-free-notch-open", .expanded, .top, false, .porcelain, { _, _ in }),
            ("16-free-notch-stage", .collapsed, .top, false, .porcelain, { state, _ in
                state.isVoiceListening = true
                state.voiceInputLevel.update(rms: 0.1)
            }),
            ("17-left-edge-stage", .collapsed, .left, false, .porcelain, { state, _ in
                state.buddyState = .working
            }),
            ("18-left-edge-open-settings", .expanded, .left, false, .porcelain, { _, model in
                model.showsSettings = true
            })
        ]

        for (name, dockState, edge, joined, theme, configure) in scenes {
            reset(dockState: dockState, theme: theme)
            let model = BibNotchModel()
            model.edge = edge
            model.joinedCutout = joined && edge == .top ? cutout : nil
            configure(state, model)
            saveNotch(name: name, model: model)
        }

        renderPanel()
        renderOverlays()
    }

    // MARK: Notch

    private func reset(dockState: NotchDockState, theme: BipEyeTheme) {
        state.notchStateMachine = NotchDockStateMachine(initialState: dockState)
        state.eyeTheme = theme
        state.beamMode = .idle
        state.buddyState = .default
        state.targetRect = nil
        state.actionLabel = nil
        state.speech = nil
        state.latencyMs = nil
        state.modelName = nil
        state.isVoiceListening = false
        state.voiceInputLevel.reset()
        state.liveTranscript = ""
        state.isVoiceSpeaking = false
        state.isVoiceEnabled = true
        state.isPaused = false
        state.isSpicyMode = true
        state.pendingApproval = nil
        state.commandAnswer = nil
        state.isCommandSubmitting = false
        state.lastErrorMessage = nil
        state.connectionState = .connected
        state.capturedTargetAppName = nil
        state.panelSession.reset()
        state.isCompareModeEnabled = false
        state.activeComparison = nil
        state.voicePermissionIssue = nil
        state.isGlassPanelOpen = false
    }

    private func saveNotch(name: String, model: BibNotchModel) {
        let panel = model.panelSize
        let sceneSize = CGSize(width: max(860, panel.width + 80), height: panel.height + 20)
        let actions = BibNotchActions(
            onApprove: {}, onAdjust: {}, onDecline: {}, onClear: {},
            onTalk: {}, onType: {}, onToggleVoice: {}, onOpenChat: {}, onCollapse: {}
        )
        let view = BipSnapshotDesktop(size: sceneSize, edge: model.edge, cutout: model.joinedCutout) {
            BibNotchView(state: state, model: model, actions: actions)
                .environment(\.notchRendersSettled, true)
        }
        save(view, size: sceneSize, name: name)
    }

    // MARK: Answer panel (BibGlassPanelView in the BIP language)

    private func renderPanel() {
        let scenes: [(String, BipEyeTheme, (PlovAppState, BibPanelPresentation) -> Void)] = [
            ("30-panel-bar", .porcelain, { _, _ in }),
            ("31-panel-bar-typed", .porcelain, { _, presentation in
                presentation.draft = "Where is the export button?"
            }),
            ("32-panel-listening", .porcelain, { state, _ in
                state.isVoiceListening = true
                state.panelSession.setUserText("Where is the export button", live: true)
            }),
            ("33-panel-thinking", .porcelain, { state, _ in
                state.panelSession.setUserText("Where is the export button?", live: false)
                state.panelSession.beginAwaitingAnswer()
            }),
            ("34-panel-answer", .porcelain, { state, _ in
                state.isSpicyMode = false
                state.latencyMs = 412
                state.modelName = "Qwen3.5-2B"
                state.panelSession.setUserText("What does this build error mean?", live: false)
                state.panelSession.setBibText(
                    "Your build failed because the signing team is missing.\n\nOpen the target settings, pick your team under Signing, and build again.",
                    revealInstantly: true
                )
                state.panelSession.finishBibTurn()
            }),
            ("35-panel-answer-smug", .porcelain, { state, _ in
                state.isSpicyMode = true
                state.latencyMs = 298
                state.modelName = "Qwen3.5-2B"
                state.panelSession.setUserText("Can you make this slide pop?", live: false)
                state.panelSession.setBibText(
                    "It already pops. It pops like a spreadsheet. Cut the second bullet and make the number bigger.",
                    revealInstantly: true
                )
                state.panelSession.finishBibTurn()
            }),
            ("36-panel-speaking", .porcelain, { state, _ in
                state.isVoiceSpeaking = true
                state.panelSession.setUserText("Summarise this tab", live: false)
                state.panelSession.setBibText(
                    "Three things: the launch moved to Friday, design review is at 3, and the beta list closes tonight.",
                    revealInstantly: true
                )
            }),
            ("37-panel-approval", .porcelain, { state, _ in
                state.panelSession.setUserText("Export this as a PDF", live: false)
                state.panelSession.setBibText("Found Export PDF in the File menu. Press it?", revealInstantly: true)
                state.panelSession.finishBibTurn()
                state.pendingApproval = Self.sampleApproval(requiresConfirmation: false)
            }),
            ("38-panel-danger", .porcelain, { state, _ in
                state.panelSession.setUserText("Pay the invoice", live: false)
                state.panelSession.setBibText(
                    "This moves 2,400 EUR. Confirm with the code sent to your phone.",
                    revealInstantly: true
                )
                state.panelSession.finishBibTurn()
                state.pendingApproval = Self.sampleApproval(requiresConfirmation: true)
            }),
            ("39-panel-error", .porcelain, { state, _ in
                state.panelSession.setUserText("Open my last screenshot", live: false)
                // Same turn `fail(_:)` creates, revealed instantly so the still frame shows it.
                state.panelSession.setBibText(
                    "I can't reach the local engine. Start it with start-sample.sh and ask again.",
                    isError: true,
                    revealInstantly: true
                )
                state.panelSession.finishBibTurn()
            }),
            ("40-panel-answer-ice", .ice, { state, _ in
                state.isCompareModeEnabled = true
                state.latencyMs = 356
                state.panelSession.setUserText("Which tab has the invoice?", live: false)
                state.panelSession.setBibText("The third tab, Stripe Dashboard.", revealInstantly: true)
                state.panelSession.finishBibTurn()
            })
        ]

        let metrics = BibGlassPanelMetrics()
        for (name, theme, configure) in scenes {
            reset(dockState: .collapsed, theme: theme)
            state.isTeachModeEnabled = false
            let presentation = BibPanelPresentation()
            presentation.isVisible = true
            configure(state, presentation)
            let panelSize = CGSize(width: metrics.expandedWidth + metrics.windowMargin * 2, height: 520)
            let view = BipSnapshotBackdrop(size: panelSize) {
                BibGlassPanelView(
                    state: state,
                    session: state.panelSession,
                    presentation: presentation,
                    metrics: metrics,
                    visibleScreenHeight: 900,
                    actions: BibGlassPanelActions(
                        close: {}, submit: { _ in }, approve: {}, declineApproval: {},
                        toggleMute: {}, toggleCompare: {}, tapMic: {}, panelFrameChanged: { _ in }
                    )
                )
                .frame(width: panelSize.width, height: panelSize.height)
            }
            save(view, size: panelSize, name: name)
        }
    }

    // MARK: Overlay pieces

    private func renderOverlays() {
        // The loaf buddy (flying cursor, compare, floating panel) in each eye state.
        reset(dockState: .collapsed, theme: .porcelain)
        let postures: [PlovGhostPosture] = [.idle, .listening, .thinking, .speaking, .point, .happy, .alert, .sleeping]
        let sheetSize = CGSize(width: 860, height: 150)
        let sheet = BipSnapshotBackdrop(size: sheetSize) {
            HStack(spacing: 26) {
                ForEach(postures, id: \.self) { posture in
                    VStack(spacing: 10) {
                        PlovGhostBuddyView(size: 58, posture: posture, animateContinuously: false)
                        Text(posture.rawValue)
                            .font(.system(size: 11))
                            .foregroundStyle(.white.opacity(0.8))
                    }
                }
            }
        }
        save(sheet, size: sheetSize, name: "50-loaf-buddy-moods")

        // Base vs BIP compare overlay with scoreboard.
        reset(dockState: .collapsed, theme: .porcelain)
        state.startDemoComparePreview()
        if let comparison = state.activeComparison {
            let screen = CGRect(x: 0, y: 0, width: 1512, height: 982)
            let compare = BipSnapshotBackdrop(size: CGSize(width: 1512, height: 640)) {
                CompareOverlayLayerView(
                    comparison: comparison,
                    scoreboard: CompareScoreboard(
                        rounds: 6, baseCorrect: 3, baseIncorrect: 3, bibCorrect: 6, bibIncorrect: 0,
                        baseAccuracyPct: 50, bibAccuracyPct: 100, baseAvgMs: 342, bibAvgMs: 184,
                        bibWins: 3, baseWins: 0, ties: 3
                    ),
                    trainedAvailable: true,
                    screenFrame: screen,
                    primaryScreenHeight: screen.height,
                    topSafeInset: 32,
                    isPrimaryScreen: true
                )
                .frame(width: screen.width, height: 640, alignment: .top)
                .clipped()
            }
            save(compare, size: CGSize(width: 1512, height: 640), name: "51-compare-overlay")
        }

    }

    // MARK: Output

    static func sampleApproval(requiresConfirmation: Bool) -> PendingApproval {
        PendingApproval(
            actionId: "snapshot",
            action: requiresConfirmation ? "click" : "click",
            targetLabel: requiresConfirmation ? "Send 2,400 EUR" : "Export PDF",
            appName: requiresConfirmation ? "Banking" : "Preview",
            speech: requiresConfirmation
                ? "This moves money. Confirm with the code sent to your phone."
                : "I found Export PDF in the File menu. Press it?",
            text: nil,
            keys: nil,
            query: nil,
            risk: requiresConfirmation ? "high_2fa" : "safe",
            requiresConfirmation: requiresConfirmation,
            safetyReason: nil,
            latencyMs: 238,
            axMs: 21,
            llmMs: 204,
            modelName: "Qwen3.5-2B"
        )
    }

    private func save<V: View>(_ view: V, size: CGSize, name: String) {
        let content = view
            .frame(width: size.width, height: size.height)
            .environment(\.bipSnapshotTime, snapshotTime)
            .environment(\.colorScheme, .dark)
        let renderer = ImageRenderer(content: content)
        renderer.scale = 2
        renderer.proposedSize = ProposedViewSize(size)
        guard let image = renderer.cgImage else {
            print("snapshot failed: \(name)")
            return
        }
        let bitmap = NSBitmapImageRep(cgImage: image)
        guard let data = bitmap.representation(using: .png, properties: [:]) else { return }
        let url = directory.appendingPathComponent("\(name).png")
        do {
            try data.write(to: url)
            print("wrote \(url.path)")
        } catch {
            print("write failed \(url.path): \(error.localizedDescription)")
        }
    }
}

/// Fake desktop: wallpaper, translucent menu bar and the physical camera housing, so the
/// snapshots show whether collapsed BIP really disappears into the hardware.
/// Fake desktop: wallpaper, translucent menu bar and the physical camera housing, so the
/// snapshots show the notch where it lives.
private struct BipSnapshotDesktop<Content: View>: View {
    let size: CGSize
    let edge: NotchEdge
    let cutout: HardwareCutout?
    @ViewBuilder let content: Content

    var body: some View {
        ZStack(alignment: edge == .left ? .leading : .top) {
            LinearGradient(
                colors: [Color(bipHex: 0x3A4654), Color(bipHex: 0x6E6257), Color(bipHex: 0xA88A6C)],
                startPoint: .topLeading,
                endPoint: .bottomTrailing
            )

            HStack(spacing: 18) {
                Image(systemName: "apple.logo").font(.system(size: 13, weight: .semibold))
                Text("Finder").font(.system(size: 13, weight: .bold))
                Text("File")
                Text("Edit")
                Text("View")
                Spacer()
                Image(systemName: "wifi")
                Text("Sat 29 Nov  11:41")
            }
            .font(.system(size: 13))
            .foregroundStyle(.white.opacity(0.92))
            .padding(.horizontal, 16)
            .frame(height: cutout?.height ?? 24)
            .frame(maxHeight: .infinity, alignment: .top)
            .background(alignment: .top) {
                Color.black.opacity(0.18).frame(height: cutout?.height ?? 24)
            }

            if let cutout {
                // Physical camera housing.
                UnevenRoundedRectangle(bottomLeadingRadius: 8, bottomTrailingRadius: 8, style: .continuous)
                    .fill(Color.black)
                    .frame(width: cutout.width, height: cutout.height)
                    .frame(maxHeight: .infinity, alignment: .top)
            }

            content
                .frame(maxHeight: .infinity, alignment: edge == .left ? .center : .top)
        }
        .frame(width: size.width, height: size.height)
        .clipped()
    }
}

private struct BipSnapshotBackdrop<Content: View>: View {
    let size: CGSize
    @ViewBuilder let content: Content

    var body: some View {
        ZStack {
            LinearGradient(
                colors: [Color(bipHex: 0x3A4654), Color(bipHex: 0x6E6257), Color(bipHex: 0xA88A6C)],
                startPoint: .topLeading,
                endPoint: .bottomTrailing
            )
            content
        }
        .frame(width: size.width, height: size.height)
    }
}
