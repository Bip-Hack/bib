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
        return NotchPlacement.panelSize(edge: edge, length: 560, depth: 400)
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
}
