import AppKit
import os
import PlovCore

@main
struct PlovAppMain {
    @MainActor
    static func main() {
        let app = NSApplication.shared
        // LSUIElement-equivalent menu bar posture (no Dock icon) for SwiftPM `swift run`.
        app.setActivationPolicy(.accessory)

        let delegate = PlovAppDelegate()
        app.delegate = delegate
        withExtendedLifetime(delegate) {
            app.run()
        }
    }
}

@MainActor
final class PlovAppDelegate: NSObject, NSApplicationDelegate {
    private let logger = Logger(subsystem: "dev.plov.app", category: "AppDelegate")
    private let state = PlovAppState()

    private var overlayManager: OverlayWindowManager?
    private var webViewBridge: BuddyWebViewBridge?
    private var buddyPanelController: BuddyPanelController?
    private var glassPanelController: BibGlassPanelController?
    private var notchDockController: NotchDockController?
    private var menuBarController: MenuBarController?
    private var speechInputController: SpeechInputController?
    private var engineClient: PlovEngineClient?
    private var globalClickThroughMonitor: Any?

    func applicationDidFinishLaunching(_ notification: Notification) {
        let overlayManager = OverlayWindowManager(state: state)
        overlayManager.start()
        self.overlayManager = overlayManager

        let speechInputController = SpeechInputController(
            state: state,
            onOpenCommandHUD: { [weak self] in
                self?.openAskPlovikHUD()
            },
            onPresentVoicePanel: { [weak self] in
                self?.glassPanelController?.presentForVoice()
            },
            onDismissVoicePanel: { [weak self] in
                self?.glassPanelController?.dismiss()
            },
            onSubmitVoiceCommand: { [weak self] prompt, pid, lassoRect, teachModeOverride in
                self?.glassPanelController?.submitVoiceCommand(
                    prompt,
                    pid: pid,
                    lassoRect: lassoRect,
                    teachModeOverride: teachModeOverride
                )
            },
            onApprovePendingVoice: { [weak self] in
                self?.glassPanelController?.approvePending()
            },
            onDeclinePendingVoice: { [weak self] in
                self?.glassPanelController?.declinePending()
            },
            onSyncOverlay: { [weak self] in
                self?.syncStateToWebView()
            },
            onVoicePermissionIssue: { [weak self] _ in
                self?.revealVoicePermissionBanner()
            }
        )
        self.speechInputController = speechInputController
        state.onVoiceSpeakingDidChange = { [weak self] isSpeaking in
            self?.speechInputController?.notifyPlaybackStateChanged(isSpeaking: isSpeaking)
        }

        let glassPanelController = BibGlassPanelController(
            state: state,
            onToggleVoiceOutput: { [weak self] in
                self?.toggleVoiceOutputAndSync()
            },
            onToggleCompareMode: { [weak self] in
                self?.toggleCompareModeAndSync()
            },
            onTalkMicTapped: { [weak self] in
                self?.speechInputController?.handleMicButtonTap()
            }
        )
        self.glassPanelController = glassPanelController

        let sharedBridge = BuddyWebViewBridge(url: state.buddyOverlayURL)
        self.webViewBridge = sharedBridge

        let buddyPanelController = BuddyPanelController(
            state: state,
            webViewBridge: sharedBridge,
            onToggleVoiceOutput: { [weak self] in
                self?.toggleVoiceOutputAndSync()
            },
            onToggleSpicyMode: { [weak self] in
                self?.toggleSpicyModeAndSync()
            },
            onToggleCompareMode: { [weak self] in
                self?.toggleCompareModeAndSync()
            },
            onTalkMicTapped: { [weak self] in
                self?.speechInputController?.handleMicButtonTap()
            },
            onToggleDemo: { [weak self] in
                self?.cycleDemoPreviewAndSync()
            },
            onAdvanceTeachStep: { [weak self] in
                self?.advanceTeachStepAndSync()
            },
            onClearAnnotations: { [weak self] in
                self?.clearBeamAndSync()
            },
            onOpenFullHUD: { [weak self] in
                self?.openFullHUD()
            }
        )
        self.buddyPanelController = buddyPanelController

        let notchDockController = NotchDockController(
            state: state,
            webViewBridge: sharedBridge,
            onToggleVoice: { [weak self] in
                self?.toggleVoiceOutputAndSync()
            },
            onTalkMicTapped: { [weak self] in
                self?.speechInputController?.handleMicButtonTap()
            },
            onTogglePauseOrStop: { [weak self] in
                self?.togglePauseOrStopAndSync()
            },
            onAdvanceTeachStep: { [weak self] in
                self?.advanceTeachStepAndSync()
            },
            onClearAnnotations: { [weak self] in
                self?.clearBeamAndSync()
            },
            onToggleDemo: { [weak self] in
                self?.cycleDemoPreviewAndSync()
            },
            onOpenFullHUD: { [weak self] in
                self?.openFullHUD()
            },
            onSwitchToFloating: { [weak self] in
                self?.selectDockMode(.floating)
            }
        )
        self.notchDockController = notchDockController

        state.onNotchStateDidChange = { [weak self] in
            self?.notchDockController?.syncInteractivity()
        }

        // Default to Notch Docking when a hardware notch is detected, otherwise floating panel.
        applyActivePresentationMode(showIfNeeded: true)

        let menuBarController = MenuBarController(
            state: state,
            onAskPlovik: { [weak self] in
                self?.openAskPlovikHUD()
            },
            onOptionSpaceDown: { [weak self] in
                self?.speechInputController?.handleOptionSpaceDown()
            },
            onOptionSpaceUp: { [weak self] in
                self?.speechInputController?.handleOptionSpaceUp()
            },
            onLassoHotkeyDown: { [weak self] in
                self?.speechInputController?.handleLassoHotkeyDown()
            },
            onLassoHotkeyUp: { [weak self] in
                self?.speechInputController?.handleLassoHotkeyUp()
            },
            onTalkMicTapped: { [weak self] in
                self?.speechInputController?.handleMicButtonTap()
            },
            onToggleVoiceOutput: { [weak self] in
                self?.toggleVoiceOutputAndSync()
            },
            onToggleSpicyMode: { [weak self] in
                self?.toggleSpicyModeAndSync()
            },
            onToggleCompareMode: { [weak self] in
                self?.toggleCompareModeAndSync()
            },
            onPreviewCompare: { [weak self] in
                self?.previewCompareAndSync()
            },
            onResetCompareScoreboard: { [weak self] in
                self?.resetCompareScoreboardAndSync()
            },
            onToggleBuddy: { [weak self] in
                self?.toggleBuddyVisibility()
            },
            onSelectDockMode: { [weak self] mode in
                self?.selectDockMode(mode)
            },
            onToggleSimulateNotch: { [weak self] in
                self?.toggleSimulateNotch()
            },
            onToggleNotchExpand: { [weak self] in
                self?.toggleNotchExpanded()
            },
            onCycleDemoBeam: { [weak self] in
                self?.cycleDemoPreviewAndSync()
            },
            onPreviewTeachGuide: { [weak self] in
                self?.startDemoTeachPreviewAndSync()
            },
            onPreviewLassoDemo: { [weak self] in
                self?.startDemoLassoPreviewAndSync()
            },
            onPreviewGlassPanel: { [weak self] in
                self?.glassPanelController?.playDemo()
            },
            onAdvanceTeachStep: { [weak self] in
                self?.advanceTeachStepAndSync()
            },
            onClearBeam: { [weak self] in
                self?.clearBeamAndSync()
            },
            onOpenFullHUD: { [weak self] in
                self?.openFullHUD()
            },
            onReloadBuddy: { [weak self] in
                self?.webViewBridge?.reload()
            },
            onResetBuddyPosition: { [weak self] in
                self?.resetBuddyPosition()
            }
        )
        menuBarController.start()
        self.menuBarController = menuBarController

        installClickThroughTeachMonitor()

        // Plays the offline glass panel preview on launch (design review and recordings).
        // `BIB_PANEL_ASK="question"` types a question into the panel and asks the real engine;
        // `|` separates follow-ups, asked one after another.
        if let ask = ProcessInfo.processInfo.environment["BIB_PANEL_ASK"], !ask.isEmpty {
            let questions = ask.split(separator: "|").map { $0.trimmingCharacters(in: .whitespaces) }
            Task { @MainActor [weak self] in
                try? await Task.sleep(for: .seconds(1.2))
                for question in questions where !question.isEmpty {
                    self?.glassPanelController?.typeAndAsk(question)
                    try? await Task.sleep(for: .seconds(Double(question.count) * 0.06 + 6.5))
                }
            }
        }

        // `BIB_PANEL_VOICE_SIM="click Downloads|do it"` feeds simulated voice transcripts through
        // `VoiceIntentRouter` and the live local engine for scripted end-to-end verification.
        if let voiceSim = ProcessInfo.processInfo.environment["BIB_PANEL_VOICE_SIM"], !voiceSim.isEmpty {
            let utterances = voiceSim.split(separator: "|").map { $0.trimmingCharacters(in: .whitespaces) }
            Task { @MainActor [weak self] in
                try? await Task.sleep(for: .seconds(1.2))
                for (index, utterance) in utterances.enumerated() where !utterance.isEmpty {
                    self?.speechInputController?.simulateVoiceTranscript(utterance)
                    try? await Task.sleep(for: .seconds(4.8))
                    self?.glassPanelController?.capturePanelSnapshotIfConfigured(tag: "voice_sim_\(index + 1)")
                }
            }
        }

        // `BIB_PANEL_DEMO=voice|typed|approval` picks the scenario (`1` means voice).
        if let demoFlag = ProcessInfo.processInfo.environment["BIB_PANEL_DEMO"], !demoFlag.isEmpty {
            let kind = BibGlassPanelController.DemoKind(rawValue: demoFlag) ?? .voice
            Task { @MainActor [weak self] in
                try? await Task.sleep(for: .seconds(1.2))
                self?.glassPanelController?.playDemo(kind)
                let captureDelay: Double = (kind == .approval) ? 3.8 : 6.0
                try? await Task.sleep(for: .seconds(captureDelay))
                self?.glassPanelController?.capturePanelSnapshotIfConfigured(tag: "demo_\(kind.rawValue)")
            }
        }

        let engineClient = PlovEngineClient(
            url: state.engineWebSocketURL,
            onEvent: { [weak self] event in
                guard let self else { return }
                self.state.apply(event: event)
                if self.state.pendingApproval != nil {
                    self.glassPanelController?.showApprovalCardIfNeeded()
                }
            },
            onConnectionChange: { [weak self] connectionState in
                guard let self else { return }
                self.state.connectionState = connectionState
                if connectionState == .connected {
                    self.refreshVoiceStateFromEngine()
                }
            }
        )
        engineClient.start()
        self.engineClient = engineClient
        refreshVoiceStateFromEngine()

        logger.info(
            "PlovApp launched (mode=\(self.state.dockMode.rawValue, privacy: .public), notch=\(self.state.notchGeometry.kind.rawValue, privacy: .public), overlay=\(self.state.buddyOverlayURL.absoluteString, privacy: .public), ws=\(self.state.engineWebSocketURL.absoluteString, privacy: .public))"
        )
    }

