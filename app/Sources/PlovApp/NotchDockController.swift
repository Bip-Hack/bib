import AppKit
import os
import PlovCore
import SwiftUI

// Multi-edge NotchPanel & drag-to-edge docking architecture adapted from vinzdg/codenotch
// (MIT License, Copyright (c) 2026 Vinz). See THIRD_PARTY_NOTICES.md at repository root.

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
        screens.contains { $0.notchMetrics.hasHardwareNotch }
    }

    @MainActor
    static func allNotchMetrics() -> [ScreenNotchMetrics] {
        let allScreens = screens
        guard !allScreens.isEmpty else {
            let fallback = CGRect(x: 0, y: 0, width: 1440, height: 900)
            return [ScreenNotchMetrics(screenFrame: fallback, visibleFrame: fallback)]
        }
        return allScreens.map(\.notchMetrics)
    }

    @MainActor
    static func activeNotchMetrics(preferredDisplayID: UInt32? = nil) -> ScreenNotchMetrics {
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

        return NotchGeometry.selectTargetScreen(
            from: metricsList,
            activeScreenIndex: activeIndex,
            preferredDisplayID: preferredDisplayID
        ) ?? metricsList[0]
    }
}

/// Borderless non-activating panel anchored flush to the MacBook hardware notch or any screen edge.
/// Overrides `constrainFrameRect(_:to:)` so AppKit does not push the window below the menu bar or
/// away from the physical display edge, and supports `codenotch`-style Option-drag & right-click menu.
@MainActor
final class NotchPanel: NSPanel {
    var allowsKeyFocus: Bool = false
    var contextMenuProvider: (() -> NSMenu?)?
    var onOptionDragStart: ((CGPoint) -> Void)?
    var onOptionDragMove: ((CGPoint) -> Void)?
    var onOptionDragEnd: ((CGPoint) -> Void)?

    override var canBecomeKey: Bool { allowsKeyFocus }
    override var canBecomeMain: Bool { false }

    override func constrainFrameRect(_ frameRect: NSRect, to screen: NSScreen?) -> NSRect {
        frameRect
    }

    override func sendEvent(_ event: NSEvent) {
        if event.type == .rightMouseDown,
           let menu = contextMenuProvider?(),
           let view = contentView,
           view.hitTest(event.locationInWindow) != nil {
            NSMenu.popUpContextMenu(menu, with: event, for: view)
            return
        }

        // Option-drag anywhere on the notch chrome smoothly drags Bib across screen edges & monitors.
        if event.type == .leftMouseDown,
           event.modifierFlags.contains(.option),
           let view = contentView,
           view.hitTest(event.locationInWindow) != nil {
            trackEdgeDrag(startingAt: NSEvent.mouseLocation)
            return
        }

        super.sendEvent(event)
    }

    func trackEdgeDrag(startingAt initialPoint: CGPoint) {
        onOptionDragStart?(initialPoint)
        while let next = nextEvent(matching: [.leftMouseDragged, .leftMouseUp]) {
            switch next.type {
            case .leftMouseDragged:
                onOptionDragMove?(NSEvent.mouseLocation)
            case .leftMouseUp:
                onOptionDragEnd?(NSEvent.mouseLocation)
                return
            default:
                onOptionDragEnd?(NSEvent.mouseLocation)
                return
            }
        }
        onOptionDragEnd?(NSEvent.mouseLocation)
    }
}

/// Manages Bib's ONE unified `codenotch`-based Notch Home:
/// - Hardware notch integration + drag-to-any-screen-edge docking (`top`, `right`, `bottom`, `left`)
/// - Multi-display tracking across `didChangeScreenParametersNotification`
/// - Smooth 60/120fps hover-to-peek, hover tooltip, live voice stage, Plan-Preview Card, and expanded glass chat
/// - Precise click-through hit-testing so transparent stage space never steals clicks
@MainActor
final class NotchDockController {
    private let logger = Logger(subsystem: "dev.plov.app", category: "NotchDock")
    private let state: PlovAppState
    private let webViewBridge: BuddyWebViewBridge
    private let panel: NotchPanel
    private let containerView: CodenotchContainerView
    private let hostingView: CodenotchHostingView<NotchBuddyView>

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
    private var contextMenuTarget: NotchContextMenuTarget?
    private var isStarted: Bool = false

