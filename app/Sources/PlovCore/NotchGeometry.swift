import CoreGraphics
import Foundation

// Edge model, placement maths and sticky-edge drag rules adapted from
// codenotch by Vinz (https://github.com/vinzdg/codenotch, MIT License).
// See THIRD_PARTY_NOTICES.md.

/// Presentation posture for the Bib buddy shell.
public enum NotchDockMode: String, Sendable, Equatable, CaseIterable {
    /// Bib lives in the black notch welded to a screen edge (or the hardware notch).
    case notch
    /// Classic draggable floating BuddyPanel window.
    case floating
}

/// Interactive expansion state of the notch.
public enum NotchDockState: String, Sendable, Equatable, CaseIterable {
    /// Folded small tab, flush with the bezel.
    case collapsed
    /// Widened on hover or while Bib is listening, thinking or speaking.
    case peek
    /// Opened by a click: the control deck and the hook toward the chat panel.
    case expanded
}

/// Which screen edge the notch is welded to.
///
/// The edge decides which way the body grows and which way cards leave it:
/// always away from the bezel.
public enum NotchEdge: String, Sendable, Equatable, CaseIterable, Identifiable {
    case top
    case right
    case bottom
    case left

    public var id: String { rawValue }

    /// True when the notch runs down the screen rather than across it.
    public var isVertical: Bool { self == .right || self == .left }

    public var title: String {
        switch self {
        case .top: "Top"
        case .right: "Right"
        case .bottom: "Bottom"
        case .left: "Left"
        }
    }

    /// Where cards and tooltips go: away from the bezel, always.
    public var cardDirection: NotchCardDirection {
        switch self {
        case .right: .leading
        case .left: .trailing
        case .top: .down
        case .bottom: .up
        }
    }
}

/// Which side of the notch body a card sits on.
public enum NotchCardDirection: Sendable, Equatable {
    /// Card to the left of the notch.
    case leading
    /// Card to the right of the notch.
    case trailing
    /// Card above the notch.
    case up
    /// Card below the notch.
    case down
}

/// The one place that knows which way round the axes are.
///
/// Everything else works in stack space: `along` runs the length of the notch,
/// `across` measures inward from the bezel (zero is always the screen edge).
/// Panel coordinates have a top-left origin, like a flipped `NSHostingView`.
public struct NotchPlacement: Sendable, Equatable {
    public let edge: NotchEdge
    public let panelSize: CGSize

    public init(edge: NotchEdge, panelSize: CGSize) {
        self.edge = edge
        self.panelSize = panelSize
    }

    public func point(along: CGFloat, across: CGFloat) -> CGPoint {
        switch edge {
        case .right: CGPoint(x: panelSize.width - across, y: along)
        case .left: CGPoint(x: across, y: along)
        case .top: CGPoint(x: along, y: across)
        case .bottom: CGPoint(x: along, y: panelSize.height - across)
        }
    }

    /// A rect spanning `depth` inward from `across`, so a region anchored at the
    /// bezel never hangs off the far side of it.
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

    public static func panelSize(edge: NotchEdge, length: CGFloat, depth: CGFloat) -> CGSize {
        edge.isVertical
            ? CGSize(width: depth, height: length)
            : CGSize(width: length, height: depth)
    }

    public var panelLength: CGFloat { edge.isVertical ? panelSize.height : panelSize.width }
    public var panelDepth: CGFloat { edge.isVertical ? panelSize.width : panelSize.height }
}

/// The display's own camera housing, measured in points.
public struct HardwareCutout: Sendable, Equatable {
    public var width: CGFloat
    public var height: CGFloat

    public init(width: CGFloat, height: CGFloat) {
        self.width = width
        self.height = height
    }

    /// Preview cutout used by "Simulate Notch" on displays without one
    /// (about the size of a 14-inch MacBook Pro's housing).
    public static let simulated = HardwareCutout(width: 190, height: 32)

    /// Measured from the two menu-bar strips either side of the notch. The
    /// strips keep reporting the notch's height even when `safeAreaTop`
    /// collapses with an auto-hidden menu bar, so the deepest of the three wins.
    public static func measure(
        screenWidth: CGFloat,
        safeAreaTop: CGFloat,
        auxiliaryLeft: CGRect?,
        auxiliaryRight: CGRect?
    ) -> HardwareCutout? {
        guard let left = auxiliaryLeft, let right = auxiliaryRight else { return nil }
        let width = screenWidth - left.width - right.width
        let height = max(safeAreaTop, left.height, right.height)
        guard width > 0, height > 0, width < screenWidth * 0.6 else { return nil }
        return HardwareCutout(width: width.rounded(), height: height.rounded())
    }
}

/// What the notch is showing. Derived from the dock state and Bib's activity.
public enum NotchPresentation: String, Sendable, Equatable, CaseIterable {
    /// Folded tab: Bib's ghost and a status dot.
    case folded
    /// Hover: Bib's name and how to talk to it.
    case peek
    /// Live voice stage: listening, thinking, speaking or waiting for approval.
    case stage
    /// Opened by a click: control deck.
    case open

    public static func resolve(dockState: NotchDockState, activity: BibNotchActivity) -> NotchPresentation {
        switch dockState {
        case .expanded:
            return activity == .awaitingApproval ? .stage : .open
        case .peek:
            return activity.isLive ? .stage : .peek
        case .collapsed:
            return activity.isLive ? .stage : .folded
        }
    }
}

/// Bib's live state as the notch shows it, in priority order.
public enum BibNotchActivity: String, Sendable, Equatable, CaseIterable {
    case idle
    case listening
    case thinking
    case speaking
    case awaitingApproval
    case pointing
    case paused

    /// States that hold the voice stage open on their own.
    public var isLive: Bool {
        switch self {
        case .listening, .thinking, .speaking, .awaitingApproval, .pointing: true
        case .idle, .paused: false
        }
    }

    public var label: String {
        switch self {
        case .idle: "BIP"
        case .listening: "Listening"
        case .thinking: "Thinking"
        case .speaking: "Speaking"
        case .awaitingApproval: "Needs you"
        case .pointing: "Look here"
        case .paused: "Paused"
        }
    }

    public static func resolve(
        isVoiceListening: Bool,
        isWorking: Bool,
        isVoiceSpeaking: Bool,
        hasPendingApproval: Bool,
        hasVisibleTarget: Bool,
        isPaused: Bool
    ) -> BibNotchActivity {
        if hasPendingApproval { return .awaitingApproval }
        if isVoiceListening { return .listening }
        if isVoiceSpeaking { return .speaking }
        if isWorking { return .thinking }
        if hasVisibleTarget { return .pointing }
        if isPaused { return .paused }
        return .idle
    }
}

/// Every size the notch uses, in one place, plus the maths that places the
/// panel on a screen. Pure, so every edge and display can be tested.
public enum NotchLayout {
    /// Body length (along the bezel) and depth (in from it).
    public struct BodySize: Sendable, Equatable {
        public var length: CGFloat
        public var depth: CGFloat

        public init(length: CGFloat, depth: CGFloat) {
            self.length = length
            self.depth = depth
        }
    }

    // Flare where the body meets the bezel, and the corner at its far side.
    // Same proportions as codenotch (curl 103px, corner 78.8px at 44/117 pt/px),
    // trimmed for Bib's smaller folded tab.
    public static let curlRadius: CGFloat = 14
    public static let cornerRadius: CGFloat = 12
    /// Smaller inverse fillet used while the body is joined to a hardware notch,
    /// which is moulded into the bezel rather than flared out of it.
    public static let cutoutFilletRadius: CGFloat = 7

    /// Gap between the body's far side and a card's tail tip.
    public static let cardGap: CGFloat = 8
    public static let cardTailLength: CGFloat = 10
    public static let planCardSize = BodySize(length: 336, depth: 248)
    public static let tooltipSize = BodySize(length: 236, depth: 70)
    public static let clearPillSize = CGSize(width: 76, height: 26)

