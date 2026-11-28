import CoreGraphics
import Foundation

// Multi-edge notch placement (`NotchEdge`, `NotchPlacement`, hardware cutout depth resolution,
// and edge-docked panel frame math) adapted from vinzdg/codenotch (MIT License, Copyright (c) 2026 Vinz).
// See THIRD_PARTY_NOTICES.md at the repository root.

/// Presentation posture for the Bib buddy shell.
public enum NotchDockMode: String, Sendable, Equatable, CaseIterable {
    /// Unified codenotch-style black notch welded to the MacBook hardware notch or any screen edge.
    case notch
    /// Classic draggable floating BuddyPanel window.
    case floating
}

/// Which physical screen edge Bib's notch is welded to.
public enum NotchEdge: String, CaseIterable, Sendable, Equatable, Identifiable, Codable {
    case top
    case right
    case bottom
    case left

    public var id: String { rawValue }

    /// True when the notch runs vertically down the left or right display bezel.
    public var isVertical: Bool { self == .left || self == .right }

    /// True when the notch runs horizontally across the top or bottom display bezel.
    public var isHorizontal: Bool { !isVertical }

    /// Direction a hover tooltip or expanded card opens relative to the notch — always away from the bezel.
    public enum TooltipDirection: String, Sendable, Equatable {
        case leading  // card to the left of a right-edge notch
        case trailing // card to the right of a left-edge notch
        case down     // card below a top-edge notch
        case up       // card above a bottom-edge notch
    }

    public var tooltipDirection: TooltipDirection {
        switch self {
        case .right: .leading
        case .left: .trailing
        case .top: .down
        case .bottom: .up
        }
    }

    /// Unit vector pointing toward the bezel in flipped panel / SwiftUI top-left coordinates.
    public var outward: CGPoint {
        switch self {
        case .right: CGPoint(x: 1, y: 0)
        case .left: CGPoint(x: -1, y: 0)
        case .top: CGPoint(x: 0, y: -1)
        case .bottom: CGPoint(x: 0, y: 1)
        }
    }

    /// Unit vector running along the screen bezel in flipped panel / SwiftUI top-left coordinates.
    public var alongDirection: CGPoint {
        isVertical ? CGPoint(x: 0, y: 1) : CGPoint(x: 1, y: 0)
    }

    public var title: String {
        switch self {
        case .top: "Top"
        case .right: "Right"
        case .bottom: "Bottom"
        case .left: "Left"
        }
    }
}

/// Maps one-dimensional stack-space coordinates (`along` the bezel, `across` inward from the bezel)
/// onto top-left-origin SwiftUI / flipped `NSHostingView` panel coordinates.
public struct NotchPlacement: Sendable, Equatable {
    public let edge: NotchEdge
    public let panelSize: CGSize

    public init(edge: NotchEdge, panelSize: CGSize) {
        self.edge = edge
        self.panelSize = panelSize
    }

    /// Converts `(along, across)` stack-space coordinates into a point in panel space.
    public func point(along: CGFloat, across: CGFloat) -> CGPoint {
        switch edge {
        case .right: CGPoint(x: panelSize.width - across, y: along)
        case .left: CGPoint(x: across, y: along)
        case .top: CGPoint(x: along, y: across)
        case .bottom: CGPoint(x: along, y: panelSize.height - across)
        }
    }

    /// Builds a rect spanning `depth` inward from `across`, and `length` along the bezel from `along`.
    public func rect(along: CGFloat, across: CGFloat, length: CGFloat, depth: CGFloat) -> CGRect {
        switch edge {
        case .right:
            CGRect(x: panelSize.width - across - depth, y: along, width: depth, height: length)
        case .left:
            CGRect(x: across, y: along, width: depth, height: length)
        case .top:
            CGRect(x: along, y: across, width: length, height: depth)
        case .bottom:
            CGRect(x: along, y: panelSize.height - across - depth, width: length, height: depth)
        }
    }

