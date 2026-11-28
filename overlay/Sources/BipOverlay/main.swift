import AppKit
import BipOverlayCore
import Darwin
import SwiftUI

@MainActor
final class OverlayAppDelegate: NSObject, NSApplicationDelegate {
    private let config: LaunchConfig
    private var panel: NonActivatingOverlayPanel?
    private var viewModel: OverlayViewModel?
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

        // Register global ⌥⌘L "Lights Out" curtain toggle without stealing focus.
        _ = hotkeyManager.registerLightsOutHotkey { [weak vm] in
            vm?.toggleLightsOut()
        }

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

let launchConfig = LaunchConfig.parse(arguments: CommandLine.arguments)
if launchConfig.showHelp {
    print(LaunchConfig.usageText)
    exit(0)
}

MainActor.assumeIsolated {
    let app = NSApplication.shared
    // LSUIElement behavior: never appear in Dock, never steal focus or menu bar ownership.
    app.setActivationPolicy(.accessory)
    let delegate = OverlayAppDelegate(config: launchConfig)
    app.delegate = delegate
    app.run()
}