    /// Wing widths (one side) when joined to a hardware notch.
    public static let foldedWing: CGFloat = 50
    public static let peekWing: CGFloat = 104
    public static let stageWing: CGFloat = 96
    /// Nothing is drawn closer than this to the camera cutout.
    public static let cutoutClearance: CGFloat = 10

    /// The usable content box on each wing of a body joined to a hardware notch.
    public struct WingMetrics: Sendable, Equatable {
        /// Inset from the outer (flared) end of the wing.
        public var outerInset: CGFloat
        /// Width available for content on one wing.
        public var contentWidth: CGFloat
        /// Gap kept clear between content and the cutout edge.
        public var cutoutClearance: CGFloat
    }

    /// Splits a joined body into two wings either side of the camera. Content laid out in
    /// `contentWidth` can never reach the cutout: outer + content + clearance == wing.
    public static func wingMetrics(bodyLength: CGFloat, cutoutWidth: CGFloat) -> WingMetrics {
        let wing = max(0, (bodyLength - cutoutWidth) / 2)
        let outer = min(cutoutFilletRadius + 8, wing)
        let clearance = min(cutoutClearance, max(0, wing - outer))
        return WingMetrics(
            outerInset: outer,
            contentWidth: max(0, wing - outer - clearance),
            cutoutClearance: clearance
        )
    }

    /// Below this much glass under the black band, the body is drawn solid black: a few
    /// points of frosted lip under the menu bar read as a grey smear, not as glass.
    public static let minimumGlassDepth: CGFloat = 16
    /// Menu bar height assumed when the menu bar is auto-hidden and the screen reports none.
    public static let fallbackMenuBarHeight: CGFloat = 24

    /// Depth, in points from the bezel, that a body welded to the top edge keeps pure `#000`.
    ///
    /// The band is the hardware notch's height when the body is joined to one (on notch Macs
    /// that is the menu bar's height), otherwise the menu bar's height, so the body reads as
    /// one piece of black with the camera housing and the menu bar line. The black-to-glass
    /// melt starts only below it. Returns `nil` for side and bottom edges, which have no menu
    /// bar to match and keep their own proportional melt.
    public static func solidBandDepth(
        edge: NotchEdge,
        cutout: HardwareCutout?,
        menuBarHeight: CGFloat,
        bodyDepth: CGFloat
    ) -> CGFloat? {
        guard edge == .top, bodyDepth > 0 else { return nil }
        let menuBar = menuBarHeight > 0 ? menuBarHeight : fallbackMenuBarHeight
        let band = cutout?.height ?? menuBar
        guard bodyDepth - band >= minimumGlassDepth else { return bodyDepth }
        return band
    }

    /// Where, as fractions of the body's depth from the bezel, a welded body's iridescent rim
    /// fades in. The rim stays out of the black band so the band never glows next to the
    /// camera housing; a body that is all band keeps only a short glow along its lower edge.
    public static func rimFadeRange(bandDepth: CGFloat, bodyDepth: CGFloat) -> ClosedRange<CGFloat> {
        let depth = max(1, bodyDepth)
        let end = min(depth, bandDepth + 10)
        let start = max(0, min(bandDepth, end - 5))
        return (start / depth)...(end / depth)
    }

    /// The hover region around the folded tab is larger than the tab itself.
    public static let foldedHotZone: CGFloat = 12

    /// How close to the hardware notch's middle a dragged notch snaps into it.
    public static let cutoutMagnet: CGFloat = 90

    /// Fixed panel per orientation, large enough for every presentation plus the
    /// plan card, so the window is never resized while a spring is running.
    public static func panelSize(for edge: NotchEdge) -> CGSize {
        if edge.isVertical {
            return NotchPlacement.panelSize(edge: edge, length: 460, depth: 440)
        }
        return NotchPlacement.panelSize(edge: edge, length: 680, depth: 400)
    }

    public static func bodySize(
        edge: NotchEdge,
        presentation: NotchPresentation,
        cutout: HardwareCutout?
    ) -> BodySize {
        if let cutout, edge == .top {
            // Joined to the hardware notch: wings either side of the camera.
            switch presentation {
            // Each wing is sized so its content clears the camera by `cutoutClearance`
            // (see `wingMetrics`): folded holds small eyes, peek eyes + name, stage eyes
            // on the left and the live indicator on the right.
            case .folded:
                return BodySize(length: cutout.width + 2 * Self.foldedWing, depth: cutout.height)
            case .peek:
                return BodySize(length: cutout.width + 2 * Self.peekWing, depth: cutout.height)
            case .stage:
                return BodySize(length: cutout.width + 2 * Self.stageWing, depth: cutout.height)
            case .open:
                return BodySize(length: max(460, cutout.width + 2 * 130), depth: cutout.height + 106)
            }
        }
        if edge.isVertical {
            switch presentation {
            case .folded: return BodySize(length: 72, depth: 30)
            case .peek: return BodySize(length: 118, depth: 44)
            case .stage: return BodySize(length: 152, depth: 48)
            case .open: return BodySize(length: 180, depth: 300)
            }
        }
        switch presentation {
        case .folded: return BodySize(length: 88, depth: 28)
        case .peek: return BodySize(length: 236, depth: 34)
        case .stage: return BodySize(length: 304, depth: 36)
        case .open: return BodySize(length: 400, depth: 142)
        }
    }

    /// The body inside the panel: centred along it, flush with the bezel.
    public static func bodyRect(panelSize: CGSize, edge: NotchEdge, body: BodySize) -> CGRect {
        let placement = NotchPlacement(edge: edge, panelSize: panelSize)
        let along = ((placement.panelLength - body.length) / 2).rounded()
        return placement.rect(along: along, across: 0, length: body.length, depth: body.depth)
    }

    /// A card of `card` size beside the body, away from the bezel, centred on it.
    /// Its tail starts `cardGap` from the body.
    public static func cardRect(
        panelSize: CGSize,
        edge: NotchEdge,
        body: BodySize,
        card: BodySize,
        extraGap: CGFloat = 0
    ) -> CGRect {
        let placement = NotchPlacement(edge: edge, panelSize: panelSize)
        let along = ((placement.panelLength - card.length) / 2).rounded()
        let across = body.depth + cardGap + extraGap
        return placement.rect(along: along, across: across, length: card.length, depth: card.depth)
    }

    /// The largest along-offset (from the edge's middle) that keeps the whole
    /// panel on the screen.
    public static func maxAlongOffset(screen: CGRect, edge: NotchEdge) -> CGFloat {
        let placement = NotchPlacement(edge: edge, panelSize: panelSize(for: edge))
        let edgeLength = edge.isVertical ? screen.height : screen.width
        return max(0, (edgeLength - placement.panelLength) / 2)
    }

    public static func clampedAlongOffset(_ offset: CGFloat, screen: CGRect, edge: NotchEdge) -> CGFloat {
        let limit = maxAlongOffset(screen: screen, edge: edge)
        return min(max(offset, -limit), limit)
    }

    /// Whether a notch at `alongOffset` on `edge` joins the hardware notch.
    public static func joinsCutout(edge: NotchEdge, alongOffset: CGFloat, cutout: HardwareCutout?) -> Bool {
        guard edge == .top, cutout != nil else { return false }
        return abs(alongOffset) <= cutoutMagnet
    }

    /// The panel frame in AppKit global coordinates (bottom-left origin).
    ///
    /// `alongOffset` runs right of the middle on a horizontal edge and *down*
    /// from the middle on a vertical one, the measure codenotch places by.
    public static func panelFrame(screen: CGRect, edge: NotchEdge, alongOffset: CGFloat) -> CGRect {
        let size = panelSize(for: edge)
        let offset = clampedAlongOffset(alongOffset, screen: screen, edge: edge)
        let origin: CGPoint
        switch edge {
        case .top:
            origin = CGPoint(x: screen.midX + offset - size.width / 2, y: screen.maxY - size.height)
        case .bottom:
            origin = CGPoint(x: screen.midX + offset - size.width / 2, y: screen.minY)
        case .right:
            origin = CGPoint(x: screen.maxX - size.width, y: screen.midY - offset - size.height / 2)
        case .left:
            origin = CGPoint(x: screen.minX, y: screen.midY - offset - size.height / 2)
        }
        return CGRect(origin: CGPoint(x: origin.x.rounded(), y: origin.y.rounded()), size: size)
    }

