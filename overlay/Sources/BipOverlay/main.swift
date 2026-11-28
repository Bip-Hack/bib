import AppKit
import BipOverlayCore
import Darwin
import SwiftUI

@MainActor
final class OverlayAppDelegate: NSObject, NSApplicationDelegate {
    private let config: LaunchConfig
    private var panel: NonActivatingOverlayPanel?
    private var viewModel: OverlayViewModel?
    private var mascotPanel: MascotDockPanel?
    private var pointerTracker: MascotPointerTracker?
    private var menuBar: MenuBarController?
    private let mascotLayout = MascotDockLayout()
    private let hotkeyManager = GlobalHotkeyManager()
    private var screenObserver: NSObjectProtocol?
    private var sigIntSource: DispatchSourceSignal?
    private var sigTermSource: DispatchSourceSignal?

    init(config: LaunchConfig) {
        self.config = config
        super.init()
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let (screen, geometry) = ScreenGeometryProvider.currentScreenAndGeometry()
        let frame = screen?.frame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)

        let vm = OverlayViewModel(config: config, screen: geometry)
        self.viewModel = vm

        let overlayPanel = NonActivatingOverlayPanel(screenFrame: frame)
        let hostingView = NSHostingView(rootView: OverlayCanvasView(viewModel: vm))
        hostingView.frame = NSRect(origin: .zero, size: frame.size)
        hostingView.autoresizingMask = [.width, .height]
        overlayPanel.contentView = hostingView
        overlayPanel.setFrame(frame, display: true)

        // Non-negotiable: orderFrontRegardless() ONLY — NEVER call NSApp.activate()!
        overlayPanel.orderFrontRegardless()
        self.panel = overlayPanel

        // Corner mascot: its own click-through panel pinned bottom-right, below the cursor overlay.
        let tracker = MascotPointerTracker(screenFrame: frame)
        let dockPanel = MascotDockPanel(frame: NSRect(origin: frame.origin, size: mascotLayout.panelSize))
        dockPanel.contentView = NSHostingView(
            rootView: MascotDockView(
                viewModel: vm,
                layout: mascotLayout,
                rendererID: config.mascotRendererID,
                pointerTracker: tracker
            )
        )
        self.pointerTracker = tracker
        self.mascotPanel = dockPanel
        pinMascot(to: screen, geometry: geometry)
        dockPanel.orderFrontRegardless()

        // Menu bar item + native menu: the home of all persistent status (privacy, model, latency, feed).
        if config.menuBarEnabled {
            self.menuBar = MenuBarController(
                viewModel: vm,
                actions: MenuBarActions(
                    listenNow: { [weak self] in self?.listenNow() },
                    openDashboard: { [weak self] in self?.openDashboard() },
                    runDemoPreview: { [weak vm] in vm?.runDemoPreview() },
                    quit: { [weak self] in self?.quitBip() }
                )
            )
        }

        // Global ⌥⌘L "Lights Out": one hotkey for the cursor overlay's curtain and the corner mascot,
        // registered without stealing focus.
        var hotkeyReport: [String] = []
        let lightsOutRegistered = hotkeyManager.registerLightsOutHotkey { [weak vm] in
            vm?.toggleLightsOut()
        }
        hotkeyReport.append("\(GlobalHotkey.lightsOut.display) lights out \(lightsOutRegistered ? "ok" : "FAILED")")

        // Global push-to-talk: ⌥B, with ⌃⌥Space as a second key. Works from any focused app.
        for hotkey in [GlobalHotkey.pushToTalk, .pushToTalkAlternate] {
            let registered = hotkeyManager.register(hotkey) { [weak self] in
                self?.listenNow()
            }
            hotkeyReport.append("\(hotkey.display) listen \(registered ? "ok" : "FAILED")")
        }
        FileHandle.standardError.write(Data("BipOverlay: global hotkeys: \(hotkeyReport.joined(separator: ", "))\n".utf8))