    private let onSubmitChatPrompt: @MainActor (String) -> Void
    private let onApprovePlan: @MainActor () -> Void
    private let onSubmitAdjustedPlan: @MainActor (String) -> Void
    private let onDismissPlan: @MainActor () -> Void
    private let onClearVoiceOrOverlay: @MainActor () -> Void
    private let onSwitchToFloating: @MainActor () -> Void
    private let onPreviewPlanCard: @MainActor () -> Void

    init(
        state: PlovAppState,
        webViewBridge: BuddyWebViewBridge,
        onToggleVoice: @escaping @MainActor () -> Void,
        onTalkMicTapped: @escaping @MainActor () -> Void,
        onToggleSpicyMode: @escaping @MainActor () -> Void,
        onTogglePauseOrStop: @escaping @MainActor () -> Void,
        onAdvanceTeachStep: @escaping @MainActor () -> Void,
        onClearAnnotations: @escaping @MainActor () -> Void,
        onClearVoiceOrOverlay: @escaping @MainActor () -> Void,
        onToggleDemo: @escaping @MainActor () -> Void,
        onOpenFullHUD: @escaping @MainActor () -> Void,
        onSwitchToFloating: @escaping @MainActor () -> Void,
        onSubmitChatPrompt: @escaping @MainActor (String) -> Void,
        onApprovePlan: @escaping @MainActor () -> Void,
        onSubmitAdjustedPlan: @escaping @MainActor (String) -> Void,
        onDismissPlan: @escaping @MainActor () -> Void,
        onPreviewPlanCard: @escaping @MainActor () -> Void = {}
    ) {
        self.state = state
        self.webViewBridge = webViewBridge
        self.onSubmitChatPrompt = onSubmitChatPrompt
        self.onApprovePlan = onApprovePlan
        self.onSubmitAdjustedPlan = onSubmitAdjustedPlan
        self.onDismissPlan = onDismissPlan
        self.onClearVoiceOrOverlay = onClearVoiceOrOverlay
        self.onSwitchToFloating = onSwitchToFloating
        self.onPreviewPlanCard = onPreviewPlanCard

        let stageFrame = state.notchGeometry.panelStageFrame()
        self.panel = NotchPanel(
            contentRect: stageFrame,
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )

        // Sit cleanly above the menu bar so the pitch-black notch welds seamlessly with the bezel.
        panel.level = NSWindow.Level(rawValue: NSWindow.Level.mainMenu.rawValue + 3)
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        panel.hidesOnDeactivate = false
        panel.isReleasedWhenClosed = false
        panel.ignoresMouseEvents = true

        self.containerView = CodenotchContainerView(frame: CGRect(origin: .zero, size: stageFrame.size))
        containerView.autoresizingMask = [.width, .height]

        // Create hosting view with placeholder first, then wire self closures cleanly.
        let placeholderRoot = NotchBuddyView(
            state: state,
            bridge: webViewBridge,
            onExpand: {},
            onCollapse: {},
            onSelectEdge: { _ in },
            onRecentreEdge: {},
            onStartEdgeDrag: {},
            onToggleVoice: onToggleVoice,
            onTalkMicTapped: onTalkMicTapped,
            onToggleSpicyMode: onToggleSpicyMode,
            onTogglePauseOrStop: onTogglePauseOrStop,
            onAdvanceTeachStep: onAdvanceTeachStep,
            onClearAnnotations: onClearAnnotations,
            onClearVoiceOrOverlay: onClearVoiceOrOverlay,
            onToggleDemo: onToggleDemo,
            onOpenFullHUD: onOpenFullHUD,
            onSwitchToFloating: onSwitchToFloating,
            onSubmitChatPrompt: onSubmitChatPrompt,
            onApprovePlan: onApprovePlan,
            onSubmitAdjustedPlan: onSubmitAdjustedPlan,
            onDismissPlan: onDismissPlan
        )
        self.hostingView = CodenotchHostingView(rootView: placeholderRoot)
        hostingView.frame = CGRect(origin: .zero, size: stageFrame.size)
        hostingView.autoresizingMask = [.width, .height]
        containerView.addSubview(hostingView)
        panel.contentView = containerView

        // Wire live callbacks now that `self` is fully initialized.
        hostingView.rootView = NotchBuddyView(
            state: state,
            bridge: webViewBridge,
            onExpand: { [weak self] in self?.expand() },
            onCollapse: { [weak self] in self?.collapse() },
            onSelectEdge: { [weak self] edge in self?.snapToEdge(edge) },
            onRecentreEdge: { [weak self] in self?.recentreOnCurrentEdge() },
            onStartEdgeDrag: { [weak self] in self?.beginInteractiveEdgeDrag() },
            onToggleVoice: onToggleVoice,
            onTalkMicTapped: onTalkMicTapped,
            onToggleSpicyMode: onToggleSpicyMode,
            onTogglePauseOrStop: onTogglePauseOrStop,
            onAdvanceTeachStep: onAdvanceTeachStep,
            onClearAnnotations: onClearAnnotations,
            onClearVoiceOrOverlay: onClearVoiceOrOverlay,
            onToggleDemo: onToggleDemo,
            onOpenFullHUD: onOpenFullHUD,
            onSwitchToFloating: onSwitchToFloating,
            onSubmitChatPrompt: onSubmitChatPrompt,
            onApprovePlan: onApprovePlan,
            onSubmitAdjustedPlan: onSubmitAdjustedPlan,
            onDismissPlan: onDismissPlan
        )

        panel.contextMenuProvider = { [weak self] in
            self?.buildContextMenu()
        }
        panel.onOptionDragStart = { [weak self] point in
            self?.handleEdgeDragStart(at: point)
        }
        panel.onOptionDragMove = { [weak self] point in
            self?.handleEdgeDragMove(to: point)
        }
        panel.onOptionDragEnd = { [weak self] point in
            self?.handleEdgeDragEnd(at: point)
        }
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

    func expand(focusPrompt: Bool = false) {
        guard isStarted else { return }
        hoverExitTask?.cancel()
        hoverExitTask = nil
        if focusPrompt {
            state.shouldFocusNotchChatInput = true
        }
        state.handleNotchEvent(.expand)
        syncInteractivity(cursorLocation: NSEvent.mouseLocation)
        panel.orderFrontRegardless()
        panel.makeKey()
    }

    func showPlanPreviewCard() {
        guard isStarted else { return }
        hoverExitTask?.cancel()
        hoverExitTask = nil
        state.handleNotchEvent(.planPreviewPresented)
        syncInteractivity(cursorLocation: NSEvent.mouseLocation)
        panel.orderFrontRegardless()
        panel.makeKey()
    }

    func collapse() {
        hoverExitTask?.cancel()
        hoverExitTask = nil
        state.shouldFocusNotchChatInput = false
        state.handleNotchEvent(.collapse)
        syncInteractivity(cursorLocation: NSEvent.mouseLocation)
    }

    func toggleExpanded() {
        if state.notchState == .expanded {
            collapse()
        } else {
            expand(focusPrompt: true)
        }
    }

    /// Snaps Bib's notch immediately to any of the four screen edges (`top`, `right`, `bottom`, `left`).
    func snapToEdge(_ edge: NotchEdge, animateFrame: Bool = true) {
        state.selectNotchEdge(edge)
        refreshGeometry(repositionPanel: true, animateFrame: animateFrame)
    }

    /// Re-centers Bib on the currently docked screen edge (offset = 0; locks to hardware notch on top edge).
    func recentreOnCurrentEdge() {
        state.recentreCurrentNotchEdge()
        refreshGeometry(repositionPanel: true, animateFrame: true)
    }

    /// Recomputes notch geometry for the pinned or active screen and repositions the panel stage frame.
    func refreshGeometry(repositionPanel: Bool = true, animateFrame: Bool = false) {
        let metrics = NSScreen.activeNotchMetrics(preferredDisplayID: state.notchDisplayID)
        state.refreshNotchGeometry(from: metrics)

        if repositionPanel {
            let stageFrame = state.notchGeometry.panelStageFrame()
            if panel.frame != stageFrame {
                let shouldAnimate = animateFrame && !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
                if shouldAnimate {
                    NSAnimationContext.runAnimationGroup { context in
                        context.duration = 0.24
                        context.timingFunction = CAMediaTimingFunction(controlPoints: 0.22, 1.0, 0.36, 1.0)
                        panel.animator().setFrame(stageFrame, display: true)
                    }
                } else {
                    panel.setFrame(stageFrame, display: true)
                }
            }
        }
        syncInteractivity(cursorLocation: NSEvent.mouseLocation)
    }

    /// Synchronizes `ignoresMouseEvents`, `CodenotchHostingView.interactiveRects`, and key-focus capability.
    func syncInteractivity(cursorLocation: CGPoint? = nil) {
        guard isStarted, panel.isVisible else {
            panel.ignoresMouseEvents = true
            panel.allowsKeyFocus = false
            hostingView.interactiveRects = []
            return
        }

        let geometry = state.notchGeometry
        let stage = panel.frame
        let pointer = cursorLocation ?? NSEvent.mouseLocation

        let padding: CGFloat = switch state.notchState {
        case .collapsed: 6
        case .peek: 12
        case .planPreview: 10
        case .expanded: 8
        }

        let mainRectGlobal = geometry.interactiveRect(for: state.notchState, insetPadding: padding)
        var localRects: [CGRect] = [
            geometry.panelLocalRect(fromAppKitGlobal: mainRectGlobal, stageFrame: stage)
        ]

        // Include the codenotch hover tooltip bubble in hit-testing when visible in `.peek`.
        let tooltipVisible = state.notchState == .peek
            && state.notchStateMachine.isHovering
            && state.liveNotchStage == .idle
        if tooltipVisible {
            let tipGlobal = geometry.hoverTooltipAppKitRect().insetBy(dx: -8, dy: -8)
            localRects.append(geometry.panelLocalRect(fromAppKitGlobal: tipGlobal, stageFrame: stage))
        }

        hostingView.interactiveRects = localRects

        let cursorInside = mainRectGlobal.contains(pointer)
            || (tooltipVisible && geometry.hoverTooltipAppKitRect().insetBy(dx: -8, dy: -8).contains(pointer))

        // While dragging or when hovering directly on the collapsed notch pill, allow events through to the pill.
        let allowCollapsedHit = state.isDraggingNotch || geometry.interactiveRect(for: .collapsed, insetPadding: 4).contains(pointer)
        panel.ignoresMouseEvents = state.notchStateMachine.shouldIgnoreMouseEvents(
            cursorInInteractiveRect: cursorInside,
            allowCollapsedHit: allowCollapsedHit
        )
        panel.allowsKeyFocus = (state.notchState == .expanded || state.notchState == .planPreview)
    }

    func stop() {
        hide()
        removeObservers()
        panel.close()
    }

    // MARK: - Drag-to-Any-Screen-Edge Docking (codenotch-inspired magnetic snap)

    private func beginInteractiveEdgeDrag() {
        guard isStarted else { return }
        panel.trackEdgeDrag(startingAt: NSEvent.mouseLocation)
    }

    private func handleEdgeDragStart(at screenPoint: CGPoint) {
        hoverExitTask?.cancel()
        hoverExitTask = nil
        state.isDraggingNotch = true
        state.handleNotchEvent(.dragStarted)
        NSCursor.closedHand.push()
        handleEdgeDragMove(to: screenPoint)
    }

    private func handleEdgeDragMove(to screenPoint: CGPoint) {
        let screens = NSScreen.allNotchMetrics()
        guard let snap = NotchEdgeSnapper.snap(
            appKitPoint: screenPoint,
            screens: screens,
            preferredEdge: state.notchEdge,
            edgeHysteresis: 18
        ) else { return }

        state.applyNotchSnap(snap)
        let stageFrame = state.notchGeometry.panelStageFrame()
        if panel.frame != stageFrame {
            panel.setFrame(stageFrame, display: true)
        }
        syncInteractivity(cursorLocation: screenPoint)
    }

    private func handleEdgeDragEnd(at screenPoint: CGPoint) {
        NSCursor.pop()
        let screens = NSScreen.allNotchMetrics()
        if let snap = NotchEdgeSnapper.snap(
            appKitPoint: screenPoint,
            screens: screens,
            preferredEdge: state.notchEdge,
            edgeHysteresis: 12
        ) {
            state.applyNotchSnap(snap)
        }
        state.isDraggingNotch = false
        state.handleNotchEvent(.dragEnded)
        refreshGeometry(repositionPanel: true, animateFrame: true)
        logger.info(
            "Bib notch snapped to edge=\(self.state.notchEdge.rawValue, privacy: .public) offset=\(Int(self.state.notchGeometry.alongOffset), privacy: .public)"
        )
    }

    // MARK: - Context Menu (Right-Click on Notch)

    private func buildContextMenu() -> NSMenu {
        let menu = NSMenu(title: "Bib Notch")

        let expandItem = NSMenuItem(
            title: state.notchState == .expanded ? "Collapse Bib" : "Expand Bib Chat",
            action: #selector(NotchContextMenuTarget.handleToggleExpand),
            keyEquivalent: ""
        )
        let pinItem = NSMenuItem(
            title: "Keep Open",
            action: #selector(NotchContextMenuTarget.handleTogglePin),
            keyEquivalent: ""
        )
        pinItem.state = state.notchStateMachine.isPinned ? .on : .off

        let target = NotchContextMenuTarget(controller: self)
        self.contextMenuTarget = target

        for item in [expandItem, pinItem] {
            item.target = target
            menu.addItem(item)
        }

        menu.addItem(.separator())

        let edgeHeader = NSMenuItem(title: "Dock Edge (or ⌥-Drag)", action: nil, keyEquivalent: "")
        edgeHeader.isEnabled = false
        menu.addItem(edgeHeader)

        for edge in NotchEdge.allCases {
            let item = NSMenuItem(
                title: "Snap to \(edge.title) Edge",
                action: #selector(NotchContextMenuTarget.handleSelectEdge(_:)),
                keyEquivalent: ""
            )
            item.representedObject = edge.rawValue
            item.state = state.notchEdge == edge ? .on : .off
            item.target = target
            menu.addItem(item)
        }

        let recentreItem = NSMenuItem(
            title: "Recentre on Edge",
            action: #selector(NotchContextMenuTarget.handleRecentre),
            keyEquivalent: ""
        )
        recentreItem.target = target
        menu.addItem(recentreItem)

        menu.addItem(.separator())

        let previewPlanItem = NSMenuItem(
            title: "Preview Plan-Preview Card",
            action: #selector(NotchContextMenuTarget.handlePreviewPlanCard),
            keyEquivalent: ""
        )
        previewPlanItem.target = target
        menu.addItem(previewPlanItem)

        let floatingItem = NSMenuItem(
            title: "Switch to Floating Window",
            action: #selector(NotchContextMenuTarget.handleSwitchFloating),
            keyEquivalent: ""
        )
        floatingItem.target = target
        menu.addItem(floatingItem)

        return menu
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
                    // Follow active display only if user hasn't explicitly pinned Bib to a display via drag.
                    if self?.state.notchDisplayID == nil {
                        self?.refreshGeometry(repositionPanel: true)
                    }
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
        for monitor in [
            globalMouseMoveMonitor,
            localMouseMoveMonitor,
            globalMouseDownMonitor,
            localMouseDownMonitor,
            localKeyDownMonitor,
            globalKeyDownMonitor
        ] {
            if let monitor {
                NSEvent.removeMonitor(monitor)
            }
        }
        globalMouseMoveMonitor = nil
        localMouseMoveMonitor = nil
        globalMouseDownMonitor = nil
        localMouseDownMonitor = nil
        localKeyDownMonitor = nil
        globalKeyDownMonitor = nil
    }

    private func handlePointerMoved(to location: CGPoint) {
        guard isStarted, panel.isVisible, !state.isDraggingNotch else { return }
        let geometry = state.notchGeometry

        switch state.notchState {
        case .collapsed:
            if geometry.hoverActivationRect.contains(location) {
                hoverExitTask?.cancel()
                hoverExitTask = nil
                state.handleNotchEvent(.hoverEntered)
            }

        case .peek:
            let peekHitRect = geometry.interactiveRect(for: .peek, insetPadding: 12)
            let tooltipHitRect = geometry.hoverTooltipAppKitRect().insetBy(dx: -10, dy: -10)
            let insidePeek = peekHitRect.contains(location)
                || (state.liveNotchStage == .idle && tooltipHitRect.contains(location))
            if insidePeek {
                hoverExitTask?.cancel()
                hoverExitTask = nil
                if !state.notchStateMachine.isHovering {
                    state.handleNotchEvent(.hoverEntered)
                }
            } else if hoverExitTask == nil {
                // Smooth 260ms grace window so pointer travel to quick buttons or tooltip never flickers.
                hoverExitTask = Task { [weak self] in
                    try? await Task.sleep(for: .milliseconds(260))
                    guard !Task.isCancelled, let self else { return }
                    self.hoverExitTask = nil
                    let latestPointer = NSEvent.mouseLocation
                    let latestRect = self.state.notchGeometry.interactiveRect(for: .peek, insetPadding: 12)
                    let latestTip = self.state.notchGeometry.hoverTooltipAppKitRect().insetBy(dx: -10, dy: -10)
                    let stillInside = latestRect.contains(latestPointer)
                        || (self.state.liveNotchStage == .idle && latestTip.contains(latestPointer))
                    if !stillInside {
                        self.state.handleNotchEvent(.hoverExited)
                        self.syncInteractivity(cursorLocation: latestPointer)
                    }
                }
            }

        case .planPreview, .expanded:
            hoverExitTask?.cancel()
            hoverExitTask = nil
        }

        syncInteractivity(cursorLocation: location)
    }

    private func handleMouseDown(at location: CGPoint) {
        guard isStarted, panel.isVisible, !state.isDraggingNotch else { return }
        let geometry = state.notchGeometry

        switch state.notchState {
        case .collapsed:
            if geometry.hoverActivationRect.contains(location) {
                if state.pendingApproval != nil {
                    showPlanPreviewCard()
                } else {
                    expand(focusPrompt: true)
                }
            }

        case .peek:
            break

        case .planPreview:
            // Do not auto-dismiss a high-risk 2FA confirmation card on accidental outside click.
            if state.planPreviewState.plan?.isHighRisk == true {
                return
            }
            let planRect = geometry.interactiveRect(for: .planPreview, insetPadding: 10)
            if !planRect.contains(location) {
                collapse()
            }

        case .expanded:
            let expandedRect = geometry.interactiveRect(for: .expanded, insetPadding: 8)
            if !expandedRect.contains(location) {
                logger.debug("Collapsing expanded notch on outside click")
                collapse()
            }
        }
    }

    @discardableResult
    private func handleKeyDown(keyCode: UInt16) -> Bool {
        // Escape key (keyCode 53) cancels inline adjust, dismisses plan preview, or collapses expanded chat.
        guard keyCode == 53, isStarted, panel.isVisible else { return false }
        if state.notchState == .planPreview {
            if state.planPreviewState.isAdjusting {
                state.cancelPlanAdjustment()
            } else {
                onDismissPlan()
            }
            return true
        }
        if state.notchState == .expanded {
            collapse()
            return true
        }
        return false
    }

    fileprivate func togglePinFromMenu() {
        state.handleNotchEvent(.togglePin)
        syncInteractivity(cursorLocation: NSEvent.mouseLocation)
    }

    fileprivate func previewPlanCardFromMenu() {
        onPreviewPlanCard()
    }

    fileprivate func switchToFloatingFromMenu() {
        onSwitchToFloating()
    }
}

@MainActor
private final class NotchContextMenuTarget: NSObject {
    weak var controller: NotchDockController?

    init(controller: NotchDockController) {
        self.controller = controller
    }

    @objc func handleToggleExpand() {
        controller?.toggleExpanded()
    }

    @objc func handleTogglePin() {
        controller?.togglePinFromMenu()
    }

    @objc func handleSelectEdge(_ sender: NSMenuItem) {
        guard let raw = sender.representedObject as? String,
              let edge = NotchEdge(rawValue: raw) else { return }
        controller?.snapToEdge(edge)
    }

    @objc func handleRecentre() {
        controller?.recentreOnCurrentEdge()
    }

    @objc func handlePreviewPlanCard() {
        controller?.previewPlanCardFromMenu()
    }

    @objc func handleSwitchFloating() {
        controller?.switchToFloatingFromMenu()
    }
}
