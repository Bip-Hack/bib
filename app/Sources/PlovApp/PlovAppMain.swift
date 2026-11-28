import AppKit
import os
import PlovCore

@main
struct PlovAppMain {
    @MainActor
    static func main() {
        let args = CommandLine.arguments
        if let flagIndex = args.firstIndex(of: "--render-notch-proof"),
           args.indices.contains(flagIndex + 1) {
            let outputDir = args[flagIndex + 1]
            let app = NSApplication.shared
            app.setActivationPolicy(.prohibited)
            NotchProofRenderer.renderAll(to: outputDir)
            return
        }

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
    private var commandHUDController: CommandHUDController?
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
            onSyncOverlay: { [weak self] in
                self?.syncStateToWebView()
            }
        )
        self.speechInputController = speechInputController
        state.onVoiceSpeakingDidChange = { [weak self] isSpeaking in
            self?.speechInputController?.notifyPlaybackStateChanged(isSpeaking: isSpeaking)
        }

        let commandHUDController = CommandHUDController(
            state: state,
            onToggleVoiceOutput: { [weak self] in
                self?.toggleVoiceOutputAndSync()
            },
            onTalkMicTapped: { [weak self] in
                self?.speechInputController?.handleMicButtonTap()
            }
        )
        self.commandHUDController = commandHUDController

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
            onToggleSpicyMode: { [weak self] in
                self?.toggleSpicyModeAndSync()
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
            onClearVoiceOrOverlay: { [weak self] in
                self?.clearVoiceOrOverlayAndSync()
            },
            onToggleDemo: { [weak self] in
                self?.cycleDemoPreviewAndSync()
            },
            onOpenFullHUD: { [weak self] in
                self?.openFullHUD()
            },
            onSwitchToFloating: { [weak self] in
                self?.selectDockMode(.floating)
            },
            onSubmitChatPrompt: { [weak self] prompt in
                self?.submitNotchChatPrompt(prompt)
            },
            onApprovePlan: { [weak self] in
                self?.approvePendingPlanFromNotch()
            },
            onSubmitAdjustedPlan: { [weak self] adjustedPrompt in
                self?.submitAdjustedPlanFromNotch(adjustedPrompt)
            },
            onDismissPlan: { [weak self] in
                self?.dismissPendingPlanFromNotch()
            },
            onPreviewPlanCard: { [weak self] in
                self?.previewNotchPlanCard()
            }
        )
        self.notchDockController = notchDockController

        state.onNotchStateDidChange = { [weak self] in
            self?.notchDockController?.syncInteractivity()
        }

