import AppKit
import BipOverlayCore
import QuartzCore
import SwiftUI

/// Floating borderless panel for the Bip mascot. Non-activating (`canBecomeKey = false`) so it
/// never steals focus or breaks front-window Accessibility capture. Only Bip's circular ~88×88 pt
/// body hitbox accepts mouse drag & double-click; the entire transparent region and speech bubble
/// remain 100% click-through to underlying apps.
@MainActor
final class MascotDockPanel: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }

    init(frame: NSRect) {
        super.init(
            contentRect: frame,
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )

        becomesKeyOnlyIfNeeded = true
        isOpaque = false
        backgroundColor = .clear
        hasShadow = false
        ignoresMouseEvents = false
        // Above app windows and the Dock, below the `.screenSaver` cursor overlay: the glowing cursor
        // passes in front of the mascot and the Lights Out curtain covers it.
        level = .statusBar
        hidesOnDeactivate = false
        isMovable = false
        isFloatingPanel = true
        isReleasedWhenClosed = false
        animationBehavior = .none
        collectionBehavior = [
            .canJoinAllSpaces,
            .fullScreenAuxiliary,
            .stationary,
            .ignoresCycle,
        ]
    }

    /// Keeps AppKit's frame constraint within the `visibleFrame` of the display containing the
    /// panel's center (or largest overlap) so AppKit never blocks dragging onto a second monitor.
    override func constrainFrameRect(_ frameRect: NSRect, to screen: NSScreen?) -> NSRect {
        let screens = NSScreen.screens
        let center = CGPoint(x: frameRect.midX, y: frameRect.midY)
        let targetScreen = screens.first(where: { $0.frame.contains(center) })
            ?? screens.max(by: { lhs, rhs in
                let lhsIntersection = lhs.frame.intersection(frameRect)
                let rhsIntersection = rhs.frame.intersection(frameRect)
                let lhsArea = lhsIntersection.isNull ? 0.0 : lhsIntersection.width * lhsIntersection.height
                let rhsArea = rhsIntersection.isNull ? 0.0 : rhsIntersection.width * rhsIntersection.height
                return lhsArea < rhsArea
            })
            ?? screen
            ?? self.screen
        guard let visible = targetScreen?.visibleFrame, !visible.isEmpty else {
            return frameRect
        }
        let width = min(frameRect.width, visible.width)
        let height = min(frameRect.height, visible.height)
        let x = min(max(frameRect.minX, visible.minX), visible.maxX - width)
        let y = min(max(frameRect.minY, visible.minY), visible.maxY - height)
        return NSRect(x: x, y: y, width: width, height: height)
    }

    /// Re-pins the panel to the bottom-right corner of `screen` strictly inside `screen.visibleFrame`
    /// and returns the mascot's center in overlay-local coordinates (the origin of the eye-tracking vector).
    @discardableResult
    func pin(
        to screen: NSScreen,
        geometry: ScreenGeometry,
        layout: MascotDockLayout,
        animated: Bool = false
    ) -> PointPayload {
        let targetFrame = layout.appKitFrame(screenFrame: screen.frame, visibleFrame: screen.visibleFrame)
        contentMinSize = targetFrame.size
        contentMaxSize = targetFrame.size
        if animated {
            NSAnimationContext.runAnimationGroup { context in
                context.duration = 0.28
                context.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
                animator().setFrame(targetFrame, display: true)
            }
        } else {
            setFrame(targetFrame, display: true)
        }
        contentView?.frame = NSRect(origin: .zero, size: targetFrame.size)

        let insets = MascotSafeInsets.fromAppKit(screenFrame: screen.frame, visibleFrame: screen.visibleFrame)
        let liveGeometry = ScreenGeometry(
            size: screen.frame.size,
            globalTopLeftOrigin: geometry.globalTopLeftOrigin,
            menuBarHeight: geometry.menuBarHeight
        )
        return layout.mascotCenter(in: liveGeometry, safeInsets: insets)
    }

    /// Places the panel at a restored AppKit origin on `screen`, clamped strictly inside `screen.visibleFrame`,
    /// and returns the mascot's center in overlay-local coordinates.
    @discardableResult
    func place(
        at origin: CGPoint,
        on screen: NSScreen,
        layout: MascotDockLayout
    ) -> PointPayload {
        let clampedOrigin = MascotBehaviorEngine.clampOrigin(
            origin,
            panelSize: layout.panelSize,
            visibleFrame: screen.visibleFrame
        )
        let targetFrame = NSRect(origin: clampedOrigin, size: layout.panelSize)
        contentMinSize = targetFrame.size
        contentMaxSize = targetFrame.size
        setFrame(targetFrame, display: true)
        contentView?.frame = NSRect(origin: .zero, size: targetFrame.size)
        return MascotBehaviorEngine.mascotEyeOrigin(
            panelOrigin: targetFrame.origin,
            panelSize: targetFrame.size,
            screenFrame: screen.frame,
            layout: layout,
            isLeadingAligned: false
        )
    }

    /// Never flips `ignoresMouseEvents = true` while `mascotVisible == true`.
    /// Because this panel is borderless and transparent (`isOpaque = false`, `backgroundColor = .clear`)
    /// and `MascotInteractiveHostingView.hitTest(_:)` returns `nil` outside Bip's circular 52 pt body hitbox,
    /// macOS WindowServer natively delivers `mouseDown` inside the body on the very first click (including
    /// fast programmatic `CGEvent` drags) while passing all clicks outside the body straight through.
    func updateClickThrough(mascotVisible: Bool) {
        let shouldIgnore = !mascotVisible
        if ignoresMouseEvents != shouldIgnore {
            ignoresMouseEvents = shouldIgnore
        }
    }
}