        // Keep full-screen panel synced if display resolution or arrangement changes.
        screenObserver = NotificationCenter.default.addObserver(
            forName: NSApplication.didChangeScreenParametersNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            Task { @MainActor in
                self?.refreshScreenGeometry()
            }
        }

        installSignalHandlers()
        vm.start()
    }

    func applicationWillTerminate(_ notification: Notification) {
        hotkeyManager.unregister()
        menuBar?.tearDown()
        menuBar = nil
        viewModel?.stop()
        if let screenObserver {
            NotificationCenter.default.removeObserver(screenObserver)
            self.screenObserver = nil
        }
    }

    private func refreshScreenGeometry() {
        let (screen, geometry) = ScreenGeometryProvider.currentScreenAndGeometry()
        if let frame = screen?.frame {
            panel?.setFrame(frame, display: true)
            panel?.orderFrontRegardless()
        }
        viewModel?.updateScreen(geometry)
        pinMascot(to: screen, geometry: geometry)
        mascotPanel?.orderFrontRegardless()
    }

    private func pinMascot(to screen: NSScreen?, geometry: ScreenGeometry) {
        guard let screen, let mascotPanel else { return }
        pointerTracker?.screenFrame = screen.frame
        let eyeOrigin = mascotPanel.pin(to: screen, geometry: geometry, layout: mascotLayout)
        viewModel?.updateMascotDock(
            eyeOrigin: eyeOrigin,
            safeInsets: MascotSafeInsets.fromAppKit(screenFrame: screen.frame, visibleFrame: screen.visibleFrame)
        )
    }

    /// `⌥B` and the menu's Listen Now row: one path, with a beep when no core is there to listen.
    private func listenNow() {
        if viewModel?.triggerListen() != true {
            NSSound.beep()
        }
    }

    /// "Quit Bip" in the menu: stops the connected core the way Ctrl+C in its terminal does, so the stage
    /// script tears down the rest of the stack, then exits. SIGINT/SIGTERM to the overlay only quit the overlay.
    private func quitBip() {
        viewModel?.requestCoreShutdown()
        NSApp.terminate(nil)
    }

    /// Opens the local, zero-CDN `out/stage_dashboard.html` in the default browser.
    private func openDashboard() {
        let path = DashboardLocator.resolve(
            executablePath: Bundle.main.executablePath ?? CommandLine.arguments[0],
            currentDirectory: FileManager.default.currentDirectoryPath,
            environment: ProcessInfo.processInfo.environment,
            fileExists: { FileManager.default.fileExists(atPath: $0) }
        )
        guard let path else {
            NSSound.beep()
            return
        }
        NSWorkspace.shared.open(URL(fileURLWithPath: path))
    }

    private func installSignalHandlers() {
        signal(SIGINT, SIG_IGN)
        signal(SIGTERM, SIG_IGN)

        let intSource = DispatchSource.makeSignalSource(signal: SIGINT, queue: .main)
        intSource.setEventHandler {
            NSApp.terminate(nil)
        }
        intSource.resume()
        sigIntSource = intSource

        let termSource = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
        termSource.setEventHandler {
            NSApp.terminate(nil)
        }
        termSource.resume()
        sigTermSource = termSource
    }
}

// MARK: - Entry Point

let launchConfig = LaunchConfig.parse(
    arguments: CommandLine.arguments,
    environment: ProcessInfo.processInfo.environment
)
if launchConfig.showHelp {
    print(LaunchConfig.usageText)
    exit(0)
}

if let snapshotDirectory = launchConfig.snapshotDirectory {
    let status = MainActor.assumeIsolated {
        SnapshotExporter.export(to: snapshotDirectory, rendererID: launchConfig.mascotRendererID)
    }
    exit(status)
}

MainActor.assumeIsolated {
    let app = NSApplication.shared
    // LSUIElement behavior: never appear in Dock, never steal focus or menu bar ownership.
    app.setActivationPolicy(.accessory)
    let delegate = OverlayAppDelegate(config: launchConfig)
    app.delegate = delegate
    app.run()
}