    func applicationWillTerminate(_ notification: Notification) {
        if let globalClickThroughMonitor {
            NSEvent.removeMonitor(globalClickThroughMonitor)
            self.globalClickThroughMonitor = nil
        }
        engineClient?.stop()
        speechInputController?.stop()
        menuBarController?.stop()
        glassPanelController?.stop()
        notchDockController?.stop()
        buddyPanelController?.stop()
        overlayManager?.stop()
    }

    /// Passive global click observer so users clicking directly through the transparent overlay
    /// onto a highlighted macOS control automatically check off the active Teach step.
    private func installClickThroughTeachMonitor() {
        globalClickThroughMonitor = NSEvent.addGlobalMonitorForEvents(matching: .leftMouseDown) { [weak self] _ in
            let appKitPoint = NSEvent.mouseLocation
            Task { @MainActor [weak self] in
                self?.handlePassiveGlobalClick(appKitPoint: appKitPoint)
            }
        }
    }

    private func handlePassiveGlobalClick(appKitPoint: CGPoint) {
        guard let teach = state.teachSession, !teach.isCompleted else { return }
        guard let primaryHeight = NSScreen.screens.first?.frame.height else { return }
        let cgPoint = ScreenCoordinateMapper.appKitPointToCGGlobal(
            appKitPoint,
            primaryScreenHeight: primaryHeight
        )
        if let sessionId = state.handleTeachClick(atCGPoint: cgPoint) {
            syncStateToWebView()
            if !sessionId.hasPrefix("demo-") {
                let baseURL = state.engineBaseURL
                Task {
                    await PlovEngineHTTPClient.advanceTeach(baseURL: baseURL, sessionId: sessionId)
                }
            }
        }
    }