    /// Panel dimensions needed for a given stack `length` and inward `depth`.
    public static func panelSize(edge: NotchEdge, length: CGFloat, depth: CGFloat) -> CGSize {
        edge.isVertical
            ? CGSize(width: depth, height: length)
            : CGSize(width: length, height: depth)
    }

    /// Distance along the bezel for a panel-space point.
    public func along(of point: CGPoint) -> CGFloat {
        edge.isVertical ? point.y : point.x
    }

    /// Distance inward from the bezel for a panel-space point.
    public func across(of point: CGPoint) -> CGFloat {
        switch edge {
        case .right: panelSize.width - point.x
        case .left: point.x
        case .top: point.y
        case .bottom: panelSize.height - point.y
        }
    }

    public var panelLength: CGFloat { edge.isVertical ? panelSize.height : panelSize.width }
    public var panelDepth: CGFloat { edge.isVertical ? panelSize.width : panelSize.height }
}

/// Physical or edge-welded housing geometry for Bib's notch.
public enum NotchKind: String, Sendable, Equatable {
    /// Real MacBook display notch detected via macOS safe area & auxiliary menu bar rects (top edge, centered).
    case hardware
    /// Synthetic MacBook camera-notch preview for non-notch displays (top edge, centered).
    case simulated
    /// Codenotch-style sleek black notch welded flush to any screen edge (top, right, bottom, or left).
    case edgeDocked
}

/// Interactive expansion state of Bib's unified notch home.
public enum NotchDockState: String, Sendable, Equatable, CaseIterable {
    /// Compact idle notch merged into the hardware bezel or screen edge.
    case collapsed
    /// Smoothly expanded hover / live voice stage (`listening`, `thinking`, `speaking`, `waitingForApproval`) + tooltip.
    case peek
    /// Notch-docked Apple-glass Plan-Preview Approval Card (`THE PLAN` / `YOU'LL GET` / `Do it - Adjust - Nah`).
    case planPreview
    /// Full interactive Bib Apple-Intelligence glass chat panel + activation beam.
    case expanded
}

/// Pure, testable snapshot of an `NSScreen`'s notch-relevant layout metrics in AppKit global coordinates
/// (bottom-left origin, `maxY` is the top edge of the display).
public struct ScreenNotchMetrics: Sendable, Equatable {
    public var screenFrame: CGRect
    public var visibleFrame: CGRect
    public var safeAreaTopInset: CGFloat
    public var auxiliaryTopLeftArea: CGRect?
    public var auxiliaryTopRightArea: CGRect?
    public var displayID: UInt32?

    public init(
        screenFrame: CGRect,
        visibleFrame: CGRect,
        safeAreaTopInset: CGFloat = 0,
        auxiliaryTopLeftArea: CGRect? = nil,
        auxiliaryTopRightArea: CGRect? = nil,
        displayID: UInt32? = nil
    ) {
        self.screenFrame = screenFrame
        self.visibleFrame = visibleFrame
        self.safeAreaTopInset = max(0, safeAreaTopInset)
        self.auxiliaryTopLeftArea = auxiliaryTopLeftArea
        self.auxiliaryTopRightArea = auxiliaryTopRightArea
        self.displayID = displayID
    }

    /// Resolved hardware camera cutout height, accounting for auto-hidden menu bars where
    /// `safeAreaTopInset` can report `0` while auxiliary strips still report the real notch depth.
    public var resolvedHardwareCutoutHeight: CGFloat {
        let auxHeights = [auxiliaryTopLeftArea?.height, auxiliaryTopRightArea?.height].compactMap { $0 }
        let maxAux = auxHeights.max() ?? 0
        if safeAreaTopInset > 0 {
            return max(safeAreaTopInset, maxAux)
        }
        // If safeAreaTopInset is 0 but both auxiliary strips exist with a centered gap, the display still has a physical cutout.
        if let left = auxiliaryTopLeftArea,
           let right = auxiliaryTopRightArea,
           left.width > 0,
           right.width > 0,
           right.minX > left.maxX,
           maxAux > 0 {
            return maxAux
        }
        return 0
    }