    /// Converts a rect in panel coordinates (top-left origin) to AppKit global
    /// coordinates for the given panel frame.
    public static func globalRect(_ local: CGRect, panelFrame: CGRect) -> CGRect {
        CGRect(
            x: panelFrame.minX + local.minX,
            y: panelFrame.maxY - local.maxY,
            width: local.width,
            height: local.height
        )
    }

    // MARK: - Dragging round the screen

    /// How much nearer another edge the pointer has to be before the notch goes
    /// round onto it, so a pointer near a corner does not flip between the two.
    public static let edgeSwitchMargin: CGFloat = 40

    /// How far `point` is from `edge` of `frame`, into the screen.
    public static func distance(from edge: NotchEdge, of point: CGPoint, on frame: CGRect) -> CGFloat {
        switch edge {
        case .top: frame.maxY - point.y
        case .bottom: point.y - frame.minY
        case .left: point.x - frame.minX
        case .right: frame.maxX - point.x
        }
    }

    /// The edge the notch belongs on for a pointer at `pointer`: the one it is
    /// on, unless another is nearer by more than `edgeSwitchMargin`.
    public static func stickyEdge(current: NotchEdge, pointer: CGPoint, frame: CGRect) -> NotchEdge {
        let nearest = NotchEdge.allCases.min {
            distance(from: $0, of: pointer, on: frame) < distance(from: $1, of: pointer, on: frame)
        } ?? current
        let here = distance(from: current, of: pointer, on: frame)
        let there = distance(from: nearest, of: pointer, on: frame)
        return there + edgeSwitchMargin < here ? nearest : current
    }

    /// The along-offset that centres the notch on `point`.
    public static func alongOffset(on edge: NotchEdge, at point: CGPoint, frame: CGRect) -> CGFloat {
        edge.isVertical ? frame.midY - point.y : point.x - frame.midX
    }

    /// Picks the screen a notch should live on: the saved display if it is
    /// still connected, otherwise the one at `fallbackIndex`, otherwise the first.
    public static func selectScreenIndex(
        identifiers: [String?],
        preferred: String?,
        fallbackIndex: Int?
    ) -> Int? {
        guard !identifiers.isEmpty else { return nil }
        if let preferred, let match = identifiers.firstIndex(where: { $0 == preferred }) {
            return match
        }
        if let fallbackIndex, identifiers.indices.contains(fallbackIndex) {
            return fallbackIndex
        }
        return 0
    }

    /// One frame of a critically-tuned spring: how far to move toward a target
    /// `gap` away, and the velocity after. Two half steps keep a stiff spring
    /// steady at a slow frame. Same integrator codenotch drags with.
    public static func springStep(
        gap: CGFloat,
        velocity: CGFloat,
        elapsed: CGFloat,
        response: CGFloat,
        damping: CGFloat
    ) -> (moved: CGFloat, velocity: CGFloat) {
        let omega = 2 * .pi / response
        var moved: CGFloat = 0
        var currentVelocity = velocity
        for _ in 0..<2 {
            let dt = elapsed / 2
            let acceleration = omega * omega * (gap - moved) - 2 * damping * omega * currentVelocity
            currentVelocity += acceleration * dt
            moved += currentVelocity * dt
        }
        return (moved, currentVelocity)
    }

    // MARK: - Free-floating buddy & magnetic notch morph

    /// Compact floating buddy sizes for each presentation when living freely outside the notch.
    public static func floatingBodySize(for presentation: NotchPresentation) -> BodySize {
        switch presentation {
        case .folded: BodySize(length: 64, depth: 46)
        case .peek: BodySize(length: 186, depth: 46)
        case .stage: BodySize(length: 236, depth: 48)
        case .open: BodySize(length: 380, depth: 142)
        }
    }

    /// Corner radius of the free-floating squircle/pill buddy (`dockBlend == 0`).
    public static func floatingCornerRadius(for presentation: NotchPresentation) -> CGFloat {
        switch presentation {
        case .folded: 21
        case .peek: 22
        case .stage: 23
        case .open: 24
        }
    }

    /// Default initial free-floating center when popped out of the notch via menu/command
    /// with no previously saved floating coordinates: upper-right workspace clear of the menu bar.
    public static func defaultFloatingCenter(screenFrame: CGRect, visibleFrame: CGRect) -> CGPoint {
        let candidate = CGPoint(
            x: visibleFrame.maxX - 88,
            y: visibleFrame.maxY - 68
        )
        return clampedFloatingCenter(candidate, screenFrame: screenFrame, visibleFrame: visibleFrame)
    }

    /// Clamps a free-floating buddy center inside `visibleFrame` so BIP never hides off-screen,
    /// under the Dock, or behind the menu bar strip.
    public static func clampedFloatingCenter(
        _ center: CGPoint,
        screenFrame: CGRect,
        visibleFrame: CGRect,
        bodySize: BodySize = BodySize(length: 64, depth: 46),
        margin: CGFloat = 14
    ) -> CGPoint {
        let usable = visibleFrame.width > 0 && visibleFrame.height > 0 ? visibleFrame : screenFrame
        let halfW = bodySize.length / 2
        let halfH = bodySize.depth / 2
        let minX = usable.minX + halfW + margin
        let maxX = max(minX, usable.maxX - halfW - margin)
        let minY = usable.minY + halfH + margin
        let topClearance = min(usable.maxY - halfH - 8, screenFrame.maxY - halfH - 36)
        let maxY = max(minY, topClearance)
        return CGPoint(
            x: min(max(center.x, minX), maxX),
            y: min(max(center.y, minY), maxY)
        )
    }

    /// Soft progressive boundary resistance (WWDC Designing Fluid Interfaces rubber-band curve).
    public static func rubberBand(overshoot: CGFloat, dimension: CGFloat, constant: CGFloat = 0.52) -> CGFloat {
        guard dimension > 0, overshoot != 0 else { return 0 }
        let sign: CGFloat = overshoot < 0 ? -1 : 1
        let absOvershoot = abs(overshoot)
        let resisted = (absOvershoot * dimension * constant) / (dimension + constant * absOvershoot)
        return sign * resisted
    }

    /// Applies soft rubber-band resistance when dragging past the safe visible bounds.
    public static func rubberBandedFloatingCenter(
        _ center: CGPoint,
        screenFrame: CGRect,
        visibleFrame: CGRect,
        bodySize: BodySize = BodySize(length: 64, depth: 46),
        margin: CGFloat = 14
    ) -> CGPoint {
        let clamped = clampedFloatingCenter(
            center,
            screenFrame: screenFrame,
            visibleFrame: visibleFrame,
            bodySize: bodySize,
            margin: margin
        )
        // Do not rubber-band upward near the top edge so approaching the top-center notch feels unhindered.
        let rawY = center.y > clamped.y
            ? min(center.y, screenFrame.maxY - bodySize.depth / 2)
            : clamped.y + rubberBand(overshoot: center.y - clamped.y, dimension: 72)
        return CGPoint(
            x: clamped.x + rubberBand(overshoot: center.x - clamped.x, dimension: 72),
            y: rawY
        )
    }

    /// Encodes a floating buddy center as normalized `[0...1]` screen coordinates so placement
    /// survives resolution changes and display fallback cleanly.
    public static func normalizedFloatingPosition(center: CGPoint, screenFrame: CGRect) -> CGPoint {
        let safeW = max(1, screenFrame.width)
        let safeH = max(1, screenFrame.height)
        return CGPoint(
            x: min(max((center.x - screenFrame.minX) / safeW, 0), 1),
            y: min(max((center.y - screenFrame.minY) / safeH, 0), 1)
        )
    }

