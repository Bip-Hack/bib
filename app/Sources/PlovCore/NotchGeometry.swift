import CoreGraphics
import Foundation

/// Presentation posture for the Plov buddy shell.
public enum NotchDockMode: String, Sendable, Equatable, CaseIterable {
    /// Docked seamlessly into the MacBook display notch (or top-center pill on non-notch screens).
    case notch
    /// Classic draggable floating BuddyPanel window.
    case floating
}

/// Physical or fallback housing geometry at the top of the target screen.
public enum NotchKind: String, Sendable, Equatable {
    /// Real MacBook display notch detected via macOS safe area & auxiliary menu bar rects.
    case hardware
    /// Synthetic MacBook notch preview for non-notch displays (e.g. Mac Studio).
    case simulated
    /// Graceful non-notch fallback: compact top-center pill anchored beneath the menu bar.
    case topEdgePill
}

/// Interactive expansion state of the notch-docked buddy.
public enum NotchDockState: String, Sendable, Equatable, CaseIterable {
    /// Compact idle capsule merged into the notch bezel.
    case collapsed
    /// Gently widened/dropped status bar shown on hover or while Plov is acting/speaking.
    case peek
    /// Full interactive Buddy surface expanded smoothly out of the notch.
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

    /// True when macOS reports a camera housing inset at the top of the screen.
    public var hasHardwareNotch: Bool {
        safeAreaTopInset > 0
    }

    /// Height occupied by the top menu bar strip on this display.
    public var menuBarHeight: CGFloat {
        max(0, screenFrame.maxY - visibleFrame.maxY)
    }
}

/// Computed notch anchor and per-state layout rects in AppKit global screen coordinates.
public struct NotchGeometry: Sendable, Equatable {
    public let kind: NotchKind
    public let screenFrame: CGRect
    /// Exact rect of the hardware notch, simulated notch, or top-edge pill anchor in AppKit coordinates.
    public let notchRect: CGRect
    /// Top menu bar height (or hardware notch depth when larger).
    public let menuBarHeight: CGFloat
    /// Vertical clearance from the top of the notch surface needed to sit below the physical camera cutout.
    public let cameraClearance: CGFloat

    public init(
        kind: NotchKind,
        screenFrame: CGRect,
        notchRect: CGRect,
        menuBarHeight: CGFloat,
        cameraClearance: CGFloat
    ) {
        self.kind = kind
        self.screenFrame = screenFrame
        self.notchRect = notchRect
        self.menuBarHeight = menuBarHeight
        self.cameraClearance = cameraClearance
    }

    public var hasHardwareNotch: Bool {
        kind == .hardware
    }

    /// True when the surface should render with concave top bezel ears flush to the top display edge.
    public var isNotchShaped: Bool {
        kind == .hardware || kind == .simulated
    }

    /// Concave top ear radius used to flare seamlessly into the display bezel on notched layouts.
    public var topEarRadius: CGFloat {
        isNotchShaped ? 12 : 0
    }

    /// Extra top canvas headroom inside the panel stage so `topEdgePill` outer bloom is never clipped.
    public var topGlowPadding: CGFloat {
        isNotchShaped ? 0 : 12
    }

    /// Computes exact notch geometry from a display's `ScreenNotchMetrics`.
    public static func compute(
        from metrics: ScreenNotchMetrics,
        simulateNotch: Bool = false
    ) -> NotchGeometry {
        let screen = metrics.screenFrame
        let menuHeight = metrics.menuBarHeight

        if metrics.hasHardwareNotch {
            let notchHeight = metrics.safeAreaTopInset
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
                screenFrame: screen,
                notchRect: rect,
                menuBarHeight: max(menuHeight, notchHeight),
                cameraClearance: notchHeight
            )
        }

