import AppKit
import Observation
import os
import PlovCore
import SwiftUI

/// The glass chat panel the notch opens toward. Built separately; the notch
/// only asks it to show or hide next to itself.
@MainActor
protocol BibChatPanelPresenting: AnyObject {
    /// `notchFrame` is the visible notch/buddy body in AppKit global coordinates; the
    /// panel opens out of it, away from `edge`.
    func presentChatPanel(anchoredTo notchFrame: CGRect, edge: NotchEdge, isWeldedToNotch: Bool)
    func dismissChatPanel()
    var isChatPanelShown: Bool { get }
}

/// Owns Bib's notch window: where it sits (any edge of any display, or joined to
/// the hardware notch), hover folding, click to open, dragging it round the
/// screen, and the plan card's keyboard focus.
///
/// Architecture follows codenotch's `NotchWindowController` by Vinz
/// (https://github.com/vinzdg/codenotch, MIT License). See THIRD_PARTY_NOTICES.md.
@MainActor
final class BibNotchController {
    struct Callbacks {
        var onApprove: @MainActor () -> Void
        var onAdjust: @MainActor () -> Void
        var onDecline: @MainActor () -> Void
        var onClear: @MainActor () -> Void
        var onTalk: @MainActor () -> Void
        var onType: @MainActor () -> Void
        var onToggleVoice: @MainActor () -> Void
        var onOpenSettings: @MainActor () -> Void = {}
        var onToggleSpicyMode: @MainActor () -> Void = {}
        var onToggleCompareMode: @MainActor () -> Void = {}
        var onFoldAnswer: @MainActor () -> Void = {}
        var onExpandAnswer: @MainActor () -> Void = {}
        var onStopSpeaking: @MainActor () -> Void = {}
        var currentBrainMode: @MainActor () -> BibBrainMode = { .offline }
        var currentBrainStatusSummary: @MainActor () -> String = { "Offline (Local 2B/4B)" }
        var onSelectBrainMode: @MainActor (BibBrainMode) -> Void = { _ in }
    }

    private enum DefaultsKey {
        static let edge = "bib.notch.edge"
        static let alongOffset = "bib.notch.alongOffset"
        static let display = "bib.notch.display"
        static let isFloating = "bib.notch.isFloating"
        static let hasFloatingPosition = "bib.notch.hasFloatingPosition"
        static let floatingNormX = "bib.notch.floatingNormX"
        static let floatingNormY = "bib.notch.floatingNormY"
    }

    /// Hover timings from codenotch: open on contact, fold after a pause.
    private static let foldGrace: TimeInterval = 0.45
    private static let hintDelay: TimeInterval = 0.55
    /// Movement before a press becomes a drag rather than a click.
    private static let dragThreshold: CGFloat = 4

    private let logger = Logger(subsystem: "dev.plov.app", category: "BibNotch")
    private let state: PlovAppState
    private let callbacks: Callbacks
    private let defaults: UserDefaults
    let model = BibNotchModel()
    weak var chatPanel: BibChatPanelPresenting?
    /// The proof runner drives hover itself; the real pointer must not undo it.
    var suspendsPointerTracking = false

    private var panel: BibNotchPanel?
    private var hostingView: NotchHostingView<BibNotchView>?
    private var isStarted = false
    private var isContextMenuOpen = false
    private var contextMenuTarget: NotchContextMenuTarget?

    private var alongOffset: CGFloat
    private var displayIdentifier: String?
    private var floatingNormalizedPosition: CGPoint?

    private var monitors: [Any] = []
    private var observers: [(NotificationCenter, NSObjectProtocol)] = []
    private var foldWork: DispatchWorkItem?
    /// Folds a short notch answer ~8 s after BIP stops speaking, unless the pointer rests on it.
    private var answerFoldTask: Task<Void, Never>?
    /// Low-duty below-window desktop luminance sampler active only while glass surfaces are visible.
    private var backdropSampleTask: Task<Void, Never>?
    private var hintWork: DispatchWorkItem?

    // 2D direct-manipulation press, velocity, and spring kinematics.
    private var pressOrigin: CGPoint?
    private var caughtMidFlight = false
    private var dragPushedCursor = false
    private var dragScreen: NSScreen?
    private var pointerHistory: [(point: CGPoint, time: TimeInterval)] = []
    private var kinematics = BipNotchDragKinematics()
    private var displayLink: CADisplayLink?
    private var displayTick: NotchDisplayTick?
    private var lastTickTimestamp: CFTimeInterval?

    init(state: PlovAppState, callbacks: Callbacks, defaults: UserDefaults = .standard) {
        self.state = state
        self.callbacks = callbacks
        self.defaults = defaults
        let savedEdge = defaults.string(forKey: DefaultsKey.edge).flatMap(NotchEdge.init(rawValue:))
        let savedFloating = defaults.bool(forKey: DefaultsKey.isFloating)
        model.edge = savedEdge ?? .top
        model.isFloating = savedFloating
        model.dockBlend = savedFloating ? 0.0 : 1.0
        alongOffset = CGFloat(defaults.double(forKey: DefaultsKey.alongOffset))
        displayIdentifier = defaults.string(forKey: DefaultsKey.display)
        if defaults.bool(forKey: DefaultsKey.hasFloatingPosition) {
            floatingNormalizedPosition = CGPoint(
                x: defaults.double(forKey: DefaultsKey.floatingNormX),
                y: defaults.double(forKey: DefaultsKey.floatingNormY)
            )
        }
        kinematics = BipNotchDragKinematics(
            isDocked: !savedFloating,
            edge: model.edge,
            alongOffset: alongOffset
        )
    }

    var isVisible: Bool { panel?.isVisible ?? false }
    var isFloating: Bool { model.isFloating }

    /// The visible notch or floating buddy body in AppKit global coordinates.
    var bodyFrame: CGRect? {
        guard let panel else { return nil }
        let regions = BibNotchScene.regions(state: state, model: model)
        return NotchLayout.globalRect(regions.body, panelFrame: panel.frame)
    }

    var edge: NotchEdge { model.edge }

    /// Where the panel should hang so the notch or floating buddy flows into it.
    var panelAnchor: (frame: CGRect, edge: NotchEdge, isWelded: Bool)? {
        guard let panel, isStarted else { return nil }
        let regions = BibNotchScene.regions(state: state, model: model)
        var frame = NotchLayout.globalRect(regions.body, panelFrame: panel.frame)
        if model.isFloating {
            let anchorEdge: NotchEdge = model.floatingCardsOpenUpward ? .bottom : .top
            return (frame, anchorEdge, false)
        }
        if model.edge == .top {
            // Join at the menu-bar line (the folded/stage notch bottom), not a taller open deck.
            let band = model.joinedCutout?.height ?? frame.height
            frame = CGRect(x: frame.minX, y: frame.maxY - band, width: frame.width, height: band)
        }
        return (frame, model.edge, model.edge == .top)
    }

    /// Short answers grow out of the notch only when docked on the top edge; elsewhere the panel takes them.
    var hostsAnswers: Bool {
        isStarted && !model.isFloating && model.edge == .top && !model.isDragging && !model.isSpringDrivingMorph
    }