        // Launch directly into Bib's unified codenotch home (hardware notch or any screen edge).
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
            onTalkMicTapped: { [weak self] in
                self?.speechInputController?.handleMicButtonTap()
            },
            onToggleVoiceOutput: { [weak self] in
                self?.toggleVoiceOutputAndSync()
            },
            onToggleSpicyMode: { [weak self] in
                self?.toggleSpicyModeAndSync()
            },
            onToggleBuddy: { [weak self] in
                self?.toggleBuddyVisibility()
            },
            onSelectDockMode: { [weak self] mode in
                self?.selectDockMode(mode)
            },
            onSelectNotchEdge: { [weak self] edge in
                self?.selectNotchEdge(edge)
            },
            onToggleSimulateNotch: { [weak self] in
                self?.toggleSimulateNotch()
            },
            onToggleNotchExpand: { [weak self] in
                self?.toggleNotchExpanded()
            },
            onPreviewPlanCard: { [weak self] in
                self?.previewNotchPlanCard()
            },
            onCycleDemoBeam: { [weak self] in
                self?.cycleDemoPreviewAndSync()
            },
            onPreviewTeachGuide: { [weak self] in
                self?.startDemoTeachPreviewAndSync()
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

        let engineClient = PlovEngineClient(
            url: state.engineWebSocketURL,
            onEvent: { [weak self] event in
                guard let self else { return }
                self.state.apply(event: event)
                if self.state.pendingApproval != nil {
                    if self.state.dockMode == .notch && self.state.isBuddyVisible {
                        self.notchDockController?.showPlanPreviewCard()
                    } else {
                        self.commandHUDController?.showApprovalCardIfNeeded()
                    }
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
        commandHUDController?.stop()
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
        state.capturedTargetPID = pid
        state.capturedTargetAppName = appName

        // Single unified Notch home: expand Bib's glass chat directly in the notch when docked.
        if state.dockMode == .notch && state.isBuddyVisible {
            notchDockController?.expand(focusPrompt: true)
            return
        }
        commandHUDController?.openPrompt(pid: pid, appName: appName)
    }

    private func selectNotchEdge(_ edge: NotchEdge) {
        if state.dockMode != .notch {
            selectDockMode(.notch)
        }
        notchDockController?.snapToEdge(edge)
    }

    private func previewNotchPlanCard() {
        if state.dockMode != .notch {
            selectDockMode(.notch)
        }
        state.startDemoPlanPreview(highRisk: false)
        notchDockController?.showPlanPreviewCard()
        syncStateToWebView()
    }

    private func clearVoiceOrOverlayAndSync() {
        if state.isVoiceListening {
            speechInputController?.cancel()
            state.voiceInputLevel = 0
        }
        if state.isVoiceSpeaking {
            state.isVoiceSpeaking = false
            let baseURL = state.engineBaseURL
            Task {
                await PlovEngineHTTPClient.stopVoicePlayback(baseURL: baseURL)
            }
        }
        clearBeamAndSync()
    }

    private func submitNotchChatPrompt(_ rawPrompt: String) {
        let prompt = rawPrompt.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !prompt.isEmpty, !state.isCommandSubmitting else { return }

        state.isCommandSubmitting = true
        state.lastErrorMessage = nil
        state.buddyState = .working
        state.syncNotchActivity()

        let targetPID = state.capturedTargetPID
        let baseURL = state.engineBaseURL
        let teachEnabled = state.isTeachModeEnabled

        Task { @MainActor [weak self] in
            guard let self else { return }
            do {
                let event: PlovEvent
                if teachEnabled {
                    event = try await PlovEngineHTTPClient.submitTeach(
                        baseURL: baseURL,
                        prompt: prompt,
                        pid: targetPID,
                        maxSteps: 4
                    )
                } else {
                    event = try await PlovEngineHTTPClient.submitCommand(
                        baseURL: baseURL,
                        prompt: prompt,
                        pid: targetPID,
                        requireApproval: true
                    )
                }
                self.state.isCommandSubmitting = false
                self.state.apply(event: event)
                if self.state.pendingApproval != nil {
                    self.notchDockController?.showPlanPreviewCard()
                }
                self.syncStateToWebView()
            } catch {
                self.state.isCommandSubmitting = false
                self.state.buddyState = .default
                self.state.lastErrorMessage = error.localizedDescription
                self.state.syncNotchActivity()
                self.logger.error("Notch chat command failed: \(error.localizedDescription, privacy: .public)")
            }
        }
    }

    private func approvePendingPlanFromNotch() {
        guard let effect = state.planPreviewState.handle(.doIt),
              case .approveAndExecute(let actionId, let confirmed) = effect else { return }

        if actionId.hasPrefix("demo-") {
            state.isApprovalExecuting = false
            state.pendingApproval = nil
            _ = state.planPreviewState.handle(.executionFinished)
            state.beamMode = .done
            state.buddyState = .default
            state.speech = "Executed locally via AXPress."
            state.handleNotchEvent(.planPreviewDismissed)
            state.syncNotchActivity()
            syncStateToWebView()
            return
        }

        state.isApprovalExecuting = true
        let baseURL = state.engineBaseURL
        Task { @MainActor [weak self] in
            guard let self else { return }
            do {
                let event = try await PlovEngineHTTPClient.approveAction(
                    baseURL: baseURL,
                    actionId: actionId,
                    confirmed: confirmed
                )
                self.state.isApprovalExecuting = false
                self.state.pendingApproval = nil
                _ = self.state.planPreviewState.handle(.executionFinished)
                self.state.apply(event: event)
                self.state.handleNotchEvent(.planPreviewDismissed)
                self.syncStateToWebView()
            } catch {
                self.state.isApprovalExecuting = false
                _ = self.state.planPreviewState.handle(.executionFailed(error.localizedDescription))
                self.state.lastErrorMessage = error.localizedDescription
                self.logger.error("Notch plan approval failed: \(error.localizedDescription, privacy: .public)")
            }
        }
    }

    private func submitAdjustedPlanFromNotch(_ adjustedPrompt: String) {
        state.updatePlanAdjustmentText(adjustedPrompt)
        guard let effect = state.planPreviewState.handle(.submitAdjust),
              case .submitAdjustedPrompt(let previousActionId, let prompt) = effect else { return }

        state.pendingApproval = nil
        state.handleNotchEvent(.planPreviewDismissed)
        let baseURL = state.engineBaseURL
        if !previousActionId.hasPrefix("demo-") {
            Task {
                await PlovEngineHTTPClient.cancelAction(baseURL: baseURL, actionId: previousActionId)
            }
        }
        submitNotchChatPrompt(prompt)
    }

    private func dismissPendingPlanFromNotch() {
        let effect = state.planPreviewState.handle(.nah)
        let cancelledId: String? = if case .cancelPending(let actionId) = effect {
            actionId
        } else {
            state.pendingApproval?.actionId
        }
        state.pendingApproval = nil
        state.clearBeam()
        notchDockController?.collapse()
        syncStateToWebView()
        if let cancelledId, !cancelledId.hasPrefix("demo-") {
            let baseURL = state.engineBaseURL
            Task {
                await PlovEngineHTTPClient.cancelAction(baseURL: baseURL, actionId: cancelledId)
            }
        }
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

    private func resetBuddyPosition() {
        switch state.dockMode {
        case .notch:
            notchDockController?.recentreOnCurrentEdge()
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
