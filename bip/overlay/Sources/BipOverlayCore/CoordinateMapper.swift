import CoreGraphics
import Foundation

// MARK: - Display & Coordinate Mapping

/// Describes the active overlay screen geometry so global top-left macOS AX / CGWindow
/// coordinates convert cleanly into overlay-local SwiftUI coordinates (single or multi-display).
public struct ScreenGeometry: Sendable, Equatable {
    /// Width & height of the screen covered by the overlay panel.
    public let size: CGSize
    /// Origin of this overlay screen in global top-left AX/CGWindow space.
    /// For the primary display this is (0, 0).
    public let globalTopLeftOrigin: CGPoint
    /// Menu bar height inset used for snap-zone previews.
    public let menuBarHeight: Double

    public init(
        size: CGSize,
        globalTopLeftOrigin: CGPoint = .zero,
        menuBarHeight: Double = 28.0
    ) {
        self.size = size
        self.globalTopLeftOrigin = globalTopLeftOrigin
        self.menuBarHeight = menuBarHeight
    }

    /// Builds a `ScreenGeometry` from AppKit (`NSScreen`) bottom-left coordinates.
    /// - Parameters:
    ///   - appKitScreenFrame: The target `NSScreen.frame` (AppKit bottom-left origin).
    ///   - primaryDisplayHeight: `NSScreen.screens[0].frame.height` (AppKit primary display height).
    ///   - menuBarHeight: Menu bar height inset in points.
    public static func fromAppKit(
        screenFrame appKitScreenFrame: CGRect,
        primaryDisplayHeight: CGFloat,
        menuBarHeight: Double = 28.0
    ) -> ScreenGeometry {
        // AppKit: primary screen is (0, 0, W0, H0) with y growing UP.
        // Global AX / CGWindow: primary screen is (0, 0, W0, H0) with y growing DOWN.
        // Top edge of `appKitScreenFrame` in AppKit is `appKitScreenFrame.maxY`.
        // In global top-left AX coords, that top edge is `primaryDisplayHeight - appKitScreenFrame.maxY`.
        let axOriginX = appKitScreenFrame.origin.x
        let axOriginY = primaryDisplayHeight - appKitScreenFrame.maxY
        return ScreenGeometry(
            size: appKitScreenFrame.size,
            globalTopLeftOrigin: CGPoint(x: axOriginX, y: axOriginY),
            menuBarHeight: menuBarHeight
        )
    }

    public var width: Double { Double(size.width) }
    public var height: Double { Double(size.height) }

    public var center: PointPayload {
        PointPayload(x: width / 2.0, y: height / 2.0)
    }

    /// Converts a global top-left AX point to overlay-local SwiftUI top-left coordinates.
    public func toLocal(point: PointPayload) -> PointPayload {
        PointPayload(
            x: point.x - Double(globalTopLeftOrigin.x),
            y: point.y - Double(globalTopLeftOrigin.y)
        )
    }

    /// Converts a global top-left AX rect to overlay-local SwiftUI top-left coordinates.
    public func toLocal(rect: RectPayload) -> RectPayload {
        RectPayload(
            x: rect.x - Double(globalTopLeftOrigin.x),
            y: rect.y - Double(globalTopLeftOrigin.y),
            w: rect.w,
            h: rect.h
        )
    }

    /// Clamps a local point to stay visible inside the overlay panel with a safe margin.
    public func clampCursor(_ localPoint: PointPayload, margin: Double = 24.0) -> PointPayload {
        let safeMarginX = min(margin, max(0.0, width / 2.0 - 1.0))
        let safeMarginY = min(margin, max(0.0, height / 2.0 - 1.0))
        return PointPayload(
            x: min(max(localPoint.x, safeMarginX), max(safeMarginX, width - safeMarginX)),
            y: min(max(localPoint.y, safeMarginY), max(safeMarginY, height - safeMarginY))
        )
    }
}

// MARK: - Semantic Screen Anchors for All 21 Tools

public enum AnchorZone: String, Sendable, Equatable, CaseIterable {
    case menuBar
    case controlCenter
    case launchCenter
    case productivityTopRight
    case browserTopCenter
    case snapZone
    case screenCenter
    case targetElement
}

public struct SemanticAnchorMapper: Sendable, Equatable {
    public init() {}

    /// Maps every one of Bip's 21 tools to its semantic anchor zone when no `target_rect` is supplied.
    public func anchorZone(for tool: String) -> AnchorZone {
        switch tool.lowercased() {
        case "invoke_menu":
            return .menuBar
        case "system_toggle", "set_volume", "media_control":
            return .controlCenter
        case "open_app", "quit_app", "find_files", "open_file":
            return .launchCenter
        case "create_reminder", "create_event", "create_note", "start_timer":
            return .productivityTopRight
        case "open_url", "web_search", "web_answer":
            return .browserTopCenter
        case "arrange_window":
            return .snapZone
        case "scroll", "press_keys":
            return .screenCenter
        case "click", "type_text", "escalate":
            return .targetElement
        default:
            return .launchCenter
        }
    }