    // MARK: - Lifecycle

    private var didReconcileLaunchPlacement = false

    func show() {
        isStarted = true
        if !didReconcileLaunchPlacement {
            didReconcileLaunchPlacement = true
            reconcileLaunchPlacement()
        }
        if panel == nil { buildPanel() }
        relayout(animated: false)
        installObserversIfNeeded()
        installMonitorsIfNeeded()
        observeState()
        panel?.orderFrontRegardless()
        refreshBackdropSample()
        syncBackdropSamplingLoop()
        syncMouseInteractivity(at: NSEvent.mouseLocation)
    }

    private func reconcileLaunchPlacement() {
        let screens = NSScreen.screens
        guard !screens.isEmpty else { return }
        let identifiers = screens.map(\.bibDisplayIdentifier)
        let screenFrames = screens.map(\.frame)
        let visibleFrames = screens.map(\.visibleFrame)
        let mainIndex = NSScreen.main.flatMap { main in screens.firstIndex(where: { $0 == main }) }
        let resolution = NotchLayout.resolveLaunchPlacement(
            connectedIdentifiers: identifiers,
            screenFrames: screenFrames,
            visibleFrames: visibleFrames,
            mainIndex: mainIndex,
            savedDisplayIdentifier: displayIdentifier,
            savedIsFloating: model.isFloating,
            savedFloatingNormalized: floatingNormalizedPosition,
            savedEdge: model.edge,
            savedAlongOffset: alongOffset,
            bodySize: NotchLayout.floatingBodySize(for: .folded)
        )
        guard resolution.snappedBackToMainNotch else { return }
        logger.info("Saved notch/floating placement invalid or display missing on launch; snapping back to main notch.")
        model.isFloating = false
        model.dockBlend = 1.0
        model.edge = .top
        alongOffset = 0
        floatingNormalizedPosition = nil
        displayIdentifier = screens[resolution.screenIndex].bibDisplayIdentifier
        state.isNotchFloating = false
        kinematics = BipNotchDragKinematics(isDocked: true, edge: .top, alongOffset: 0)
        if state.persistsPreferences {
            defaults.removeObject(forKey: DefaultsKey.hasFloatingPosition)
            defaults.removeObject(forKey: DefaultsKey.floatingNormX)
            defaults.removeObject(forKey: DefaultsKey.floatingNormY)
            persistPlacement()
        }
    }

    func hide() {
        isStarted = false
        cancelHoverWork()
        backdropSampleTask?.cancel()
        backdropSampleTask = nil
        stopFollowing()
        if dragPushedCursor {
            NSCursor.pop()
            dragPushedCursor = false
        }
        removeMonitors()
        model.isDragging = false
        model.isSpringDrivingMorph = false
        model.magneticProximity = 0
        model.squashScale = CGSize(width: 1, height: 1)
        model.tetherExtraDepth = 0
        model.showsHint = false
        state.notchScreenRect = nil
        state.handleNotchEvent(.dockModeDeactivated)
        chatPanel?.dismissChatPanel()
        panel?.allowsKeyFocus = false
        panel?.ignoresMouseEvents = true
        panel?.orderOut(nil)
    }

    func stop() {
        hide()
        removeObservers()
        panel?.close()
        panel = nil
        hostingView = nil
    }

    func expand() {
        guard isStarted else { return }
        cancelHoverWork()
        model.showsHint = false
        // With the glass panel wired in, the notch/buddy opens into it instead of
        // unfolding its own control deck (the panel has the mic, input and mute).
        if let chatPanel, let anchor = panelAnchor {
            chatPanel.presentChatPanel(anchoredTo: anchor.frame, edge: anchor.edge, isWeldedToNotch: anchor.isWelded)
        } else {
            state.handleNotchEvent(.expand)
        }
        updateInteractiveRects()
    }

    func collapse() {
        cancelHoverWork()
        model.showsHint = false
        state.handleNotchEvent(.collapse)
        chatPanel?.dismissChatPanel()
        updateInteractiveRects()
    }

    func toggleExpanded() {
        if let chatPanel, chatPanel.isChatPanelShown {
            chatPanel.dismissChatPanel()
        } else if state.notchState == .expanded {
            collapse()
        } else {
            expand()
        }
    }

    /// Moves the notch to `edge` (from the menu), docking it cleanly on its display.
    func move(to edge: NotchEdge) {
        stopFollowing()
        model.isDragging = false
        model.isSpringDrivingMorph = false
        model.isFloating = false
        model.dockBlend = 1.0
        model.magneticProximity = 0
        model.squashScale = CGSize(width: 1, height: 1)
        model.tetherExtraDepth = 0
        model.edge = edge
        alongOffset = 0
        persistPlacement()
        relayout(animated: false)
    }

    /// Smoothly docks BIP into the top-center notch (or pseudo-notch on non-notch Macs).
    func dockIntoNotch(animated: Bool = true) {
        guard let screen = currentScreen() else { return }
        cancelHoverWork()
        model.showsHint = false
        chatPanel?.dismissChatPanel()
        if state.notchState == .expanded { state.handleNotchEvent(.collapse) }

        let screenCutout = cutout(for: screen)
        let destination = NotchMagneticField.notchHomeCenter(screenFrame: screen.frame, cutout: screenCutout)

        guard animated, isStarted, let panel, panel.isVisible else {
            move(to: .top)
            return
        }

        if let liveBody = bodyFrame {
            let liveCenter = CGPoint(x: liveBody.midX, y: liveBody.midY)
            if !kinematics.isDragging && !kinematics.isSettling {
                kinematics.snap(
                    to: liveCenter,
                    isDocked: !model.isFloating,
                    edge: model.edge,
                    alongOffset: alongOffset
                )
            }
        }
        dragScreen = screen
        model.edge = .top
        alongOffset = 0
        model.isFloating = false
        model.isSpringDrivingMorph = true
        let reduceMotion = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
        kinematics.animateTransition(
            toDocked: true,
            destination: destination,
            edge: .top,
            alongOffset: 0,
            reduceMotion: reduceMotion
        )
        persistPlacement()
        startFollowing()
    }

