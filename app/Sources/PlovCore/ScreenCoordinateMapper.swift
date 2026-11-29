import CoreGraphics

/// Converts CoreGraphics / AXUIElement global top-left coordinates into
/// SwiftUI top-left coordinates local to a specific `NSScreen.frame`.
///
/// Why this exists:
/// - `AXUIElement` (`kAXPositionAttribute` / `kAXSizeAttribute`) and `CGEvent`
///   use a global top-left coordinate system anchored at the primary display's top-left.
/// - `NSScreen.frame` uses AppKit's global bottom-left coordinate system anchored
///   at the primary display's bottom-left.
/// - SwiftUI inside an `OverlayWindow` covering `screenFrame` draws in local
///   top-left coordinates `(0, 0) ... (screenFrame.width, screenFrame.height)`.
public enum ScreenCoordinateMapper {
    /// Maps a global CG top-left rect onto a display's local SwiftUI coordinate space.
    /// Returns `nil` when the rect does not intersect this screen.
    public static func cgRectToOverlayLocal(
        _ cgRect: CGRect,
        screenFrame: CGRect,
        primaryScreenHeight: CGFloat
    ) -> CGRect? {
        guard cgRect.width > 0, cgRect.height > 0 else { return nil }

        // Display's top-left corner in global CG coordinates.
        let screenCGOriginX = screenFrame.minX
        let screenCGOriginY = primaryScreenHeight - screenFrame.maxY

        let localRect = CGRect(
            x: cgRect.origin.x - screenCGOriginX,
            y: cgRect.origin.y - screenCGOriginY,
            width: cgRect.width,
            height: cgRect.height
        )

        let screenBounds = CGRect(origin: .zero, size: screenFrame.size)
        guard localRect.intersects(screenBounds) else { return nil }
        return localRect
    }

    /// Maps a global CG top-left point onto a display's local SwiftUI coordinate space.
    public static func cgPointToOverlayLocal(
        _ cgPoint: CGPoint,
        screenFrame: CGRect,
        primaryScreenHeight: CGFloat
    ) -> CGPoint? {
        let screenCGOriginX = screenFrame.minX
        let screenCGOriginY = primaryScreenHeight - screenFrame.maxY

        let localPoint = CGPoint(
            x: cgPoint.x - screenCGOriginX,
            y: cgPoint.y - screenCGOriginY
        )

        let screenBounds = CGRect(origin: .zero, size: screenFrame.size)
        guard screenBounds.contains(localPoint) else { return nil }
        return localPoint
    }

    /// Converts an AppKit global bottom-left point (e.g., `NSEvent.mouseLocation`)
    /// into CoreGraphics / AXUIElement global top-left coordinates.
    ///
    /// Both coordinate systems use macOS display points (independent of 1x/2x Retina backing scale),
    /// anchored to the primary screen (`NSScreen.screens[0]`).
    public static func appKitPointToCGGlobal(
        _ appKitPoint: CGPoint,
        primaryScreenHeight: CGFloat
    ) -> CGPoint {
        CGPoint(
            x: appKitPoint.x,
            y: primaryScreenHeight - appKitPoint.y
        )
    }

    /// Converts a CoreGraphics / AXUIElement global top-left point into AppKit global
    /// bottom-left coordinates.
    public static func cgPointToAppKitGlobal(
        _ cgPoint: CGPoint,
        primaryScreenHeight: CGFloat
    ) -> CGPoint {
        CGPoint(
            x: cgPoint.x,
            y: primaryScreenHeight - cgPoint.y
        )
    }

    /// Computes the usable overlay canvas bounds inside a display, keeping drawn badges
    /// and curved arrows clear of the MacBook notch / menu bar and screen edges.
    public static func safeOverlayBounds(
        screenSize: CGSize,
        topSafeInset: CGFloat = 0,
        edgeMargin: CGFloat = 12
    ) -> CGRect {
        let clampedTop = max(0, topSafeInset) + max(0, edgeMargin)
        let margin = max(0, edgeMargin)
        let width = max(0, screenSize.width - margin * 2)
        let height = max(0, screenSize.height - clampedTop - margin)
        return CGRect(x: margin, y: clampedTop, width: width, height: height)
    }
}