    /// Validated launch-time placement decision.
    ///
    /// If the saved display UUID is disconnected, or a persisted floating/docked position
    /// is off-screen or hugging a corner/edge (for example `normX = 0.03, normY = 0.04`),
    /// launch snaps cleanly back to the top-center notch of the main display so BIP is
    /// never invisible after relaunch.
    public struct LaunchPlacementResolution: Equatable, Sendable {
        public let screenIndex: Int
        public let isFloating: Bool
        public let edge: NotchEdge
        public let alongOffset: CGFloat
        public let floatingNormalizedPosition: CGPoint?
        public let snappedBackToMainNotch: Bool

        public init(
            screenIndex: Int,
            isFloating: Bool,
            edge: NotchEdge,
            alongOffset: CGFloat,
            floatingNormalizedPosition: CGPoint?,
            snappedBackToMainNotch: Bool
        ) {
            self.screenIndex = screenIndex
            self.isFloating = isFloating
            self.edge = edge
            self.alongOffset = alongOffset
            self.floatingNormalizedPosition = floatingNormalizedPosition
            self.snappedBackToMainNotch = snappedBackToMainNotch
        }
    }

    public static func resolveLaunchPlacement(
        connectedIdentifiers: [String?],
        screenFrames: [CGRect],
        visibleFrames: [CGRect],
        mainIndex: Int?,
        savedDisplayIdentifier: String?,
        savedIsFloating: Bool,
        savedFloatingNormalized: CGPoint?,
        savedEdge: NotchEdge = .top,
        savedAlongOffset: CGFloat = 0,
        bodySize: BodySize = BodySize(length: 64, depth: 46)
    ) -> LaunchPlacementResolution {
        let count = min(connectedIdentifiers.count, min(screenFrames.count, visibleFrames.count))
        let resolvedMain: Int = {
            if let mainIndex, mainIndex >= 0, mainIndex < count { return mainIndex }
            return 0
        }()
        func snapToMainNotch() -> LaunchPlacementResolution {
            LaunchPlacementResolution(
                screenIndex: resolvedMain,
                isFloating: false,
                edge: .top,
                alongOffset: 0,
                floatingNormalizedPosition: nil,
                snappedBackToMainNotch: true
            )
        }

        guard count > 0 else {
            return LaunchPlacementResolution(
                screenIndex: 0,
                isFloating: false,
                edge: .top,
                alongOffset: 0,
                floatingNormalizedPosition: nil,
                snappedBackToMainNotch: savedIsFloating || savedDisplayIdentifier != nil
            )
        }

        // 1. Saved display missing -> snap back to the notch of the main display.
        let targetIndex: Int
        if let savedID = savedDisplayIdentifier, !savedID.isEmpty {
            guard let matched = (0..<count).first(where: { connectedIdentifiers[$0] == savedID }) else {
                return snapToMainNotch()
            }
            targetIndex = matched
        } else {
            targetIndex = resolvedMain
        }

        let screenFrame = screenFrames[targetIndex]
        let visibleFrame = visibleFrames[targetIndex]
        let usable = visibleFrame.width > 0 && visibleFrame.height > 0 ? visibleFrame : screenFrame

        // 2. Floating mode: reject missing, NaN, out-of-range, or edge/corner-hugging normalized positions.
        if savedIsFloating {
            guard let norm = savedFloatingNormalized,
                  norm.x.isFinite, norm.y.isFinite else {
                return snapToMainNotch()
            }
            let minNormMargin: CGFloat = 0.08
            if norm.x < minNormMargin || norm.x > (1.0 - minNormMargin)
                || norm.y < minNormMargin || norm.y > (1.0 - minNormMargin) {
                return snapToMainNotch()
            }

            let rawCenter = CGPoint(
                x: screenFrame.minX + norm.x * screenFrame.width,
                y: screenFrame.minY + norm.y * screenFrame.height
            )
            let halfW = bodySize.length / 2
            let halfH = bodySize.depth / 2
            let minX = usable.minX + halfW + 24
            let maxX = usable.maxX - halfW - 24
            let minY = usable.minY + halfH + 24
            let maxY = min(usable.maxY - halfH - 16, screenFrame.maxY - halfH - 40)
            if minX > maxX || minY > maxY
                || rawCenter.x < minX || rawCenter.x > maxX
                || rawCenter.y < minY || rawCenter.y > maxY {
                return snapToMainNotch()
            }

            return LaunchPlacementResolution(
                screenIndex: targetIndex,
                isFloating: true,
                edge: .top,
                alongOffset: 0,
                floatingNormalizedPosition: norm,
                snappedBackToMainNotch: false
            )
        }

        // 3. Docked mode: reject NaN or extreme off-bezel offsets.
        let axisSpan = savedEdge.isVertical ? screenFrame.height : screenFrame.width
        if !savedAlongOffset.isFinite || abs(savedAlongOffset) > max(0, axisSpan * 0.42) {
            return snapToMainNotch()
        }

        return LaunchPlacementResolution(
            screenIndex: targetIndex,
            isFloating: false,
            edge: savedEdge,
            alongOffset: savedAlongOffset,
            floatingNormalizedPosition: nil,
            snappedBackToMainNotch: false
        )
    }

    /// Restores a global floating buddy center from normalized `[0...1]` screen coordinates,
    /// clamped safely inside the current display's `visibleFrame`.
    public static func floatingCenter(
        fromNormalized normalized: CGPoint,
        screenFrame: CGRect,
        visibleFrame: CGRect,
        bodySize: BodySize = BodySize(length: 64, depth: 46)
    ) -> CGPoint {
        let candidate = CGPoint(
            x: screenFrame.minX + min(max(normalized.x, 0), 1) * screenFrame.width,
            y: screenFrame.minY + min(max(normalized.y, 0), 1) * screenFrame.height
        )
        return clampedFloatingCenter(
            candidate,
            screenFrame: screenFrame,
            visibleFrame: visibleFrame,
            bodySize: bodySize
        )
    }

    /// Exponential-decay scroll/throw momentum projection (WWDC Designing Fluid Interfaces).
    public static func projectMomentum(
        position: CGPoint,
        velocity: CGPoint,
        decelerationRate: CGFloat = 0.990
    ) -> CGPoint {
        let factor = (decelerationRate / max(0.0001, 1 - decelerationRate)) / 1000.0
        return CGPoint(
            x: position.x + velocity.x * factor,
            y: position.y + velocity.y * factor
        )
    }

    /// Global center of the docked notch body on `edge` at `alongOffset`.
    public static func dockedBodyCenter(
        screen: CGRect,
        edge: NotchEdge,
        alongOffset: CGFloat,
        presentation: NotchPresentation = .folded,
        cutout: HardwareCutout?
    ) -> CGPoint {
        let joins = joinsCutout(edge: edge, alongOffset: alongOffset, cutout: cutout)
        let placedOffset = joins ? 0 : alongOffset
        let panel = panelFrame(screen: screen, edge: edge, alongOffset: placedOffset)
        let body = bodySize(edge: edge, presentation: presentation, cutout: joins ? cutout : nil)
        let local = bodyRect(panelSize: panel.size, edge: edge, body: body)
        let global = globalRect(local, panelFrame: panel)
        return CGPoint(x: global.midX, y: global.midY)
    }
}

/// Pure magnetic field around the top-center notch (hardware cutout on notched MacBooks,
/// or top-center pseudo-notch on non-notch displays) governing pull-out surface tension,
/// hysteresis breakaway, and magnetic pull-in capture.
public enum NotchMagneticField {
    /// Downward pull distance (pt) before a docked notch breaks free into a floating buddy.
    public static let pullOutBreakawayDistance: CGFloat = 56
    /// Normalized elliptical radius (`0...1`) inside which a free-dragged buddy magnetically snaps in.
    public static let snapInNormalizedRadius: CGFloat = 0.56
    /// Larger exit radius (`> snapInNormalizedRadius`) providing hysteresis so steady hands never chatter.
    public static let snapOutNormalizedRadius: CGFloat = 0.68
    /// Outer vertical reach (pt below the notch center) where subtle magnetic attraction begins.
    public static let outerFieldDepth: CGFloat = 132