    /// Smoothly pops BIP out of the notch to live freely on the desktop at `destination`
    /// (or its last remembered floating spot).
    func floatOutsideNotch(at destination: CGPoint? = nil, animated: Bool = true) {
        guard let screen = currentScreen() else { return }
        cancelHoverWork()
        model.showsHint = false
        chatPanel?.dismissChatPanel()
        if state.notchState == .expanded { state.handleNotchEvent(.collapse) }

        let targetCenter: CGPoint = if let destination {
            NotchLayout.clampedFloatingCenter(destination, screenFrame: screen.frame, visibleFrame: screen.visibleFrame)
        } else if let savedNorm = floatingNormalizedPosition {
            NotchLayout.floatingCenter(fromNormalized: savedNorm, screenFrame: screen.frame, visibleFrame: screen.visibleFrame)
        } else {
            NotchLayout.defaultFloatingCenter(screenFrame: screen.frame, visibleFrame: screen.visibleFrame)
        }

        floatingNormalizedPosition = NotchLayout.normalizedFloatingPosition(center: targetCenter, screenFrame: screen.frame)

        guard animated, isStarted, let panel, panel.isVisible else {
            stopFollowing()
            model.isDragging = false
            model.isSpringDrivingMorph = false
            model.isFloating = true
            model.dockBlend = 0.0
            model.magneticProximity = 0
            model.squashScale = CGSize(width: 1, height: 1)
            persistPlacement()
            relayout(animated: false)
            return
        }

        if let liveBody = bodyFrame {
            let liveCenter = CGPoint(x: liveBody.midX, y: liveBody.midY)
            if !kinematics.isDragging && !kinematics.isSettling {
                kinematics.snap(
                    to: liveCenter,
                    isDocked: !model.isFloating,
                    edge: model.edge,
                    alongOffset: alongOffset
                )
            }
        }
        dragScreen = screen
        model.edge = .top
        model.isFloating = true
        model.isSpringDrivingMorph = true
        let reduceMotion = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
        kinematics.animateTransition(
            toDocked: false,
            destination: targetCenter,
            edge: .top,
            alongOffset: 0,
            reduceMotion: reduceMotion
        )
        persistPlacement()
        startFollowing()
    }

    /// Recomputes the display, the hardware notch join and the panel frame.
    func refreshPlacement() {
        relayout(animated: true)
    }

    // MARK: - Panel

    private func buildPanel() {
        let actions = BibNotchActions(
            onApprove: callbacks.onApprove,
            onAdjust: callbacks.onAdjust,
            onDecline: callbacks.onDecline,
            onClear: callbacks.onClear,
            onTalk: callbacks.onTalk,
            onType: callbacks.onType,
            onToggleVoice: callbacks.onToggleVoice,
            onOpenSettings: callbacks.onOpenSettings,
            onOpenChat: { [weak self] in self?.openChat() },
            onCollapse: { [weak self] in self?.collapse() },
            onToggleSpicyMode: callbacks.onToggleSpicyMode,
            onToggleCompareMode: callbacks.onToggleCompareMode,
            onFoldAnswer: callbacks.onFoldAnswer,
            onExpandAnswer: callbacks.onExpandAnswer,
            onStopSpeaking: callbacks.onStopSpeaking
        )
        let frame = CGRect(origin: .zero, size: model.panelSize)
        let panel = BibNotchPanel(contentRect: frame)
        let hosting = NotchHostingView(rootView: BibNotchView(state: state, model: model, actions: actions))
        let container = NotchContainerView(frame: CGRect(origin: .zero, size: frame.size))
        container.autoresizingMask = [.width, .height]
        hosting.frame = container.bounds
        hosting.autoresizingMask = [.width, .height]
        container.addSubview(hosting)
        panel.contentView = container
        panel.ignoresMouseEvents = true

        panel.onBodyPress = { [weak self] local in
            self?.beginPress(atLocal: local) ?? false
        }
        panel.onBodyRightClick = { [weak self] event, local in
            self?.showNotchContextMenu(for: event, atLocal: local) ?? false
        }
        panel.onPressDragged = { [weak self] global in
            self?.pressDragged(to: global)
        }
        panel.onPressReleased = { [weak self] global in
            self?.pressReleased(at: global)
        }

        self.panel = panel
        self.hostingView = hosting
    }

    private func openChat() {
        if let chatPanel, let anchor = panelAnchor {
            if state.notchState == .expanded { state.handleNotchEvent(.collapse) }
            chatPanel.presentChatPanel(anchoredTo: anchor.frame, edge: anchor.edge, isWeldedToNotch: anchor.isWelded)
        } else {
            collapse()
            callbacks.onType()
        }
    }

    // MARK: - Placement

    private func currentScreen() -> NSScreen? {
        let screens = NSScreen.screens
        let identifiers = screens.map(\.bibDisplayIdentifier)
        let mainIndex = NSScreen.main.flatMap { main in screens.firstIndex(where: { $0 == main }) }
        guard let index = NotchLayout.selectScreenIndex(
            identifiers: identifiers,
            preferred: displayIdentifier,
            fallbackIndex: mainIndex
        ) else { return nil }
        return screens[index]
    }

    private func cutout(for screen: NSScreen) -> HardwareCutout? {
        if let hardware = screen.bibHardwareCutout { return hardware }
        return state.simulateNotch ? .simulated : nil
    }

    private func relayout(animated: Bool) {
        let activeMotion = kinematics.isDragging || kinematics.isSettling
        guard let panel, let screen = activeMotion ? (dragScreen ?? currentScreen()) : currentScreen() else { return }
        let screenCutout = cutout(for: screen)
        model.targetCutout = screenCutout
        let menuBar = screen.bibMenuBarHeight
        if model.menuBarDepth != menuBar {
            model.menuBarDepth = menuBar
        }

        if activeMotion || model.isFloating {
            let reduceMotion = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
            let liveCenter: CGPoint
            if activeMotion {
                liveCenter = kinematics.shownCenter
                model.dockBlend = kinematics.dockBlend
                model.magneticProximity = kinematics.isDragging ? kinematics.magneticProximity : 0
                model.squashScale = kinematics.squashScale(reduceMotion: reduceMotion)
                model.tetherExtraDepth = kinematics.tetherExtraDepth
            } else {
                let baseBodySize = NotchLayout.floatingBodySize(for: .folded)
                let baseCenter: CGPoint = if let savedNorm = floatingNormalizedPosition {
                    NotchLayout.floatingCenter(
                        fromNormalized: savedNorm,
                        screenFrame: screen.frame,
                        visibleFrame: screen.visibleFrame,
                        bodySize: baseBodySize
                    )
                } else {
                    NotchLayout.defaultFloatingCenter(
                        screenFrame: screen.frame,
                        visibleFrame: screen.visibleFrame
                    )
                }
                liveCenter = baseCenter
                model.dockBlend = 0
                model.magneticProximity = 0
                model.squashScale = CGSize(width: 1, height: 1)
                model.tetherExtraDepth = 0
                kinematics.snap(to: liveCenter, isDocked: false, edge: .top, alongOffset: 0)
            }

            model.floatingCardsOpenUpward = liveCenter.y < (screen.visibleFrame.minY + screen.visibleFrame.height * 0.36)
            model.floatingScreenRoomLeft = max(0, liveCenter.x - (screen.visibleFrame.minX + 12))
            model.floatingScreenRoomRight = max(0, (screen.visibleFrame.maxX - 12) - liveCenter.x)
            model.buddyGlobalCenter = liveCenter
            let joined: HardwareCutout? = (model.dockBlend > 0.72 && model.edge == .top) ? screenCutout : nil
            if model.joinedCutout != joined {
                model.joinedCutout = joined
            }

            let regions = BibNotchScene.regions(state: state, model: model)
            let pSize = model.panelSize
            let origin = CGPoint(
                x: (liveCenter.x - pSize.width / 2).rounded(),
                y: (liveCenter.y + regions.body.height / 2 + regions.body.minY - pSize.height).rounded()
            )
            let frame = CGRect(origin: origin, size: pSize)
            if panel.frame.size != frame.size {
                panel.setFrame(frame, display: true)
            } else if panel.frame.origin != frame.origin {
                panel.setFrameOrigin(frame.origin)
            }
            publishNotchGeometry()
            updateInteractiveRects()
            return
        }

        model.dockBlend = 1.0
        model.magneticProximity = 0
        model.squashScale = CGSize(width: 1, height: 1)
        model.tetherExtraDepth = 0
        model.floatingCardsOpenUpward = false

        let joins = NotchLayout.joinsCutout(edge: model.edge, alongOffset: alongOffset, cutout: screenCutout)
        let joined = joins ? screenCutout : nil
        if model.joinedCutout != joined {
            if animated {
                withAnimation(NotchMotion.unfold) { model.joinedCutout = joined }
            } else {
                model.joinedCutout = joined
            }
        }
        let placedOffset = joins ? 0 : alongOffset
        let frame = NotchLayout.panelFrame(screen: screen.frame, edge: model.edge, alongOffset: placedOffset)
        if panel.frame != frame {
            panel.setFrame(frame, display: true)
        }
        if let body = bodyFrame {
            let center = CGPoint(x: body.midX, y: body.midY)
            model.buddyGlobalCenter = center
            kinematics.snap(to: center, isDocked: true, edge: model.edge, alongOffset: placedOffset)
        }
        publishNotchGeometry()
        updateInteractiveRects()
    }