    /// True when macOS reports a camera housing cutout at the top of this screen.
    public var hasHardwareNotch: Bool {
        resolvedHardwareCutoutHeight > 0
    }

    /// Height occupied by the top menu bar strip on this display.
    public var menuBarHeight: CGFloat {
        max(0, screenFrame.maxY - visibleFrame.maxY)
    }
}

/// Result of magnetically snapping a dragged pointer position onto the nearest screen edge or hardware notch.
public struct NotchSnapResult: Sendable, Equatable {
    public let screen: ScreenNotchMetrics
    public let edge: NotchEdge
    public let alongOffset: CGFloat
    public let snappedToHardwareNotch: Bool

    public init(
        screen: ScreenNotchMetrics,
        edge: NotchEdge,
        alongOffset: CGFloat,
        snappedToHardwareNotch: Bool
    ) {
        self.screen = screen
        self.edge = edge
        self.alongOffset = alongOffset
        self.snappedToHardwareNotch = snappedToHardwareNotch
    }
}

/// Magnetic drag-to-any-edge and multi-display snap solver inspired by `codenotch`.
public enum NotchEdgeSnapper {
    /// Distance (pt) from hardware camera center on `.top` within which dragging snaps magnetically into the hardware notch.
    public static let hardwareNotchCaptureRadius: CGFloat = 110

    /// Minimum margin kept from display corners along any edge so concave outer ears never clip off screen.
    public static let cornerMargin: CGFloat = 72

    /// Snaps an AppKit global screen point to the closest monitor and screen edge (`.top`, `.right`, `.bottom`, `.left`),
    /// applying magnetic capture to the hardware camera notch when dragging near the top-center of a notched MacBook.
    public static func snap(
        appKitPoint: CGPoint,
        screens: [ScreenNotchMetrics],
        preferredEdge: NotchEdge? = nil,
        edgeHysteresis: CGFloat = 14
    ) -> NotchSnapResult? {
        guard let targetScreen = nearestScreen(to: appKitPoint, in: screens) else {
            return nil
        }

        let frame = targetScreen.screenFrame
        let clampedX = min(max(appKitPoint.x, frame.minX), frame.maxX)
        let clampedY = min(max(appKitPoint.y, frame.minY), frame.maxY)

        // Distances from pointer to each of the four physical screen edges.
        let distTop = max(0, frame.maxY - clampedY)
        let distBottom = max(0, clampedY - frame.minY)
        let distLeft = max(0, clampedX - frame.minX)
        let distRight = max(0, frame.maxX - clampedX)

        var candidates: [(edge: NotchEdge, distance: CGFloat)] = [
            (.top, distTop),
            (.right, distRight),
            (.bottom, distBottom),
            (.left, distLeft)
        ]

        // Apply slight hysteresis bias to the current edge so dragging near a corner feels stable and deliberate.
        if let preferredEdge, edgeHysteresis > 0 {
            candidates = candidates.map { item in
                if item.edge == preferredEdge {
                    return (item.edge, max(0, item.distance - edgeHysteresis))
                }
                return item
            }
        }

        let winningEdge = candidates.min { lhs, rhs in
            if abs(lhs.distance - rhs.distance) < 0.5 {
                // Deterministic tie-break: top > right > left > bottom.
                return edgePriority(lhs.edge) < edgePriority(rhs.edge)
            }
            return lhs.distance < rhs.distance
        }?.edge ?? .top

        // Compute raw alongOffset from midpoint of the chosen edge.
        // Horizontal edges: +offset moves right. Vertical edges: +offset moves downward (matching codenotch).
        let rawOffset: CGFloat = switch winningEdge {
        case .top, .bottom:
            clampedX - frame.midX
        case .left, .right:
            frame.midY - clampedY
        }

        // Magnetic capture into the physical MacBook hardware notch when releasing near top-center.
        if winningEdge == .top && targetScreen.hasHardwareNotch && abs(rawOffset) <= hardwareNotchCaptureRadius {
            return NotchSnapResult(
                screen: targetScreen,
                edge: .top,
                alongOffset: 0,
                snappedToHardwareNotch: true
            )
        }

        let maxOffset = maxAlongOffset(for: winningEdge, in: frame)
        let clampedOffset = min(max(rawOffset, -maxOffset), maxOffset).rounded()

        return NotchSnapResult(
            screen: targetScreen,
            edge: winningEdge,
            alongOffset: clampedOffset,
            snappedToHardwareNotch: false
        )
    }