    public struct Evaluation: Sendable, Equatable {
        /// Where BIP's center wants to move on this frame.
        public var targetCenter: CGPoint
        /// Target morph blend (`0` = free-floating pebble, `1` = welded notch).
        public var targetDockBlend: CGFloat
        /// `0...1` proximity inside the notch's magnetic field (drives subtle rim/stretch anticipation).
        public var magneticProximity: CGFloat
        /// True while BIP is still held by surface tension when pulling out of a docked state.
        public var isTethered: Bool
        /// True while a free-dragged buddy is captured inside the magnetic notch pocket.
        public var isCapturedInPocket: Bool
        /// Vertical liquid tether stretch (`0...1`) while pulling against notch surface tension.
        public var tetherStretch: CGFloat
        /// Extra downward liquid elongation (pt) while top edge stays welded to `screen.maxY`.
        public var tetherExtraDepth: CGFloat
    }

    /// Top-center notch home in AppKit global coordinates — hardware notch when `cutout != nil`,
    /// or top-center pseudo-notch when `cutout == nil`.
    public static func notchHomeCenter(screenFrame: CGRect, cutout: HardwareCutout?) -> CGPoint {
        let docked = NotchLayout.bodySize(edge: .top, presentation: .folded, cutout: cutout)
        return CGPoint(x: screenFrame.midX, y: screenFrame.maxY - docked.depth / 2)
    }

    public static func outerFieldRadiusX(cutout: HardwareCutout?) -> CGFloat {
        let docked = NotchLayout.bodySize(edge: .top, presentation: .folded, cutout: cutout)
        return max(168, docked.length / 2 + 82)
    }

    /// Normalized elliptical distance from `point` to the top-center notch (`0` at notch home,
    /// `1` at outer magnetic boundary, `> 1` in free open space).
    public static func normalizedDistance(
        from point: CGPoint,
        screenFrame: CGRect,
        cutout: HardwareCutout?
    ) -> CGFloat {
        let home = notchHomeCenter(screenFrame: screenFrame, cutout: cutout)
        let rx = outerFieldRadiusX(cutout: cutout)
        let ry = outerFieldDepth
        let dx = (point.x - home.x) / rx
        let dy = max(0, home.y - point.y) / ry
        return hypot(dx, dy)
    }

    public static func smoothstep(_ edge0: CGFloat, _ edge1: CGFloat, _ x: CGFloat) -> CGFloat {
        guard edge1 != edge0 else { return x >= edge1 ? 1 : 0 }
        let t = min(max((x - edge0) / (edge1 - edge0), 0), 1)
        return t * t * (3 - 2 * t)
    }

    /// Evaluates magnetic notch attraction, pull-out surface tension, and breakaway hysteresis
    /// for a raw desired buddy center (`pointer + grabOffset`).
    public static func evaluate(
        rawCenter: CGPoint,
        screenFrame: CGRect,
        visibleFrame: CGRect,
        cutout: HardwareCutout?,
        dockedEdge: NotchEdge = .top,
        dockedAlongOffset: CGFloat = 0,
        wasTethered: Bool,
        wasCapturedInPocket: Bool
    ) -> Evaluation {
        let topHome = notchHomeCenter(screenFrame: screenFrame, cutout: cutout)

        // 1. Pulling OUT from an initially docked notch or edge (surface tension until breakaway).
        if wasTethered {
            let anchor = NotchLayout.dockedBodyCenter(
                screen: screenFrame,
                edge: dockedEdge,
                alongOffset: dockedAlongOffset,
                presentation: .folded,
                cutout: cutout
            )
            let dockedBody = NotchLayout.bodySize(
                edge: dockedEdge,
                presentation: .folded,
                cutout: NotchLayout.joinsCutout(edge: dockedEdge, alongOffset: dockedAlongOffset, cutout: cutout) ? cutout : nil
            )
            let dx = rawCenter.x - anchor.x
            let dy = rawCenter.y - anchor.y
            let inwardPull: CGFloat = switch dockedEdge {
            case .top: max(0, anchor.y - rawCenter.y)
            case .bottom: max(0, rawCenter.y - anchor.y)
            case .left: max(0, rawCenter.x - anchor.x)
            case .right: max(0, anchor.x - rawCenter.x)
            }
            let alongPull = dockedEdge.isVertical ? abs(dy) : abs(dx)
            let lateralLimit = max(135, dockedBody.length / 2 + 48)

            if inwardPull <= pullOutBreakawayDistance && alongPull <= lateralLimit {
                let pullFrac = min(
                    1,
                    hypot(
                        inwardPull / pullOutBreakawayDistance,
                        max(0, alongPull - dockedBody.length * 0.2) / lateralLimit
                    )
                )
                let topExtraDepth = dockedEdge == .top ? inwardPull * 0.42 : 0
                let tetheredCenter: CGPoint = switch dockedEdge {
                case .top:
                    // Keep top edge 100% flush with `screen.maxY` while bottom elongates downward!
                    CGPoint(
                        x: anchor.x + NotchLayout.rubberBand(overshoot: dx, dimension: 85, constant: 0.34),
                        y: anchor.y - topExtraDepth / 2
                    )
                case .bottom:
                    CGPoint(
                        x: anchor.x + NotchLayout.rubberBand(overshoot: dx, dimension: 110, constant: 0.44),
                        y: anchor.y + inwardPull * 0.36
                    )
                case .left:
                    CGPoint(
                        x: anchor.x + inwardPull * 0.36,
                        y: anchor.y + NotchLayout.rubberBand(overshoot: dy, dimension: 110, constant: 0.44)
                    )
                case .right:
                    CGPoint(
                        x: anchor.x - inwardPull * 0.36,
                        y: anchor.y + NotchLayout.rubberBand(overshoot: dy, dimension: 110, constant: 0.44)
                    )
                }
                return Evaluation(
                    targetCenter: tetheredCenter,
                    targetDockBlend: dockedEdge == .top ? (1.0 - 0.16 * pullFrac) : (1.0 - 0.34 * pullFrac),
                    magneticProximity: 1.0 - 0.3 * pullFrac,
                    isTethered: true,
                    isCapturedInPocket: true,
                    tetherStretch: pullFrac,
                    tetherExtraDepth: topExtraDepth
                )
            }
        }

        // 2. Free 2D dragging — check top-center notch / pseudo-notch magnetic field.
        let normDist = normalizedDistance(from: rawCenter, screenFrame: screenFrame, cutout: cutout)
        let freeTarget = NotchLayout.rubberBandedFloatingCenter(
            rawCenter,
            screenFrame: screenFrame,
            visibleFrame: visibleFrame
        )

        guard normDist < 1.0 else {
            return Evaluation(
                targetCenter: freeTarget,
                targetDockBlend: 0,
                magneticProximity: 0,
                isTethered: false,
                isCapturedInPocket: false,
                tetherStretch: 0,
                tetherExtraDepth: 0
            )
        }

        let isCaptured = wasCapturedInPocket
            ? (normDist <= snapOutNormalizedRadius)
            : (normDist <= snapInNormalizedRadius)
        let proximity = smoothstep(1.0, 0.0, normDist)

        if isCaptured {
            let innerT = smoothstep(snapOutNormalizedRadius, 0.0, normDist)
            let dx = rawCenter.x - topHome.x
            let dy = max(0, topHome.y - rawCenter.y)
            // Keep top edge welded flush to `screen.maxY` inside the pocket while bottom stretches subtly toward pointer.
            let pocketExtraDepth = min(14, dy * 0.18 * (1 - 0.5 * innerT))
            let pocketCenter = CGPoint(
                x: topHome.x + dx * 0.10 * (1 - innerT * 0.6),
                y: topHome.y - pocketExtraDepth / 2
            )
            return Evaluation(
                targetCenter: pocketCenter,
                targetDockBlend: 0.94 + 0.06 * innerT,
                magneticProximity: proximity,
                isTethered: false,
                isCapturedInPocket: true,
                tetherStretch: 0.14 * (1 - innerT),
                tetherExtraDepth: pocketExtraDepth
            )
        } else {
            let pull = 0.34 * pow(proximity, 1.5)
            let pulledCenter = CGPoint(
                x: freeTarget.x + (topHome.x - freeTarget.x) * pull,
                y: freeTarget.y + (topHome.y - freeTarget.y) * pull
            )
            return Evaluation(
                targetCenter: pulledCenter,
                targetDockBlend: 0.34 * pow(proximity, 1.4),
                magneticProximity: proximity,
                isTethered: false,
                isCapturedInPocket: false,
                tetherStretch: 0.28 * proximity,
                tetherExtraDepth: 0
            )
        }
    }