    private func publishNotchGeometry() {
        state.notchEdge = model.edge
        let floatingNow = model.isFloating || model.dockBlend < 0.5
        if state.isNotchFloating != floatingNow {
            state.isNotchFloating = floatingNow
        }
        guard isStarted, let panel, let primaryHeight = NSScreen.screens.first?.frame.height else {
            state.notchScreenRect = nil
            state.notchSilhouette = nil
            return
        }
        let regions = BibNotchScene.regions(state: state, model: model)
        let appKitBody = NotchLayout.globalRect(regions.body, panelFrame: panel.frame)
        let cgRect = CGRect(
            x: appKitBody.minX,
            y: primaryHeight - appKitBody.maxY,
            width: appKitBody.width,
            height: appKitBody.height
        )
        if state.notchScreenRect != cgRect {
            state.notchScreenRect = cgRect
        }
        let silhouette = NotchSilhouette(
            edge: model.usesFloatingCanvas ? .top : model.edge,
            flareRadius: regions.morph.flareRadius,
            cornerRadius: regions.morph.farCornerRadius,
            bezelHidden: regions.morph.bezelHidden,
            bezelCornerRadius: regions.morph.bezelCornerRadius
        )
        if state.notchSilhouette != silhouette {
            state.notchSilhouette = silhouette
        }
    }

    func refreshBackdropSample() {
        guard isStarted, let panel, let screen = currentScreen() else { return }
        let sampleW: CGFloat = min(320, screen.frame.width * 0.35)
        let sampleH: CGFloat = min(220, screen.frame.height * 0.25)
        let appKitBody = bodyFrame ?? CGRect(x: screen.frame.midX - 140, y: screen.frame.maxY - 32, width: 280, height: 32)
        let sampleRect: CGRect
        if model.isFloating || model.dockBlend < 0.5 {
            sampleRect = CGRect(
                x: min(max(screen.frame.minX, appKitBody.midX - sampleW / 2), screen.frame.maxX - sampleW),
                y: min(max(screen.frame.minY, appKitBody.midY - sampleH / 2), screen.frame.maxY - sampleH),
                width: sampleW,
                height: sampleH
            )
        } else {
            sampleRect = switch model.edge {
            case .top:
                CGRect(x: appKitBody.midX - sampleW / 2, y: max(screen.frame.minY, appKitBody.minY - sampleH), width: sampleW, height: sampleH)
            case .bottom:
                CGRect(x: appKitBody.midX - sampleW / 2, y: min(screen.frame.maxY - sampleH, appKitBody.maxY), width: sampleW, height: sampleH)
            case .left:
                CGRect(x: appKitBody.maxX, y: appKitBody.midY - sampleH / 2, width: sampleW, height: sampleH)
            case .right:
                CGRect(x: max(screen.frame.minX, appKitBody.minX - sampleW), y: appKitBody.midY - sampleH / 2, width: sampleW, height: sampleH)
            }
        }
        guard let sample = BipBackdropSampler.sampleBelow(
            windowNumber: panel.windowNumber,
            globalAppKitRect: sampleRect
        ) else { return }

        if abs(state.backdropLuminance - sample.luminance) > 0.015 {
            state.backdropLuminance = sample.luminance
        }
        let dr = abs(state.backdropTint.red - sample.tint.red)
            + abs(state.backdropTint.green - sample.tint.green)
            + abs(state.backdropTint.blue - sample.tint.blue)
        if dr > 0.025 {
            state.backdropTint = sample.tint
        }
    }