    /// Maximum legal offset from edge center so the resting notch and its concave ears remain comfortably on screen.
    public static func maxAlongOffset(for edge: NotchEdge, in screenFrame: CGRect) -> CGFloat {
        let edgeLength = edge.isVertical ? screenFrame.height : screenFrame.width
        return max(0, (edgeLength / 2) - cornerMargin)
    }

    /// Finds the screen containing `point`, or the nearest screen by Euclidean distance to its frame.
    public static func nearestScreen(to point: CGPoint, in screens: [ScreenNotchMetrics]) -> ScreenNotchMetrics? {
        guard !screens.isEmpty else { return nil }
        if let containing = screens.first(where: { $0.screenFrame.contains(point) }) {
            return containing
        }
        return screens.min { lhs, rhs in
            distanceSquared(from: point, to: lhs.screenFrame) < distanceSquared(from: point, to: rhs.screenFrame)
        }
    }

    private static func distanceSquared(from point: CGPoint, to rect: CGRect) -> CGFloat {
        let dx: CGFloat = if point.x < rect.minX {
            rect.minX - point.x
        } else if point.x > rect.maxX {
            point.x - rect.maxX
        } else {
            0
        }
        let dy: CGFloat = if point.y < rect.minY {
            rect.minY - point.y
        } else if point.y > rect.maxY {
            point.y - rect.maxY
        } else {
            0
        }
        return dx * dx + dy * dy
    }

    private static func edgePriority(_ edge: NotchEdge) -> Int {
        switch edge {
        case .top: 0
        case .right: 1
        case .left: 2
        case .bottom: 3
        }
    }
}

/// Computed notch anchor and per-state layout rects in AppKit global screen coordinates
/// across all four display edges (`top`, `right`, `bottom`, `left`) and hardware notches.
public struct NotchGeometry: Sendable, Equatable {
    public let kind: NotchKind
    public let edge: NotchEdge
    /// User-chosen offset along the docked bezel (`0` = centered; `+` = right on horizontal edges, downward on vertical edges).
    public let alongOffset: CGFloat
    public let screenFrame: CGRect
    /// Exact rect of the hardware notch, simulated notch, or edge-welded resting notch in AppKit global coordinates.
    public let notchRect: CGRect
    /// Top menu bar height (or hardware notch depth when larger).
    public let menuBarHeight: CGFloat
    /// Vertical clearance from the top of the notch surface needed to sit below the physical camera cutout (top hardware/simulated only).
    public let cameraClearance: CGFloat
    /// Display identifier this geometry belongs to, if known.
    public let displayID: UInt32?

    public init(
        kind: NotchKind,
        edge: NotchEdge = .top,
        alongOffset: CGFloat = 0,
        screenFrame: CGRect,
        notchRect: CGRect,
        menuBarHeight: CGFloat,
        cameraClearance: CGFloat,
        displayID: UInt32? = nil
    ) {
        self.kind = kind
        self.edge = edge
        self.alongOffset = alongOffset
        self.screenFrame = screenFrame
        self.notchRect = notchRect
        self.menuBarHeight = menuBarHeight
        self.cameraClearance = cameraClearance
        self.displayID = displayID
    }

    /// True when docked directly onto the physical MacBook display camera cutout.
    public var hasHardwareNotch: Bool {
        kind == .hardware
    }

    /// True when docked onto a physical or simulated camera cutout at the top center (flanking left/right camera wings).
    public var hasCameraCutout: Bool {
        edge == .top && (kind == .hardware || kind == .simulated)
    }

