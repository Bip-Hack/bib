import CoreGraphics
import Foundation

// Notch docking for the notch-eyes mascot. `HardwareCutout.measure` and `NotchDockGeometry.selectScreenIndex`
// are ported from the team repo (Bip-Hack/bib, app/Sources/PlovCore/NotchGeometry.swift, whose edge model was
// adapted from codenotch by Vinz, MIT). The dock state machine is a smaller cousin of the team's
// `NotchDockStateMachine`: Bip only needs floating, hovering over the notch zone, and docked.
// All rectangles are AppKit global coordinates (origin bottom-left, y up).

/// The display's own camera housing, measured in points.
public struct HardwareCutout: Sendable, Equatable {
    public var width: CGFloat
    public var height: CGFloat

    public init(width: CGFloat, height: CGFloat) {
        self.width = width
        self.height = height
    }

    /// Measured from the two menu-bar strips either side of the notch (`NSScreen.auxiliaryTopLeftArea` and
    /// `auxiliaryTopRightArea`). The strips keep reporting the notch's height even when `safeAreaInsets.top`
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

/// Pure geometry of the docked notch band: where it sits, how big it is, and the snap zone around it.
public enum NotchDockGeometry {
    /// How far (pt) around the notch a released drag still snaps in.
    public static let snapDistance: CGFloat = 80
    /// How far (pt) a docked drag must travel before the eyes break free of the notch.
    public static let breakawayDistance: CGFloat = 28
    /// Menu bar height used on screens that do not report one.
    public static let fallbackMenuBarHeight: CGFloat = 24
    /// Width of the black wings either side of the camera housing.
    public static let wingWidth: CGFloat = 32
    /// Band width on a screen without a hardware notch.
    public static let pseudoNotchWidth: CGFloat = 190
    /// Depth (pt) of the eye strip that hangs below the solid band.
    public static let eyeStripDepth: CGFloat = 30
    /// Room (pt) around the body inside the panel for the fur and the hover outline.
    public static let furMargin: CGFloat = 34
    /// Room (pt) under the body for a speech bubble.
    public static let bubbleRoom: CGFloat = 120

    /// The notch the band welds to: the hardware cutout centred on the top edge, or a pseudo-notch at menu bar
    /// height under the menu bar line on a screen without one.
    public static func notchRect(screenFrame: CGRect, cutout: HardwareCutout?, menuBarHeight: CGFloat) -> CGRect {
        let width = cutout?.width ?? pseudoNotchWidth
        let height = cutout?.height ?? (menuBarHeight > 0 ? menuBarHeight : fallbackMenuBarHeight)
        return CGRect(x: screenFrame.midX - width / 2, y: screenFrame.maxY - height, width: width, height: height)
    }

    /// The solid black body when docked: the notch widened by the wings, deep enough to hold the eyes under the
    /// camera housing. Its top edge is the screen's top edge, so it reads as one piece with the notch.
    public static func bodyRect(screenFrame: CGRect, cutout: HardwareCutout?, menuBarHeight: CGFloat) -> CGRect {
        let notch = notchRect(screenFrame: screenFrame, cutout: cutout, menuBarHeight: menuBarHeight)
        let width = notch.width + wingWidth * 2
        let depth = notch.height + eyeStripDepth
        return CGRect(x: notch.midX - width / 2, y: screenFrame.maxY - depth, width: width, height: depth)
    }

    /// Depth of the solid band, equal to the notch's height (the eyes hang just below it).
    public static func solidBandDepth(cutout: HardwareCutout?, menuBarHeight: CGFloat) -> CGFloat {
        cutout?.height ?? (menuBarHeight > 0 ? menuBarHeight : fallbackMenuBarHeight)
    }

    /// The docked panel: the body plus room for the fur at the sides and below, and a bubble under it.
    public static func panelFrame(screenFrame: CGRect, cutout: HardwareCutout?, menuBarHeight: CGFloat) -> CGRect {
        let body = bodyRect(screenFrame: screenFrame, cutout: cutout, menuBarHeight: menuBarHeight)
        let width = max(body.width + furMargin * 2, 340)
        let height = body.height + furMargin + bubbleRoom
        return CGRect(x: body.midX - width / 2, y: screenFrame.maxY - height, width: width, height: height)
    }