    private func syncBackdropSamplingLoop() {
        let presentation = BibNotchScene.presentation(state: state, model: model)
        let needsSampling = isStarted && (model.isFloating || presentation != .folded || state.isGlassPanelOpen)
        if !needsSampling {
            backdropSampleTask?.cancel()
            backdropSampleTask = nil
            return
        }
        guard backdropSampleTask == nil else { return }
        refreshBackdropSample()
        backdropSampleTask = Task { @MainActor [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(850))
                guard let self, !Task.isCancelled, self.isStarted else { return }
                let currentPres = BibNotchScene.presentation(state: self.state, model: self.model)
                if !self.model.isFloating && currentPres == .folded && !self.state.isGlassPanelOpen {
                    self.backdropSampleTask = nil
                    return
                }
                self.refreshBackdropSample()
            }
        }
    }

    private func persistPlacement() {
        guard state.persistsPreferences else { return }
        defaults.set(model.edge.rawValue, forKey: DefaultsKey.edge)
        defaults.set(Double(alongOffset), forKey: DefaultsKey.alongOffset)
        defaults.set(model.isFloating, forKey: DefaultsKey.isFloating)
        if let norm = floatingNormalizedPosition {
            defaults.set(true, forKey: DefaultsKey.hasFloatingPosition)
            defaults.set(Double(norm.x), forKey: DefaultsKey.floatingNormX)
            defaults.set(Double(norm.y), forKey: DefaultsKey.floatingNormY)
        }
        if let displayIdentifier {
            defaults.set(displayIdentifier, forKey: DefaultsKey.display)
        }
    }

    // MARK: - Hit regions

    /// Every region that should take the pointer, in panel coordinates.
    private func interactiveRegions() -> [CGRect] {
        let regions = BibNotchScene.regions(state: state, model: model)
        let hotZone: CGFloat = switch regions.presentation {
        case .folded: NotchLayout.foldedHotZone
        case .peek, .stage: 6
        case .open: 2
        }
        var rects = [regions.body.insetBy(dx: -hotZone, dy: -hotZone)]
        if let card = regions.planCard { rects.append(card) }
        if let pill = regions.clearPill { rects.append(pill.insetBy(dx: -4, dy: -4)) }
        if let caption = regions.caption { rects.append(caption) }
        if let permission = regions.permission { rects.append(permission) }
        if let settings = regions.settings { rects.append(settings) }
        return rects
    }

    private func updateInteractiveRects() {
        hostingView?.interactiveRects = interactiveRegions()
        syncMouseInteractivity(at: NSEvent.mouseLocation)
    }

    private func pointerIsOverNotch(_ global: CGPoint) -> Bool {
        guard let panel else { return false }
        return interactiveRegions().contains { local in
            NotchLayout.globalRect(local, panelFrame: panel.frame).contains(global)
        }
    }

    private func syncMouseInteractivity(at global: CGPoint) {
        guard let panel else { return }
        guard isStarted, panel.isVisible else {
            panel.ignoresMouseEvents = true
            return
        }
        let ignores = !(model.isDragging || pointerIsOverNotch(global))
        if panel.ignoresMouseEvents != ignores {
            panel.ignoresMouseEvents = ignores
        }
    }

    // MARK: - Hover

    private func handlePointerMoved(to global: CGPoint) {
        guard isStarted, !suspendsPointerTracking, !isContextMenuOpen, !model.isDragging, let panel, panel.isVisible else { return }
        let over = pointerIsOverNotch(global)
        switch state.notchState {
        case .collapsed:
            if over {
                cancelHoverWork()
                state.handleNotchEvent(.hoverEntered)
                scheduleHint()
            }
        case .peek:
            if over {
                foldWork?.cancel()
                foldWork = nil
                if !state.notchStateMachine.isHovering {
                    state.handleNotchEvent(.hoverEntered)
                }
                if !model.showsHint && hintWork == nil { scheduleHint() }
            } else if foldWork == nil {
                scheduleFold()
            }
        case .expanded:
            break
        }
        syncMouseInteractivity(at: global)
    }

    private func scheduleFold() {
        let work = DispatchWorkItem { [weak self] in
            MainActor.assumeIsolated {
                guard let self else { return }
                self.foldWork = nil
                guard !self.pointerIsOverNotch(NSEvent.mouseLocation) else { return }
                self.hintWork?.cancel()
                self.hintWork = nil
                self.model.showsHint = false
                self.state.handleNotchEvent(.hoverExited)
                self.updateInteractiveRects()
            }
        }
        foldWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + Self.foldGrace, execute: work)
    }

    private func scheduleHint() {
        hintWork?.cancel()
        let work = DispatchWorkItem { [weak self] in
            MainActor.assumeIsolated {
                guard let self else { return }
                self.hintWork = nil
                guard self.state.notchState == .peek,
                      !BibNotchScene.activity(for: self.state).isLive,
                      self.pointerIsOverNotch(NSEvent.mouseLocation)
                else { return }
                self.model.showsHint = true
            }
        }
        hintWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + Self.hintDelay, execute: work)
    }

    private func cancelHoverWork() {
        foldWork?.cancel()
        foldWork = nil
        hintWork?.cancel()
        hintWork = nil
    }

    private func handleGlobalMouseDown(at global: CGPoint) {
        if isStarted, state.isNotchAnswerVisible, !pointerIsOverNotch(global) {
            callbacks.onFoldAnswer()
            return
        }
        guard isStarted, state.notchState == .expanded else { return }
        if !pointerIsOverNotch(global) {
            collapse()
        }
    }

    @discardableResult
    private func handleKeyDown(keyCode: UInt16) -> Bool {
        // Escape folds the open deck; the plan card answers Escape itself.
        guard keyCode == 53, isStarted, state.pendingApproval == nil else { return false }
        if state.isNotchAnswerVisible {
            callbacks.onFoldAnswer()
            return true
        }
        if state.notchState == .expanded {
            collapse()
            return true
        }
        return false
    }

    // MARK: - Press, click and drag

    private func beginPress(atLocal local: CGPoint) -> Bool {
        let regions = BibNotchScene.regions(state: state, model: model)
        let body = regions.body.insetBy(dx: -NotchLayout.foldedHotZone, dy: -NotchLayout.foldedHotZone)
        guard body.contains(local) else { return false }
        if regions.presentation == .open && !isInOpenHeader(local, body: regions.body) {
            // The open deck's buttons take their own clicks.
            return false
        }
        let mouse = NSEvent.mouseLocation
        pressOrigin = mouse
        recordPointerSample(mouse)
        // Catching BIP mid-flight immediately engages direct manipulation with zero threshold lag.
        if kinematics.isSettling {
            caughtMidFlight = true
            beginDrag(at: mouse, pushHandCursor: true)
        } else {
            caughtMidFlight = false
        }
        return true
    }

    /// The strip of the open deck nearest the bezel carries the notch like the
    /// folded tab does, so it can still be dragged while open.
    private func isInOpenHeader(_ local: CGPoint, body: CGRect) -> Bool {
        let band: CGFloat = 26
        if model.isFloating {
            return local.y <= body.minY + band
        }
        switch model.edge {
        case .top: return local.y <= body.minY + band
        case .bottom: return local.y >= body.maxY - band
        case .left: return local.x <= body.minX + band
        case .right: return local.x >= body.maxX - band
        }
    }

    private func pressDragged(to global: CGPoint) {
        guard let origin = pressOrigin else { return }
        recordPointerSample(global)
        if !model.isDragging {
            guard hypot(global.x - origin.x, global.y - origin.y) >= Self.dragThreshold else { return }
            beginDrag(at: origin, pushHandCursor: true)
        }
        drag(to: global)
    }

    private func pressReleased(at global: CGPoint) {
        defer {
            pressOrigin = nil
            caughtMidFlight = false
            pointerHistory.removeAll(keepingCapacity: true)
        }
        recordPointerSample(global)
        if model.isDragging {
            endDrag()
        } else if !caughtMidFlight {
            handleClick()
        }
    }

    private func handleClick() {
        if BibNotchScene.showsPlanCard(state: state, model: model) { return }
        toggleExpanded()
    }

    private func recordPointerSample(_ point: CGPoint) {
        let now = ProcessInfo.processInfo.systemUptime
        pointerHistory.append((point: point, time: now))
        let cutoff = now - 0.10
        while pointerHistory.count > 2, let first = pointerHistory.first, first.time < cutoff {
            pointerHistory.removeFirst()
        }
        if pointerHistory.count > 8 {
            pointerHistory.removeFirst(pointerHistory.count - 8)
        }
    }

    private func currentPointerVelocity() -> CGPoint {
        let now = ProcessInfo.processInfo.systemUptime
        guard pointerHistory.count >= 2,
              let first = pointerHistory.first,
              let last = pointerHistory.last,
              now - last.time < 0.08
        else { return .zero }
        let dt = last.time - first.time
        guard dt > 0.004 else { return .zero }
        return CGPoint(
            x: CGFloat(Double(last.point.x - first.point.x) / dt),
            y: CGFloat(Double(last.point.y - first.point.y) / dt)
        )
    }

    private func beginDrag(at origin: CGPoint, pushHandCursor: Bool) {
        guard let screen = dragScreen ?? currentScreen() else { return }
        cancelHoverWork()
        model.showsHint = false
        chatPanel?.dismissChatPanel()
        if state.notchState == .expanded { state.handleNotchEvent(.collapse) }

        let liveBody = bodyFrame
        let fallbackCenter = NotchMagneticField.notchHomeCenter(screenFrame: screen.frame, cutout: cutout(for: screen))
        let liveCenter = liveBody.map { CGPoint(x: $0.midX, y: $0.midY) } ?? fallbackCenter

        dragScreen = screen
        kinematics.beginDrag(
            pointer: origin,
            liveCenter: liveCenter,
            liveDockBlend: model.dockBlend,
            currentlyDocked: !model.isFloating,
            edge: model.edge,
            alongOffset: model.joinedCutout != nil ? 0 : alongOffset
        )
        model.isDragging = true
        model.isSpringDrivingMorph = true
        if pushHandCursor && !dragPushedCursor {
            NSCursor.closedHand.push()
            dragPushedCursor = true
        }
        relayout(animated: false)
        startFollowing()
    }

    private func drag(to global: CGPoint) {
        guard let current = dragScreen ?? currentScreen() else { return }
        let screen = NSScreen.screens.first { $0.frame.contains(global) } ?? current
        if screen != current {
            dragScreen = screen
            displayIdentifier = screen.bibDisplayIdentifier
        }
        let reduceMotion = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
        kinematics.updateDrag(
            pointer: global,
            screenFrame: screen.frame,
            visibleFrame: screen.visibleFrame,
            cutout: cutout(for: screen),
            reduceMotion: reduceMotion
        )
        if model.edge != kinematics.dockedEdge {
            model.edge = kinematics.dockedEdge
        }
    }

    private func endDrag() {
        guard let screen = dragScreen ?? currentScreen() else {
            finishSpringSettle()
            return
        }
        if dragPushedCursor {
            NSCursor.pop()
            dragPushedCursor = false
        }
        model.isDragging = false
        let reduceMotion = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
        let releaseVel = currentPointerVelocity()
        let docks = kinematics.endDrag(
            releaseVelocity: releaseVel,
            screenFrame: screen.frame,
            visibleFrame: screen.visibleFrame,
            cutout: cutout(for: screen),
            reduceMotion: reduceMotion
        )
        model.isFloating = !docks
        if docks {
            model.edge = kinematics.dockedEdge
            alongOffset = kinematics.dockedAlongOffset
        } else {
            floatingNormalizedPosition = NotchLayout.normalizedFloatingPosition(
                center: kinematics.targetCenter,
                screenFrame: screen.frame
            )
        }
        displayIdentifier = screen.bibDisplayIdentifier
        persistPlacement()
        if displayLink == nil {
            startFollowing()
        }
        if displayLink == nil {
            finishSpringSettle()
        }
    }

    private func finishSpringSettle() {
        stopFollowing()
        if dragPushedCursor {
            NSCursor.pop()
            dragPushedCursor = false
        }
        let settledDocked = kinematics.willDockOnSettle
        model.isFloating = !settledDocked
        model.isDragging = false
        model.isSpringDrivingMorph = false
        model.magneticProximity = 0
        model.squashScale = CGSize(width: 1, height: 1)
        model.tetherExtraDepth = 0

        if let screen = dragScreen ?? currentScreen() {
            displayIdentifier = screen.bibDisplayIdentifier
            if settledDocked {
                model.edge = kinematics.dockedEdge
                alongOffset = kinematics.dockedAlongOffset
                model.dockBlend = 1.0
            } else {
                model.dockBlend = 0.0
                floatingNormalizedPosition = NotchLayout.normalizedFloatingPosition(
                    center: kinematics.targetCenter,
                    screenFrame: screen.frame
                )
            }
        }
        dragScreen = nil
        state.handleNotchEvent(.hoverExited)
        persistPlacement()
        relayout(animated: false)
        refreshBackdropSample()
        syncBackdropSamplingLoop()
        handlePointerMoved(to: NSEvent.mouseLocation)
        if settledDocked {
            logger.info("BIP docked on \(self.model.edge.rawValue, privacy: .public) edge, offset \(Double(self.alongOffset), privacy: .public)")
        } else {
            logger.info("BIP placed freely at (\(Double(self.kinematics.shownCenter.x), privacy: .public), \(Double(self.kinematics.shownCenter.y), privacy: .public))")
        }
    }

    // MARK: - Live verification drag hooks

    func beginInteractiveDragSimulation(at globalPoint: CGPoint) {
        pressOrigin = globalPoint
        pointerHistory.removeAll(keepingCapacity: true)
        recordPointerSample(globalPoint)
        beginDrag(at: globalPoint, pushHandCursor: false)
    }

    func updateInteractiveDragSimulation(to globalPoint: CGPoint) {
        recordPointerSample(globalPoint)
        drag(to: globalPoint)
    }

    func endInteractiveDragSimulation(at globalPoint: CGPoint) {
        recordPointerSample(globalPoint)
        pressOrigin = nil
        endDrag()
        pointerHistory.removeAll(keepingCapacity: true)
    }

    // MARK: - Following the hand

    private func startFollowing() {
        guard displayLink == nil, let screen = dragScreen ?? currentScreen() else { return }
        let tick = NotchDisplayTick { [weak self] link in
            MainActor.assumeIsolated { self?.follow(link) }
        }
        let link = screen.displayLink(target: tick, selector: #selector(NotchDisplayTick.tick(_:)))
        // Common modes: the press-tracking loop holds the run loop in event tracking.
        link.add(to: .main, forMode: .common)
        displayLink = link
        displayTick = tick
        lastTickTimestamp = nil
    }

    private func stopFollowing() {
        displayLink?.invalidate()
        displayLink = nil
        displayTick = nil
        lastTickTimestamp = nil
    }

    private func follow(_ link: CADisplayLink) {
        let previous = lastTickTimestamp ?? (link.timestamp - link.duration)
        let elapsed = CGFloat(min(max(link.timestamp - previous, 1.0 / 240.0), 1.0 / 30.0))
        lastTickTimestamp = link.timestamp
        let reduceMotion = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
        let settled = kinematics.step(dt: elapsed, reduceMotion: reduceMotion)
        relayout(animated: false)
        if settled {
            finishSpringSettle()
        }
    }

    // MARK: - State observation

    /// Re-runs placement whenever anything the notch draws changes, so hit
    /// regions, key focus and the window always match the picture.
    private func observeState() {
        guard isStarted else { return }
        withObservationTracking {
            _ = BibNotchScene.regions(state: state, model: model)
            _ = state.pendingApproval
            _ = state.isGlassPanelOpen
            _ = state.isNotchAnswerVisible
            _ = state.simulateNotch
            _ = state.panelSession.isExpanded
            _ = state.panelSession.hasTurns
            _ = state.panelSession.isAwaitingAnswer
            _ = state.isVoiceListening
        } onChange: { [weak self] in
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard let self, self.isStarted else { return }
                    self.stateDidChange()
                    self.observeState()
                }
            }
        }
    }

    private func stateDidChange() {
        guard let panel else { return }
        syncAnswerAutoFold()
        syncBackdropSamplingLoop()
        if !model.isDragging && !model.isSpringDrivingMorph {
            relayout(animated: true)
            // Cards appearing or leaving under a still pointer send no mouse
            // events, so hover is re-read here (codenotch polls for the same reason).
            handlePointerMoved(to: NSEvent.mouseLocation)
        }
        let wantsKey = BibNotchScene.showsPlanCard(state: state, model: model)
        if wantsKey != panel.allowsKeyFocus {
            panel.allowsKeyFocus = wantsKey
            if wantsKey {
                cancelHoverWork()
                model.showsHint = false
                panel.orderFrontRegardless()
                panel.makeKey()
            } else if panel.isKeyWindow {
                panel.resignKey()
            }
        }
    }

    /// Starts or stops the answer's fold timer. Idle time only counts while BIP is silent,
    /// the text has finished arriving and the pointer is elsewhere.
    private func syncAnswerAutoFold() {
        let showing = BibNotchScene.notchAnswer(state: state, model: model) != nil
        if !showing {
            answerFoldTask?.cancel()
            answerFoldTask = nil
            return
        }
        guard answerFoldTask == nil else { return }
        answerFoldTask = Task { @MainActor [weak self] in
            var idle: TimeInterval = 0
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(500))
                guard let self, !Task.isCancelled else { return }
                guard BibNotchScene.notchAnswer(state: self.state, model: self.model) != nil else {
                    self.answerFoldTask = nil
                    return
                }
                let busy = self.state.isVoiceSpeaking
                    || self.state.panelSession.isStreamingBibTurn
                    || self.pointerIsOverNotch(NSEvent.mouseLocation)
                idle = busy ? 0 : idle + 0.5
                if idle >= 8 {
                    self.answerFoldTask = nil
                    self.callbacks.onFoldAnswer()
                    return
                }
            }
        }
    }

    // MARK: - Observers and monitors

    private func installObserversIfNeeded() {
        guard observers.isEmpty else { return }
        let center = NotificationCenter.default
        let workspace = NSWorkspace.shared.notificationCenter
        observers.append((center, center.addObserver(
            forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated { self?.relayout(animated: false) }
        }))
        observers.append((workspace, workspace.addObserver(
            forName: NSWorkspace.activeSpaceDidChangeNotification, object: nil, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self, self.isStarted else { return }
                self.panel?.orderFrontRegardless()
                self.refreshBackdropSample()
            }
        }))
    }

    private func removeObservers() {
        for (center, token) in observers {
            center.removeObserver(token)
        }
        observers.removeAll()
    }

    private func installMonitorsIfNeeded() {
        guard monitors.isEmpty else { return }
        let moved: NSEvent.EventTypeMask = [.mouseMoved]
        if let global = NSEvent.addGlobalMonitorForEvents(matching: moved, handler: { [weak self] _ in
            MainActor.assumeIsolated { self?.handlePointerMoved(to: NSEvent.mouseLocation) }
        }) {
            monitors.append(global)
        }
        if let local = NSEvent.addLocalMonitorForEvents(matching: moved, handler: { [weak self] event in
            MainActor.assumeIsolated { self?.handlePointerMoved(to: NSEvent.mouseLocation) }
            return event
        }) {
            monitors.append(local)
        }
        if let press = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown], handler: { [weak self] _ in
            MainActor.assumeIsolated { self?.handleGlobalMouseDown(at: NSEvent.mouseLocation) }
        }) {
            monitors.append(press)
        }
        if let keys = NSEvent.addLocalMonitorForEvents(matching: .keyDown, handler: { [weak self] event in
            let consumed = MainActor.assumeIsolated { self?.handleKeyDown(keyCode: event.keyCode) ?? false }
            return consumed ? nil : event
        }) {
            monitors.append(keys)
        }
        if let keys = NSEvent.addGlobalMonitorForEvents(matching: .keyDown, handler: { [weak self] event in
            let keyCode = event.keyCode
            MainActor.assumeIsolated { _ = self?.handleKeyDown(keyCode: keyCode) }
        }) {
            monitors.append(keys)
        }
    }

    private func removeMonitors() {
        for monitor in monitors {
            NSEvent.removeMonitor(monitor)
        }
        monitors.removeAll()
    }

    // MARK: - Snapshots

    /// Renders the notch panel over the matching crop of the desktop picture
    /// and writes it as a PNG. Used for proof screenshots without needing the
    /// Screen Recording permission.
    /// Wallpaper drawn behind snapshots; nil uses the screen's desktop picture.
    var snapshotWallpaperURL: URL?

    @discardableResult
    func writeSnapshot(to url: URL) -> Bool {
        guard let panel, let screen = dragScreen ?? currentScreen() else { return false }
        let size = panel.frame.size
        // SwiftUI's own renderer keeps the transparent stage transparent;
        // `cacheDisplay` on the hosting view flattens it to black.
        let renderer = ImageRenderer(
            content: BibNotchView(state: state, model: model, actions: snapshotActions)
                .environment(\.notchRendersSettled, true)
        )
        renderer.scale = 2
        renderer.isOpaque = false
        guard let notchImage = renderer.cgImage else { return false }

        let pixelWidth = Int(size.width * 2)
        let pixelHeight = Int(size.height * 2)
        guard let context = CGContext(
            data: nil,
            width: pixelWidth,
            height: pixelHeight,
            bitsPerComponent: 8,
            bytesPerRow: 0,
            space: CGColorSpace(name: CGColorSpace.sRGB)!,
            bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
        ) else { return false }
        context.scaleBy(x: 2, y: 2)

        if let wallpaperURL = snapshotWallpaperURL ?? NSWorkspace.shared.desktopImageURL(for: screen),
           let source = CGImageSourceCreateWithURL(wallpaperURL as CFURL, nil),
           let wallpaper = CGImageSourceCreateImageAtIndex(source, 0, nil) {
            // Aspect-fill the wallpaper to the screen, then keep the panel's crop.
            let screenSize = screen.frame.size
            let imageSize = CGSize(width: wallpaper.width, height: wallpaper.height)
            let fill = max(screenSize.width / imageSize.width, screenSize.height / imageSize.height)
            let drawn = CGSize(width: imageSize.width * fill, height: imageSize.height * fill)
            let origin = CGPoint(
                x: (screenSize.width - drawn.width) / 2 - (panel.frame.minX - screen.frame.minX),
                y: (screenSize.height - drawn.height) / 2 - (panel.frame.minY - screen.frame.minY)
            )
            context.draw(wallpaper, in: CGRect(origin: origin, size: drawn))
        } else {
            context.setFillColor(CGColor(srgbRed: 0.20, green: 0.27, blue: 0.38, alpha: 1))
            context.fill(CGRect(origin: .zero, size: size))
        }
        context.draw(notchImage, in: CGRect(origin: .zero, size: size))

        guard let composed = context.makeImage() else { return false }
        let bitmap = NSBitmapImageRep(cgImage: composed)
        guard let png = bitmap.representation(using: .png, properties: [:]) else { return false }
        do {
            try png.write(to: url)
            return true
        } catch {
            logger.error("Snapshot failed: \(error.localizedDescription, privacy: .public)")
            return false
        }
    }

    /// Debug: what the live hosting view actually draws (opaque, no wallpaper).
    func writeWindowCapture(to url: URL) {
        guard let hosting = hostingView,
              let rep = hosting.bitmapImageRepForCachingDisplay(in: hosting.bounds) else { return }
        hosting.cacheDisplay(in: hosting.bounds, to: rep)
        try? rep.representation(using: .png, properties: [:])?.write(to: url)
    }

    private var snapshotActions: BibNotchActions {
        BibNotchActions(
            onApprove: {}, onAdjust: {}, onDecline: {}, onClear: {},
            onTalk: {}, onType: {}, onToggleVoice: {}, onOpenSettings: {}, onOpenChat: {}, onCollapse: {}
        )
    }

    // MARK: - Right-Click Context Menu (Top-Level Brain Picker + Quick Actions)

    /// Builds the native right-click menu for the notch/buddy body with the three Brain options.
    func buildNotchContextMenu() -> NSMenu {
        let target = NotchContextMenuTarget(
            onSelectBrainMode: { [weak self] mode in
                self?.callbacks.onSelectBrainMode(mode)
            },
            onOpenSettings: { [weak self] in
                self?.callbacks.onOpenSettings()
            },
            onAsk: { [weak self] in
                self?.openChat()
            },
            onToggleVoice: { [weak self] in
                self?.callbacks.onToggleVoice()
            },
            onToggleSpicy: { [weak self] in
                self?.callbacks.onToggleSpicyMode()
            },
            onToggleFloat: { [weak self] in
                guard let self else { return }
                if self.model.isFloating {
                    self.dockIntoNotch(animated: true)
                } else {
                    self.floatOutsideNotch(animated: true)
                }
            }
        )
        self.contextMenuTarget = target

        let menu = NSMenu(title: "BIP")
        menu.autoenablesItems = false

        let activeBrain = callbacks.currentBrainMode()
        let header = NSMenuItem(title: "Brain · \(callbacks.currentBrainStatusSummary())", action: nil, keyEquivalent: "")
        header.isEnabled = false
        menu.addItem(header)

        for mode in BibBrainMode.allCases {
            let item = NSMenuItem(
                title: mode.menuTitle,
                action: #selector(NotchContextMenuTarget.selectBrain(_:)),
                keyEquivalent: ""
            )
            item.target = target
            item.representedObject = mode.rawValue
            item.state = (mode == activeBrain) ? .on : .off
            menu.addItem(item)
        }

        menu.addItem(.separator())

        let settingsItem = NSMenuItem(
            title: "Open Settings…",
            action: #selector(NotchContextMenuTarget.openSettings),
            keyEquivalent: ""
        )
        settingsItem.target = target
        menu.addItem(settingsItem)

        let askItem = NSMenuItem(
            title: "Ask BIP",
            action: #selector(NotchContextMenuTarget.askBip),
            keyEquivalent: ""
        )
        askItem.target = target
        menu.addItem(askItem)

        let voiceItem = NSMenuItem(
            title: "Voice Output",
            action: #selector(NotchContextMenuTarget.toggleVoice),
            keyEquivalent: ""
        )
        voiceItem.target = target
        voiceItem.state = state.isVoiceEnabled ? .on : .off
        menu.addItem(voiceItem)

        let spicyItem = NSMenuItem(
            title: "Spicy Mode",
            action: #selector(NotchContextMenuTarget.toggleSpicy),
            keyEquivalent: ""
        )
        spicyItem.target = target
        spicyItem.state = state.isSpicyMode ? .on : .off
        menu.addItem(spicyItem)

        menu.addItem(.separator())

        let placementItem = NSMenuItem(
            title: model.isFloating ? "Dock in Notch" : "Float Outside Notch",
            action: #selector(NotchContextMenuTarget.toggleFloat),
            keyEquivalent: ""
        )
        placementItem.target = target
        menu.addItem(placementItem)

        return menu
    }

    private func showNotchContextMenu(for event: NSEvent, atLocal local: CGPoint) -> Bool {
        guard isStarted, let hostingView else { return false }
        let regions = BibNotchScene.regions(state: state, model: model)
        let hitBody = regions.body.insetBy(dx: -NotchLayout.foldedHotZone, dy: -NotchLayout.foldedHotZone).contains(local)
        guard hitBody else { return false }

        cancelHoverWork()
        model.showsHint = false
        let menu = buildNotchContextMenu()
        isContextMenuOpen = true
        NSMenu.popUpContextMenu(menu, with: event, for: hostingView)
        isContextMenuOpen = false
        syncMouseInteractivity(at: NSEvent.mouseLocation)
        return true
    }
}