/// Custom `NSHostingView` whose `hitTest(_:)` returns `nil` for EVERY point outside Bip's circular
/// ~104×104 pt body hitbox (radius 52 pt), keeping the transparent region and speech bubble 100% click-through.
/// Handles drag (`mouseDown`/`mouseDragged`/`mouseUp`), double-click, and open/closed hand cursor feedback
/// cleanly without activating the app.
@MainActor
final class MascotInteractiveHostingView<Content: View>: NSHostingView<Content> {
    let layout: MascotDockLayout
    let hitboxRadius: CGFloat
    var isMascotVisible: () -> Bool = { true }
    var isLeadingAligned: () -> Bool = { false }
    var onDragBegan: (@MainActor (CGPoint) -> Void)?
    var onDragChanged: (@MainActor (CGPoint, TimeInterval) -> Void)?
    var onDragEnded: (@MainActor () -> Void)?
    var onDoubleClick: (@MainActor () -> Void)?

    private var isTrackingMouse = false
    private var hasStartedDrag = false
    private var mouseDownScreenPoint: CGPoint = .zero
    private var mouseDownClickCount = 0
    private var maxDragDistance: CGFloat = 0.0
    private var lastEventTimestamp: TimeInterval = 0.0
    private var hoverTrackingArea: NSTrackingArea?
    private var isShowingHandCursor = false

    private let dragThresholdPoints: CGFloat = 2.0

    init(
        rootView: Content,
        layout: MascotDockLayout,
        hitboxRadius: CGFloat = 52.0
    ) {
        self.layout = layout
        self.hitboxRadius = hitboxRadius
        super.init(rootView: rootView)
        self.sizingOptions = []
    }

    @available(*, unavailable)
    @MainActor @preconcurrency required init(rootView: Content) {
        fatalError("Use init(rootView:layout:hitboxRadius:)")
    }

