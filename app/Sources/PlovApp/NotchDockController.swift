import AppKit
import os
import PlovCore
import SwiftUI

extension NSScreen {
    /// Captures pure notch-relevant screen geometry using public macOS 12+ APIs
    /// (`safeAreaInsets.top`, `auxiliaryTopLeftArea`, `auxiliaryTopRightArea`).
    @MainActor
    var notchMetrics: ScreenNotchMetrics {
        let screenNumber = deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber
        return ScreenNotchMetrics(
            screenFrame: frame,
            visibleFrame: visibleFrame,
            safeAreaTopInset: safeAreaInsets.top,
            auxiliaryTopLeftArea: auxiliaryTopLeftArea,
            auxiliaryTopRightArea: auxiliaryTopRightArea,
            displayID: screenNumber?.uint32Value
        )
    }

    @MainActor
    static var hasAnyHardwareNotch: Bool {
        screens.contains { $0.safeAreaInsets.top > 0 }
    }

    @MainActor
    static func activeNotchMetrics() -> ScreenNotchMetrics {
        let allScreens = screens
        guard !allScreens.isEmpty else {
            let fallback = CGRect(x: 0, y: 0, width: 1440, height: 900)
            return ScreenNotchMetrics(screenFrame: fallback, visibleFrame: fallback)
        }

        let metricsList = allScreens.map(\.notchMetrics)
        let activeIndex: Int?
        if let mainScreen = NSScreen.main {
            activeIndex = allScreens.firstIndex { $0 == mainScreen }
        } else {
            activeIndex = 0
        }

        return NotchGeometry.selectTargetScreen(from: metricsList, activeScreenIndex: activeIndex)
            ?? metricsList[0]
    }
}

/// Borderless non-activating panel anchored flush to the MacBook notch / menu bar region.
/// Overrides `constrainFrameRect(_:to:)` so AppKit does not push the window below the menu bar.
@MainActor
final class NotchPanel: NSPanel {
    var allowsKeyFocus: Bool = false

    override var canBecomeKey: Bool { allowsKeyFocus }
    override var canBecomeMain: Bool { false }

    override func constrainFrameRect(_ frameRect: NSRect, to screen: NSScreen?) -> NSRect {
        frameRect
    }
}

/// Manages the notch-docked `NotchPanel`, display/active-screen tracking,
/// hover-to-peek hysteresis, click-outside/Escape collapse, and click-through passthrough.
@MainActor
final class NotchDockController {
    private let logger = Logger(subsystem: "dev.plov.app", category: "NotchDock")
    private let state: PlovAppState
    private let webViewBridge: BuddyWebViewBridge
    private let panel: NotchPanel

    private var screenObserver: NSObjectProtocol?
    private var appActivateObserver: NSObjectProtocol?
    private var spaceObserver: NSObjectProtocol?

    private var globalMouseMoveMonitor: Any?
    private var localMouseMoveMonitor: Any?
    private var globalMouseDownMonitor: Any?
    private var localMouseDownMonitor: Any?
    private var localKeyDownMonitor: Any?
    private var globalKeyDownMonitor: Any?

    private var hoverExitTask: Task<Void, Never>?
    private var isStarted: Bool = false

    init(
        state: PlovAppState,
        webViewBridge: BuddyWebViewBridge,
        onToggleVoice: @escaping @MainActor () -> Void,
        onTalkMicTapped: @escaping @MainActor () -> Void,
        onTogglePauseOrStop: @escaping @MainActor () -> Void,
        onAdvanceTeachStep: @escaping @MainActor () -> Void,
        onClearAnnotations: @escaping @MainActor () -> Void,
        onToggleDemo: @escaping @MainActor () -> Void,
        onOpenFullHUD: @escaping @MainActor () -> Void,
        onSwitchToFloating: @escaping @MainActor () -> Void
    ) {
        self.state = state
        self.webViewBridge = webViewBridge

        let stageFrame = state.notchGeometry.panelStageFrame()
        self.panel = NotchPanel(
            contentRect: stageFrame,
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )

        // Sit right above the menu bar so the black notch bezel blends seamlessly with hardware.
        panel.level = NSWindow.Level(rawValue: NSWindow.Level.mainMenu.rawValue + 3)
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        panel.hidesOnDeactivate = false
        panel.isReleasedWhenClosed = false
        panel.ignoresMouseEvents = true

        let rootView = NotchBuddyView(
            state: state,
            bridge: webViewBridge,
            onExpand: { [weak self] in
                self?.expand()
            },
            onCollapse: { [weak self] in
                self?.collapse()
            },
            onToggleVoice: onToggleVoice,
            onTalkMicTapped: onTalkMicTapped,
            onTogglePauseOrStop: onTogglePauseOrStop,
            onAdvanceTeachStep: onAdvanceTeachStep,
            onClearAnnotations: onClearAnnotations,
            onToggleDemo: onToggleDemo,
            onOpenFullHUD: onOpenFullHUD,
            onSwitchToFloating: onSwitchToFloating
        )

        let hostingView = NSHostingView(rootView: rootView)
        hostingView.frame = CGRect(origin: .zero, size: stageFrame.size)
        hostingView.autoresizingMask = [.width, .height]
        panel.contentView = hostingView
    }