    /// The zone a released (or hovering) pointer snaps into: the notch grown by `snapDistance` on the sides and
    /// below, open above (the top edge of the screen).
    public static func snapZone(screenFrame: CGRect, cutout: HardwareCutout?, menuBarHeight: CGFloat) -> CGRect {
        let body = bodyRect(screenFrame: screenFrame, cutout: cutout, menuBarHeight: menuBarHeight)
        return CGRect(
            x: body.minX - snapDistance,
            y: body.minY - snapDistance,
            width: body.width + snapDistance * 2,
            height: body.height + snapDistance + 1
        )
    }

    public static func isInSnapZone(
        _ point: CGPoint,
        screenFrame: CGRect,
        cutout: HardwareCutout?,
        menuBarHeight: CGFloat
    ) -> Bool {
        let zone = snapZone(screenFrame: screenFrame, cutout: cutout, menuBarHeight: menuBarHeight)
        return point.x >= zone.minX && point.x <= zone.maxX && point.y >= zone.minY && point.y <= zone.maxY + 2
    }

    /// Whether a drag that started docked at `start` has travelled far enough to break free.
    public static func breaksAway(from start: CGPoint, to point: CGPoint) -> Bool {
        hypot(point.x - start.x, point.y - start.y) >= breakawayDistance
    }

    /// The screen the notch lives on: the first one with a hardware cutout, otherwise `fallbackIndex`
    /// (the screen under the pointer), otherwise the first.
    public static func dockScreenIndex(hasCutout: [Bool], fallbackIndex: Int?) -> Int? {
        guard !hasCutout.isEmpty else { return nil }
        if let notched = hasCutout.firstIndex(of: true) { return notched }
        if let fallbackIndex, hasCutout.indices.contains(fallbackIndex) { return fallbackIndex }
        return 0
    }

    /// Ported from the team: the saved display if still connected, otherwise `fallbackIndex`, otherwise the first.
    public static func selectScreenIndex(identifiers: [String?], preferred: String?, fallbackIndex: Int?) -> Int? {
        guard !identifiers.isEmpty else { return nil }
        if let preferred, let match = identifiers.firstIndex(where: { $0 == preferred }) {
            return match
        }
        if let fallbackIndex, identifiers.indices.contains(fallbackIndex) {
            return fallbackIndex
        }
        return 0
    }
}

/// Floating, hovering over the notch during a drag (the outline hint is shown), or docked in the notch.
public enum NotchDockPhase: String, Sendable, Equatable, CaseIterable {
    case floating
    case hovering
    case docked
}

/// Pure state machine of the notch dock. The host feeds it drag events with "is the pointer in the snap zone";
/// it answers with the phase to show.
public struct NotchDockStateMachine: Sendable, Equatable {
    public enum Event: Sendable, Equatable {
        /// A free drag moved; `inZone` tells whether the pointer is in the snap zone.
        case dragMoved(inZone: Bool)
        /// A drag ended; `inZone` tells whether the pointer was released in the snap zone.
        case dragEnded(inZone: Bool)
        /// A docked drag travelled past the breakaway distance.
        case pulledOut
        /// The dock no longer applies (another mascot was picked, or the notch screen went away).
        case dockUnavailable
    }

    public private(set) var phase: NotchDockPhase

    public init(phase: NotchDockPhase = .floating) {
        self.phase = phase
    }

    public var isDocked: Bool { phase == .docked }
    public var showsHint: Bool { phase == .hovering }

    @discardableResult
    public mutating func handle(_ event: Event) -> NotchDockPhase {
        switch event {
        case .dragMoved(let inZone):
            if phase != .docked {
                phase = inZone ? .hovering : .floating
            }
        case .dragEnded(let inZone):
            phase = inZone ? .docked : .floating
        case .pulledOut:
            if phase == .docked {
                phase = .floating
            }
        case .dockUnavailable:
            phase = .floating
        }
        return phase
    }
}

/// Persists whether the eyes live in the notch across restarts. The free position is kept by
/// `MascotPositionStore`, which this store never touches.
public struct NotchDockStore {
    public static let dockedKey = "bip.mascot.notchDocked"

    private let defaults: UserDefaults

    public init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
    }

    public var isDocked: Bool {
        defaults.bool(forKey: Self.dockedKey)
    }

    public func save(docked: Bool) {
        defaults.set(docked, forKey: Self.dockedKey)
    }
}