    @available(*, unavailable)
    @MainActor @preconcurrency required init?(coder: NSCoder) {
        fatalError("MascotInteractiveHostingView is created in code")
    }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool {
        true
    }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let existing = hoverTrackingArea {
            removeTrackingArea(existing)
        }
        let area = NSTrackingArea(
            rect: bounds,
            options: [.mouseEnteredAndExited, .mouseMoved, .activeAlways, .inVisibleRect],
            owner: self,
            userInfo: nil
        )
        addTrackingArea(area)
        hoverTrackingArea = area
    }

    override func hitTest(_ point: NSPoint) -> NSView? {
        guard isMascotVisible() else { return nil }
        let localPoint = superview.map { convert(point, from: $0) } ?? point
        guard MascotBehaviorEngine.isPointInMascotHitbox(
            localPoint,
            panelSize: bounds.size,
            layout: layout,
            isLeadingAligned: isLeadingAligned(),
            hitboxRadius: hitboxRadius
        ) else {
            return nil
        }
        return self
    }

    override func mouseEntered(with event: NSEvent) {
        updateHandCursor(for: convert(event.locationInWindow, from: nil), pressing: isTrackingMouse)
    }

    override func mouseMoved(with event: NSEvent) {
        updateHandCursor(for: convert(event.locationInWindow, from: nil), pressing: isTrackingMouse)
    }

    override func mouseExited(with event: NSEvent) {
        if !isTrackingMouse {
            updateHandCursor(for: nil, pressing: false)
        }
    }

    override func mouseDown(with event: NSEvent) {
        isTrackingMouse = true
        hasStartedDrag = false
        mouseDownScreenPoint = window.map { $0.convertPoint(toScreen: event.locationInWindow) } ?? NSEvent.mouseLocation
        mouseDownClickCount = event.clickCount
        maxDragDistance = 0.0
        lastEventTimestamp = event.timestamp
        updateHandCursor(for: nil, pressing: true)
    }

    override func mouseDragged(with event: NSEvent) {
        guard isTrackingMouse else { return }
        let currentScreenPoint = NSEvent.mouseLocation
        let distance = hypot(
            currentScreenPoint.x - mouseDownScreenPoint.x,
            currentScreenPoint.y - mouseDownScreenPoint.y
        )
        maxDragDistance = max(maxDragDistance, distance)

        if !hasStartedDrag, distance >= dragThresholdPoints {
            hasStartedDrag = true
            onDragBegan?(mouseDownScreenPoint)
        }

        if hasStartedDrag {
            let dt = max(1.0 / 240.0, event.timestamp - lastEventTimestamp)
            lastEventTimestamp = event.timestamp
            onDragChanged?(currentScreenPoint, dt)
        }
    }

    override func mouseUp(with event: NSEvent) {
        guard isTrackingMouse else { return }
        isTrackingMouse = false

        if hasStartedDrag {
            hasStartedDrag = false
            onDragEnded?()
        } else if mouseDownClickCount == 2, maxDragDistance < dragThresholdPoints {
            onDoubleClick?()
        }
        updateHandCursor(for: convert(event.locationInWindow, from: nil), pressing: false)
    }

    private func updateHandCursor(for localPoint: NSPoint?, pressing: Bool) {
        if pressing {
            NSCursor.closedHand.set()
            isShowingHandCursor = true
            return
        }
        if let localPoint,
           isMascotVisible(),
           MascotBehaviorEngine.isPointInMascotHitbox(
               localPoint,
               panelSize: bounds.size,
               layout: layout,
               isLeadingAligned: isLeadingAligned(),
               hitboxRadius: hitboxRadius
           )
        {
            NSCursor.openHand.set()
            isShowingHandCursor = true
        } else if isShowingHandCursor {
            NSCursor.arrow.set()
            isShowingHandCursor = false
        }
    }
}

/// Reads the user's own mouse pointer in overlay-local top-left coordinates (no permissions needed).
@MainActor
final class MascotPointerTracker {
    var screenFrame: CGRect

    init(screenFrame: CGRect) {
        self.screenFrame = screenFrame
    }

    func localPointer() -> PointPayload {
        let location = NSEvent.mouseLocation
        return PointPayload(
            x: Double(location.x - screenFrame.minX),
            y: Double(screenFrame.maxY - location.y)
        )
    }
}

/// Root view of the floating mascot panel: speech bubble on top, timer chip and mascot on the bottom edge.
/// Never draws extra floating glyphs, caps, hats, or particles around the mascot; only the existing
/// `MascotBubbleView` displays speech lines and drag captions.
struct MascotDockView: View {
    let viewModel: OverlayViewModel
    let layout: MascotDockLayout
    var rendererID: String? = nil
    let pointerTracker: MascotPointerTracker