    /// Always true in Bib's unified codenotch architecture: every edge renders with concave outer bezel ears welded flush to the display edge.
    public var isNotchShaped: Bool {
        true
    }

    /// Concave outer ear curl radius used where the black notch flows seamlessly into the screen bezel.
    public var earCurlRadius: CGFloat {
        hasCameraCutout ? 13 : 16
    }

    /// Backward-compatible alias for `earCurlRadius`.
    public var topEarRadius: CGFloat {
        earCurlRadius
    }

    /// Extra canvas headroom on the bezel side (0 because codenotch is always welded flush to the physical display edge).
    public var topGlowPadding: CGFloat {
        0
    }

    /// Computes exact notch geometry from a display's `ScreenNotchMetrics`, desired `edge`, and `alongOffset`.
    public static func compute(
        from metrics: ScreenNotchMetrics,
        simulateNotch: Bool = false,
        edge: NotchEdge = .top,
        alongOffset: CGFloat = 0
    ) -> NotchGeometry {
        let screen = metrics.screenFrame
        let menuHeight = metrics.menuBarHeight
        let maxOffset = NotchEdgeSnapper.maxAlongOffset(for: edge, in: screen)
        let clampedOffset = min(max(alongOffset, -maxOffset), maxOffset).rounded()

        // 1. Hardware camera notch on the top edge when centered (within capture offset).
        if edge == .top && metrics.hasHardwareNotch && abs(clampedOffset) < 1.0 {
            let notchHeight = metrics.resolvedHardwareCutoutHeight
            let resolvedWidth: CGFloat
            let resolvedOriginX: CGFloat

            if let left = metrics.auxiliaryTopLeftArea,
               let right = metrics.auxiliaryTopRightArea,
               left.width > 0,
               right.width > 0,
               right.minX > left.maxX {
                let gapWidth = right.minX - left.maxX
                if gapWidth >= 40 && gapWidth < screen.width * 0.6 {
                    resolvedWidth = gapWidth
                    resolvedOriginX = left.maxX
                } else {
                    resolvedWidth = fallbackNotchWidth(for: screen.width)
                    resolvedOriginX = screen.midX - resolvedWidth / 2
                }
            } else {
                resolvedWidth = fallbackNotchWidth(for: screen.width)
                resolvedOriginX = screen.midX - resolvedWidth / 2
            }

            let rect = CGRect(
                x: resolvedOriginX.rounded(),
                y: (screen.maxY - notchHeight).rounded(),
                width: resolvedWidth.rounded(),
                height: notchHeight.rounded()
            )
            return NotchGeometry(
                kind: .hardware,
                edge: .top,
                alongOffset: 0,
                screenFrame: screen,
                notchRect: rect,
                menuBarHeight: max(menuHeight, notchHeight),
                cameraClearance: notchHeight,
                displayID: metrics.displayID
            )
        }

        // 2. Simulated MacBook Pro camera notch preview on top-center of a non-notch screen.
        if edge == .top && simulateNotch && abs(clampedOffset) < 1.0 {
            let notchWidth = fallbackNotchWidth(for: screen.width)
            let notchHeight = min(max(menuHeight > 0 ? menuHeight : 34, 32), 38)
            let rect = CGRect(
                x: (screen.midX - notchWidth / 2).rounded(),
                y: (screen.maxY - notchHeight).rounded(),
                width: notchWidth.rounded(),
                height: notchHeight.rounded()
            )
            return NotchGeometry(
                kind: .simulated,
                edge: .top,
                alongOffset: 0,
                screenFrame: screen,
                notchRect: rect,
                menuBarHeight: max(menuHeight, notchHeight),
                cameraClearance: notchHeight,
                displayID: metrics.displayID
            )
        }

        // 3. Codenotch-style sleek black notch welded flush to any screen edge (top, right, bottom, left).
        let rect: CGRect
        switch edge {
        case .top:
            let width: CGFloat = 156
            let height: CGFloat = max(30, min(34, menuHeight > 0 ? menuHeight : 32))
            let x = clampCoord(screen.midX - width / 2 + clampedOffset, min: screen.minX + 16, max: screen.maxX - width - 16)
            rect = CGRect(x: x.rounded(), y: (screen.maxY - height).rounded(), width: width, height: height)

        case .bottom:
            let width: CGFloat = 156
            let height: CGFloat = 30
            let x = clampCoord(screen.midX - width / 2 + clampedOffset, min: screen.minX + 16, max: screen.maxX - width - 16)
            rect = CGRect(x: x.rounded(), y: screen.minY.rounded(), width: width, height: height)

        case .right:
            let width: CGFloat = 30
            let height: CGFloat = 124
            let y = clampCoord(screen.midY - height / 2 - clampedOffset, min: screen.minY + 24, max: screen.maxY - height - 24)
            rect = CGRect(x: (screen.maxX - width).rounded(), y: y.rounded(), width: width, height: height)

        case .left:
            let width: CGFloat = 30
            let height: CGFloat = 124
            let y = clampCoord(screen.midY - height / 2 - clampedOffset, min: screen.minY + 24, max: screen.maxY - height - 24)
            rect = CGRect(x: screen.minX.rounded(), y: y.rounded(), width: width, height: height)
        }

        return NotchGeometry(
            kind: .edgeDocked,
            edge: edge,
            alongOffset: clampedOffset,
            screenFrame: screen,
            notchRect: rect,
            menuBarHeight: menuHeight,
            cameraClearance: 0,
            displayID: metrics.displayID
        )
    }