@MainActor
private final class NotchContextMenuTarget: NSObject {
    let onSelectBrainMode: @MainActor (BibBrainMode) -> Void
    let onOpenSettings: @MainActor () -> Void
    let onAsk: @MainActor () -> Void
    let onToggleVoice: @MainActor () -> Void
    let onToggleSpicy: @MainActor () -> Void
    let onToggleFloat: @MainActor () -> Void

    init(
        onSelectBrainMode: @escaping @MainActor (BibBrainMode) -> Void,
        onOpenSettings: @escaping @MainActor () -> Void,
        onAsk: @escaping @MainActor () -> Void,
        onToggleVoice: @escaping @MainActor () -> Void,
        onToggleSpicy: @escaping @MainActor () -> Void,
        onToggleFloat: @escaping @MainActor () -> Void
    ) {
        self.onSelectBrainMode = onSelectBrainMode
        self.onOpenSettings = onOpenSettings
        self.onAsk = onAsk
        self.onToggleVoice = onToggleVoice
        self.onToggleSpicy = onToggleSpicy
        self.onToggleFloat = onToggleFloat
    }

    @objc func selectBrain(_ sender: NSMenuItem) {
        guard let raw = sender.representedObject as? String,
              let mode = BibBrainMode(rawValue: raw) else { return }
        onSelectBrainMode(mode)
    }