    /// Decides whether releasing at `currentCenter` with `velocity` commits BIP into the notch
    /// (including upward flick momentum projection) or settles freely on the desktop.
    public static func shouldDockOnRelease(
        currentCenter: CGPoint,
        velocity: CGPoint,
        screenFrame: CGRect,
        cutout: HardwareCutout?,
        isTethered: Bool,
        isCapturedInPocket: Bool,
        reduceMotion: Bool = false
    ) -> Bool {
        if isTethered {
            return true
        }
        // Sharp downward throw out of the pocket lets the user flick BIP free.
        if !reduceMotion && velocity.y < -560 {
            return false
        }
        if isCapturedInPocket {
            return true
        }
        guard !reduceMotion, velocity.y > 200 else {
            return false
        }
        let projected = NotchLayout.projectMomentum(
            position: currentCenter,
            velocity: velocity,
            decelerationRate: 0.990
        )
        let projectedDist = normalizedDistance(from: projected, screenFrame: screenFrame, cutout: cutout)
        return projectedDist <= 0.66
    }
}

/// Continuous shape & eye interpolation across `dockBlend` (`0` = floating buddy, `1` = welded notch)
/// so BIP's silhouette and living eyes morph as one continuous surface without view swaps.
public struct BipFloatingMorphMetrics: Sendable, Equatable {
    public var bodyWidth: CGFloat
    public var bodyHeight: CGFloat
    public var flareRadius: CGFloat
    public var farCornerRadius: CGFloat
    public var bezelCornerRadius: CGFloat
    public var bezelHidden: CGFloat
    /// Eye center inside `(0...bodyWidth) x (0...bodyHeight)` in flipped top-left coordinates.
    public var eyeCenter: CGPoint
    /// `size` parameter passed to `BipEyes` (`eyeHeight = size * 0.5`, frame `size * 1.8 x size`).
    public var eyeSize: CGFloat

    public static func resolve(
        edge: NotchEdge,
        presentation: NotchPresentation,
        cutout: HardwareCutout?,
        dockBlend rawBlend: CGFloat,
        extraTetherDepth: CGFloat = 0,
        isTopPanelBridge: Bool = false,
        attachedPanelWidth: CGFloat? = nil,
        notchAnswerDepth: CGFloat? = nil,
        notchAnswerWidth: CGFloat = 460
    ) -> BipFloatingMorphMetrics {
        let blend = min(max(rawBlend, 0), 1)
        let effectiveCutout = (edge == .top) ? cutout : nil

        var dockedBody = NotchLayout.bodySize(
            edge: edge,
            presentation: presentation,
            cutout: effectiveCutout
        )
        if isTopPanelBridge, let attachedPanelWidth, edge == .top {
            let flare = effectiveCutout != nil ? NotchLayout.cutoutFilletRadius : NotchLayout.curlRadius
            dockedBody = NotchLayout.BodySize(
                length: attachedPanelWidth + 2 * flare,
                depth: effectiveCutout?.height ?? 28
            )
        } else if let notchAnswerDepth, edge == .top {
            dockedBody = NotchLayout.BodySize(length: notchAnswerWidth, depth: notchAnswerDepth)
        }

        let dockedRect = edge.isVertical
            ? CGSize(width: dockedBody.depth, height: dockedBody.length)
            : CGSize(width: dockedBody.length, height: dockedBody.depth)

        let freeBody = NotchLayout.floatingBodySize(for: presentation)
        let freeRect = CGSize(width: freeBody.length, height: freeBody.depth)

        let width = freeRect.width + (dockedRect.width - freeRect.width) * blend
        let baseHeight = freeRect.height + (dockedRect.height - freeRect.height) * blend
        let height = baseHeight + max(0, extraTetherDepth)

        let freeCorner = NotchLayout.floatingCornerRadius(for: presentation)
        let dockedCorner: CGFloat = if isTopPanelBridge {
            0
        } else {
            switch presentation {
            case .folded: edge.isVertical ? 11 : 10
            case .peek, .stage: 13
            case .open: 22
            }
        }
        let dockedFlare = effectiveCutout != nil ? NotchLayout.cutoutFilletRadius : NotchLayout.curlRadius

        // Keep all four corners rounded throughout mid-air travel (`0 ... 0.78`);
        // flatten top corners and bloom concave bezel shoulders only as BIP meets the top bezel (`0.78 ... 1.0`).
        let farCorner = freeCorner + (dockedCorner - freeCorner) * blend
        let bezelCorner = freeCorner * max(0, 1 - blend / 0.82)
        let flare = dockedFlare * max(0, (blend - 0.78) / 0.22)
        let hidden = max(0, (blend - 0.80) / 0.20)

        let (freeEyeX, freeEyeY, freeEyeSize): (CGFloat, CGFloat, CGFloat) = switch presentation {
        case .folded:
            (freeRect.width / 2, freeRect.height / 2, 22)
        case .peek:
            (35, freeRect.height / 2, 22)
        case .stage:
            (35, freeRect.height / 2, 22)
        case .open:
            (42, 29, 24)
        }

        let (dockedEyeX, dockedEyeY, dockedEyeSize): (CGFloat, CGFloat, CGFloat) = {
            if let cutout = effectiveCutout {
                let wings = NotchLayout.wingMetrics(bodyLength: dockedRect.width, cutoutWidth: cutout.width)
                switch presentation {
                case .folded:
                    return (wings.outerInset + wings.contentWidth / 2, cutout.height / 2, 14)
                case .peek:
                    let groupWidth: CGFloat = 68
                    let lead = max(0, (wings.contentWidth - groupWidth) / 2)
                    return (wings.outerInset + lead + 18, cutout.height / 2, 20)
                case .stage:
                    return (wings.outerInset + wings.contentWidth / 2, cutout.height / 2, 22)
                case .open:
                    let pad = NotchLayout.curlRadius + 12
                    return (pad + 20, cutout.height / 2, 22)
                }
            } else if edge.isVertical {
                let ends = NotchLayout.curlRadius + 8
                switch presentation {
                case .folded:
                    return (dockedRect.width / 2, ends + 9, 18)
                case .peek, .stage:
                    return (dockedRect.width / 2, ends + 12, 24)
                case .open:
                    return (36, ends + 17, 24)
                }
            } else {
                let ends = NotchLayout.curlRadius + 8
                switch presentation {
                case .folded:
                    return (ends + 16.2, dockedRect.height / 2, 18)
                case .peek, .stage:
                    return (ends + 19.8, dockedRect.height / 2, 22)
                case .open:
                    let pad = NotchLayout.curlRadius + 12
                    return (pad + 23, 29, 26)
                }
            }
        }()

        let freeU = freeEyeX / max(1, freeRect.width)
        let freeV = freeEyeY / max(1, freeRect.height)
        let dockedU = dockedEyeX / max(1, dockedRect.width)
        let dockedV = dockedEyeY / max(1, dockedRect.height)

        // When docking into a hardware camera cutout, part the eyes onto the left wing slightly
        // ahead of vertical entry so the glowing capsules smoothly clear the camera housing.
        let horizontalBlend = effectiveCutout != nil
            ? NotchMagneticField.smoothstep(0.08, 0.80, blend)
            : blend
        let eyeU = freeU + (dockedU - freeU) * horizontalBlend
        let eyeV = freeV + (dockedV - freeV) * blend
        let eyeSize = freeEyeSize + (dockedEyeSize - freeEyeSize) * blend

        return BipFloatingMorphMetrics(
            bodyWidth: width,
            bodyHeight: height,
            flareRadius: flare,
            farCornerRadius: farCorner,
            bezelCornerRadius: bezelCorner,
            bezelHidden: hidden,
            eyeCenter: CGPoint(x: eyeU * width, y: eyeV * height),
            eyeSize: eyeSize
        )
    }
}

