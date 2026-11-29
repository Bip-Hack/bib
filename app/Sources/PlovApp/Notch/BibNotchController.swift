import AppKit
import Observation
import os
import PlovCore
import SwiftUI

/// The glass chat panel the notch opens toward. Built separately; the notch
/// only asks it to show or hide next to itself.
@MainActor
protocol BibChatPanelPresenting: AnyObject {
    /// `notchFrame` is the visible notch body in AppKit global coordinates; the
    /// panel opens out of it, away from `edge`.
    func presentChatPanel(anchoredTo notchFrame: CGRect, edge: NotchEdge)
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
    }

    private enum DefaultsKey {
        static let edge = "bib.notch.edge"
        static let alongOffset = "bib.notch.alongOffset"
        static let display = "bib.notch.display"
    }

    /// Hover timings from codenotch: open on contact, fold after a pause.
    private static let foldGrace: TimeInterval = 0.45
    private static let hintDelay: TimeInterval = 0.55
    /// Movement before a press becomes a drag rather than a click.
    private static let dragThreshold: CGFloat = 4
    /// The notch follows the hand on a spring, brisk while held and a little
    /// gentler as it settles after release (codenotch's follow constants).
    private static let followResponse: CGFloat = 0.2
    private static let followDamping: CGFloat = 0.84
    private static let settleResponse: CGFloat = 0.3
    private static let settleDamping: CGFloat = 0.74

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

    private var alongOffset: CGFloat
    private var displayIdentifier: String?

    private var monitors: [Any] = []
    private var observers: [(NotificationCenter, NSObjectProtocol)] = []
    private var foldWork: DispatchWorkItem?
    /// Folds a short notch answer ~8 s after BIP stops speaking, unless the pointer rests on it.
    private var answerFoldTask: Task<Void, Never>?
    /// Low-duty below-window desktop luminance sampler active only while glass surfaces are visible.
    private var backdropSampleTask: Task<Void, Never>?
    private var hintWork: DispatchWorkItem?

    // Press and drag tracking.
    private var pressOrigin: CGPoint?
    private var dragScreen: NSScreen?
    private var grip: CGFloat = 0
    private var dragTarget: CGFloat = 0
    private var dragShown: CGFloat = 0
    private var dragVelocity: CGFloat = 0
    private var isSettling = false
    private var displayLink: CADisplayLink?
    private var displayTick: NotchDisplayTick?
    private var lastTickTimestamp: CFTimeInterval?

    init(state: PlovAppState, callbacks: Callbacks, defaults: UserDefaults = .standard) {
        self.state = state
        self.callbacks = callbacks
        self.defaults = defaults
        let savedEdge = defaults.string(forKey: DefaultsKey.edge).flatMap(NotchEdge.init(rawValue:))
        model.edge = savedEdge ?? .top
        alongOffset = CGFloat(defaults.double(forKey: DefaultsKey.alongOffset))
        displayIdentifier = defaults.string(forKey: DefaultsKey.display)
    }

    var isVisible: Bool { panel?.isVisible ?? false }

    /// The visible notch body in AppKit global coordinates.
    var bodyFrame: CGRect? {
        guard let panel else { return nil }
        let regions = BibNotchScene.regions(state: state, model: model)
        return NotchLayout.globalRect(regions.body, panelFrame: panel.frame)
    }

    var edge: NotchEdge { model.edge }

    /// Where the panel should hang so the notch flows into it: the notch's band at the top
    /// edge (the panel joins its bottom), or the body itself on the other edges.
    var panelAnchor: (frame: CGRect, edge: NotchEdge)? {
        guard let panel, isStarted else { return nil }
        let regions = BibNotchScene.regions(state: state, model: model)
        var frame = NotchLayout.globalRect(regions.body, panelFrame: panel.frame)
        if model.edge == .top {
            // Join at the menu-bar line (the folded/stage notch bottom), not a taller open deck.
            let band = model.joinedCutout?.height ?? frame.height
            frame = CGRect(x: frame.minX, y: frame.maxY - band, width: frame.width, height: band)
        }
        return (frame, model.edge)
    }

    /// Short answers grow out of the notch only on the top edge; elsewhere the panel takes them.
    var hostsAnswers: Bool { isStarted && model.edge == .top && !model.isDragging }

    // MARK: - Lifecycle

    func show() {
        isStarted = true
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

    func hide() {
        isStarted = false
        cancelHoverWork()
        backdropSampleTask?.cancel()
        backdropSampleTask = nil
        stopFollowing()
        removeMonitors()
        model.isDragging = false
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
        // With the glass panel wired in, the notch opens into it instead of
        // unfolding its own control deck (the panel has the mic, input and mute).
        if let chatPanel, let body = bodyFrame {
            chatPanel.presentChatPanel(anchoredTo: body, edge: model.edge)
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

    /// Moves the notch to `edge` (from the menu), keeping its display.
    func move(to edge: NotchEdge) {
        guard edge != model.edge else { return }
        model.edge = edge
        alongOffset = 0
        persistPlacement()
        relayout(animated: false)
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
        if let chatPanel, let body = bodyFrame {
            if state.notchState == .expanded { state.handleNotchEvent(.collapse) }
            chatPanel.presentChatPanel(anchoredTo: body, edge: model.edge)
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
        guard let panel, let screen = model.isDragging ? (dragScreen ?? currentScreen()) : currentScreen() else { return }
        let cutout = cutout(for: screen)
        let offset = model.isDragging ? dragShown : alongOffset
        let joins = NotchLayout.joinsCutout(edge: model.edge, alongOffset: offset, cutout: cutout)
        let joined = joins ? cutout : nil
        if model.joinedCutout != joined {
            if animated {
                withAnimation(NotchMotion.unfold) { model.joinedCutout = joined }
            } else {
                model.joinedCutout = joined
            }
        }
        let placedOffset = joins && !model.isDragging ? 0 : offset
        let frame = NotchLayout.panelFrame(screen: screen.frame, edge: model.edge, alongOffset: placedOffset)
        if panel.frame != frame {
            panel.setFrame(frame, display: true)
        }
        publishNotchGeometry()
        updateInteractiveRects()
    }

    private func publishNotchGeometry() {
        state.notchEdge = model.edge
        guard isStarted, let appKitBody = bodyFrame, let primaryHeight = NSScreen.screens.first?.frame.height else {
            state.notchScreenRect = nil
            return
        }
        let cgRect = CGRect(
            x: appKitBody.minX,
            y: primaryHeight - appKitBody.maxY,
            width: appKitBody.width,
            height: appKitBody.height
        )
        if state.notchScreenRect != cgRect {
            state.notchScreenRect = cgRect
        }
    }

    func refreshBackdropSample() {
        guard isStarted, let panel, let screen = currentScreen() else { return }
        let sampleW: CGFloat = min(320, screen.frame.width * 0.35)
        let sampleH: CGFloat = min(220, screen.frame.height * 0.25)
        let appKitBody = bodyFrame ?? CGRect(x: screen.frame.midX - 140, y: screen.frame.maxY - 32, width: 280, height: 32)
        let sampleRect: CGRect = switch model.edge {
        case .top:
            CGRect(x: appKitBody.midX - sampleW / 2, y: max(screen.frame.minY, appKitBody.minY - sampleH), width: sampleW, height: sampleH)
        case .bottom:
            CGRect(x: appKitBody.midX - sampleW / 2, y: min(screen.frame.maxY - sampleH, appKitBody.maxY), width: sampleW, height: sampleH)
        case .left:
            CGRect(x: appKitBody.maxX, y: appKitBody.midY - sampleH / 2, width: sampleW, height: sampleH)
        case .right:
            CGRect(x: max(screen.frame.minX, appKitBody.minX - sampleW), y: appKitBody.midY - sampleH / 2, width: sampleW, height: sampleH)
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
        let needsSampling = isStarted && (presentation != .folded || state.isGlassPanelOpen)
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
                if currentPres == .folded && !self.state.isGlassPanelOpen {
                    self.backdropSampleTask = nil
                    return
                }
                self.refreshBackdropSample()
            }
        }
    }

    private func persistPlacement() {
        defaults.set(model.edge.rawValue, forKey: DefaultsKey.edge)
        defaults.set(Double(alongOffset), forKey: DefaultsKey.alongOffset)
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
        guard isStarted, !suspendsPointerTracking, !model.isDragging, let panel, panel.isVisible else { return }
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
        pressOrigin = NSEvent.mouseLocation
        return true
    }

    /// The strip of the open deck nearest the bezel carries the notch like the
    /// folded tab does, so it can still be dragged while open.
    private func isInOpenHeader(_ local: CGPoint, body: CGRect) -> Bool {
        let band: CGFloat = 26
        switch model.edge {
        case .top: return local.y <= body.minY + band
        case .bottom: return local.y >= body.maxY - band
        case .left: return local.x <= body.minX + band
        case .right: return local.x >= body.maxX - band
        }
    }

    private func pressDragged(to global: CGPoint) {
        guard let origin = pressOrigin else { return }
        if !model.isDragging {
            guard hypot(global.x - origin.x, global.y - origin.y) >= Self.dragThreshold else { return }
            beginDrag(at: origin)
        }
        drag(to: global)
    }

    private func pressReleased(at global: CGPoint) {
        defer { pressOrigin = nil }
        if model.isDragging {
            endDrag()
        } else {
            handleClick()
        }
    }

    private func handleClick() {
        if BibNotchScene.showsPlanCard(state: state, model: model) { return }
        toggleExpanded()
    }

    private func beginDrag(at origin: CGPoint) {
        guard let screen = currentScreen() else { return }
        cancelHoverWork()
        model.showsHint = false
        chatPanel?.dismissChatPanel()
        if state.notchState == .expanded { state.handleNotchEvent(.collapse) }
        dragScreen = screen
        let shown = model.joinedCutout != nil ? 0 : alongOffset
        let pointerAlong = NotchLayout.alongOffset(on: model.edge, at: origin, frame: screen.frame)
        grip = shown - pointerAlong
        dragShown = shown
        dragTarget = shown
        dragVelocity = 0
        isSettling = false
        withAnimation(NotchMotion.lift) {
            model.isDragging = true
        }
        NSCursor.closedHand.push()
        startFollowing()
    }

    private func drag(to global: CGPoint) {
        guard let current = dragScreen else { return }
        let screen = NSScreen.screens.first { $0.frame.contains(global) } ?? current
        var jumped = false
        if screen != current {
            dragScreen = screen
            displayIdentifier = screen.bibDisplayIdentifier
            jumped = true
        }
        let edge = jumped
            ? NotchLayout.stickyEdge(current: .top, pointer: global, frame: screen.frame)
            : NotchLayout.stickyEdge(current: model.edge, pointer: global, frame: screen.frame)
        if edge != model.edge {
            // A new edge is a new axis: it lands under the hand at once and the
            // shape re-forms there, rather than sliding in from the old axis.
            model.edge = edge
            grip = 0
            jumped = true
        }
        var target = NotchLayout.alongOffset(on: edge, at: global, frame: screen.frame) + grip
        target = NotchLayout.clampedAlongOffset(target, screen: screen.frame, edge: edge)
        if NotchLayout.joinsCutout(edge: edge, alongOffset: target, cutout: cutout(for: screen)) {
            // The hardware notch pulls the tab into itself.
            target = 0
        }
        dragTarget = target
        if jumped {
            dragShown = target
            dragVelocity = 0
            relayout(animated: true)
        }
    }

    private func endDrag() {
        isSettling = true
        if displayLink == nil { finishDrag() }
    }

    private func finishDrag() {
        stopFollowing()
        NSCursor.pop()
        isSettling = false
        alongOffset = dragTarget
        if let dragScreen { displayIdentifier = dragScreen.bibDisplayIdentifier }
        dragScreen = nil
        withAnimation(NotchMotion.unfold) {
            model.isDragging = false
        }
        // Set down: fold, then let the pointer's resting place decide hover.
        state.handleNotchEvent(.hoverExited)
        persistPlacement()
        relayout(animated: true)
        handlePointerMoved(to: NSEvent.mouseLocation)
        logger.info("BIP notch placed on \(self.model.edge.rawValue, privacy: .public) edge, offset \(Double(self.alongOffset), privacy: .public)")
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
        let elapsed = CGFloat(min(max(link.timestamp - previous, 0), 1.0 / 30.0))
        lastTickTimestamp = link.timestamp
        let gap = dragTarget - dragShown
        if isSettling, abs(gap) < 0.3, abs(dragVelocity) < 6 {
            dragShown = dragTarget
            relayout(animated: false)
            finishDrag()
            return
        }
        let step = NotchLayout.springStep(
            gap: gap,
            velocity: dragVelocity,
            elapsed: elapsed,
            response: isSettling ? Self.settleResponse : Self.followResponse,
            damping: isSettling ? Self.settleDamping : Self.followDamping
        )
        dragVelocity = step.velocity
        dragShown += step.moved
        relayout(animated: true)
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
        if !model.isDragging {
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