    /// Selects the active target screen from available displays, preferring `preferredDisplayID` if present,
    /// then `activeScreenIndex`, then falling back to the primary screen.
    public static func selectTargetScreen(
        from screens: [ScreenNotchMetrics],
        activeScreenIndex: Int?,
        preferredDisplayID: UInt32? = nil
    ) -> ScreenNotchMetrics? {
        guard !screens.isEmpty else { return nil }
        if let preferredDisplayID,
           let matched = screens.first(where: { $0.displayID == preferredDisplayID }) {
            return matched
        }
        if let index = activeScreenIndex, screens.indices.contains(index) {
            return screens[index]
        }
        return screens[0]
    }

    /// Visible black notch body size (`width x height`) for the requested state on the current edge.
    public func surfaceSize(for state: NotchDockState) -> CGSize {
        let maxW = max(220, screenFrame.width - 32)
        let maxH = max(220, screenFrame.height - 48)
        let earAllowance = earCurlRadius * 2

        if edge.isVertical {
            // Side-edge (`left` / `right`) codenotch proportions: sleek vertical pill that unfolds inward.
            switch state {
            case .collapsed:
                return CGSize(width: 30, height: 124)
            case .peek:
                return CGSize(width: 78, height: min(maxH, 232))
            case .planPreview:
                return CGSize(width: min(maxW, 396), height: min(maxH, 368))
            case .expanded:
                return CGSize(width: min(maxW, 404), height: min(maxH, 468))
            }
        }

        // Horizontal edges (`.top` / `.bottom`), including hardware camera cutout clearance on `.top`.
        switch state {
        case .collapsed:
            if hasCameraCutout {
                // Compact left/right wings flanking the hardware camera cutout.
                let width = min(maxW, notchRect.width + 68 + earAllowance)
                let height = notchRect.height + 2
                return CGSize(width: width.rounded(), height: height.rounded())
            } else {
                return CGSize(width: min(maxW, 156), height: notchRect.height)
            }

        case .peek:
            let baseWidth: CGFloat = hasCameraCutout
                ? max(notchRect.width + 206 + earAllowance, 424)
                : 396
            let width = min(maxW, baseWidth)
            let height: CGFloat = hasCameraCutout ? cameraClearance + 58 : 64
            return CGSize(width: width.rounded(), height: height.rounded())

        case .planPreview:
            let width = min(maxW, hasCameraCutout ? 454 : 434)
            let targetHeight: CGFloat = hasCameraCutout ? cameraClearance + 348 : 344
            return CGSize(width: width.rounded(), height: min(maxH, targetHeight).rounded())

        case .expanded:
            let width = min(maxW, hasCameraCutout ? 452 : 432)
            let targetHeight: CGFloat = hasCameraCutout ? cameraClearance + 462 : 466
            return CGSize(width: width.rounded(), height: min(maxH, targetHeight).rounded())
        }
    }