        if simulateNotch {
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
                screenFrame: screen,
                notchRect: rect,
                menuBarHeight: max(menuHeight, notchHeight),
                cameraClearance: notchHeight
            )
        }

        // Graceful non-notch fallback: compact top-center pill docked cleanly below the menu bar.
        let pillWidth = min(192, max(152, (screen.width * 0.14).rounded()))
        let pillHeight: CGFloat = 30
        let topOffset: CGFloat = menuHeight > 0 ? menuHeight + 6 : 8
        let rect = CGRect(
            x: (screen.midX - pillWidth / 2).rounded(),
            y: (screen.maxY - topOffset - pillHeight).rounded(),
            width: pillWidth,
            height: pillHeight
        )
        return NotchGeometry(
            kind: .topEdgePill,
            screenFrame: screen,
            notchRect: rect,
            menuBarHeight: menuHeight,
            cameraClearance: 0
        )
    }

    /// Selects the active target screen from available displays, preferring `activeScreenIndex`
    /// when valid and falling back to the primary screen.
    public static func selectTargetScreen(
        from screens: [ScreenNotchMetrics],
        activeScreenIndex: Int?
    ) -> ScreenNotchMetrics? {
        guard !screens.isEmpty else { return nil }
        if let index = activeScreenIndex, screens.indices.contains(index) {
            return screens[index]
        }
        return screens[0]
    }

    /// Visible surface size (width x height) for the requested notch state.
    public func surfaceSize(for state: NotchDockState) -> CGSize {
        let maxAllowedWidth = max(240, screenFrame.width - 32)
        let earAllowance = topEarRadius * 2

        switch state {
        case .collapsed:
            if isNotchShaped {
                // Adds compact 34pt wings left/right of the physical camera cutout so
                // the Plov emblem and semantic indicator stay visible around the bezel.
                let width = min(maxAllowedWidth, notchRect.width + 68 + earAllowance)
                let height = notchRect.height + 2
                return CGSize(width: width.rounded(), height: height.rounded())
            } else {
                return CGSize(
                    width: min(maxAllowedWidth, notchRect.width),
                    height: notchRect.height
                )
            }

        case .peek:
            let baseWidth: CGFloat = isNotchShaped
                ? max(notchRect.width + 176 + earAllowance, 392)
                : 376
            let width = min(maxAllowedWidth, baseWidth)
            let height: CGFloat = isNotchShaped ? cameraClearance + 58 : 66
            return CGSize(width: width.rounded(), height: height.rounded())

        case .expanded:
            let width = min(maxAllowedWidth, isNotchShaped ? 432 : 412)
            let maxAllowedHeight = max(280, screenFrame.height - 64)
            let targetHeight: CGFloat = isNotchShaped ? cameraClearance + 432 : 448
            return CGSize(
                width: width.rounded(),
                height: min(maxAllowedHeight, targetHeight).rounded()
            )
        }
    }

    /// Fixed top-center AppKit window stage frame large enough to host every state and
    /// outer BorderBeam bloom without resizing the `NSPanel` mid-spring.
    public func panelStageFrame(glowPadding: CGFloat = 24) -> CGRect {
        let expanded = surfaceSize(for: .expanded)
        let stageWidth = min(screenFrame.width, expanded.width + glowPadding * 2)
        let stageHeight = min(screenFrame.height, expanded.height + glowPadding + topGlowPadding)

        // Anchor horizontally to the notch center (clamped inside screenFrame).
        let idealOriginX = notchRect.midX - stageWidth / 2
        let clampedOriginX = min(
            max(screenFrame.minX, idealOriginX),
            max(screenFrame.minX, screenFrame.maxX - stageWidth)
        )

        // Top edge aligns flush with screenFrame.maxY for notch layouts, or notchRect.maxY + topGlowPadding for topEdgePill.
        let topEdgeY = isNotchShaped
            ? screenFrame.maxY
            : min(screenFrame.maxY, notchRect.maxY + topGlowPadding)
        let originY = topEdgeY - stageHeight

        return CGRect(
            x: clampedOriginX.rounded(),
            y: originY.rounded(),
            width: stageWidth.rounded(),
            height: stageHeight.rounded()
        )
    }

    /// Exact interactive surface rect in AppKit global screen coordinates for hit-testing,
    /// hover hysteresis, and click-outside dismissal.
    public func interactiveRect(for state: NotchDockState, insetPadding: CGFloat = 0) -> CGRect {
        let size = surfaceSize(for: state)
        let topEdgeY = isNotchShaped ? screenFrame.maxY : notchRect.maxY
        let originX = notchRect.midX - size.width / 2
        let originY = topEdgeY - size.height

        let rect = CGRect(x: originX, y: originY, width: size.width, height: size.height)
        return insetPadding == 0 ? rect : rect.insetBy(dx: -insetPadding, dy: -insetPadding)
    }

    /// Generous hover activation rect around the collapsed notch/pill so moving the pointer
    /// up to the MacBook notch triggers `peek` effortlessly (including top screen edge `maxY`).
    public var hoverActivationRect: CGRect {
        let base = interactiveRect(for: .collapsed)
        return CGRect(
            x: base.minX - 6,
            y: base.minY - 8,
            width: base.width + 12,
            height: base.height + 10
        )
    }

    private static func fallbackNotchWidth(for screenWidth: CGFloat) -> CGFloat {
        min(210, max(164, (screenWidth * 0.135).rounded()))
    }
}