    /// Computes the local overlay coordinate for a semantic anchor zone.
    public func anchorPoint(for zone: AnchorZone, in screen: ScreenGeometry) -> PointPayload {
        switch zone {
        case .menuBar:
            // Top-left Menu Bar anchor (~14% X, ~36pt Y)
            return PointPayload(x: screen.width * 0.14, y: 36.0)
        case .controlCenter:
            // Top-right Control Center anchor (~88% X, ~44pt Y)
            return PointPayload(x: screen.width * 0.88, y: 44.0)
        case .launchCenter:
            // Upper-center Launch anchor (~50% X, ~24% Y)
            return PointPayload(x: screen.width * 0.50, y: screen.height * 0.24)
        case .productivityTopRight:
            // Top-right Productivity/Timer anchor (~82% X, ~18% Y)
            return PointPayload(x: screen.width * 0.82, y: screen.height * 0.18)
        case .browserTopCenter:
            // Top-center Browser/Answer anchor (~50% X, ~16% Y)
            return PointPayload(x: screen.width * 0.50, y: screen.height * 0.16)
        case .snapZone, .screenCenter, .targetElement:
            return screen.center
        }
    }

    /// Computes the semantic anchor point for a specific tool & optional arguments.
    public func anchorPoint(
        forTool tool: String,
        args: [String: JSONValue] = [:],
        in screen: ScreenGeometry
    ) -> PointPayload {
        let zone = anchorZone(for: tool)
        if zone == .snapZone {
            let layout = args["layout"]?.stringValue ?? "maximize"
            return snapZoneRect(layout: layout, in: screen).center
        }
        return anchorPoint(for: zone, in: screen)
    }

    /// Computes the snap-zone highlight rectangle in overlay-local coordinates for `arrange_window`.
    public func snapZoneRect(layout: String, in screen: ScreenGeometry) -> RectPayload {
        let pad = 10.0
        let top = screen.menuBarHeight + pad
        let usableW = max(100.0, screen.width - pad * 2.0)
        let usableH = max(100.0, screen.height - top - pad)

        switch layout.lowercased().trimmingCharacters(in: .whitespacesAndNewlines) {
        case "left_half", "left":
            return RectPayload(
                x: pad,
                y: top,
                w: (usableW - pad) / 2.0,
                h: usableH
            )
        case "right_half", "right":
            let halfW = (usableW - pad) / 2.0
            return RectPayload(
                x: pad + halfW + pad,
                y: top,
                w: halfW,
                h: usableH
            )
        case "center", "centered":
            let cw = usableW * 0.68
            let ch = usableH * 0.72
            return RectPayload(
                x: pad + (usableW - cw) / 2.0,
                y: top + (usableH - ch) / 2.0,
                w: cw,
                h: ch
            )
        case "next_display", "other_display":
            // Right-edge display transition portal
            let portalW = min(220.0, usableW * 0.18)
            return RectPayload(
                x: screen.width - portalW - pad,
                y: top + usableH * 0.12,
                w: portalW,
                h: usableH * 0.76
            )
        case "maximize", "full", "fullscreen":
            return RectPayload(
                x: pad,
                y: top,
                w: usableW,
                h: usableH
            )
        default:
            return RectPayload(
                x: pad,
                y: top,
                w: usableW,
                h: usableH
            )
        }
    }

    /// Returns an SF Symbol name tailored to each of the 21 tools for crisp badge visuals.
    public func symbolName(forTool tool: String, args: [String: JSONValue] = [:]) -> String {
        switch tool.lowercased() {
        case "click": return "cursorarrow.click.2"
        case "type_text": return "keyboard"
        case "press_keys": return "command"
        case "scroll": return ScrollDirection(fromString: args["direction"]?.stringValue).symbolName
        case "arrange_window": return "macwindow.on.rectangle"
        case "invoke_menu": return "menubar.rectangle"
        case "system_toggle":
            switch args["target"]?.stringValue?.lowercased() ?? args["setting"]?.stringValue?.lowercased() ?? "" {
            case "dark_mode": return "moon.stars.fill"
            case "dnd": return "moon.fill"
            case "wifi": return "wifi"
            case "bluetooth": return "wave.3.right"
            case "night_shift": return "sun.haze.fill"
            default: return "switch.2"
            }
        case "set_volume":
            return args["muted"]?.boolValue == true ? "speaker.slash.fill" : "speaker.wave.2.fill"
        case "media_control": return "playpause.fill"
        case "open_app": return "app.badge.checkmark"
        case "quit_app": return "xmark.app.fill"
        case "find_files": return "magnifyingglass"
        case "open_file": return "doc.text.fill"
        case "create_reminder": return "checklist"
        case "create_event": return "calendar.badge.plus"
        case "create_note": return "note.text"
        case "start_timer": return "timer"
        case "open_url": return "safari.fill"
        case "web_search": return "globe"
        case "web_answer": return "sparkles.rectangle.stack"
        case "escalate": return "eye.trianglebadge.exclamationmark"
        default: return "sparkle"
        }
    }
}
