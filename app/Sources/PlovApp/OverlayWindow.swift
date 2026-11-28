import AppKit
import SwiftUI

/// Click-through, full-screen transparent window modeled after Clicky's `OverlayWindow` (MIT).
/// One instance is created per `NSScreen` so the Plov Boreal Aurora edge-light, ambient listening
/// halo, and target `AXFrame` focus ripples work across single-display and multi-monitor macOS
/// setups without stealing focus. Strictly capped at max 2 simultaneous beams per screen.
@MainActor
final class OverlayWindow: NSWindow {
    init(screen: NSScreen) {
        super.init(
            contentRect: screen.frame,
            styleMask: .borderless,
            backing: .buffered,
            defer: false
        )

        isOpaque = false
        backgroundColor = .clear
        level = .screenSaver
        ignoresMouseEvents = true
        collectionBehavior = [.canJoinAllSpaces, .stationary, .fullScreenAuxiliary, .ignoresCycle]
        isReleasedWhenClosed = false
        hasShadow = false
        hidesOnDeactivate = false

        setFrame(screen.frame, display: true)
    }

    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

/// Manages one click-through `OverlayWindow` per attached `NSScreen` and rebuilds
/// them automatically whenever display arrangement changes.
@MainActor
final class OverlayWindowManager {
    private let state: PlovAppState
    private var windows: [OverlayWindow] = []
    private var screenObserver: NSObjectProtocol?

    init(state: PlovAppState) {
        self.state = state
    }

    func start() {
        rebuildWindows()
        screenObserver = NotificationCenter.default.addObserver(
            forName: NSApplication.didChangeScreenParametersNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            Task { @MainActor [weak self] in
                self?.rebuildWindows()
            }
        }
    }

    func stop() {
        if let screenObserver {
            NotificationCenter.default.removeObserver(screenObserver)
            self.screenObserver = nil
        }
        teardownWindows()
    }

    func rebuildWindows() {
        teardownWindows()

        let screens = NSScreen.screens
        guard let primaryScreen = screens.first else { return }
        let primaryHeight = primaryScreen.frame.height

        for (index, screen) in screens.enumerated() {
            let window = OverlayWindow(screen: screen)
            let menuBarHeight = max(0, screen.frame.maxY - screen.visibleFrame.maxY)
            let topSafeInset = max(screen.safeAreaInsets.top, menuBarHeight)
            let canvas = OverlayCanvasView(
                screenFrame: screen.frame,
                primaryScreenHeight: primaryHeight,
                topSafeInset: topSafeInset,
                isPrimaryScreen: index == 0,
                state: state
            )
            let hostingView = NSHostingView(rootView: canvas)
            hostingView.frame = CGRect(origin: .zero, size: screen.frame.size)
            hostingView.autoresizingMask = [.width, .height]
            window.contentView = hostingView
            window.orderFrontRegardless()
            windows.append(window)
        }
    }

    private func teardownWindows() {
        for window in windows {
            window.orderOut(nil)
            window.close()
        }
        windows.removeAll()
    }
}