/// Velocity-preserving, interruptible 60/120 fps spring-damper kinematics driving BIP's
/// 2D drag tracking, magnetic notch pull-in, pull-out pop, and volume-preserving squash/stretch.
public struct BipNotchDragKinematics: Sendable, Equatable {
    public private(set) var shownCenter: CGPoint
    public private(set) var targetCenter: CGPoint
    public private(set) var velocity: CGPoint = .zero

    public private(set) var dockBlend: CGFloat
    public private(set) var targetDockBlend: CGFloat
    public private(set) var dockBlendVelocity: CGFloat = 0

    /// Signed squash/stretch scalar (`> 0` = vertical stretch / horizontal narrow; `< 0` = vertical squash / horizontal widen).
    public private(set) var deformation: CGFloat = 0
    public private(set) var targetDeformation: CGFloat = 0
    public private(set) var deformationVelocity: CGFloat = 0

    /// Extra downward liquid elongation (pt) while top edge stays flush with `screen.maxY`.
    public private(set) var tetherExtraDepth: CGFloat = 0
    private var targetTetherExtraDepth: CGFloat = 0
    private var tetherExtraDepthVelocity: CGFloat = 0

    public private(set) var grabOffset: CGPoint = .zero
    public private(set) var isDragging: Bool = false
    public private(set) var isSettling: Bool = false
    public private(set) var willDockOnSettle: Bool = true
    public private(set) var isTethered: Bool = true
    public private(set) var isCapturedInPocket: Bool = true
    public private(set) var magneticProximity: CGFloat = 0
    public private(set) var dockedEdge: NotchEdge = .top
    public private(set) var dockedAlongOffset: CGFloat = 0

    public init(initialCenter: CGPoint = .zero, isDocked: Bool = true, edge: NotchEdge = .top, alongOffset: CGFloat = 0) {
        self.shownCenter = initialCenter
        self.targetCenter = initialCenter
        self.dockBlend = isDocked ? 1 : 0
        self.targetDockBlend = isDocked ? 1 : 0
        self.willDockOnSettle = isDocked
        self.isTethered = isDocked
        self.isCapturedInPocket = isDocked
        self.dockedEdge = edge
        self.dockedAlongOffset = alongOffset
    }

    /// Volume-preserving `(scaleX, scaleY)` derived from `deformation`, strictly `1x1` under Reduce Motion.
    public func squashScale(reduceMotion: Bool) -> CGSize {
        guard !reduceMotion else { return CGSize(width: 1, height: 1) }
        let clamped = min(max(deformation, -0.11), 0.13)
        let scaleY = 1.0 + clamped
        let scaleX = 1.0 - clamped * 0.68
        return CGSize(width: scaleX, height: scaleY)
    }

    /// Snaps the kinematics cleanly to a resting state (e.g. display reconfiguration or initial show).
    public mutating func snap(
        to center: CGPoint,
        isDocked: Bool,
        edge: NotchEdge = .top,
        alongOffset: CGFloat = 0
    ) {
        shownCenter = center
        targetCenter = center
        velocity = .zero
        dockBlend = isDocked ? 1 : 0
        targetDockBlend = isDocked ? 1 : 0
        dockBlendVelocity = 0
        deformation = 0
        targetDeformation = 0
        deformationVelocity = 0
        tetherExtraDepth = 0
        targetTetherExtraDepth = 0
        tetherExtraDepthVelocity = 0
        isDragging = false
        isSettling = false
        willDockOnSettle = isDocked
        isTethered = isDocked
        isCapturedInPocket = isDocked
        magneticProximity = 0
        dockedEdge = edge
        dockedAlongOffset = alongOffset
    }

    /// Begins a direct-manipulation drag from the live on-screen `liveCenter` and `liveDockBlend`,
    /// smoothly interrupting any in-flight settle spring with zero positional jump.
    public mutating func beginDrag(
        pointer: CGPoint,
        liveCenter: CGPoint,
        liveDockBlend: CGFloat,
        currentlyDocked: Bool,
        edge: NotchEdge,
        alongOffset: CGFloat
    ) {
        if !isDragging && !isSettling {
            shownCenter = liveCenter
            dockBlend = liveDockBlend
        }
        targetCenter = shownCenter
        targetDockBlend = dockBlend
        grabOffset = CGPoint(x: shownCenter.x - pointer.x, y: shownCenter.y - pointer.y)
        isDragging = true
        isSettling = false
        dockedEdge = edge
        dockedAlongOffset = alongOffset
        // Only start tethered if genuinely docked right now (`dockBlend > 0.72`).
        isTethered = currentlyDocked && dockBlend > 0.72
        isCapturedInPocket = dockBlend > 0.65
    }

    /// Updates the drag target for a new pointer position at 60/120 fps.
    public mutating func updateDrag(
        pointer: CGPoint,
        screenFrame: CGRect,
        visibleFrame: CGRect,
        cutout: HardwareCutout?,
        reduceMotion: Bool = false
    ) {
        guard isDragging else { return }
        let rawCenter = CGPoint(x: pointer.x + grabOffset.x, y: pointer.y + grabOffset.y)
        let prevTethered = isTethered
        let prevCaptured = isCapturedInPocket

        let eval = NotchMagneticField.evaluate(
            rawCenter: rawCenter,
            screenFrame: screenFrame,
            visibleFrame: visibleFrame,
            cutout: cutout,
            dockedEdge: dockedEdge,
            dockedAlongOffset: dockedAlongOffset,
            wasTethered: isTethered,
            wasCapturedInPocket: isCapturedInPocket
        )

        targetCenter = eval.targetCenter
        targetDockBlend = eval.targetDockBlend
        magneticProximity = eval.magneticProximity
        isTethered = eval.isTethered
        isCapturedInPocket = eval.isCapturedInPocket
        targetTetherExtraDepth = reduceMotion ? 0 : eval.tetherExtraDepth

        if !reduceMotion {
            if prevTethered && !eval.isTethered {
                // Pop! Breaking surface tension gives a crisp round rebound impulse.
                deformationVelocity -= 2.4
                dockedEdge = .top
                dockedAlongOffset = 0
            } else if !prevCaptured && eval.isCapturedInPocket {
                // Magnetic snap-in! Subtle horizontal squash impulse as BIP meets the notch pocket.
                deformationVelocity -= 1.8
                dockedEdge = .top
                dockedAlongOffset = 0
            }
            targetDeformation = eval.tetherStretch * 0.11
        } else {
            if prevTethered && !eval.isTethered {
                dockedEdge = .top
                dockedAlongOffset = 0
            } else if !prevCaptured && eval.isCapturedInPocket {
                dockedEdge = .top
                dockedAlongOffset = 0
            }
            deformation = 0
            targetDeformation = 0
            deformationVelocity = 0
        }
    }

