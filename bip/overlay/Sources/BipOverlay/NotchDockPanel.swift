import AppKit
import BipOverlayCore
import SwiftUI

/// Drag the notch eyes into the hardware notch. Released within `NotchDockGeometry.snapDistance` of the notch
/// (top centre of the screen that has one, or under the menu bar on a screen without), the free mascot panel
/// hides and this panel shows the eyes welded into a solid black band at notch height. Dragging the band out
/// past `breakawayDistance` hands the same drag back to the free panel. While a free drag hovers over the zone,
/// the band's outline is shown as a hint. Only the notch-eyes mascot docks; other mascots drag as before.
/// The dock state persists in `NotchDockStore`; the free position stays in `MascotPositionStore`.
@MainActor
final class NotchDockController {
    struct FreeDragHandlers {
        let began: @MainActor (CGPoint) -> Void
        let changed: @MainActor (CGPoint, TimeInterval) -> Void
        let ended: @MainActor () -> Void
        let doubleClick: @MainActor () -> Void
    }

    private let viewModel: OverlayViewModel
    private let freePanel: MascotDockPanel
    private let layout: MascotDockLayout
    private let store: NotchDockStore
    private let positionStore: MascotPositionStore
    private let panel: NotchDockPanel
    private let hostingView: NotchDockHostingView<NotchDockedView>
    private var machine: NotchDockStateMachine
    private var dragStartOrigin: CGPoint?
    private var shownStyle: NotchEyesStyle?
    var freeDrag: FreeDragHandlers?

    init(
        viewModel: OverlayViewModel,
        freePanel: MascotDockPanel,
        layout: MascotDockLayout,
        pointerTracker: MascotPointerTracker,
        defaults: UserDefaults = .standard
    ) {
        self.viewModel = viewModel
        self.freePanel = freePanel
        self.layout = layout
        self.store = NotchDockStore(defaults: defaults)
        self.positionStore = MascotPositionStore(defaults: defaults)
        self.machine = NotchDockStateMachine()
        let place = Self.placement(pointer: nil)
        self.panel = NotchDockPanel(frame: place?.panel ?? NSRect(x: 0, y: 0, width: 340, height: 216))
        self.hostingView = NotchDockHostingView(
            rootView: NotchDockedView(
                viewModel: viewModel,
                style: .floating,
                panelSize: (place?.panel ?? .zero).size,
                pointerTracker: pointerTracker
            )
        )
        hostingView.sizingOptions = []
        hostingView.autoresizingMask = [.width, .height]
        panel.contentView = hostingView
        hostingView.onDragBegan = { [weak self] point in self?.dockedDragBegan(at: point) }
        hostingView.onDragChanged = { [weak self] point, dt in self?.dockedDragChanged(to: point, dt: dt) }
        hostingView.onDragEnded = { [weak self] in self?.dockedDragEnded() }
        hostingView.onDoubleClick = { [weak self] in self?.freeDrag?.doubleClick() }
    }

    var isDocked: Bool { machine.isDocked }

    private var dockApplies: Bool {
        viewModel.mascotRendererID == NotchEyesMascotRenderer.id
    }

    // MARK: Placement

    struct Placement {
        let screen: NSScreen
        let cutout: HardwareCutout?
        let menuBarHeight: CGFloat
        let panel: CGRect
        let body: CGRect
        let band: CGFloat

        func contains(_ point: CGPoint) -> Bool {
            NotchDockGeometry.isInSnapZone(point, screenFrame: screen.frame, cutout: cutout, menuBarHeight: menuBarHeight)
        }
    }

    static func cutout(of screen: NSScreen) -> HardwareCutout? {
        HardwareCutout.measure(
            screenWidth: screen.frame.width,
            safeAreaTop: screen.safeAreaInsets.top,
            auxiliaryLeft: screen.auxiliaryTopLeftArea,
            auxiliaryRight: screen.auxiliaryTopRightArea
        )
    }

    /// The dock lives on the screen with the hardware notch, otherwise on the screen under `pointer`.
    static func placement(pointer: CGPoint?) -> Placement? {
        let screens = NSScreen.screens
        let cutouts = screens.map(cutout(of:))
        let pointerIndex = pointer.flatMap { point in screens.firstIndex(where: { $0.frame.contains(point) }) }
        guard let index = NotchDockGeometry.dockScreenIndex(
            hasCutout: cutouts.map { $0 != nil },
            fallbackIndex: pointerIndex ?? screens.firstIndex(where: { $0 == NSScreen.main })
        ) else { return nil }
        let screen = screens[index]
        let cutout = cutouts[index]
        let menuBar = max(0, screen.frame.maxY - screen.visibleFrame.maxY)
        return Placement(
            screen: screen,
            cutout: cutout,
            menuBarHeight: menuBar,
            panel: NotchDockGeometry.panelFrame(screenFrame: screen.frame, cutout: cutout, menuBarHeight: menuBar),
            body: NotchDockGeometry.bodyRect(screenFrame: screen.frame, cutout: cutout, menuBarHeight: menuBar),
            band: NotchDockGeometry.solidBandDepth(cutout: cutout, menuBarHeight: menuBar)
        )
    }