    var isVisible: Bool {
        panel.isVisible
    }

    func show() {
        isStarted = true
        refreshGeometry(repositionPanel: true)
        installObserversIfNeeded()
        installEventMonitorsIfNeeded()
        panel.orderFrontRegardless()
        syncInteractivity(cursorLocation: NSEvent.mouseLocation)
    }

    func hide() {
        isStarted = false
        hoverExitTask?.cancel()
        hoverExitTask = nil
        removeEventMonitors()
        state.handleNotchEvent(.dockModeDeactivated)
        panel.ignoresMouseEvents = true
        panel.allowsKeyFocus = false
        panel.orderOut(nil)
    }

    func expand() {
        guard isStarted else { return }
        hoverExitTask?.cancel()
        hoverExitTask = nil
        state.handleNotchEvent(.expand)
        syncInteractivity(cursorLocation: NSEvent.mouseLocation)
        panel.orderFrontRegardless()
        panel.makeKey()
    }

    func collapse() {
        hoverExitTask?.cancel()
        hoverExitTask = nil
        state.handleNotchEvent(.collapse)
        syncInteractivity(cursorLocation: NSEvent.mouseLocation)
    }

    func toggleExpanded() {
        if state.notchState == .expanded {
            collapse()
        } else {
            expand()
        }
    }

    /// Recomputes notch geometry for the active screen and repositions the panel stage frame.
    func refreshGeometry(repositionPanel: Bool = true) {
        let metrics = NSScreen.activeNotchMetrics()
        state.refreshNotchGeometry(from: metrics)

        if repositionPanel {
            let stageFrame = state.notchGeometry.panelStageFrame()
            if panel.frame != stageFrame {
                panel.setFrame(stageFrame, display: true)
            }
        }
        syncInteractivity(cursorLocation: NSEvent.mouseLocation)
    }

    /// Synchronizes `ignoresMouseEvents` and key-focus capability after any state transition.
    func syncInteractivity(cursorLocation: CGPoint? = nil) {
        guard isStarted, panel.isVisible else {
            panel.ignoresMouseEvents = true
            panel.allowsKeyFocus = false
            return
        }

        let pointer = cursorLocation ?? NSEvent.mouseLocation
        let interactiveRect = state.notchGeometry.interactiveRect(
            for: state.notchState,
            insetPadding: state.notchState == .expanded ? 6 : 10
        )
        let cursorInside = interactiveRect.contains(pointer)
        panel.ignoresMouseEvents = state.notchStateMachine.shouldIgnoreMouseEvents(
            cursorInInteractiveRect: cursorInside
        )
        panel.allowsKeyFocus = (state.notchState != .collapsed)
    }

    func stop() {
        hide()
        removeObservers()
        panel.close()
    }

    // MARK: - Display & Workspace Observers

    private func installObserversIfNeeded() {
        if screenObserver == nil {
            screenObserver = NotificationCenter.default.addObserver(
                forName: NSApplication.didChangeScreenParametersNotification,
                object: nil,
                queue: .main
            ) { [weak self] _ in
                Task { @MainActor [weak self] in
                    self?.refreshGeometry(repositionPanel: true)
                }
            }
        }

        if appActivateObserver == nil {
            appActivateObserver = NSWorkspace.shared.notificationCenter.addObserver(
                forName: NSWorkspace.didActivateApplicationNotification,
                object: nil,
                queue: .main
            ) { [weak self] _ in
                Task { @MainActor [weak self] in
                    self?.refreshGeometry(repositionPanel: true)
                }
            }
        }

        if spaceObserver == nil {
            spaceObserver = NSWorkspace.shared.notificationCenter.addObserver(
                forName: NSWorkspace.activeSpaceDidChangeNotification,
                object: nil,
                queue: .main
            ) { [weak self] _ in
                Task { @MainActor [weak self] in
                    self?.refreshGeometry(repositionPanel: true)
                }
            }
        }
    }

    private func removeObservers() {
        if let screenObserver {
            NotificationCenter.default.removeObserver(screenObserver)
            self.screenObserver = nil
        }
        if let appActivateObserver {
            NSWorkspace.shared.notificationCenter.removeObserver(appActivateObserver)
            self.appActivateObserver = nil
        }
        if let spaceObserver {
            NSWorkspace.shared.notificationCenter.removeObserver(spaceObserver)
            self.spaceObserver = nil
        }
    }

    // MARK: - Pointer & Escape Monitors