    @objc func openSettings() { onOpenSettings() }
    @objc func askBip() { onAsk() }
    @objc func toggleVoice() { onToggleVoice() }
    @objc func toggleSpicy() { onToggleSpicy() }
    @objc func toggleFloat() { onToggleFloat() }
}

extension NSScreen {
    /// Survives display reconfiguration and restarts, so a saved choice still
    /// names the same physical monitor.
    var bibDisplayIdentifier: String? {
        let key = NSDeviceDescriptionKey("NSScreenNumber")
        guard let number = deviceDescription[key] as? NSNumber,
              let unmanaged = CGDisplayCreateUUIDFromDisplayID(number.uint32Value)
        else { return nil }
        let uuid = unmanaged.takeRetainedValue()
        return CFUUIDCreateString(nil, uuid) as String
    }

    /// The menu bar's height on this display, or `0` while it is auto-hidden. On notch Macs
    /// this equals the camera housing's height.
    var bibMenuBarHeight: CGFloat {
        max(0, frame.maxY - visibleFrame.maxY)
    }

    var bibHardwareCutout: HardwareCutout? {
        HardwareCutout.measure(
            screenWidth: frame.width,
            safeAreaTop: safeAreaInsets.top,
            auxiliaryLeft: auxiliaryTopLeftArea,
            auxiliaryRight: auxiliaryTopRightArea
        )
    }

    @MainActor
    static var hasAnyHardwareNotch: Bool {
        screens.contains { $0.bibHardwareCutout != nil }
    }
}