    // MARK: Lifecycle

    /// At launch: back into the notch if the eyes lived there when Bip quit.
    func restore() {
        guard store.isDocked, dockApplies else { return }
        machine = NotchDockStateMachine(phase: .docked)
        apply()
    }

    /// Screen changes, Space changes and every tick: keep the right panel up for the current phase.
    func refresh() {
        if machine.isDocked, !dockApplies {
            machine.handle(.dockUnavailable)
            store.save(docked: false)
        }
        apply()
    }

    /// Every overlay tick: cheap, touches only the click-through flag and a mascot switch.
    func tick() {
        if machine.isDocked, !dockApplies {
            refresh()
            return
        }
        if machine.isDocked {
            let shouldIgnore = !viewModel.presentation.mascotVisible
            if panel.ignoresMouseEvents != shouldIgnore { panel.ignoresMouseEvents = shouldIgnore }
        }
    }

    private func apply() {
        let visible = viewModel.presentation.mascotVisible
        switch machine.phase {
        case .docked:
            guard let place = Self.placement(pointer: nil) else {
                machine.handle(.dockUnavailable)
                apply()
                return
            }
            show(place, style: .docked(body: place.body.size, band: place.band), interactive: true, visible: visible)
            if freePanel.isVisible { freePanel.orderOut(nil) }
        case .hovering:
            if let place = Self.placement(pointer: NSEvent.mouseLocation) {
                show(place, style: .hint(body: place.body.size, band: place.band), interactive: false, visible: true)
            }
            if !freePanel.isVisible { freePanel.orderFrontRegardless() }
        case .floating:
            // A pull-out drag is still tracked by this panel's view: hide it by alpha until the mouse is up,
            // so AppKit keeps delivering the drag events.
            if handedOver {
                panel.alphaValue = 0
                panel.ignoresMouseEvents = false
            } else if panel.isVisible {
                panel.orderOut(nil)
            }
            shownStyle = nil
            if !freePanel.isVisible { freePanel.orderFrontRegardless() }
        }
    }

    private func show(_ place: Placement, style: NotchEyesStyle, interactive: Bool, visible: Bool) {
        if panel.frame != place.panel {
            panel.setFrame(place.panel, display: true)
        }
        let local = CGRect(
            x: place.body.minX - place.panel.minX,
            y: place.panel.maxY - place.body.maxY,
            width: place.body.width,
            height: place.body.height
        )
        hostingView.bodyRectFromTop = local
        if shownStyle != style || hostingView.rootView.panelSize != place.panel.size {
            shownStyle = style
            hostingView.rootView = NotchDockedView(
                viewModel: viewModel,
                style: style,
                panelSize: place.panel.size,
                pointerTracker: hostingView.rootView.pointerTracker
            )
        }
        panel.alphaValue = 1
        panel.ignoresMouseEvents = !(interactive && visible)
        if !panel.isVisible { panel.orderFrontRegardless() }
    }

    // MARK: Free drag (the floating panel)

    func freeDragBegan() {
        dragStartOrigin = freePanel.frame.origin
    }

    func freeDragMoved(to pointer: CGPoint) {
        guard dockApplies else { return }
        let inZone = Self.placement(pointer: pointer)?.contains(pointer) ?? false
        let before = machine.phase
        machine.handle(.dragMoved(inZone: inZone))
        if machine.phase != before { apply() }
    }

    func freeDragEnded(at pointer: CGPoint) {
        guard dockApplies else {
            machine.handle(.dragEnded(inZone: false))
            apply()
            return
        }
        let inZone = Self.placement(pointer: pointer)?.contains(pointer) ?? false
        machine.handle(.dragEnded(inZone: inZone))
        if machine.isDocked {
            // Keep the free spot from before the drag, not the top edge the drag ended at.
            if let dragStartOrigin { positionStore.save(dragStartOrigin) }
            store.save(docked: true)
        }
        dragStartOrigin = nil
        apply()
    }

    // MARK: Docked drag (this panel)

    private var dockedDragStart: CGPoint?
    private var handedOver = false

    private func dockedDragBegan(at point: CGPoint) {
        dockedDragStart = point
        handedOver = false
    }

    private func dockedDragChanged(to point: CGPoint, dt: TimeInterval) {
        if handedOver {
            freeDrag?.changed(point, dt)
            return
        }
        guard let start = dockedDragStart, NotchDockGeometry.breaksAway(from: start, to: point) else { return }
        // Pull out: the free panel appears with the eyes under the pointer and takes over the same drag.
        handedOver = true
        machine.handle(.pulledOut)
        store.save(docked: false)
        let inset = CGFloat(layout.contentInset)
        let half = CGFloat(layout.mascotSize) / 2
        let offsetX = viewModel.isMascotLeadingAligned ? inset + half : layout.panelSize.width - inset - half
        let origin = CGPoint(x: point.x - offsetX, y: point.y - inset - half)
        freePanel.setFrameOrigin(origin)
        apply()
        freeDrag?.began(point)
        freeDrag?.changed(point, dt)
    }