    /// Size of the pointed codenotch hover tooltip card displayed beside the notch on hover.
    public var hoverTooltipSize: CGSize {
        CGSize(width: 256, height: 92)
    }

    /// Gap between the notch surface and the hover tooltip bubble (including beak tail).
    public var hoverTooltipOffset: CGFloat {
        16
    }

    /// Fixed AppKit window stage frame anchored flush to `edge`, large enough to host every state
    /// (`collapsed`, `peek` + hover tooltip, `planPreview`, `expanded`) and outer glow without resizing mid-spring.
    public func panelStageFrame(glowPadding: CGFloat = 24) -> CGRect {
        let expanded = surfaceSize(for: .expanded)
        let plan = surfaceSize(for: .planPreview)
        let peek = surfaceSize(for: .peek)

        let maxSurfaceW = max(expanded.width, plan.width)
        let maxSurfaceH = max(expanded.height, plan.height)

        let stageWidth: CGFloat
        let stageHeight: CGFloat

        if edge.isVertical {
            // Room for either expanded panel OR peek + pointed hover tooltip beside it.
            let peekPlusTooltipW = peek.width + hoverTooltipOffset + hoverTooltipSize.width + glowPadding
            stageWidth = min(screenFrame.width, max(maxSurfaceW + glowPadding, peekPlusTooltipW))
            stageHeight = min(screenFrame.height, max(maxSurfaceH, peek.height) + glowPadding * 2)
        } else {
            let peekPlusTooltipH = peek.height + hoverTooltipOffset + hoverTooltipSize.height + glowPadding
            stageWidth = min(screenFrame.width, max(maxSurfaceW, hoverTooltipSize.width) + glowPadding * 2)
            stageHeight = min(screenFrame.height, max(maxSurfaceH + glowPadding, peekPlusTooltipH))
        }

        let originX: CGFloat
        let originY: CGFloat

        switch edge {
        case .top:
            originX = Self.clampCoord(notchRect.midX - stageWidth / 2, min: screenFrame.minX, max: screenFrame.maxX - stageWidth)
            originY = screenFrame.maxY - stageHeight
        case .bottom:
            originX = Self.clampCoord(notchRect.midX - stageWidth / 2, min: screenFrame.minX, max: screenFrame.maxX - stageWidth)
            originY = screenFrame.minY
        case .right:
            originX = screenFrame.maxX - stageWidth
            originY = Self.clampCoord(notchRect.midY - stageHeight / 2, min: screenFrame.minY, max: screenFrame.maxY - stageHeight)
        case .left:
            originX = screenFrame.minX
            originY = Self.clampCoord(notchRect.midY - stageHeight / 2, min: screenFrame.minY, max: screenFrame.maxY - stageHeight)
        }

        return CGRect(
            x: originX.rounded(),
            y: originY.rounded(),
            width: stageWidth.rounded(),
            height: stageHeight.rounded()
        )
    }