    private func openAskPlovikHUD() {
        let myPID = ProcessInfo.processInfo.processIdentifier
        let frontApp = NSWorkspace.shared.frontmostApplication
        let pid: Int32?
        let appName: String?
        if let frontApp, frontApp.processIdentifier != myPID {
            pid = frontApp.processIdentifier
            appName = frontApp.localizedName
        } else {
            pid = state.capturedTargetPID
            appName = state.capturedTargetAppName
        }
        glassPanelController?.openPrompt(pid: pid, appName: appName)
    }

    private func applyActivePresentationMode(showIfNeeded: Bool) {
        guard showIfNeeded && state.isBuddyVisible else {
            notchDockController?.hide()
            buddyPanelController?.hide()
            return
        }

        switch state.dockMode {
        case .notch:
            buddyPanelController?.hide()
            state.isBuddyVisible = true
            notchDockController?.show()
        case .floating:
            notchDockController?.hide()
            buddyPanelController?.show()
        }
    }

    private func toggleBuddyVisibility() {
        if state.isBuddyVisible {
            state.isBuddyVisible = false
            notchDockController?.hide()
            buddyPanelController?.hide()
        } else {
            state.isBuddyVisible = true
            applyActivePresentationMode(showIfNeeded: true)
        }
    }

    private func selectDockMode(_ mode: NotchDockMode) {
        state.dockMode = mode
        state.isBuddyVisible = true
        applyActivePresentationMode(showIfNeeded: true)
    }

