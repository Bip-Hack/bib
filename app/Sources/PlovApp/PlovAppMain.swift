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
    private var buddyPanelController: BuddyPanelController?
    private var commandHUDController: CommandHUDController?
    private var menuBarController: MenuBarController?
    private var engineClient: PlovEngineClient?

    func applicationDidFinishLaunching(_ notification: Notification) {
        let overlayManager = OverlayWindowManager(state: state)
        overlayManager.start()
        self.overlayManager = overlayManager

        let commandHUDController = CommandHUDController(state: state)
        self.commandHUDController = commandHUDController

        let buddyPanelController = BuddyPanelController(
            state: state,
            onToggleDemo: { [weak self] in
                self?.cycleDemoPreviewAndSync()
            },
            onOpenFullHUD: { [weak self] in
                self?.openFullHUD()
            }
        )
        buddyPanelController.show()
        self.buddyPanelController = buddyPanelController

        let menuBarController = MenuBarController(
            state: state,
            onAskPlovik: { [weak self] in
                self?.openAskPlovikHUD()
            },
            onToggleBuddy: { [weak self] in
                self?.buddyPanelController?.toggle()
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
                self?.buddyPanelController?.reloadWebView()
            },
            onResetBuddyPosition: { [weak self] in
                self?.buddyPanelController?.resetPosition()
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
            "PlovApp launched (overlay=\(self.state.buddyOverlayURL.absoluteString, privacy: .public), ws=\(self.state.engineWebSocketURL.absoluteString, privacy: .public))"
        )
    }

    func applicationWillTerminate(_ notification: Notification) {
        engineClient?.stop()
        menuBarController?.stop()
        commandHUDController?.stop()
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

    private func openFullHUD() {
        NSWorkspace.shared.open(state.fullHUDURL)
    }

    private func cycleDemoPreviewAndSync() {
        state.cycleDemoPreview()
        buddyPanelController?.pushDemoEventToWebView(
            state: state.buddyState,
            beam: state.beamMode,
            action: state.actionLabel,
            speech: state.speech,
            latencyMs: state.latencyMs,
            model: state.modelName
        )
    }

    private func clearBeamAndSync() {
        state.clearBeam()
        buddyPanelController?.pushDemoEventToWebView(
            state: .default,
            beam: .idle,
            action: nil,
            speech: nil,
            latencyMs: nil,
            model: nil
        )
    }
}
