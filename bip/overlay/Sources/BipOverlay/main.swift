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
    private var confirmPanel: ConfirmActionPanel?
    private var commandBarPanel: CommandBarPanel?
    private var pointerTracker: MascotPointerTracker?
    private var menuBar: MenuBarController?
    private var notchDock: NotchDockController?
    private let mascotLayout = MascotDockLayout()
    private let confirmLayout = ConfirmActionLayout()
    private let commandBarLayout = CommandBarLayout()
    private let hotkeyManager = GlobalHotkeyManager()
    private var screenObserver: NSObjectProtocol?
    private var spaceObserver: NSObjectProtocol?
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
        hostingView.sizingOptions = []
        hostingView.frame = NSRect(origin: .zero, size: frame.size)
        hostingView.autoresizingMask = [.width, .height]
        overlayPanel.contentView = hostingView
        overlayPanel.setFrame(frame, display: true)

        // Non-negotiable: orderFrontRegardless() ONLY — NEVER call NSApp.activate()!
        overlayPanel.orderFrontRegardless()
        self.panel = overlayPanel

        // Corner mascot: click-through-safe draggable floating pet panel, below the cursor overlay.
        let tracker = MascotPointerTracker(screenFrame: frame)
        let initialDockFrame = screen.map {
            mascotLayout.appKitFrame(screenFrame: $0.frame, visibleFrame: $0.visibleFrame)
        } ?? NSRect(origin: frame.origin, size: mascotLayout.panelSize)
        let dockPanel = MascotDockPanel(frame: initialDockFrame)
        let dockHostingView = MascotInteractiveHostingView(
            rootView: MascotDockView(
                viewModel: vm,
                layout: mascotLayout,
                pointerTracker: tracker
            ),
            layout: mascotLayout
        )
        // Lock hosting view sizing so SwiftUI speech-bubble updates can never resize the NSPanel
        // past `visibleFrame.maxX` and push the mascot off-screen.
        dockHostingView.sizingOptions = []
        dockHostingView.frame = NSRect(origin: .zero, size: initialDockFrame.size)
        dockHostingView.autoresizingMask = [.width, .height]
        dockHostingView.isMascotVisible = { [weak vm] in
            vm?.presentation.mascotVisible ?? false
        }
        dockHostingView.isLeadingAligned = { [weak vm] in
            vm?.isMascotLeadingAligned ?? false
        }
        dockHostingView.onDragBegan = { [weak self, weak vm, weak dockPanel] screenPoint in
            guard let vm, let dockPanel else { return }
            self?.notchDock?.freeDragBegan()
            vm.beginMascotDrag(at: screenPoint, panelOrigin: dockPanel.frame.origin)
        }
        dockHostingView.onDragChanged = { [weak self, weak vm] screenPoint, dt in
            guard let vm else { return }
            let targetScreen = NSScreen.screens.first(where: { $0.frame.contains(screenPoint) })
                ?? self?.mascotPanel?.screen
                ?? NSScreen.main
                ?? NSScreen.screens.first
            if let targetScreen {
                self?.pointerTracker?.screenFrame = targetScreen.frame
            }
            _ = vm.updateMascotDrag(
                to: screenPoint,
                dt: dt,
                screenFrame: targetScreen?.frame,
                visibleFrame: targetScreen?.visibleFrame
            )
            self?.notchDock?.freeDragMoved(to: screenPoint)
        }
        dockHostingView.onDragEnded = { [weak self, weak vm] in
            _ = vm?.endMascotDrag()
            self?.notchDock?.freeDragEnded(at: NSEvent.mouseLocation)
        }
        dockHostingView.onDoubleClick = { [weak self, weak vm] in
            vm?.triggerMascotDoubleClickSpin()
            self?.listenNow()
        }
        dockPanel.contentView = dockHostingView
        self.pointerTracker = tracker
        self.mascotPanel = dockPanel

        vm.onMascotOriginChange = { [weak dockPanel] origin in
            dockPanel?.setFrameOrigin(origin)
        }
        vm.onTickVisualSync = { [weak self, weak vm, weak dockPanel] in
            guard let vm, let dockPanel else { return }
            dockPanel.updateClickThrough(mascotVisible: vm.presentation.mascotVisible)
            self?.notchDock?.tick()
        }

        pinMascot(to: screen, geometry: geometry)
        dockPanel.updateClickThrough(mascotVisible: vm.presentation.mascotVisible)
        dockPanel.orderFrontRegardless()

        // Drag the notch eyes into the hardware notch (NotchDockPanel.swift); restores a saved dock.
        let notchDock = NotchDockController(viewModel: vm, freePanel: dockPanel, layout: mascotLayout, pointerTracker: tracker)
        notchDock.freeDrag = .init(
            began: { [weak dockHostingView] point in dockHostingView?.onDragBegan?(point) },
            changed: { [weak dockHostingView] point, dt in dockHostingView?.onDragChanged?(point, dt) },
            ended: { [weak dockHostingView] in dockHostingView?.onDragEnded?() },
            doubleClick: { [weak dockHostingView] in dockHostingView?.onDoubleClick?() }
        )
        self.notchDock = notchDock
        notchDock.restore()

        // Non-activating one-click Confirmation Card anchored above the corner mascot; visible ONLY
        // while `viewModel.state.activeConfirm != nil` so it never intercepts mouse events otherwise.
        let initialConfirmFrame = screen.map {
            confirmLayout.appKitFrame(
                screenFrame: $0.frame,
                visibleFrame: $0.visibleFrame,
                dockLayout: mascotLayout
            )
        } ?? NSRect(origin: frame.origin, size: confirmLayout.panelSize)
        let confirmActionPanel = ConfirmActionPanel(frame: initialConfirmFrame)
        confirmActionPanel.installContent(
            viewModel: vm,
            layout: confirmLayout,
            onApprove: { [weak vm] in
                _ = vm?.replyToConfirm(approved: true)
            },
            onCancel: { [weak vm] in
                _ = vm?.replyToConfirm(approved: false)
            }
        )
        self.confirmPanel = confirmActionPanel
        pinConfirm(to: screen)
        vm.onActiveConfirmChange = { [weak self] visible in
            self?.updateConfirmPanelVisibility(visible)
        }

        // Spotlight/Raycast-style floating glass Command Bar (`⌥⌘B` / Menu Bar "Ask Bip…").
        self.commandBarPanel = CommandBarPanel(
            layout: commandBarLayout,
            onSubmitCommand: { [weak self] text in
                self?.submitTextCommand(text)
            },
            onTriggerListen: { [weak self] in
                self?.listenNow()
            }
        )

        // Menu bar item + native menu: the home of all persistent status (privacy, model, latency, feed).
        if config.menuBarEnabled {
            self.menuBar = MenuBarController(
                viewModel: vm,
                actions: MenuBarActions(
                    listenNow: { [weak self] in self?.listenNow() },
                    askBip: { [weak self] in
                        DispatchQueue.main.async {
                            self?.showCommandBar()
                        }
                    },
                    setHandsFree: { [weak vm] enabled in
                        _ = vm?.setHandsFree(enabled)
                    },
                    toggleHandsFree: { [weak vm] in
                        _ = vm?.toggleHandsFree()
                    },
                    setWanderingPet: { [weak vm] enabled in
                        vm?.setWanderingPetEnabled(enabled)
                    },
                    toggleWanderingPet: { [weak vm] in
                        _ = vm?.toggleWanderingPet()
                    },
                    resetMascotPosition: { [weak self] in
                        self?.resetMascotPosition()
                    },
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

        // Inside Bib.app the notch owns input (push-to-talk, dictation, command HUD), so
        // `BIP_OVERLAY_HOTKEYS=0` leaves those keys free and the overlay only draws.
        let inputHotkeysEnabled = ProcessInfo.processInfo.environment["BIP_OVERLAY_HOTKEYS"] != "0"
        if inputHotkeysEnabled {
            // Global push-to-talk: ⌥B, with ⌃⌥Space as a second key. Works from any focused app.
            for hotkey in [GlobalHotkey.pushToTalk, .pushToTalkAlternate] {
                // Hold-to-talk: key down starts listening, key up ends the turn.
                let registered = hotkeyManager.register(hotkey, onRelease: { [weak self] in
                    self?.viewModel?.releaseListen()
                }) { [weak self] in
                    self?.listenNow(hold: true)
                }
                hotkeyReport.append("\(hotkey.display) listen \(registered ? "ok" : "FAILED")")
            }

            // Global floating Command Bar: ⌥⌘B ("Ask Bip…").
            let commandBarRegistered = hotkeyManager.register(.commandBar) { [weak self] in
                self?.toggleCommandBar()
            }
            hotkeyReport.append("\(GlobalHotkey.commandBar.display) command bar \(commandBarRegistered ? "ok" : "FAILED")")
        } else {
            hotkeyReport.append("input hotkeys off (BIP_OVERLAY_HOTKEYS=0)")
        }
        FileHandle.standardError.write(Data("BipOverlay: global hotkeys: \(hotkeyReport.joined(separator: ", "))\n".utf8))

        // Keep full-screen and mascot panels synced if display resolution, arrangement or Space changes.
        screenObserver = NotificationCenter.default.addObserver(
            forName: NSApplication.didChangeScreenParametersNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            Task { @MainActor in
                self?.refreshScreenGeometry()
            }
        }
        spaceObserver = NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.activeSpaceDidChangeNotification,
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
        viewModel?.onActiveConfirmChange = nil
        viewModel?.onMascotOriginChange = nil
        viewModel?.onTickVisualSync = nil
        commandBarPanel?.orderOut(nil)
        confirmPanel?.orderOut(nil)
        viewModel?.stop()
        if let screenObserver {
            NotificationCenter.default.removeObserver(screenObserver)
            self.screenObserver = nil
        }
        if let spaceObserver {
            NSWorkspace.shared.notificationCenter.removeObserver(spaceObserver)
            self.spaceObserver = nil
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
        if let notchDock {
            notchDock.refresh()
        } else {
            mascotPanel?.orderFrontRegardless()
        }
        pinConfirm(to: screen)
        if viewModel?.state.activeConfirm != nil {
            confirmPanel?.orderFrontRegardless()
        }
    }

    private func pinConfirm(to screen: NSScreen?) {
        guard let screen, let confirmPanel else { return }
        confirmPanel.pin(to: screen, layout: confirmLayout, dockLayout: mascotLayout)
    }

    private func updateConfirmPanelVisibility(_ visible: Bool) {
        guard let confirmPanel else { return }
        if visible {
            let (screen, _) = ScreenGeometryProvider.currentScreenAndGeometry()
            pinConfirm(to: screen)
            // Non-activating: orderFrontRegardless() ONLY — never call NSApp.activate()!
            confirmPanel.orderFrontRegardless()
        } else {
            confirmPanel.orderOut(nil)
        }
    }

    private func pinMascot(to screen: NSScreen?, geometry: ScreenGeometry) {
        guard let screen, let mascotPanel else { return }
        let screens = NSScreen.screens
        if let restored = viewModel?.restoreSavedMascotOrigin(
            visibleFrames: screens.map(\.visibleFrame),
            layout: mascotLayout
        ), screens.indices.contains(restored.screenIndex) {
            let targetScreen = screens[restored.screenIndex]
            pointerTracker?.screenFrame = targetScreen.frame
            _ = mascotPanel.place(at: restored.origin, on: targetScreen, layout: mascotLayout)
            viewModel?.configureMascotDock(
                screenFrame: targetScreen.frame,
                visibleFrame: targetScreen.visibleFrame,
                panelOrigin: mascotPanel.frame.origin,
                layout: mascotLayout
            )
            return
        }

        pointerTracker?.screenFrame = screen.frame
        _ = mascotPanel.pin(to: screen, geometry: geometry, layout: mascotLayout)
        viewModel?.configureMascotDock(
            screenFrame: screen.frame,
            visibleFrame: screen.visibleFrame,
            panelOrigin: mascotPanel.frame.origin,
            layout: mascotLayout
        )
    }

    private func resetMascotPosition() {
        viewModel?.clearSavedMascotOrigin()
        let (screen, geometry) = ScreenGeometryProvider.currentScreenAndGeometry()
        guard let screen, let mascotPanel else { return }
        pointerTracker?.screenFrame = screen.frame
        let targetFrame = mascotLayout.appKitFrame(screenFrame: screen.frame, visibleFrame: screen.visibleFrame)
        _ = mascotPanel.pin(to: screen, geometry: geometry, layout: mascotLayout, animated: true)
        viewModel?.resetMascotPosition(
            screenFrame: screen.frame,
            visibleFrame: screen.visibleFrame,
            panelOrigin: targetFrame.origin,
            layout: mascotLayout
        )
    }

    /// `⌥B`, `⌃⌥Space`, Menu Bar "Listen Now", and Command Bar mic button: one path, with an instant
    /// tactile "Tink" cue on success and a beep when no core is there to listen.
    private func listenNow(hold: Bool = false) {
        if viewModel?.triggerListen(hold: hold) == true {
            playListenCue()
        } else {
            NSSound.beep()
        }
    }

    private func playListenCue() {
        guard let sound = (NSSound(named: NSSound.Name("Tink"))?.copy() as? NSSound)
            ?? NSSound(named: NSSound.Name("Tink"))
        else { return }
        sound.volume = 0.35
        sound.play()
    }

    private func showCommandBar() {
        commandBarPanel?.present()
    }

    private func toggleCommandBar() {
        commandBarPanel?.toggle()
    }

    private func submitTextCommand(_ text: String) {
        if viewModel?.submitTextCommand(text) != true {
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