    private func installEventMonitorsIfNeeded() {
        if globalMouseMoveMonitor == nil {
            globalMouseMoveMonitor = NSEvent.addGlobalMonitorForEvents(matching: .mouseMoved) { [weak self] _ in
                Task { @MainActor [weak self] in
                    self?.handlePointerMoved(to: NSEvent.mouseLocation)
                }
            }
        }

        if localMouseMoveMonitor == nil {
            localMouseMoveMonitor = NSEvent.addLocalMonitorForEvents(matching: .mouseMoved) { [weak self] event in
                MainActor.assumeIsolated {
                    self?.handlePointerMoved(to: NSEvent.mouseLocation)
                }
                return event
            }
        }

        if globalMouseDownMonitor == nil {
            globalMouseDownMonitor = NSEvent.addGlobalMonitorForEvents(matching: .leftMouseDown) { [weak self] _ in
                Task { @MainActor [weak self] in
                    self?.handleMouseDown(at: NSEvent.mouseLocation)
                }
            }
        }

        if localMouseDownMonitor == nil {
            localMouseDownMonitor = NSEvent.addLocalMonitorForEvents(matching: .leftMouseDown) { [weak self] event in
                MainActor.assumeIsolated {
                    self?.handleMouseDown(at: NSEvent.mouseLocation)
                }
                return event
            }
        }

        if localKeyDownMonitor == nil {
            localKeyDownMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
                let consumed = MainActor.assumeIsolated {
                    self?.handleKeyDown(keyCode: event.keyCode) ?? false
                }
                return consumed ? nil : event
            }
        }

        if globalKeyDownMonitor == nil {
            globalKeyDownMonitor = NSEvent.addGlobalMonitorForEvents(matching: .keyDown) { [weak self] event in
                let keyCode = event.keyCode
                Task { @MainActor [weak self] in
                    _ = self?.handleKeyDown(keyCode: keyCode)
                }
            }
        }
    }

    private func removeEventMonitors() {
        if let monitor = globalMouseMoveMonitor {
            NSEvent.removeMonitor(monitor)
            globalMouseMoveMonitor = nil
        }
        if let monitor = localMouseMoveMonitor {
            NSEvent.removeMonitor(monitor)
            localMouseMoveMonitor = nil
        }
        if let monitor = globalMouseDownMonitor {
            NSEvent.removeMonitor(monitor)
            globalMouseDownMonitor = nil
        }
        if let monitor = localMouseDownMonitor {
            NSEvent.removeMonitor(monitor)
            localMouseDownMonitor = nil
        }
        if let monitor = localKeyDownMonitor {
            NSEvent.removeMonitor(monitor)
            localKeyDownMonitor = nil
        }
        if let monitor = globalKeyDownMonitor {
            NSEvent.removeMonitor(monitor)
            globalKeyDownMonitor = nil
        }
    }

    private func handlePointerMoved(to location: CGPoint) {
        guard isStarted, panel.isVisible else { return }
        let geometry = state.notchGeometry

        switch state.notchState {
        case .collapsed:
            if geometry.hoverActivationRect.contains(location) {
                hoverExitTask?.cancel()
                hoverExitTask = nil
                state.handleNotchEvent(.hoverEntered)
            }

        case .peek:
            let peekHitRect = geometry.interactiveRect(for: .peek, insetPadding: 10)
            if peekHitRect.contains(location) {
                hoverExitTask?.cancel()
                hoverExitTask = nil
                if !state.notchStateMachine.isHovering {
                    state.handleNotchEvent(.hoverEntered)
                }
            } else if hoverExitTask == nil {
                // Short grace period so diagonal pointer travel toward quick controls never flickers.
                hoverExitTask = Task { [weak self] in
                    try? await Task.sleep(for: .milliseconds(260))
                    guard !Task.isCancelled, let self else { return }
                    self.hoverExitTask = nil
                    let latestPointer = NSEvent.mouseLocation
                    let latestRect = self.state.notchGeometry.interactiveRect(for: .peek, insetPadding: 10)
                    if !latestRect.contains(latestPointer) {
                        self.state.handleNotchEvent(.hoverExited)
                        self.syncInteractivity(cursorLocation: latestPointer)
                    }
                }
            }

        case .expanded:
            hoverExitTask?.cancel()
            hoverExitTask = nil
        }

        syncInteractivity(cursorLocation: location)
    }

    private func handleMouseDown(at location: CGPoint) {
        guard isStarted, panel.isVisible else { return }
        let geometry = state.notchGeometry

        switch state.notchState {
        case .collapsed:
            if geometry.hoverActivationRect.contains(location) {
                expand()
            }

        case .peek:
            break

        case .expanded:
            let expandedRect = geometry.interactiveRect(for: .expanded, insetPadding: 6)
            if !expandedRect.contains(location) {
                logger.debug("Collapsing expanded notch on outside click")
                collapse()
            }
        }
    }

    @discardableResult
    private func handleKeyDown(keyCode: UInt16) -> Bool {
        // Escape key (keyCode 53) collapses the expanded notch cleanly.
        guard keyCode == 53, isStarted, panel.isVisible else { return false }
        if state.notchState == .expanded {
            collapse()
            return true
        }
        return false
    }
}