    private func toggleSimulateNotch() {
        state.simulateNotch.toggle()
        if state.simulateNotch {
            state.dockMode = .notch
            state.isBuddyVisible = true
        }
        notchDockController?.refreshGeometry(repositionPanel: true)
        applyActivePresentationMode(showIfNeeded: true)
    }

    private func toggleNotchExpanded() {
        if state.dockMode != .notch {
            selectDockMode(.notch)
            notchDockController?.expand()
            return
        }
        if !state.isBuddyVisible {
            state.isBuddyVisible = true
            notchDockController?.show()
            notchDockController?.expand()
            return
        }
        notchDockController?.toggleExpanded()
    }

    /// Brings the Buddy surface forward so the permission banner is visible no matter where
    /// the talk request came from (hotkey, menu bar, notch, or floating panel).
    private func revealVoicePermissionBanner() {
        state.isBuddyVisible = true
        switch state.dockMode {
        case .notch:
            notchDockController?.show()
            notchDockController?.expand()
        case .floating:
            buddyPanelController?.show()
        }
    }

    private func resetBuddyPosition() {
        switch state.dockMode {
        case .notch:
            notchDockController?.refreshGeometry(repositionPanel: true)
            notchDockController?.collapse()
        case .floating:
            buddyPanelController?.resetPosition()
        }
    }

    private func refreshVoiceStateFromEngine() {
        let baseURL = state.engineBaseURL
        Task { @MainActor [weak self] in
            guard let self else { return }
            if let health = await PlovEngineHTTPClient.fetchHealthVoiceState(baseURL: baseURL) {
                self.state.applyVoiceStatus(
                    enabled: health.resolvedEnabled,
                    mode: health.resolvedMode,
                    provider: health.resolvedProvider,
                    speaking: health.resolvedSpeaking
                )
                self.state.applyPersonaAndTierStatus(
                    spicyMode: health.resolvedSpicyMode,
                    activeTier: health.active_tier
                )
                self.state.applyCompareStatus(
                    enabled: health.compare_mode,
                    trainedAvailable: health.trained_available,
                    trainedFallbackToBase: health.trained_fallback_to_base,
                    scoreboard: health.compare_scoreboard
                )
            }
        }
    }

    private func toggleCompareModeAndSync() {
        let targetEnabled = !state.isCompareModeEnabled
        state.applyCompareStatus(enabled: targetEnabled, cleared: !targetEnabled)
        state.syncNotchActivity()
        let baseURL = state.engineBaseURL
        Task { @MainActor [weak self] in
            guard let self else { return }
            if let updated = await PlovEngineHTTPClient.toggleCompareMode(baseURL: baseURL, enabled: targetEnabled) {
                self.state.applyCompareStatus(
                    enabled: updated.resolvedEnabled,
                    trainedAvailable: updated.trained_available,
                    trainedFallbackToBase: updated.trained_fallback_to_base,
                    scoreboard: updated.resolvedScoreboard,
                    cleared: updated.resolvedEnabled == false
                )
                self.state.syncNotchActivity()
            }
        }
    }