    /// Ends the active drag, projecting release velocity to commit either into the notch
    /// or to a clamped free-floating resting spot on `screenFrame`.
    @discardableResult
    public mutating func endDrag(
        releaseVelocity: CGPoint,
        screenFrame: CGRect,
        visibleFrame: CGRect,
        cutout: HardwareCutout?,
        reduceMotion: Bool = false
    ) -> Bool {
        isDragging = false
        isSettling = true
        targetDeformation = 0
        targetTetherExtraDepth = 0
        magneticProximity = 0

        let docks = NotchMagneticField.shouldDockOnRelease(
            currentCenter: targetCenter,
            velocity: releaseVelocity,
            screenFrame: screenFrame,
            cutout: cutout,
            isTethered: isTethered,
            isCapturedInPocket: isCapturedInPocket,
            reduceMotion: reduceMotion
        )
        willDockOnSettle = docks

        // Hand off finger velocity seamlessly into the settle spring (capped to avoid wild overshoots).
        if !reduceMotion {
            let maxSpeed: CGFloat = 2400
            let speed = hypot(releaseVelocity.x, releaseVelocity.y)
            let scale = speed > maxSpeed ? maxSpeed / speed : 1
            velocity = CGPoint(
                x: 0.45 * velocity.x + 0.55 * releaseVelocity.x * scale,
                y: 0.45 * velocity.y + 0.55 * releaseVelocity.y * scale
            )
        } else {
            velocity = .zero
        }

        if docks {
            let settleEdge = isTethered ? dockedEdge : .top
            let settleOffset: CGFloat = (isTethered && !NotchLayout.joinsCutout(edge: settleEdge, alongOffset: dockedAlongOffset, cutout: cutout) && settleEdge != .top)
                ? dockedAlongOffset
                : 0
            dockedEdge = settleEdge
            dockedAlongOffset = settleOffset
            targetCenter = NotchLayout.dockedBodyCenter(
                screen: screenFrame,
                edge: settleEdge,
                alongOffset: settleOffset,
                presentation: .folded,
                cutout: cutout
            )
            targetDockBlend = 1.0
            if !reduceMotion && dockBlend < 0.92 {
                // Gentle landing squash against the bezel as BIP flows into the notch.
                deformationVelocity -= 1.6
            }
        } else {
            let dropOrigin = targetCenter
            let projected = reduceMotion
                ? dropOrigin
                : NotchLayout.projectMomentum(position: dropOrigin, velocity: releaseVelocity, decelerationRate: 0.982)
            targetCenter = NotchLayout.clampedFloatingCenter(
                projected,
                screenFrame: screenFrame,
                visibleFrame: visibleFrame
            )
            targetDockBlend = 0.0
            isTethered = false
            isCapturedInPocket = false
        }

        return docks
    }

    /// Programmatically triggers a smooth spring flight into the top-center notch or out to `floatingDestination`.
    public mutating func animateTransition(
        toDocked docks: Bool,
        destination: CGPoint,
        edge: NotchEdge = .top,
        alongOffset: CGFloat = 0,
        reduceMotion: Bool = false
    ) {
        isDragging = false
        isSettling = true
        willDockOnSettle = docks
        dockedEdge = edge
        dockedAlongOffset = alongOffset
        isTethered = docks
        isCapturedInPocket = docks
        magneticProximity = 0
        targetCenter = destination
        targetDockBlend = docks ? 1.0 : 0.0
        targetDeformation = 0
        targetTetherExtraDepth = 0
        if !reduceMotion {
            deformationVelocity += docks ? -1.5 : 1.4
        } else {
            velocity = .zero
            dockBlendVelocity = 0
            deformation = 0
            deformationVelocity = 0
        }
    }

    /// Advances all coupled springs by one frame (`dt` seconds). Returns `true` once fully settled.
    @discardableResult
    public mutating func step(dt rawDt: CGFloat, reduceMotion: Bool = false) -> Bool {
        let dt = min(max(rawDt, 1.0 / 240.0), 1.0 / 30.0)

        if reduceMotion {
            if isDragging {
                shownCenter = targetCenter
                velocity = .zero
                let blendStep = NotchLayout.springStep(
                    gap: targetDockBlend - dockBlend,
                    velocity: dockBlendVelocity,
                    elapsed: dt,
                    response: 0.14,
                    damping: 1.0
                )
                dockBlend = min(max(dockBlend + blendStep.moved, 0), 1)
                dockBlendVelocity = blendStep.velocity
                deformation = 0
                deformationVelocity = 0
                tetherExtraDepth = 0
                tetherExtraDepthVelocity = 0
                return false
            }
            let xStep = NotchLayout.springStep(gap: targetCenter.x - shownCenter.x, velocity: velocity.x, elapsed: dt, response: 0.16, damping: 1.0)
            let yStep = NotchLayout.springStep(gap: targetCenter.y - shownCenter.y, velocity: velocity.y, elapsed: dt, response: 0.16, damping: 1.0)
            let bStep = NotchLayout.springStep(gap: targetDockBlend - dockBlend, velocity: dockBlendVelocity, elapsed: dt, response: 0.16, damping: 1.0)
            shownCenter.x += xStep.moved
            shownCenter.y += yStep.moved
            velocity = CGPoint(x: xStep.velocity, y: yStep.velocity)
            dockBlend = min(max(dockBlend + bStep.moved, 0), 1)
            dockBlendVelocity = bStep.velocity
            deformation = 0
            deformationVelocity = 0
            tetherExtraDepth = 0
            tetherExtraDepthVelocity = 0

            if isSettling,
               hypot(targetCenter.x - shownCenter.x, targetCenter.y - shownCenter.y) < 0.35,
               abs(targetDockBlend - dockBlend) < 0.008 {
                shownCenter = targetCenter
                velocity = .zero
                dockBlend = targetDockBlend
                dockBlendVelocity = 0
                isSettling = false
                return true
            }
            return !isDragging && !isSettling
        }

        let posResponse: CGFloat = isDragging ? 0.15 : (willDockOnSettle ? 0.34 : 0.36)
        let posDamping: CGFloat = isDragging ? 0.88 : (willDockOnSettle ? 0.78 : 0.84)
        let morphResponse: CGFloat = isDragging ? 0.24 : 0.36
        let morphDamping: CGFloat = isDragging ? 0.84 : 0.76

        let xStep = NotchLayout.springStep(
            gap: targetCenter.x - shownCenter.x,
            velocity: velocity.x,
            elapsed: dt,
            response: posResponse,
            damping: posDamping
        )
        let yStep = NotchLayout.springStep(
            gap: targetCenter.y - shownCenter.y,
            velocity: velocity.y,
            elapsed: dt,
            response: posResponse,
            damping: posDamping
        )
        shownCenter.x += xStep.moved
        shownCenter.y += yStep.moved
        velocity = CGPoint(x: xStep.velocity, y: yStep.velocity)

        let bStep = NotchLayout.springStep(
            gap: targetDockBlend - dockBlend,
            velocity: dockBlendVelocity,
            elapsed: dt,
            response: morphResponse,
            damping: morphDamping
        )
        dockBlend = min(max(dockBlend + bStep.moved, 0), 1)
        dockBlendVelocity = bStep.velocity

        // Subtle velocity-coupled elongation in flight + damped squash recovery.
        let flightSpeed = hypot(velocity.x, velocity.y)
        let velocityStretch = isDragging ? 0 : min(0.055, flightSpeed / 14000.0) * (abs(velocity.y) > abs(velocity.x) ? 1 : -0.6)
        let defStep = NotchLayout.springStep(
            gap: (targetDeformation + velocityStretch) - deformation,
            velocity: deformationVelocity,
            elapsed: dt,
            response: 0.26,
            damping: 0.68
        )
        deformation += defStep.moved
        deformationVelocity = defStep.velocity

        let tetherStep = NotchLayout.springStep(
            gap: targetTetherExtraDepth - tetherExtraDepth,
            velocity: tetherExtraDepthVelocity,
            elapsed: dt,
            response: 0.18,
            damping: 0.86
        )
        tetherExtraDepth = max(0, tetherExtraDepth + tetherStep.moved)
        tetherExtraDepthVelocity = tetherStep.velocity

        if isSettling,
           hypot(targetCenter.x - shownCenter.x, targetCenter.y - shownCenter.y) < 0.35,
           hypot(velocity.x, velocity.y) < 8,
           abs(targetDockBlend - dockBlend) < 0.006,
           abs(dockBlendVelocity) < 0.08,
           abs(deformation) < 0.004,
           abs(deformationVelocity) < 0.08,
           tetherExtraDepth < 0.25 {
            shownCenter = targetCenter
            velocity = .zero
            dockBlend = targetDockBlend
            dockBlendVelocity = 0
            deformation = 0
            deformationVelocity = 0
            tetherExtraDepth = 0
            tetherExtraDepthVelocity = 0
            isSettling = false
            return true
        }

        return !isDragging && !isSettling
    }
}

