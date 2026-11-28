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
    private var commandHUDController: CommandHUDController?
    private var notchDockController: NotchDockController?
    private var menuBarController: MenuBarController?
    private var engineClient: PlovEngineClient?

    func applicationDidFinishLaunching(_ notification: Notification) {
        let overlayManager = OverlayWindowManager(state: state)
        overlayManager.start()
        self.overlayManager = overlayManager

        let commandHUDController = CommandHUDController(state: state)
        self.commandHUDController = commandHUDController

        let sharedBridge = BuddyWebViewBridge(url: state.buddyOverlayURL)
        self.webViewBridge = sharedBridge

        let buddyPanelController = BuddyPanelController(
            state: state,
            webViewBridge: sharedBridge,
            onToggleDemo: { [weak self] in
                self?.cycleDemoPreviewAndSync()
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
                self?.toggleVoiceAndSync()
            },
            onTogglePauseOrStop: { [weak self] in
                self?.togglePauseOrStopAndSync()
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

        let engineClient = PlovEngineClient(
            url: state.engineWebSocketURL,
            onEvent: { [weak self] event in
                guard let self else { return }
                self.state.apply(event: event)
                if self.state.pendingApproval != nil {
                    self.commandHUDController?.showApprovalCardIfNeeded()
                }
            },
            onConnectionChange: { [weak self] connectionState in
                self?.state.connectionState = connectionState
            }
        )
        engineClient.start()
        self.engineClient = engineClient

        logger.info(
            "PlovApp launched (mode=\(self.state.dockMode.rawValue, privacy: .public), notch=\(self.state.notchGeometry.kind.rawValue, privacy: .public), overlay=\(self.state.buddyOverlayURL.absoluteString, privacy: .public), ws=\(self.state.engineWebSocketURL.absoluteString, privacy: .public))"
        )
    }

    func applicationWillTerminate(_ notification: Notification) {
        engineClient?.stop()
        menuBarController?.stop()
        commandHUDController?.stop()
        notchDockController?.stop()
        buddyPanelController?.stop()
        overlayManager?.stop()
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
        commandHUDController?.openPrompt(pid: pid, appName: appName)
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
            notchDockController?.refreshGeometry(repositionPanel: true)
            notchDockController?.collapse()
        case .floating:
            buddyPanelController?.resetPosition()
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

    private func clearBeamAndSync() {
        state.clearBeam()
        webViewBridge?.pushOverlayEvent(
            state: state.buddyState,
            beam: .idle,
            action: nil,
            speech: nil,
            latencyMs: nil,
            model: nil
        )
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
