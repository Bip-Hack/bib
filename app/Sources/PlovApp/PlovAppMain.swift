import AppKit
import os
import PlovCore

@main
struct PlovAppMain {
    @MainActor
    static func main() {
        // `PlovApp --bip-snapshots <dir>` renders every notch/panel state to PNGs offscreen and
        // exits without creating any window, status item, or engine connection.
        if BipSnapshotRunner.runIfRequested() {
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
    private var glassPanelController: BibGlassPanelController?
    private var notchController: BibNotchController?
    private var menuBarController: MenuBarController?
    private var speechInputController: SpeechInputController?
    private var settingsStore: BibSettingsStore?
    private var settingsWindowController: BibSettingsWindowController?
    private var controlRoomController: BipControlRoomWindowController?
    private var dictationController: DictationController?
    private var dictationModelObserver: NSObjectProtocol?
    private var engineClient: PlovEngineClient?
    private var globalClickThroughMonitor: Any?
    private var notchProofRunner: NotchProofRunner?
    private var liveVerifyRunner: BipLiveVerifyRunner?
    private var openSettingsObserver: NSObjectProtocol?
    private var permissionPollTask: Task<Void, Never>?

    func applicationDidFinishLaunching(_ notification: Notification) {
        let settingsStore = BibSettingsStore(engineBaseURL: state.engineBaseURL)
        self.settingsStore = settingsStore

        // Apply persisted user preferences cleanly at launch.
        state.isVoiceEnabled = settingsStore.settings.speakReplies
        state.isSpicyMode = settingsStore.settings.spicyMode
        state.isScreenEdgeGlowEnabled = settingsStore.settings.screenEdgeGlowEnabled
        state.brainMode = settingsStore.settings.effectiveBrainMode
        switch settingsStore.settings.placement {
        case .notch:
            state.dockMode = .notch
            state.isBuddyVisible = true
        case .screenEdge:
            state.dockMode = .floating
            state.isBuddyVisible = true
        case .menuBarOnly:
            state.isBuddyVisible = false
        }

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
            onSyncOverlay: { [weak self] in
                self?.syncStateToWebView()
            },
            onVoicePermissionIssue: { [weak self] _ in
                self?.revealVoicePermissionBanner()
            },
            settingsProvider: { [weak settingsStore] in
                settingsStore?.settings ?? BibSettings()
            }
        )
        self.speechInputController = speechInputController
        state.onVoiceSpeakingDidChange = { [weak self] isSpeaking in
            self?.speechInputController?.notifyPlaybackStateChanged(isSpeaking: isSpeaking)
        }

        let dictationController = DictationController(
            state: state,
            onCancelVoiceAgent: { [weak self] in
                self?.speechInputController?.cancel()
            },
            onSubmitBibCommand: { [weak self] command, pid, appName in
                self?.speechInputController?.submitExternalVoiceCommand(
                    command,
                    targetPID: pid,
                    targetAppName: appName
                )
            },
            onVoicePermissionIssue: { [weak self] _ in
                self?.revealVoicePermissionBanner()
            },
            isOfflineOnlyProvider: { [weak settingsStore] in
                settingsStore?.settings.offlineOnly ?? false
            }
        )
        self.dictationController = dictationController
        state.dictationSettingsHook = dictationController
        dictationModelObserver = NotificationCenter.default.addObserver(
            forName: .bibDictationModelStatusDidChange,
            object: nil,
            queue: .main
        ) { [weak settingsStore] _ in
            Task { @MainActor [weak settingsStore] in
                await settingsStore?.refreshModelsStatus()
            }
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

        let notchController = BibNotchController(
            state: state,
            callbacks: BibNotchController.Callbacks(
                onApprove: { [weak self] in
                    self?.glassPanelController?.approvePending()
                },
                onAdjust: { [weak self] in
                    self?.glassPanelController?.adjustPending()
                },
                onDecline: { [weak self] in
                    self?.glassPanelController?.declinePending()
                },
                onClear: { [weak self] in
                    self?.clearFromNotch()
                },
                onTalk: { [weak self] in
                    self?.speechInputController?.handleMicButtonTap()
                },
                onType: { [weak self] in
                    self?.openAskPlovikHUD()
                },
                onToggleVoice: { [weak self] in
                    self?.toggleVoiceOutputAndSync()
                },
                onOpenSettings: { [weak self] in
                    self?.openSettings()
                },
                onToggleSpicyMode: { [weak self] in
                    self?.toggleSpicyModeAndSync()
                },
                onToggleCompareMode: { [weak self] in
                    self?.toggleCompareModeAndSync()
                },
                onFoldAnswer: { [weak self] in
                    self?.glassPanelController?.foldNotchAnswer()
                },
                onExpandAnswer: { [weak self] in
                    self?.glassPanelController?.expandNotchAnswer()
                },
                onStopSpeaking: { [weak self] in
                    self?.glassPanelController?.stopSpeaking()
                },
                currentBrainMode: { [weak settingsStore] in
                    settingsStore?.settings.effectiveBrainMode ?? .offline
                },
                currentBrainStatusSummary: { [weak settingsStore] in
                    settingsStore?.brainStatusSummary ?? "Offline (Local 2B/8B)"
                },
                onSelectBrainMode: { [weak settingsStore] mode in
                    settingsStore?.selectBrainMode(mode)
                }
            )
        )
        self.notchController = notchController
        // Answers grow out of the notch; the panel, when needed, hangs from it.
        glassPanelController.notchAnchor = { [weak notchController] in
            notchController?.panelAnchor
        }
        glassPanelController.notchHostsAnswers = { [weak notchController, weak self] in
            guard let notchController, let self else { return false }
            return self.state.dockMode == .notch && notchController.isVisible && notchController.hostsAnswers
        }
        glassPanelController.onClear = { [weak self] in
            self?.clearFromNotch()
        }
        // Clicking the notch opens the glass panel out of it.
        notchController.chatPanel = glassPanelController
        glassPanelController.approvalIsDockedInNotch = { [weak self] in
            guard let self else { return false }
            return self.state.dockMode == .notch
                && self.state.isBuddyVisible
                && (self.notchController?.isVisible ?? false)
                && !(self.glassPanelController?.isShown ?? false)
        }

        let settingsWindowController = BibSettingsWindowController(
            store: settingsStore,
            appState: state,
            onOpenFullHUD: { [weak self] in
                self?.openFullHUD()
            }
        )
        self.settingsWindowController = settingsWindowController

        // The control room: the native window that replaced the browser "Full HUD".
        let controlRoomController = BipControlRoomWindowController(
            state: state,
            settingsStore: settingsStore,
            glassPanel: glassPanelController,
            hooks: BipControlRoomWindowController.Hooks(
                toggleVoiceOutput: { [weak self] in self?.toggleVoiceOutputAndSync() },
                toggleSpicyMode: { [weak self] in self?.toggleSpicyModeAndSync() },
                toggleCompareMode: { [weak self] in self?.toggleCompareModeAndSync() },
                previewCompare: { [weak self] in self?.previewCompareAndSync() },
                resetCompareScoreboard: { [weak self] in self?.resetCompareScoreboardAndSync() },
                tapMic: { [weak self] in
                    self?.dictationController?.cancel()
                    self?.speechInputController?.handleMicButtonTap()
                },
                openSettings: { [weak self] tab in self?.openSettings(tab: tab) }
            )
        )
        self.controlRoomController = controlRoomController
        glassPanelController.controlRoomOwnsConversation = { [weak controlRoomController] in
            controlRoomController?.ownsConversation ?? false
        }

        settingsStore.onPlacementChanged = { [weak self] placement in
            self?.applyPlacementSetting(placement)
        }
        settingsStore.onSpeakRepliesChanged = { [weak self] enabled in
            self?.state.applyVoiceStatus(enabled: enabled, speaking: enabled ? nil : false)
        }
        settingsStore.onSpicyModeChanged = { [weak self] spicy in
            self?.state.applyPersonaAndTierStatus(spicyMode: spicy)
        }
        settingsStore.onScreenEdgeGlowChanged = { [weak self] enabled in
            self?.state.isScreenEdgeGlowEnabled = enabled
        }
        settingsStore.onBrainModeChanged = { [weak self] mode in
            self?.state.brainMode = mode
        }
        state.onScreenEdgeGlowPreferenceDidChange = { [weak settingsStore] enabled in
            settingsStore?.absorbExternalScreenEdgeGlowState(enabled: enabled)
        }
        settingsStore.onHandoffStatusChanged = { [weak self] handoff, isOnline in
            self?.state.cloudHandoffStatus = handoff
            self?.state.networkIsOnline = isOnline
        }
        state.onCloudHandoffEvent = { [weak settingsStore] rawStatus in
            settingsStore?.applyHandoffFromEvent(rawStatus: rawStatus)
        }

        openSettingsObserver = NotificationCenter.default.addObserver(
            forName: .bibOpenSettings,
            object: nil,
            queue: .main
        ) { [weak self] notification in
            let rawTab = notification.userInfo?["tab"] as? String
            let tab = rawTab.flatMap(BibSettingsTab.init(rawValue:))
            Task { @MainActor [weak self] in
                self?.openSettings(tab: tab)
            }
        }
        settingsStore.start()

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
                self?.dictationController?.cancel()
                self?.speechInputController?.handleMicButtonTap()
            },
            onDictationKeyEdge: { [weak self] isPressed in
                self?.dictationController?.handleHotkeyEdge(isPressed: isPressed)
            },
            onDictationMenuToggle: { [weak self] in
                self?.dictationController?.handleMenuToggle()
            },
            onDictationCancel: { [weak self] in
                self?.dictationController?.cancel()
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
            onFloatBuddyOutsideNotch: { [weak self] in
                self?.floatBuddyOutsideNotch()
            },
            onToggleSimulateNotch: { [weak self] in
                self?.toggleSimulateNotch()
            },
            onToggleNotchExpand: { [weak self] in
                self?.toggleNotchExpanded()
            },
            onSelectNotchEdge: { [weak self] edge in
                self?.selectNotchEdge(edge)
            },
            currentNotchEdge: { [weak self] in
                self?.notchController?.edge ?? .top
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
            onOpenWebHUD: { [weak self] in
                self?.openWebHUD()
            },
            onOpenSettings: { [weak self] in
                self?.openSettings()
            },
            onReloadBuddy: { [weak self] in
                self?.webViewBridge?.reload()
            },
            onResetBuddyPosition: { [weak self] in
                self?.resetBuddyPosition()
            },
            onSelectBrainMode: { [weak settingsStore] mode in
                settingsStore?.selectBrainMode(mode)
            },
            settingsProvider: { [weak settingsStore] in
                settingsStore?.settings ?? BibSettings()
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

        // `BIB_PANEL_DEMO=voice|typed|approval` picks the scenario (`1` means voice).
        // `BIB_PREVIEW=teach|beam` starts the same preview as the menu item, for live testing.
        if let preview = ProcessInfo.processInfo.environment["BIB_PREVIEW"], !preview.isEmpty {
            Task { @MainActor [weak self] in
                try? await Task.sleep(for: .seconds(1.5))
                switch preview {
                case "beam": self?.cycleDemoPreviewAndSync()
                default: self?.startDemoTeachPreviewAndSync()
                }
            }
        }

        if let demoFlag = ProcessInfo.processInfo.environment["BIB_PANEL_DEMO"], !demoFlag.isEmpty {
            let kind = BibGlassPanelController.DemoKind(rawValue: demoFlag) ?? .voice
            Task { @MainActor [weak self] in
                try? await Task.sleep(for: .seconds(1.2))
                self?.glassPanelController?.playDemo(kind)
            }
        }

        // `BIB_OPEN_CONTROL_ROOM=1` opens the control room on launch (live review).
        if ProcessInfo.processInfo.environment["BIB_OPEN_CONTROL_ROOM"] == "1" {
            Task { @MainActor [weak self] in
                try? await Task.sleep(for: .milliseconds(400))
                self?.openFullHUD()
            }
        }

        if let runner = NotchProofRunner(
               state: state,
               controller: notchController,
               environment: ProcessInfo.processInfo.environment
           ) {
            notchProofRunner = runner
            runner.start()
        }

        if let verifyRunner = BipLiveVerifyRunner(
               state: state,
               notchController: notchController,
               glassPanelController: glassPanelController,
               environment: ProcessInfo.processInfo.environment
           ) {
            liveVerifyRunner = verifyRunner
            verifyRunner.start()
        }

        // `BIB_OPEN_SETTINGS=general|voice|models|personality|safety|privacyPartners|history|info`
        // opens Settings on launch for visual verification and demo screenshots.
        if let settingsFlag = ProcessInfo.processInfo.environment["BIB_OPEN_SETTINGS"], !settingsFlag.isEmpty {
            let tab = BibSettingsTab(rawValue: settingsFlag) ?? .general
            let snapshotPath = ProcessInfo.processInfo.environment["BIB_SETTINGS_SNAPSHOT_PATH"]
            let brainPreview = ProcessInfo.processInfo.environment["BIB_SETTINGS_BRAIN_MODE"]
                .flatMap(BibBrainMode.init(rawValue:))
            Task { @MainActor [weak self] in
                try? await Task.sleep(for: .milliseconds(350))
                if let brainPreview {
                    self?.settingsStore?.selectBrainMode(brainPreview)
                }
                self?.openSettings(tab: tab)
                if let snapshotPath, !snapshotPath.isEmpty {
                    try? await Task.sleep(for: .milliseconds(650))
                    _ = self?.settingsWindowController?.saveSnapshot(to: URL(fileURLWithPath: snapshotPath))
                    NSApp.terminate(nil)
                }
            }
        }

        let engineClient = PlovEngineClient(
            url: state.engineWebSocketURL,
            onEvent: { [weak self] event in
                guard let self else { return }
                self.state.apply(event: event)
                if event.eventType == "draw_start" {
                    self.glassPanelController?.showDrawingPanelIfNeeded(prompt: event.prompt)
                }
                if self.state.pendingApproval != nil {
                    self.glassPanelController?.showApprovalCardIfNeeded()
                }
            },
            onConnectionChange: { [weak self] connectionState in
                guard let self else { return }
                self.state.connectionState = connectionState
                if connectionState == .connected {
                    self.refreshVoiceStateFromEngine()
                    if self.controlRoomController?.isVisible == true {
                        self.controlRoomController?.refreshEngineCapabilities()
                    }
                    Task { @MainActor [weak self] in
                        guard self?.state.persistsPreferences == true else { return }
                        await self?.settingsStore?.syncEverythingToEngine()
                    }
                }
            }
        )
        engineClient.start()
        self.engineClient = engineClient
        refreshVoiceStateFromEngine()

        installAppMainMenu()
        let env = ProcessInfo.processInfo.environment
        let isAutomatedCapture = env["BIP_LIVE_VERIFY_DIR"] != nil || env["PLOV_NOTCH_PROOF_DIR"] != nil
        state.refreshPermissionSnapshot()
        if !isAutomatedCapture && !state.accessibilityPermissionGranted {
            // Prompt macOS once on launch so TCC adds Bib.app to Privacy & Security > Accessibility.
            _ = BibAppAXExecutor.promptAccessibilityIfNeeded()
            startPermissionPolling()
        }

        logger.info(
            "PlovApp launched (mode=\(self.state.dockMode.rawValue, privacy: .public), notch=\(self.notchController?.edge.rawValue ?? "none", privacy: .public), overlay=\(self.state.buddyOverlayURL.absoluteString, privacy: .public), ws=\(self.state.engineWebSocketURL.absoluteString, privacy: .public))"
        )
    }

    func applicationWillTerminate(_ notification: Notification) {
        permissionPollTask?.cancel()
        permissionPollTask = nil
        if let globalClickThroughMonitor {
            NSEvent.removeMonitor(globalClickThroughMonitor)
            self.globalClickThroughMonitor = nil
        }
        if let openSettingsObserver {
            NotificationCenter.default.removeObserver(openSettingsObserver)
            self.openSettingsObserver = nil
        }
        if let dictationModelObserver {
            NotificationCenter.default.removeObserver(dictationModelObserver)
            self.dictationModelObserver = nil
        }
        settingsWindowController?.stop()
        controlRoomController?.stop()
        settingsStore?.stop()
        engineClient?.stop()
        dictationController?.stop()
        speechInputController?.stop()
        menuBarController?.stop()
        glassPanelController?.stop()
        notchController?.stop()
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
            notchController?.hide()
            buddyPanelController?.hide()
            return
        }

        switch state.dockMode {
        case .notch:
            buddyPanelController?.hide()
            state.isBuddyVisible = true
            notchController?.show()
        case .floating:
            notchController?.hide()
            buddyPanelController?.show()
        }
    }

    private func openSettings(tab: BibSettingsTab? = nil) {
        settingsWindowController?.show(tab: tab)
    }

    @objc private func openSettingsFromMainMenu(_ sender: Any?) {
        openSettings(tab: nil)
    }

    /// Minimal application menu so `⌘,` (Settings), `⌘Q` (Quit), and standard Edit shortcuts
    /// (`⌘C`/`⌘V`/`⌘A`/`⌘X`/`⌘Z`) always work in BIP windows even when the menu bar extra is
    /// hidden behind a MacBook notch.
    private func installAppMainMenu() {
        let mainMenu = NSMenu()

        let appMenuItem = NSMenuItem()
        let appMenu = NSMenu(title: "BIP")
        let settingsItem = NSMenuItem(title: "Settings…", action: #selector(openSettingsFromMainMenu(_:)), keyEquivalent: ",")
        settingsItem.target = self
        appMenu.addItem(settingsItem)
        appMenu.addItem(.separator())
        appMenu.addItem(NSMenuItem(title: "Quit BIP", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q"))
        appMenuItem.submenu = appMenu
        mainMenu.addItem(appMenuItem)

        let editMenuItem = NSMenuItem()
        let editMenu = NSMenu(title: "Edit")
        editMenu.addItem(NSMenuItem(title: "Undo", action: Selector(("undo:")), keyEquivalent: "z"))
        editMenu.addItem(NSMenuItem(title: "Redo", action: Selector(("redo:")), keyEquivalent: "Z"))
        editMenu.addItem(.separator())
        editMenu.addItem(NSMenuItem(title: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x"))
        editMenu.addItem(NSMenuItem(title: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c"))
        editMenu.addItem(NSMenuItem(title: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v"))
        editMenu.addItem(NSMenuItem(title: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a"))
        editMenuItem.submenu = editMenu
        mainMenu.addItem(editMenuItem)

        NSApplication.shared.mainMenu = mainMenu
    }

    private func startPermissionPolling() {
        permissionPollTask?.cancel()
        permissionPollTask = Task { @MainActor [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(2))
                guard let self, !Task.isCancelled else { break }
                let wasTrusted = self.state.accessibilityPermissionGranted
                self.state.refreshPermissionSnapshot()
                if !wasTrusted && self.state.accessibilityPermissionGranted {
                    self.engineClient?.announceClientHello(axTrusted: true)
                    self.state.syncNotchActivity()
                    break
                }
            }
        }
    }

    private func applyPlacementSetting(_ placement: BibPlacement) {
        switch placement {
        case .notch:
            state.dockMode = .notch
            state.isBuddyVisible = true
            applyActivePresentationMode(showIfNeeded: true)
        case .screenEdge:
            state.dockMode = .floating
            state.isBuddyVisible = true
            applyActivePresentationMode(showIfNeeded: true)
        case .menuBarOnly:
            state.isBuddyVisible = false
            applyActivePresentationMode(showIfNeeded: false)
        }
    }

    private func toggleBuddyVisibility() {
        if state.isBuddyVisible {
            state.isBuddyVisible = false
            notchController?.hide()
            buddyPanelController?.hide()
        } else {
            state.isBuddyVisible = true
            applyActivePresentationMode(showIfNeeded: true)
        }
        settingsStore?.absorbExternalPlacement(dockMode: state.dockMode, isBuddyVisible: state.isBuddyVisible)
    }

    private func selectDockMode(_ mode: NotchDockMode) {
        let wasVisibleNotch = state.dockMode == .notch && state.isBuddyVisible
        state.dockMode = mode
        state.isBuddyVisible = true
        applyActivePresentationMode(showIfNeeded: true)
        if mode == .notch {
            notchController?.dockIntoNotch(animated: wasVisibleNotch)
        }
        settingsStore?.absorbExternalPlacement(dockMode: state.dockMode, isBuddyVisible: state.isBuddyVisible)
    }

    private func floatBuddyOutsideNotch() {
        let wasVisibleNotch = state.dockMode == .notch && state.isBuddyVisible
        state.dockMode = .notch
        state.isBuddyVisible = true
        applyActivePresentationMode(showIfNeeded: true)
        notchController?.floatOutsideNotch(animated: wasVisibleNotch)
        settingsStore?.absorbExternalPlacement(dockMode: state.dockMode, isBuddyVisible: state.isBuddyVisible)
    }

    private func toggleSimulateNotch() {
        state.simulateNotch.toggle()
        if state.simulateNotch {
            state.dockMode = .notch
            state.isBuddyVisible = true
        }
        notchController?.refreshPlacement()
        applyActivePresentationMode(showIfNeeded: true)
    }

    private func selectNotchEdge(_ edge: NotchEdge) {
        if state.dockMode != .notch || !state.isBuddyVisible {
            selectDockMode(.notch)
        }
        notchController?.move(to: edge)
    }

    /// The notch's Clear pill: takes away highlights and stops Bib talking.
    private func clearFromNotch() {
        let wasSpeaking = state.isVoiceSpeaking
        clearBeamAndSync()
        if wasSpeaking {
            state.applyVoiceStatus(enabled: nil, speaking: false)
            let baseURL = state.engineBaseURL
            Task {
                await PlovEngineHTTPClient.stopVoicePlayback(baseURL: baseURL)
            }
        }
    }

    private func toggleNotchExpanded() {
        if state.dockMode != .notch {
            selectDockMode(.notch)
            notchController?.expand()
            return
        }
        if !state.isBuddyVisible {
            state.isBuddyVisible = true
            notchController?.show()
            notchController?.expand()
            return
        }
        notchController?.toggleExpanded()
    }

    /// Brings the Buddy surface forward so the permission banner is visible no matter where
    /// the talk request came from (hotkey, menu bar, notch, or floating panel).
    private func revealVoicePermissionBanner() {
        state.isBuddyVisible = true
        switch state.dockMode {
        case .notch:
            notchController?.show()
            notchController?.expand()
        case .floating:
            buddyPanelController?.show()
        }
    }

    private func resetBuddyPosition() {
        switch state.dockMode {
        case .notch:
            notchController?.dockIntoNotch(animated: true)
            notchController?.collapse()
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
        settingsStore?.absorbExternalSpicyState(enabled: targetSpicy)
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
        settingsStore?.absorbExternalVoiceState(enabled: targetEnabled)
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

    /// "Full HUD" is the native control room now. `BIB_WEB_HUD=1` brings back the browser
    /// version (developer fallback, also in the menu while holding Shift).
    private func openFullHUD() {
        if ProcessInfo.processInfo.environment["BIB_WEB_HUD"] == "1" {
            openWebHUD()
            return
        }
        controlRoomController?.show()
    }

    /// Developer fallback: the web control room served by `buddy-ui` on 127.0.0.1:5173.
    private func openWebHUD() {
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
        let hadDrawing = state.drawingOverlay.isVisible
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
        if hadDrawing {
            Task {
                await PlovEngineHTTPClient.clearDrawing(baseURL: baseURL)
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