    private func dockedDragEnded() {
        let wasHandedOver = handedOver
        handedOver = false
        dockedDragStart = nil
        if wasHandedOver {
            freeDrag?.ended()
        }
        apply()
    }
}

/// The docked notch's own window: above the menu bar (the team's level, `mainMenu + 3`), non-activating,
/// on every Space, click-through except on the band itself.
@MainActor
final class NotchDockPanel: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }

    init(frame: NSRect) {
        super.init(contentRect: frame, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        becomesKeyOnlyIfNeeded = true
        isOpaque = false
        backgroundColor = .clear
        hasShadow = false
        level = NSWindow.Level(rawValue: NSWindow.Level.mainMenu.rawValue + 3)
        hidesOnDeactivate = false
        isMovable = false
        isFloatingPanel = true
        isReleasedWhenClosed = false
        animationBehavior = .none
        collectionBehavior = [.canJoinAllSpaces, .stationary, .fullScreenAuxiliary, .ignoresCycle]
    }

    // The band sits in the menu bar strip: never let AppKit push it below the menu bar.
    override func constrainFrameRect(_ frameRect: NSRect, to screen: NSScreen?) -> NSRect { frameRect }
}

/// Hit-tests only the band; drag, double-click and hand cursor like the free mascot panel.
@MainActor
final class NotchDockHostingView<Content: View>: NSHostingView<Content> {
    /// The band in top-left local coordinates.
    var bodyRectFromTop: CGRect = .zero
    var onDragBegan: (@MainActor (CGPoint) -> Void)?
    var onDragChanged: (@MainActor (CGPoint, TimeInterval) -> Void)?
    var onDragEnded: (@MainActor () -> Void)?
    var onDoubleClick: (@MainActor () -> Void)?

    private var tracking = false
    private var lastTimestamp: TimeInterval = 0
    private var downPoint: CGPoint = .zero
    private var moved: CGFloat = 0

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    private func inBody(_ local: NSPoint) -> Bool {
        let y = isFlipped ? local.y : bounds.height - local.y
        return bodyRectFromTop.insetBy(dx: -4, dy: -4).contains(CGPoint(x: local.x, y: y))
    }

    override func hitTest(_ point: NSPoint) -> NSView? {
        let local = superview.map { convert(point, from: $0) } ?? point
        return inBody(local) ? self : nil
    }

    override func mouseDown(with event: NSEvent) {
        tracking = true
        moved = 0
        downPoint = NSEvent.mouseLocation
        lastTimestamp = event.timestamp
        NSCursor.closedHand.set()
        if event.clickCount == 2 {
            onDoubleClick?()
        } else {
            onDragBegan?(downPoint)
        }
    }

    override func mouseDragged(with event: NSEvent) {
        guard tracking else { return }
        let point = NSEvent.mouseLocation
        moved = max(moved, hypot(point.x - downPoint.x, point.y - downPoint.y))
        let dt = max(1.0 / 240.0, event.timestamp - lastTimestamp)
        lastTimestamp = event.timestamp
        onDragChanged?(point, dt)
    }

    override func mouseUp(with event: NSEvent) {
        guard tracking else { return }
        tracking = false
        onDragEnded?()
        NSCursor.arrow.set()
    }
}

/// The docked panel's content: the notch-eyes renderer in its docked (or hint) style, welded to the top
/// edge, and Bip's speech bubble under the band.
struct NotchDockedView: View {
    let viewModel: OverlayViewModel
    let style: NotchEyesStyle
    let panelSize: CGSize
    let pointerTracker: MascotPointerTracker

    var body: some View {
        let mascot = viewModel.mascot
        let presentation = viewModel.presentation
        let bodyHeight: CGFloat = {
            switch style {
            case .docked(let body, _), .hint(let body, _): return body.height
            case .floating: return 0
            }
        }()
        let bubble: MascotBubble? = {
            guard case .docked = style, presentation.bubblesVisible,
                  let candidate = mascot.bubble, candidate.hasVisibleText else { return nil }
            return candidate
        }()
        ZStack(alignment: .top) {
            BipMascotView(
                state: mascot,
                size: panelSize.width,
                rendererID: NotchEyesMascotRenderer.id,
                isAnimating: presentation.mascotVisible,
                pointerProvider: { [pointerTracker] in pointerTracker.localPointer() }
            )
            .environment(\.notchEyesStyle, style)
            .frame(width: panelSize.width, height: panelSize.height, alignment: .top)
            .opacity(presentation.mascotVisible || !isDocked ? 1 : 0)

            if let bubble {
                MascotBubbleView(
                    bubble: bubble,
                    tailInset: max(40, panelSize.width / 2 - 24),
                    maxWidth: panelSize.width - 24,
                    tailFromLeading: true
                )
                .padding(.top, bodyHeight + NotchDockGeometry.furMargin * 0.6)
                .transition(.opacity)
            }
        }
        .frame(width: panelSize.width, height: panelSize.height, alignment: .top)
        .clipped()
        .allowsHitTesting(false)
        .animation(.spring(response: 0.30, dampingFraction: 0.8), value: bubble)
    }

    private var isDocked: Bool {
        if case .docked = style { return true }
        return false
    }
}