    /// Exact interactive surface rect in AppKit global screen coordinates for hit-testing,
    /// hover hysteresis, and click-outside dismissal.
    public func interactiveRect(for state: NotchDockState, insetPadding: CGFloat = 0) -> CGRect {
        let size = surfaceSize(for: state)
        let stage = panelStageFrame()
        let rect: CGRect

        switch edge {
        case .top:
            let idealX = notchRect.midX - size.width / 2
            let x = Self.clampCoord(idealX, min: stage.minX, max: stage.maxX - size.width)
            rect = CGRect(x: x, y: screenFrame.maxY - size.height, width: size.width, height: size.height)

        case .bottom:
            let idealX = notchRect.midX - size.width / 2
            let x = Self.clampCoord(idealX, min: stage.minX, max: stage.maxX - size.width)
            rect = CGRect(x: x, y: screenFrame.minY, width: size.width, height: size.height)

        case .right:
            let idealY = notchRect.midY - size.height / 2
            let y = Self.clampCoord(idealY, min: stage.minY, max: stage.maxY - size.height)
            rect = CGRect(x: screenFrame.maxX - size.width, y: y, width: size.width, height: size.height)

        case .left:
            let idealY = notchRect.midY - size.height / 2
            let y = Self.clampCoord(idealY, min: stage.minY, max: stage.maxY - size.height)
            rect = CGRect(x: screenFrame.minX, y: y, width: size.width, height: size.height)
        }

        return insetPadding == 0 ? rect : rect.insetBy(dx: -insetPadding, dy: -insetPadding)
    }

    /// Converts an AppKit global rect into flipped top-left panel-local coordinates for `NSHostingView.hitTest`.
    public func panelLocalRect(fromAppKitGlobal globalRect: CGRect, stageFrame: CGRect? = nil) -> CGRect {
        let stage = stageFrame ?? panelStageFrame()
        return CGRect(
            x: globalRect.minX - stage.minX,
            y: stage.maxY - globalRect.maxY,
            width: globalRect.width,
            height: globalRect.height
        )
    }

    /// Hover tooltip rect in AppKit global coordinates when hovering in `.peek`.
    public func hoverTooltipAppKitRect() -> CGRect {
        let peek = interactiveRect(for: .peek)
        let tip = hoverTooltipSize
        let gap = hoverTooltipOffset
        let stage = panelStageFrame()

        switch edge {
        case .top:
            let x = Self.clampCoord(peek.midX - tip.width / 2, min: stage.minX + 6, max: stage.maxX - tip.width - 6)
            return CGRect(x: x, y: peek.minY - gap - tip.height, width: tip.width, height: tip.height)
        case .bottom:
            let x = Self.clampCoord(peek.midX - tip.width / 2, min: stage.minX + 6, max: stage.maxX - tip.width - 6)
            return CGRect(x: x, y: peek.maxY + gap, width: tip.width, height: tip.height)
        case .right:
            let y = Self.clampCoord(peek.midY - tip.height / 2, min: stage.minY + 6, max: stage.maxY - tip.height - 6)
            return CGRect(x: peek.minX - gap - tip.width, y: y, width: tip.width, height: tip.height)
        case .left:
            let y = Self.clampCoord(peek.midY - tip.height / 2, min: stage.minY + 6, max: stage.maxY - tip.height - 6)
            return CGRect(x: peek.maxX + gap, y: y, width: tip.width, height: tip.height)
        }
    }

    /// Generous hover activation rect around the collapsed notch so moving the pointer
    /// onto the screen edge or MacBook camera notch triggers `.peek` effortlessly.
    public var hoverActivationRect: CGRect {
        let base = interactiveRect(for: .collapsed)
        switch edge {
        case .top:
            return CGRect(x: base.minX - 8, y: base.minY - 8, width: base.width + 16, height: base.height + 10)
        case .bottom:
            return CGRect(x: base.minX - 8, y: base.minY - 2, width: base.width + 16, height: base.height + 10)
        case .right:
            return CGRect(x: base.minX - 10, y: base.minY - 8, width: base.width + 12, height: base.height + 16)
        case .left:
            return CGRect(x: base.minX - 2, y: base.minY - 8, width: base.width + 12, height: base.height + 16)
        }
    }

    private static func fallbackNotchWidth(for screenWidth: CGFloat) -> CGFloat {
        min(210, max(164, (screenWidth * 0.135).rounded()))
    }

    private static func clampCoord(_ value: CGFloat, min lo: CGFloat, max hi: CGFloat) -> CGFloat {
        guard lo <= hi else { return lo }
        return Swift.min(Swift.max(value, lo), hi)
    }
}