    var body: some View {
        let presentation = viewModel.presentation
        let mascot = viewModel.mascot
        let behaviorEngine = viewModel.behaviorEngine
        let isLeading = viewModel.isMascotLeadingAligned
        let visible = presentation.mascotVisible
        let activeRendererID = rendererID ?? viewModel.mascotRendererID
        let inset = CGFloat(layout.contentInset)
        let mascotSide = CGFloat(layout.mascotSize)
        let bubbleMaxWidth = CGFloat(layout.effectiveBubbleMaxWidth)
        let timerMaxWidth = max(80.0, layout.panelSize.width - inset * 2.0 - mascotSide - 8.0)

        let activeBubble: MascotBubble? = {
            guard presentation.bubblesVisible else { return nil }
            if let dragCaption = behaviorEngine.dragCaption,
               !dragCaption.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            {
                return MascotBubble(
                    text: dragCaption,
                    tone: .speaking,
                    caption: nil,
                    shownAt: viewModel.now,
                    expiresAt: nil
                )
            }
            guard let candidate = mascot.bubble, candidate.hasVisibleText else { return nil }
            return candidate
        }()

        let visibleTimer: ActiveTimerState? = presentation.runningTimer.flatMap { timer in
            timer.isExpired(at: viewModel.now) ? nil : timer
        }

        let horizontalAlignment: HorizontalAlignment = isLeading ? .leading : .trailing
        let frameAlignment: Alignment = isLeading ? .bottomLeading : .bottomTrailing
        let transitionAnchor: UnitPoint = isLeading ? .bottomLeading : .bottomTrailing

        VStack(alignment: horizontalAlignment, spacing: 2) {
            Spacer(minLength: 0)

            if let bubble = activeBubble {
                MascotBubbleView(
                    bubble: bubble,
                    tailInset: mascotSide / 2.0,
                    maxWidth: bubbleMaxWidth,
                    tailFromLeading: isLeading
                )
                .transition(.scale(scale: 0.8, anchor: transitionAnchor).combined(with: .opacity))
            }

            HStack(alignment: .bottom, spacing: 6) {
                if !isLeading, let timer = visibleTimer {
                    MascotTimerChipView(timer: timer)
                        .frame(maxWidth: timerMaxWidth, alignment: .trailing)
                        .padding(.bottom, 10)
                        .transition(.move(edge: .trailing).combined(with: .opacity))
                }

                BipMascotView(
                    state: mascot,
                    size: mascotSide,
                    rendererID: activeRendererID,
                    isAnimating: visible,
                    behavior: behaviorEngine.behavior,
                    behaviorAge: behaviorEngine.behaviorAge,
                    facing: behaviorEngine.facing,
                    velocity: behaviorEngine.velocity,
                    shakeIntensity: behaviorEngine.shakeIntensity,
                    bonkImpulse: behaviorEngine.bonkImpulse,
                    pointerProvider: { [pointerTracker] in pointerTracker.localPointer() }
                )
                .layoutPriority(1)

                if isLeading, let timer = visibleTimer {
                    MascotTimerChipView(timer: timer)
                        .frame(maxWidth: timerMaxWidth, alignment: .leading)
                        .padding(.bottom, 10)
                        .transition(.move(edge: .leading).combined(with: .opacity))
                }
            }
        }
        .padding(inset)
        .frame(
            width: layout.panelSize.width,
            height: layout.panelSize.height,
            alignment: frameAlignment
        )
        .clipped()
        .scaleEffect(visible ? 1.0 : 0.55, anchor: transitionAnchor)
        .opacity(visible ? 1.0 : 0.0)
        .animation(.spring(response: 0.34, dampingFraction: 0.8), value: visible)
        .animation(.spring(response: 0.30, dampingFraction: 0.8), value: activeBubble)
        .animation(.spring(response: 0.30, dampingFraction: 0.85), value: visibleTimer)
        .allowsHitTesting(false)
    }
}