    private func previewCompareAndSync() {
        let baseURL = state.engineBaseURL
        Task { @MainActor [weak self] in
            guard let self else { return }
            if let event = await PlovEngineHTTPClient.previewCompare(baseURL: baseURL) {
                self.state.apply(event: event)
            } else {
                self.state.startDemoComparePreview()
            }
            self.syncStateToWebView()
        }
    }

    private func resetCompareScoreboardAndSync() {
        state.applyCompareStatus(scoreboard: .empty, cleared: true)
        state.syncNotchActivity()
        let baseURL = state.engineBaseURL
        Task { @MainActor [weak self] in
            guard let self else { return }
            if let updated = await PlovEngineHTTPClient.resetCompareScoreboard(baseURL: baseURL) {
                self.state.applyCompareStatus(
                    enabled: updated.resolvedEnabled,
                    trainedAvailable: updated.trained_available,
                    trainedFallbackToBase: updated.trained_fallback_to_base,
                    scoreboard: updated.resolvedScoreboard ?? .empty,
                    cleared: true
                )
                self.state.syncNotchActivity()
            }
        }
    }

    private func toggleSpicyModeAndSync() {
        let targetSpicy = !state.isSpicyMode
        state.applyPersonaAndTierStatus(spicyMode: targetSpicy)
        let baseURL = state.engineBaseURL
        Task { @MainActor [weak self] in
            guard let self else { return }
            if let updated = await PlovEngineHTTPClient.toggleSpicyMode(baseURL: baseURL, spicyMode: targetSpicy) {
                self.state.applyPersonaAndTierStatus(
                    spicyMode: updated.resolvedSpicyMode,
                    activeTier: updated.active_tier
                )
            }
        }
    }

    private func toggleVoiceOutputAndSync() {
        let targetEnabled = !state.isVoiceEnabled
        state.applyVoiceStatus(enabled: targetEnabled, speaking: targetEnabled ? nil : false)
        let baseURL = state.engineBaseURL
        Task { @MainActor [weak self] in
            guard let self else { return }
            if let voice = await PlovEngineHTTPClient.toggleVoice(baseURL: baseURL, enabled: targetEnabled) {
                self.state.applyVoiceStatus(
                    enabled: voice.resolvedEnabled,
                    mode: voice.resolvedMode,
                    provider: voice.resolvedProvider,
                    speaking: voice.resolvedSpeaking
                )
            }
        }
    }

    private func toggleVoiceAndSync() {
        state.toggleVoiceListening()
        syncStateToWebView()
    }

    private func togglePauseOrStopAndSync() {
        let cleared = state.togglePauseOrStop()
        if cleared {
            clearBeamAndSync()
        } else {
            syncStateToWebView()
        }
    }

    private func openFullHUD() {
        NSWorkspace.shared.open(state.fullHUDURL)
    }

    private func cycleDemoPreviewAndSync() {
        state.cycleDemoPreview()
        syncStateToWebView()
    }

    private func startDemoTeachPreviewAndSync() {
        state.startDemoTeachPreview()
        syncStateToWebView()
    }

    private func startDemoLassoPreviewAndSync() {
        state.startDemoLassoPreview()
        syncStateToWebView()
    }

    private func advanceTeachStepAndSync() {
        if let sessionId = state.advanceTeachStep() {
            syncStateToWebView()
            if !sessionId.hasPrefix("demo-") {
                let baseURL = state.engineBaseURL
                Task {
                    await PlovEngineHTTPClient.advanceTeach(baseURL: baseURL, sessionId: sessionId)
                }
            }
        }
    }

    private func clearBeamAndSync() {
        let activeSessionId = state.teachSession?.sessionId
        let baseURL = state.engineBaseURL
        state.clearBeam()
        webViewBridge?.pushOverlayEvent(
            state: state.buddyState,
            beam: .idle,
            action: nil,
            speech: nil,
            latencyMs: nil,
            model: nil
        )
        if let activeSessionId, !activeSessionId.hasPrefix("demo-") {
            Task {
                await PlovEngineHTTPClient.clearTeach(baseURL: baseURL, sessionId: activeSessionId)
            }
        }
    }

    private func syncStateToWebView() {
        webViewBridge?.pushOverlayEvent(
            state: state.buddyState,
            beam: state.beamMode,
            action: state.actionLabel,
            speech: state.speech,
            latencyMs: state.latencyMs,
            model: state.modelName,
            isDemo: state.isDemoPreviewActive
        )
    }
}
