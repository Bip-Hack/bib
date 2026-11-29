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
        let renderer = BipSnapshotRenderer(directory: directory)
        // `--bip-snapshots <dir> answer` renders only the notch-answer set, `polish` the notch at
        // real MacBook Air 15" geometry (cutout outlined), `room` only the control room.
        let extra = arguments.dropFirst(flagIndex + 2)
        if extra.contains("answer") {
            renderer.renderNotchAnswers()
        } else if extra.contains("polish") {
            renderer.renderPolish()
        } else if extra.contains("room") {
            renderer.renderControlRoom()
        } else {
            renderer.renderAll()
            renderer.renderNotchAnswers()
            renderer.renderControlRoom()
        }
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
        state.isNotchAnswerVisible = false
        state.activeModelTier = "2B"
        state.safetyHold = nil
        state.lastSearchSources = []
        state.lastCloudBytes = 0
        state.lastEventAction = ""
        state.teachSession = nil
        state.compareScoreboard = .empty
        state.isApprovalExecuting = false
    }

    // MARK: Answers out of the notch

    private static let shortAnswer = "Not much! Just hanging out in your notch. What are we working on?"
    private static let longAnswer = """
        Your build failed because the signing team is missing for the app target.

        Open the target settings, pick your team under Signing & Capabilities, then build again. \
        If the team list is empty, sign in to your Apple ID in Xcode settings first.
        """

    /// MacBook Air 15": 1710 pt wide screen, camera cutout about 200 x 32 pt.
    func renderPolish() {
        let air15 = HardwareCutout(width: 200, height: 32)
        func model() -> BibNotchModel {
            let model = BibNotchModel()
            model.edge = .top
            model.joinedCutout = air15
            return model
        }
        typealias Scene = (String, NotchDockState, (PlovAppState, BibNotchModel) -> Void)
        let scenes: [Scene] = [
            ("p01-folded", .collapsed, { _, _ in }),
            ("p02-peek", .peek, { _, _ in }),
            ("p03-hover-hint", .peek, { _, model in model.showsHint = true }),
            ("p04-listening", .collapsed, { state, _ in
                state.isVoiceListening = true
                state.voiceInputLevel.update(rms: 0.1)
            }),
            ("p05-thinking", .collapsed, { state, _ in state.buddyState = .working }),
            ("p06-thinking-8b", .collapsed, { state, _ in
                state.buddyState = .working
                state.activeModelTier = "8B"
            }),
            ("p07-speaking", .collapsed, { state, _ in state.isVoiceSpeaking = true }),
            ("p08-pointing-clear", .collapsed, { state, _ in
                state.beamMode = .active
                state.targetRect = TargetRect(x: 600, y: 320, width: 180, height: 36)
                state.actionLabel = "Search"
            }),
            ("p09-open", .expanded, { state, _ in state.latencyMs = 239 }),
            ("p10-short-answer", .collapsed, { state, _ in
                self.seedAnswer(Self.shortAnswer, prompt: "Hey, what's up?")
                state.isNotchAnswerVisible = true
                state.isVoiceSpeaking = true
            }),
            ("p11-plan-card", .collapsed, { state, _ in
                state.pendingApproval = Self.sampleApproval(requiresConfirmation: false)
            })
        ]
        for (name, dockState, configure) in scenes {
            reset(dockState: dockState, theme: .porcelain)
            let notch = model()
            configure(state, notch)
            let sceneSize = CGSize(width: 900, height: 440)
            let view = BipSnapshotDesktop(size: sceneSize, edge: .top, cutout: air15, outlinesCutout: true) {
                BibNotchView(state: state, model: notch, actions: noopNotchActions)
                    .environment(\.notchRendersSettled, true)
            }
            save(view, size: sceneSize, name: name)
        }
    }

    func renderNotchAnswers() {
        let notchModel: (NotchEdge, Bool) -> BibNotchModel = { edge, joined in
            let model = BibNotchModel()
            model.edge = edge
            model.joinedCutout = joined && edge == .top ? cutout : nil
            return model
        }

        // 1. Listening: the notch pill with the waveform between the eyes.
        reset(dockState: .collapsed, theme: .porcelain)
        state.isVoiceListening = true
        state.voiceInputLevel.update(rms: 0.1)
        saveComposite(name: "a01-listening", model: notchModel(.top, true))

        // 2. Short answer growing out of the notch (speaking, then settled).
        reset(dockState: .collapsed, theme: .porcelain)
        seedAnswer(Self.shortAnswer, prompt: "Hey, what's up?")
        state.isNotchAnswerVisible = true
        state.isVoiceSpeaking = true
        saveComposite(name: "a02-short-answer-speaking", model: notchModel(.top, true))
        state.isVoiceSpeaking = false
        saveComposite(name: "a03-short-answer", model: notchModel(.top, true))

        // 3. Short -> panel expand: the notch answer, the panel dropping out of it, settled.
        for (index, scale) in [0.25, 0.6].enumerated() {
            reset(dockState: .collapsed, theme: .porcelain)
            seedAnswer(Self.shortAnswer, prompt: "Hey, what's up?")
            state.isGlassPanelOpen = true
            saveComposite(name: "a0\(4 + index)-expand-\(Int(scale * 100))", model: notchModel(.top, true), panelScaleY: scale)
        }
        reset(dockState: .collapsed, theme: .porcelain)
        seedAnswer(Self.shortAnswer, prompt: "Hey, what's up?")
        state.isGlassPanelOpen = true
        saveComposite(name: "a06-expand-settled", model: notchModel(.top, true), panelScaleY: 1)

        // 4. Long answer in the attached panel, while speaking (waveform clipped, Clear inside).
        reset(dockState: .collapsed, theme: .porcelain)
        seedAnswer(Self.longAnswer, prompt: "What does this build error mean?")
        state.isGlassPanelOpen = true
        state.isVoiceSpeaking = true
        state.beamMode = .active
        state.targetRect = TargetRect(x: 600, y: 320, width: 180, height: 36)
        saveComposite(name: "a07-long-answer-panel", model: notchModel(.top, true), panelScaleY: 1)

        // 5. Approval and danger in the attached panel.
        reset(dockState: .collapsed, theme: .porcelain)
        seedAnswer("Found Export PDF in the File menu. Press it?", prompt: "Export this as a PDF")
        state.pendingApproval = Self.sampleApproval(requiresConfirmation: false)
        state.isGlassPanelOpen = true
        saveComposite(name: "a08-approval-panel", model: notchModel(.top, true), panelScaleY: 1)

        reset(dockState: .collapsed, theme: .porcelain)
        seedAnswer("This moves 2,400 EUR. Confirm with the code sent to your phone.", prompt: "Pay the invoice")
        state.pendingApproval = Self.sampleApproval(requiresConfirmation: true)
        state.isGlassPanelOpen = true
        saveComposite(name: "a09-danger-panel", model: notchModel(.top, true), panelScaleY: 1)

        // 6. Type-to-BIP bar hanging from the notch.
        reset(dockState: .collapsed, theme: .porcelain)
        state.isGlassPanelOpen = true
        saveComposite(name: "a10-bar-attached", model: notchModel(.top, true), panelScaleY: 1)

        // 7. Mac without a notch: the free notch at top center answers the same way.
        reset(dockState: .collapsed, theme: .porcelain)
        seedAnswer(Self.shortAnswer, prompt: "Hey, what's up?")
        state.isNotchAnswerVisible = true
        state.latencyMs = 412
        saveComposite(name: "a11-no-notch-short-answer", model: notchModel(.top, false))
        reset(dockState: .collapsed, theme: .porcelain)
        seedAnswer(Self.longAnswer, prompt: "What does this build error mean?")
        state.isGlassPanelOpen = true
        saveComposite(name: "a12-no-notch-long-answer", model: notchModel(.top, false), panelScaleY: 1)

        // 8. Side edge: the notch on the left keeps its stage; the answer opens beside it.
        reset(dockState: .collapsed, theme: .porcelain)
        seedAnswer(Self.shortAnswer, prompt: "Hey, what's up?")
        state.isNotchAnswerVisible = true
        state.isGlassPanelOpen = true
        state.isVoiceSpeaking = true
        saveSideEdge(name: "a13-left-edge-answer")
    }

    private func seedAnswer(_ text: String, prompt: String) {
        state.latencyMs = 298
        state.modelName = "Qwen3.5-2B"
        state.panelSession.setUserText(prompt, live: false)
        state.panelSession.setBibText(text, revealInstantly: true)
        state.panelSession.finishBibTurn()
    }

    private var noopNotchActions: BibNotchActions {
        BibNotchActions(
            onApprove: {}, onAdjust: {}, onDecline: {}, onClear: {},
            onTalk: {}, onType: {}, onToggleVoice: {}, onOpenChat: {}, onCollapse: {}
        )
    }

    private func panelView(attached: Bool) -> some View {
        let metrics = BibGlassPanelMetrics()
        let presentation = BibPanelPresentation()
        presentation.isVisible = true
        presentation.isAttachedToNotch = attached
        presentation.notchCarriesEyes = !attached
        return BibGlassPanelView(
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
        .frame(width: metrics.expandedWidth + metrics.windowMargin * 2, height: 640, alignment: .top)
    }

    /// Notch plus (optionally) the glass panel hanging from it, as one screen.
    private func saveComposite(name: String, model: BibNotchModel, panelScaleY: CGFloat? = nil) {
        let metrics = BibGlassPanelMetrics()
        let band = model.joinedCutout?.height ?? NotchLayout.bodySize(edge: .top, presentation: .stage, cutout: nil).depth
        let sceneSize = CGSize(width: 1100, height: panelScaleY == nil ? 420 : 720)
        let view = BipSnapshotDesktop(size: sceneSize, edge: .top, cutout: model.joinedCutout) {
            ZStack(alignment: .top) {
                if let panelScaleY {
                    // Mid-morph frames: the same top-seam reveal the live panel animates.
                    panelView(attached: true)
                        .mask(alignment: .top) {
                            Rectangle().frame(height: metrics.windowMargin + 420 * panelScaleY + (panelScaleY >= 1 ? 400 : 0))
                        }
                        .offset(y: band - metrics.windowMargin)
                }
                BibNotchView(state: state, model: model, actions: noopNotchActions)
                    .environment(\.notchRendersSettled, true)
            }
        }
        save(view, size: sceneSize, name: name)
    }

    /// Notch on the left edge with the panel opened beside it (side edges never grow answers).
    private func saveSideEdge(name: String) {
        let model = BibNotchModel()
        model.edge = .left
        let sceneSize = CGSize(width: 1100, height: 720)
        let view = BipSnapshotDesktop(size: sceneSize, edge: .left, cutout: nil) {
            HStack(alignment: .center, spacing: -60) {
                BibNotchView(state: state, model: model, actions: noopNotchActions)
                    .environment(\.notchRendersSettled, true)
                panelView(attached: false)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        save(view, size: sceneSize, name: name)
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
    /// Draws the camera cutout's outline above everything, so anything under it shows.
    var outlinesCutout: Bool = false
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

            if outlinesCutout, let cutout {
                // Red: the camera. Dashed: the 10 pt keep-clear zone around it.
                ZStack {
                    Rectangle()
                        .stroke(Color.red, lineWidth: 1)
                        .frame(width: cutout.width, height: cutout.height)
                    Rectangle()
                        .stroke(Color.red.opacity(0.6), style: StrokeStyle(lineWidth: 0.75, dash: [3, 3]))
                        .frame(width: cutout.width + NotchLayout.cutoutClearance * 2, height: cutout.height)
                }
                .frame(maxHeight: .infinity, alignment: .top)
                .allowsHitTesting(false)
            }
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

// MARK: - Control room

extension BipSnapshotRenderer {
    private static let roomSize = CGSize(width: 1180, height: 760)

    /// Engine-shaped `/api/stats` sample, parsed through the real parser.
    private static var sampleStats: BipLocalStats {
        BipLocalStats.parse([
            "total_actions": 37,
            "actions_today": 12,
            "seconds_saved_today": 204,
            "saved_summary": "BIP saved you 3.4 min today",
            "online_actions": 2,
            "offline_actions": 35,
            "p50_ms": 231.4,
            "cloud_baseline_ms": 3000,
            "speedup_x": 12.96,
            "total_bytes_sent_cloud": 4_210,
            "blocked_high_risk": 3,
            "engine": "chDB",
            "top_apps": [
                ["app_name": "Figma", "actions": 14, "share_pct": 37.8, "top_action": "point"],
                ["app_name": "Safari", "actions": 11, "share_pct": 29.7, "top_action": "click"],
                ["app_name": "Finder", "actions": 7, "share_pct": 18.9, "top_action": "teach"],
                ["app_name": "Logic Pro", "actions": 5, "share_pct": 13.5, "top_action": "midi_cue"]
            ],
            "recent_actions": [
                ["ts": "2026-11-29T10:41:02", "app_name": "Figma", "prompt": "Highlight the Export PNG button in the inspector", "action": "point", "total_ms": 224.0, "bytes_sent_cloud": 0],
                ["ts": "2026-11-29T10:38:40", "app_name": "Safari", "prompt": "Who won the 2018 World Cup?", "action": "answer", "total_ms": 1840.0, "bytes_sent_cloud": 2105],
                ["ts": "2026-11-29T10:31:12", "app_name": "Finder", "prompt": "Show me how to make a new folder", "action": "teach", "total_ms": 612.0, "bytes_sent_cloud": 0]
            ]
        ])
    }

    private func seedRoom(_ model: BipControlRoomModel, turns: [(you: String, bip: String)], error: Bool = false) {
        for (index, turn) in turns.enumerated() {
            state.panelSession.beginExchange()
            state.panelSession.setUserText(turn.you, live: false)
            if !turn.bip.isEmpty {
                state.panelSession.setBibText(turn.bip, isError: error && index == turns.count - 1, revealInstantly: true)
                state.panelSession.finishBibTurn()
            }
        }
        model.mirror(state.panelSession.turns, latencyMs: state.latencyMs)
    }

    func renderControlRoom() {
        typealias Scene = (name: String, theme: BipEyeTheme, size: CGSize, settings: BibSettings, configure: (PlovAppState, BipControlRoomModel) -> Void)
        var defaults = BibSettings()
        defaults.dryRun = false
        var researchOn = defaults
        researchOn.tavilyEnabled = true
        var dryRun = defaults
        dryRun.dryRun = true

        let scenes: [Scene] = [
            ("r01-empty-preview", .porcelain, Self.roomSize, defaults, { state, model in
                state.connectionState = .disconnected
                state.modelName = nil
                model.stats = .empty
            }),
            ("r02-empty-connected", .porcelain, Self.roomSize, defaults, { state, model in
                state.modelName = "Qwen3.5-2B-Q4_K_M.gguf"
                model.stats = Self.sampleStats
            }),
            ("r03-answer", .porcelain, Self.roomSize, defaults, { state, model in
                state.latencyMs = 231
                state.modelName = "Qwen3.5-2B-Q4_K_M.gguf"
                state.beamMode = .done
                state.lastEventAction = "point"
                self.seedRoom(model, turns: [("Where is the export button?", "Top right, in the inspector. I'm pointing at it.")])
                model.stats = Self.sampleStats
            }),
            ("r04-answer-online", .porcelain, Self.roomSize, researchOn, { state, model in
                state.latencyMs = 1840
                state.modelName = "Qwen3.5-2B"
                state.isTavilyConfigured = true
                state.lastAnswerWasOnline = true
                state.lastSearchSources = [
                    BipResearchSource(title: "2018 FIFA World Cup final", url: "https://en.wikipedia.org/wiki/2018_FIFA_World_Cup_final", domain: "en.wikipedia.org"),
                    BipResearchSource(title: "France 4-2 Croatia", url: "https://www.fifa.com/", domain: "fifa.com")
                ]
                state.lastCloudBytes = 2105
                self.seedRoom(model, turns: [(
                    "Who won the 2018 World Cup and how?",
                    "France won, beating Croatia 4-2 in the final in Moscow on 15 July 2018.\n\nMario Mandžukić's own goal opened it, Perišić equalised, then Griezmann's penalty, Pogba and Mbappé put it away before Mandžukić pulled one back. It was France's second title, twenty years after 1998."
                )])
                model.stats = Self.sampleStats
            }),
            ("r05-conversation", .porcelain, Self.roomSize, defaults, { state, model in
                state.latencyMs = 288
                state.modelName = "Qwen3.5-2B"
                self.seedRoom(model, turns: [
                    ("Hey, what's up?", "Not much. Hanging out in your notch. What are we working on?"),
                    ("Open my Downloads folder", "Done. Downloads is open."),
                    ("What's the biggest file in there?", "Xcode_17.xip, 9.1 GB. I'd delete it, but you'd have to ask nicely."),
                    ("Make this slide pop", "It already pops. Like a spreadsheet. Cut the second bullet and make the number bigger.")
                ])
                model.stats = Self.sampleStats
            }),
            ("r06-thinking", .porcelain, Self.roomSize, defaults, { state, model in
                state.panelSession.setUserText("Analyze the board and point to the best fork on f7", live: false)
                state.panelSession.beginAwaitingAnswer()
                state.isCommandSubmitting = true
                state.buddyState = .working
                model.mirror(state.panelSession.turns, latencyMs: nil)
                model.stats = Self.sampleStats
            }),
            ("r07-listening", .ice, Self.roomSize, defaults, { state, model in
                state.isVoiceListening = true
                state.liveTranscript = "Cue a warm jazz chord progression in"
                state.voiceInputLevel.update(rms: 0.1)
                BibAudioLevelMeter.shared.push(rms: 0.08)
                model.stats = Self.sampleStats
            }),
            ("r08-approval", .porcelain, Self.roomSize, defaults, { state, model in
                self.seedRoom(model, turns: [("Export this as a PDF", "I found Export PDF in the File menu. Press it?")])
                state.pendingApproval = Self.sampleApproval(requiresConfirmation: false)
                state.beamMode = .active
                state.targetRect = TargetRect(x: 600, y: 320, width: 180, height: 36)
                model.stats = Self.sampleStats
            }),
            ("r09-hold-intro", .porcelain, Self.roomSize, defaults, { state, model in
                self.seedRoom(model, turns: [("Pay the invoice from Studio North", "This moves money. Confirm with the code sent to your phone.")])
                state.pendingApproval = Self.sampleApproval(requiresConfirmation: true)
                state.beamMode = .alert
                model.syncHold(key: "snapshot", approval: state.pendingApproval)
                model.stats = Self.sampleStats
            }),
            ("r10-hold-code", .porcelain, Self.roomSize, defaults, { state, model in
                self.seedRoom(model, turns: [("Delete old build artifacts and empty Trash", "Hold on. That one needs your code first.")])
                state.connectionState = .disconnected
                state.safetyHold = BipSafetyHold(
                    prompt: "Delete old build artifacts and empty Trash",
                    reason: BipOfflinePreview.holdReason(for: "Delete old build artifacts"),
                    action: "confirm_required",
                    actionId: nil,
                    isPreview: true
                )
                model.syncHold(key: "prompt:Delete old build artifacts and empty Trash", approval: nil)
                model.hold.stage = .entering
                model.hold.code = "281"
                model.hold.challenge = PlovEngineHTTPClient.TwoFAStart(
                    requestId: "local-preview",
                    destination: "Engine offline: use the preview code",
                    sandboxHint: BipSafetyCode.previewCode,
                    isLive: false
                )
            }),
            ("r11-hold-wrong", .porcelain, Self.roomSize, defaults, { state, model in
                self.seedRoom(model, turns: [("Pay the invoice from Studio North", "This moves money. Confirm with the code sent to your phone.")])
                state.pendingApproval = Self.sampleApproval(requiresConfirmation: true)
                state.beamMode = .alert
                model.syncHold(key: "snapshot", approval: state.pendingApproval)
                model.hold.stage = .entering
                model.hold.error = "That code doesn't match."
                model.hold.challenge = PlovEngineHTTPClient.TwoFAStart(
                    requestId: "sandbox-1",
                    destination: "Sandbox: Vonage keys aren't set, so the engine made the code",
                    sandboxHint: "604213",
                    isLive: true
                )
                model.stats = Self.sampleStats
            }),
            ("r12-compare", .porcelain, Self.roomSize, defaults, { state, model in
                state.isTrainedModelAvailable = true
                state.isTrainedFallbackToBase = false
                state.startDemoComparePreview()
                state.compareScoreboard = CompareScoreboard(
                    rounds: 6, baseCorrect: 3, baseIncorrect: 3, bibCorrect: 6, bibIncorrect: 0,
                    baseAccuracyPct: 50, bibAccuracyPct: 100, baseAvgMs: 342, bibAvgMs: 184,
                    bibWins: 3, baseWins: 0, ties: 3
                )
                self.seedRoom(model, turns: [("Export canvas as PNG", "Base missed 'Cancel' (342 ms). BIP hit 'Export PNG' (184 ms).")])
                model.stats = Self.sampleStats
            }),
            ("r13-teach", .ember, Self.roomSize, dryRun, { state, model in
                self.seedRoom(model, turns: [("Show me how to export this as a PDF", "Three steps. First, click File to open the document menu.")])
                let frame = CGRect(x: 0, y: 0, width: 1440, height: 900)
                let steps = [
                    TeachStep(step: 1, title: "Click File", instruction: "Open the File menu to start exporting.", action: "click", targetId: 1, targetLabel: "File", rect: TargetRect(x: 120, y: 10, width: 40, height: 22), status: .completed, kind: .ring),
                    TeachStep(step: 2, title: "Choose Export as PDF", instruction: "It's near the bottom of the menu.", action: "click", targetId: 2, targetLabel: "Export as PDF", rect: TargetRect(x: 140, y: 300, width: 160, height: 24), status: .active, kind: .spotlight),
                    TeachStep(step: 3, title: "Click Save", instruction: "Pick a folder, then Save.", action: "click", targetId: 3, targetLabel: "Save", rect: TargetRect(x: frame.width * 0.6, y: 500, width: 80, height: 30), status: .upcoming, kind: .ring)
                ]
                state.teachSession = TeachSessionState(sessionId: "snapshot-teach", goal: "Export as PDF", steps: steps, activeStepIndex: 1)
                state.beamMode = .active
                model.stats = Self.sampleStats
            }),
            ("r14-settings-stats-tall", .ice, CGSize(width: 1180, height: 1480), researchOn, { state, model in
                state.isVoiceOnlineConfigured = true
                state.isTavilyConfigured = true
                state.isSpicyMode = false
                state.isCompareModeEnabled = true
                state.modelName = "Qwen3.5-2B-Q4_K_M.gguf"
                model.stats = Self.sampleStats
            }),
            ("r15-nap", .porcelain, Self.roomSize, defaults, { state, model in
                state.isPaused = true
                state.buddyState = .sleeping
                model.stats = Self.sampleStats
            }),
            ("r16-compact-error", .ember, CGSize(width: 1000, height: 640), defaults, { state, model in
                state.connectionState = .disconnected
                self.seedRoom(model, turns: [
                    ("Find the export button", BipOfflinePreview.engineOffReply)
                ])
                model.stats = model.offlineEstimate
                model.copiedStartCommand = true
            })
        ]

        for scene in scenes {
            reset(dockState: .collapsed, theme: scene.theme)
            let model = BipControlRoomModel()
            scene.configure(state, model)
            let settings = scene.settings
            let view = BipControlRoomView(
                state: state,
                session: state.panelSession,
                settings: { settings },
                model: model,
                actions: BipControlRoomActions()
            )
            save(view, size: scene.size, name: scene.name)
        }
    }
}

