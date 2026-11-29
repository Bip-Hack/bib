import AppKit
import ApplicationServices
import AudioToolbox
import Carbon.HIToolbox
import CoreAudio
import CoreGraphics
import CoreWLAN
import Darwin
import EventKit
import Foundation

// MARK: - Spoken App Alias Map

public enum AppAliasMap {
    private static let aliases: [String: String] = [
        "vs code": "Visual Studio Code",
        "vscode": "Visual Studio Code",
        "code": "Visual Studio Code",
        "chrome": "Google Chrome",
        "google chrome": "Google Chrome",
        "iterm": "iTerm",
        "iterm2": "iTerm",
        "terminal": "Terminal",
        "slack": "Slack",
        "notes": "Notes",
        "apple notes": "Notes",
        "finder": "Finder",
        "safari": "Safari",
        "mail": "Mail",
        "apple mail": "Mail",
        "messages": "Messages",
        "imessage": "Messages",
        "calendar": "Calendar",
        "apple calendar": "Calendar",
        "reminders": "Reminders",
        "apple reminders": "Reminders",
        "music": "Music",
        "apple music": "Music",
        "spotify": "Spotify",
        "settings": "System Settings",
        "system settings": "System Settings",
        "system preferences": "System Settings",
        "preferences": "System Settings",
        "figma": "Figma",
        "arc": "Arc",
        "notion": "Notion",
        "cursor": "Cursor",
        "discord": "Discord",
        "whatsapp": "WhatsApp",
        "telegram": "Telegram",
        "xcode": "Xcode",
        "preview": "Preview",
        "calculator": "Calculator",
        "activity monitor": "Activity Monitor",
        "obsidian": "Obsidian",
        "linear": "Linear",
        "zoom": "zoom.us",
    ]

    public static func resolve(_ spokenName: String) -> String {
        let trimmed = spokenName.trimmingCharacters(in: .whitespacesAndNewlines)
        let key = trimmed.lowercased()
        return aliases[key] ?? trimmed
    }
}

// MARK: - App Resolution & Matching (Pure, Unit-Tested)

public enum AppActivationPolicy: Int, Equatable, Sendable {
    case regular = 0
    case accessory = 1
    case prohibited = 2

    public init(_ policy: NSApplication.ActivationPolicy) {
        switch policy {
        case .regular:
            self = .regular
        case .accessory:
            self = .accessory
        case .prohibited:
            self = .prohibited
        @unknown default:
            self = .prohibited
        }
    }
}

public struct RunningAppCandidate: Equatable, Sendable {
    public let pid: pid_t
    public let localizedName: String?
    public let bundleIdentifier: String?
    public let bundleName: String?
    public let activationPolicy: AppActivationPolicy
    public let isTerminated: Bool

    public init(
        pid: pid_t,
        localizedName: String?,
        bundleIdentifier: String? = nil,
        bundleName: String? = nil,
        activationPolicy: AppActivationPolicy,
        isTerminated: Bool = false
    ) {
        self.pid = pid
        self.localizedName = localizedName
        self.bundleIdentifier = bundleIdentifier
        self.bundleName = bundleName
        self.activationPolicy = activationPolicy
        self.isTerminated = isTerminated
    }

    public init(app: NSRunningApplication) {
        self.pid = app.processIdentifier
        self.localizedName = app.localizedName
        self.bundleIdentifier = app.bundleIdentifier
        self.bundleName = app.bundleURL?.deletingPathExtension().lastPathComponent
        self.activationPolicy = AppActivationPolicy(app.activationPolicy)
        self.isTerminated = app.isTerminated
    }
}

public enum AppMatcher {
    /// Selects the best matching running application candidate for `query`.
    ///
    /// Ranking (strictly prefers `.regular` GUI apps and exact matches over fuzzy matches):
    /// 1. `.regular` exact match on `localizedName` or `bundleName` (case-insensitive)
    /// 2. `.regular` exact match on `bundleIdentifier` (case-insensitive)
    /// 3. `.regular` prefix match on `localizedName` or `bundleName` (when `allowFuzzy == true`, shortest name wins)
    /// 4. `.regular` substring match on `localizedName` or `bundleName` (when `allowFuzzy == true`, shortest name wins)
    /// 5. `.accessory` exact match on `localizedName`, `bundleName`, or `bundleIdentifier`
    /// 6. `.prohibited` exact match on `localizedName`, `bundleName`, or `bundleIdentifier`
    ///
    /// Background/accessory helpers (e.g. `LinkedNotesUIService`) NEVER match via prefix or substring.
    ///
    /// Tie-break inside one tier (e.g. two running `Google Chrome` instances): `frontmostPid` first,
    /// then a pid in `pidsWithWindows` (owns an on-screen layer-0 user window), then the shortest name,
    /// then the earlier candidate. Without hints the old order is kept.
    public static func selectBestRunningApp(
        named query: String,
        from candidates: [RunningAppCandidate],
        allowFuzzy: Bool = true,
        frontmostPid: pid_t? = nil,
        pidsWithWindows: Set<pid_t> = []
    ) -> RunningAppCandidate? {
        guard let idx = selectBestRunningAppIndex(
            named: query,
            from: candidates,
            allowFuzzy: allowFuzzy,
            frontmostPid: frontmostPid,
            pidsWithWindows: pidsWithWindows
        ) else {
            return nil
        }
        return candidates[idx]
    }

    /// Outcome of resolving an optional app name for a tool that targets one app.
    public enum TargetAppChoice: Equatable, Sendable {
        /// No name given: the caller uses the frontmost user app.
        case frontmost
        /// A name was given and nothing running matches it: the caller must NOT fall back to the front app.
        case notFound
        /// Index into the candidates.
        case candidate(Int)
    }

    /// Pure resolution used by `AXReader.resolveTargetApp(named:)`: only a nil/blank name means "front app".
    public static func chooseTargetApp(
        named appName: String?,
        from candidates: [RunningAppCandidate],
        frontmostPid: pid_t? = nil,
        pidsWithWindows: Set<pid_t> = []
    ) -> TargetAppChoice {
        guard let name = appName?.trimmingCharacters(in: .whitespacesAndNewlines), !name.isEmpty else {
            return .frontmost
        }
        guard let idx = selectBestRunningAppIndex(
            named: AppAliasMap.resolve(name),
            from: candidates,
            frontmostPid: frontmostPid,
            pidsWithWindows: pidsWithWindows
        ) else {
            return .notFound
        }
        return .candidate(idx)
    }

    public static func selectBestRunningAppIndex(
        named query: String,
        from candidates: [RunningAppCandidate],
        allowFuzzy: Bool = true,
        frontmostPid: pid_t? = nil,
        pidsWithWindows: Set<pid_t> = []
    ) -> Int? {
        let trimmed = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return nil }

        let needle = trimmed.lowercased()
        let cleanNeedle = stripAppSuffix(needle)
        guard !cleanNeedle.isEmpty else { return nil }

        var bestIndex: Int?
        var bestRank: (tier: Int, notFront: Int, noWindow: Int, nameLength: Int)?

        for (idx, cand) in candidates.enumerated() {
            if cand.isTerminated { continue }

            let loc = normalizeAppName(cand.localizedName)
            let bname = normalizeAppName(cand.bundleName)
            let bid = (cand.bundleIdentifier ?? "")
                .trimmingCharacters(in: .whitespacesAndNewlines)
                .lowercased()

            let isExactName = (!loc.isEmpty && (loc == cleanNeedle || loc == needle))
                || (!bname.isEmpty && (bname == cleanNeedle || bname == needle))
            let isExactBundleId = !bid.isEmpty && bid == needle

            let matchedTier: Int?
            let matchedLength: Int

            switch cand.activationPolicy {
            case .regular:
                if isExactName {
                    matchedTier = 0
                    matchedLength = minNonZero(loc.count, bname.count)
                } else if isExactBundleId {
                    matchedTier = 1
                    matchedLength = bid.count
                } else if allowFuzzy && ((!loc.isEmpty && loc.hasPrefix(cleanNeedle)) || (!bname.isEmpty && bname.hasPrefix(cleanNeedle))) {
                    matchedTier = 2
                    let lenLoc = (!loc.isEmpty && loc.hasPrefix(cleanNeedle)) ? loc.count : Int.max
                    let lenBname = (!bname.isEmpty && bname.hasPrefix(cleanNeedle)) ? bname.count : Int.max
                    matchedLength = min(lenLoc, lenBname)
                } else if allowFuzzy && ((!loc.isEmpty && loc.contains(cleanNeedle)) || (!bname.isEmpty && bname.contains(cleanNeedle))) {
                    matchedTier = 3
                    let lenLoc = (!loc.isEmpty && loc.contains(cleanNeedle)) ? loc.count : Int.max
                    let lenBname = (!bname.isEmpty && bname.contains(cleanNeedle)) ? bname.count : Int.max
                    matchedLength = min(lenLoc, lenBname)
                } else {
                    matchedTier = nil
                    matchedLength = Int.max
                }

            case .accessory:
                if isExactName {
                    matchedTier = 4
                    matchedLength = minNonZero(loc.count, bname.count)
                } else if isExactBundleId {
                    matchedTier = 5
                    matchedLength = bid.count
                } else {
                    matchedTier = nil
                    matchedLength = Int.max
                }

            case .prohibited:
                if isExactName {
                    matchedTier = 6
                    matchedLength = minNonZero(loc.count, bname.count)
                } else if isExactBundleId {
                    matchedTier = 7
                    matchedLength = bid.count
                } else {
                    matchedTier = nil
                    matchedLength = Int.max
                }
            }

            guard let tier = matchedTier else { continue }
            let rank = (
                tier: tier,
                notFront: (frontmostPid != nil && cand.pid == frontmostPid) ? 0 : 1,
                noWindow: pidsWithWindows.contains(cand.pid) ? 0 : 1,
                nameLength: matchedLength
            )
            if let current = bestRank {
                if rank < current {
                    bestRank = rank
                    bestIndex = idx
                }
            } else {
                bestRank = rank
                bestIndex = idx
            }
        }

        return bestIndex
    }

    public static func selectBestRunningApp(
        named query: String,
        from apps: [NSRunningApplication],
        allowFuzzy: Bool = true,
        frontmostPid: pid_t? = nil,
        pidsWithWindows: Set<pid_t> = []
    ) -> NSRunningApplication? {
        let candidates = apps.map { RunningAppCandidate(app: $0) }
        guard let idx = selectBestRunningAppIndex(
            named: query,
            from: candidates,
            allowFuzzy: allowFuzzy,
            frontmostPid: frontmostPid,
            pidsWithWindows: pidsWithWindows
        ) else {
            return nil
        }
        return apps[idx]
    }

    private static func normalizeAppName(_ raw: String?) -> String {
        guard let raw else { return "" }
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return stripAppSuffix(trimmed)
    }

    private static func stripAppSuffix(_ lower: String) -> String {
        if lower.hasSuffix(".app") {
            return String(lower.dropLast(4))
        }
        return lower
    }

    private static func minNonZero(_ a: Int, _ b: Int) -> Int {
        if a > 0 && b > 0 { return min(a, b) }
        return max(a, b)
    }
}

// MARK: - Security Validators & Pure Helpers (Unit-Tested)

public enum URLValidator {
    private static let allowedSchemes: Set<String> = ["http", "https"]

    public static func validateHTTPURL(_ raw: String) -> URL? {
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let url = URL(string: trimmed),
              let scheme = url.scheme?.lowercased(),
              allowedSchemes.contains(scheme),
              let host = url.host,
              !host.isEmpty else {
            return nil
        }
        return url
    }
}

public enum WebSearchTemplates {
    private static let rfc3986Unreserved = CharacterSet(
        charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
    )

    public static func buildURL(site: String, query: String) -> URL? {
        let trimmedQuery = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmedQuery.isEmpty,
              let encoded = trimmedQuery.addingPercentEncoding(withAllowedCharacters: rfc3986Unreserved) else {
            return nil
        }
        let template: String
        switch site.lowercased() {
        case "google":
            template = "https://www.google.com/search?q=\(encoded)"
        case "youtube":
            template = "https://www.youtube.com/results?search_query=\(encoded)"
        case "maps":
            template = "https://www.google.com/maps/search/\(encoded)"
        case "amazon":
            template = "https://www.amazon.com/s?k=\(encoded)"
        case "wikipedia":
            template = "https://en.wikipedia.org/w/index.php?search=\(encoded)"
        case "github":
            template = "https://github.com/search?q=\(encoded)"
        default:
            return nil
        }
        return URLValidator.validateHTTPURL(template)
    }
}

public enum PathValidator {
    private static let deniedRelativePrefixes: [String] = [
        ".ssh",
        ".gnupg",
        ".aws",
        ".kube",
        "Library/Keychains",
    ]

    /// Validates that `rawPath` resolves strictly inside `homeDirectory` (symlink-safe) and outside secret dirs.
    public static func validateHomePath(
        _ rawPath: String,
        homeDirectory: String = NSHomeDirectory()
    ) -> URL? {
        let expanded: String
        if rawPath == "~" {
            expanded = homeDirectory
        } else if rawPath.hasPrefix("~/") {
            expanded = homeDirectory + String(rawPath.dropFirst(1))
        } else if rawPath.hasPrefix("/") {
            expanded = rawPath
        } else {
            expanded = (homeDirectory as NSString).appendingPathComponent(rawPath)
        }

        let homeURL = URL(fileURLWithPath: homeDirectory).standardizedFileURL.resolvingSymlinksInPath()
        let targetURL = URL(fileURLWithPath: expanded).standardizedFileURL.resolvingSymlinksInPath()

        let homePrefix = homeURL.path.hasSuffix("/") ? homeURL.path : homeURL.path + "/"
        guard targetURL.path == homeURL.path || targetURL.path.hasPrefix(homePrefix) else {
            return nil
        }

        let relative = targetURL.path == homeURL.path
            ? ""
            : String(targetURL.path.dropFirst(homePrefix.count))

        for denied in deniedRelativePrefixes {
            if relative == denied || relative.hasPrefix(denied + "/") {
                return nil
            }
        }
        return targetURL
    }
}

public enum HTMLSanitizer {
    /// Escapes HTML special characters and converts newlines to `<br>` for Apple Notes.
    public static func escape(_ input: String) -> String {
        var out = input
        out = out.replacingOccurrences(of: "&", with: "&amp;")
        out = out.replacingOccurrences(of: "<", with: "&lt;")
        out = out.replacingOccurrences(of: ">", with: "&gt;")
        out = out.replacingOccurrences(of: "\"", with: "&quot;")
        out = out.replacingOccurrences(of: "'", with: "&#39;")
        out = out.replacingOccurrences(of: "\r\n", with: "<br>")
        out = out.replacingOccurrences(of: "\n", with: "<br>")
        return out
    }
}

public enum LocalISODateParser {
    /// Parses `YYYY-MM-DDTHH:MM` (or with seconds) in local timezone.
    public static func parse(_ iso: String, timeZone: TimeZone = .current) -> Date? {
        let trimmed = iso.trimmingCharacters(in: .whitespacesAndNewlines)
        let formats = ["yyyy-MM-dd'T'HH:mm", "yyyy-MM-dd'T'HH:mm:ss", "yyyy-MM-dd HH:mm"]
        for fmt in formats {
            let formatter = DateFormatter()
            formatter.locale = Locale(identifier: "en_US_POSIX")
            formatter.timeZone = timeZone
            formatter.dateFormat = fmt
            if let date = formatter.date(from: trimmed) {
                return date
            }
        }
        return nil
    }
}

// MARK: - Window Layout Geometry (AppKit Bottom-Left -> AX Top-Left Y-Flip)

public struct ScreenMetrics: Equatable, Sendable {
    public let fullFrame: CGRect
    public let visibleFrame: CGRect

    public init(fullFrame: CGRect, visibleFrame: CGRect) {
        self.fullFrame = fullFrame
        self.visibleFrame = visibleFrame
    }
}

public enum WindowAXWriteOp: Equatable, Sendable {
    case position(CGPoint)
    case size(CGSize)
}

public struct DualPassAXResult: Equatable, Sendable {
    public let positionPass1: AXError
    public let sizePass: AXError
    public let positionPass2: AXError

    public init(positionPass1: AXError, sizePass: AXError, positionPass2: AXError) {
        self.positionPass1 = positionPass1
        self.sizePass = sizePass
        self.positionPass2 = positionPass2
    }

    public var ok: Bool {
        positionPass1 == .success || sizePass == .success || positionPass2 == .success
    }
}

public enum WindowLayoutCalculator {
    public static let minWindowSize = CGSize(width: 420.0, height: 320.0)

    private static let supportedLayouts: Set<String> = [
        "left_half",
        "right_half",
        "top_half",
        "bottom_half",
        "maximize",
        "center",
        "top_left",
        "top_right",
        "bottom_left",
        "bottom_right",
        "next_display",
        "bigger",
        "smaller",
        "move_left",
        "move_right",
        "move_center",
    ]

    public static func isSupportedLayout(_ layout: String) -> Bool {
        supportedLayouts.contains(normalizeLayout(layout))
    }

    private static func normalizeLayout(_ layout: String) -> String {
        layout.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
    }

    /// Clamps `rect` strictly inside `visibleFrame` (respecting Menu Bar & Dock).
    public static func clamp(_ rect: CGRect, to visibleFrame: CGRect) -> CGRect {
        guard visibleFrame.width > 0, visibleFrame.height > 0 else {
            return visibleFrame
        }
        let w = max(1.0, min(rect.width, visibleFrame.width))
        let h = max(1.0, min(rect.height, visibleFrame.height))
        let minX = visibleFrame.origin.x
        let maxX = visibleFrame.origin.x + visibleFrame.width - w
        let minY = visibleFrame.origin.y
        let maxY = visibleFrame.origin.y + visibleFrame.height - h
        let x = min(max(rect.origin.x, minX), maxX)
        let y = min(max(rect.origin.y, minY), maxY)
        return CGRect(x: x, y: y, width: w, height: h)
    }

    /// Returns the dual-pass macOS AX write sequence: `AXPosition -> AXSize -> AXPosition`.
    /// Defeats macOS screen-clamping bugs when resizing/moving Electron, Chrome, Spotify,
    /// Notes, Keynote, and Preview windows across frames or multi-display bounds.
    public static func dualPassWriteSequence(for targetFrame: CGRect) -> [WindowAXWriteOp] {
        [
            .position(targetFrame.origin),
            .size(targetFrame.size),
            .position(targetFrame.origin),
        ]
    }

    /// Executes the dual-pass AX order (`AXPosition -> AXSize -> AXPosition`) via injected writers.
    public static func applyDualPassAXFrame(
        _ targetFrame: CGRect,
        setPosition: (CGPoint) -> AXError,
        setSize: (CGSize) -> AXError
    ) -> DualPassAXResult {
        let p1 = setPosition(targetFrame.origin)
        let sz = setSize(targetFrame.size)
        let p2 = setPosition(targetFrame.origin)
        return DualPassAXResult(positionPass1: p1, sizePass: sz, positionPass2: p2)
    }

    /// Computes a target frame in AppKit coordinates strictly clamped inside `visibleFrame`.
    ///
    /// Supports:
    /// - Halves & quadrants: `left_half`, `right_half`, `top_half`, `bottom_half`,
    ///   `top_left`, `top_right`, `bottom_left`, `bottom_right`
    /// - Full / centered / multi-display: `maximize`, `center`, `next_display`
    /// - Relative sizing & movement: `bigger` (+20%), `smaller` (-20%, min 420x320),
    ///   `move_left`, `move_right`, `move_center`
    public static func frame(
        for layout: String,
        in visibleFrame: CGRect,
        currentFrame: CGRect? = nil
    ) -> CGRect? {
        guard visibleFrame.width > 0, visibleFrame.height > 0 else {
            return nil
        }
        let key = normalizeLayout(layout)
        let vis = visibleFrame
        let halfW = floor(vis.width / 2.0)
        let halfH = floor(vis.height / 2.0)

        let defaultCentered: CGRect = {
            let w = floor(vis.width * 0.72)
            let h = floor(vis.height * 0.78)
            return CGRect(
                x: vis.origin.x + floor((vis.width - w) / 2.0),
                y: vis.origin.y + floor((vis.height - h) / 2.0),
                width: w,
                height: h
            )
        }()

        let baseCurrent: CGRect = {
            if let cur = currentFrame, cur.width > 0, cur.height > 0 {
                return cur
            }
            return defaultCentered
        }()

        let rawTarget: CGRect
        switch key {
        case "left_half":
            rawTarget = CGRect(
                x: vis.origin.x,
                y: vis.origin.y,
                width: halfW,
                height: vis.height
            )
        case "right_half":
            rawTarget = CGRect(
                x: vis.origin.x + halfW,
                y: vis.origin.y,
                width: vis.width - halfW,
                height: vis.height
            )
        case "top_half":
            // AppKit Y increases upward: upper half starts at vis.origin.y + halfH
            rawTarget = CGRect(
                x: vis.origin.x,
                y: vis.origin.y + halfH,
                width: vis.width,
                height: vis.height - halfH
            )
        case "bottom_half":
            rawTarget = CGRect(
                x: vis.origin.x,
                y: vis.origin.y,
                width: vis.width,
                height: halfH
            )
        case "top_left":
            rawTarget = CGRect(
                x: vis.origin.x,
                y: vis.origin.y + halfH,
                width: halfW,
                height: vis.height - halfH
            )
        case "top_right":
            rawTarget = CGRect(
                x: vis.origin.x + halfW,
                y: vis.origin.y + halfH,
                width: vis.width - halfW,
                height: vis.height - halfH
            )
        case "bottom_left":
            rawTarget = CGRect(
                x: vis.origin.x,
                y: vis.origin.y,
                width: halfW,
                height: halfH
            )
        case "bottom_right":
            rawTarget = CGRect(
                x: vis.origin.x + halfW,
                y: vis.origin.y,
                width: vis.width - halfW,
                height: halfH
            )
        case "maximize", "next_display":
            rawTarget = vis
        case "center":
            rawTarget = defaultCentered
        case "bigger":
            let newW = min(vis.width, floor(baseCurrent.width * 1.20))
            let newH = min(vis.height, floor(baseCurrent.height * 1.20))
            rawTarget = CGRect(
                x: floor(baseCurrent.midX - newW / 2.0),
                y: floor(baseCurrent.midY - newH / 2.0),
                width: newW,
                height: newH
            )
        case "smaller":
            let minW = min(minWindowSize.width, vis.width)
            let minH = min(minWindowSize.height, vis.height)
            let newW = max(minW, floor(baseCurrent.width * 0.80))
            let newH = max(minH, floor(baseCurrent.height * 0.80))
            rawTarget = CGRect(
                x: floor(baseCurrent.midX - newW / 2.0),
                y: floor(baseCurrent.midY - newH / 2.0),
                width: newW,
                height: newH
            )
        case "move_left":
            let w = min(baseCurrent.width, vis.width)
            let h = min(baseCurrent.height, vis.height)
            let step = max(1.0, floor(vis.width * 0.25))
            rawTarget = CGRect(
                x: baseCurrent.origin.x - step,
                y: baseCurrent.origin.y,
                width: w,
                height: h
            )
        case "move_right":
            let w = min(baseCurrent.width, vis.width)
            let h = min(baseCurrent.height, vis.height)
            let step = max(1.0, floor(vis.width * 0.25))
            rawTarget = CGRect(
                x: baseCurrent.origin.x + step,
                y: baseCurrent.origin.y,
                width: w,
                height: h
            )
        case "move_center":
            let w = min(baseCurrent.width, vis.width)
            let h = min(baseCurrent.height, vis.height)
            rawTarget = CGRect(
                x: vis.origin.x + floor((vis.width - w) / 2.0),
                y: vis.origin.y + floor((vis.height - h) / 2.0),
                width: w,
                height: h
            )
        default:
            return nil
        }

        return clamp(rawTarget, to: vis)
    }

    /// Converts an AX window frame (top-left origin, Y downward relative to primary display)
    /// to AppKit coordinates (bottom-left origin, Y upward) and returns the screen containing
    /// the window's center point (or largest overlapping screen if the center lies outside).
    /// Returns `nil` when no screen matches so callers can fall back to `NSScreen.main ?? primary`.
    public static func screenContaining(
        axWindowFrame: CGRect,
        screens: [ScreenMetrics],
        primaryScreenHeight: CGFloat
    ) -> ScreenMetrics? {
        guard !screens.isEmpty else { return nil }

        let axCenter = CGPoint(
            x: axWindowFrame.origin.x + axWindowFrame.size.width / 2.0,
            y: axWindowFrame.origin.y + axWindowFrame.size.height / 2.0
        )
        let appKitCenter = CGPoint(
            x: axCenter.x,
            y: primaryScreenHeight - axCenter.y
        )

        if let exact = screens.first(where: { $0.fullFrame.contains(appKitCenter) }) {
            return exact
        }

        // If the window center is on a boundary or slightly off-screen, pick the screen
        // with the largest positive intersection area against the converted AppKit rect.
        if axWindowFrame.size.width > 0 && axWindowFrame.size.height > 0 {
            let appKitY = primaryScreenHeight - (axWindowFrame.origin.y + axWindowFrame.size.height)
            let appKitRect = CGRect(
                x: axWindowFrame.origin.x,
                y: appKitY,
                width: axWindowFrame.size.width,
                height: axWindowFrame.size.height
            )
            var bestScreen: ScreenMetrics?
            var bestArea: CGFloat = 0
            for screen in screens {
                let overlap = screen.fullFrame.intersection(appKitRect)
                if !overlap.isNull && !overlap.isEmpty {
                    let area = overlap.width * overlap.height
                    if area > bestArea {
                        bestArea = area
                        bestScreen = screen
                    }
                }
            }
            if let bestScreen {
                return bestScreen
            }
        }

        return nil
    }

    /// Computes target AX top-left origin + size from AppKit `NSScreen.visibleFrame` (bottom-left origin).
    public static func targetAXFrame(
        layout: String,
        currentScreen: ScreenMetrics,
        primaryScreenHeight: CGFloat,
        allScreens: [ScreenMetrics] = [],
        currentAXFrame: CGRect? = nil
    ) -> CGRect? {
        let key = normalizeLayout(layout)
        let chosenScreen: ScreenMetrics
        if key == "next_display", allScreens.count > 1 {
            if let idx = allScreens.firstIndex(of: currentScreen) {
                chosenScreen = allScreens[(idx + 1) % allScreens.count]
            } else {
                chosenScreen = allScreens[0]
            }
        } else {
            chosenScreen = currentScreen
        }

        let currentAppKitFrame: CGRect? = currentAXFrame.map { ax in
            CGRect(
                x: ax.origin.x,
                y: primaryScreenHeight - (ax.origin.y + ax.size.height),
                width: ax.size.width,
                height: ax.size.height
            )
        }

        guard let appKitTarget = frame(
            for: key,
            in: chosenScreen.visibleFrame,
            currentFrame: currentAppKitFrame
        ) else {
            return nil
        }

        // Convert AppKit bottom-left coordinates into Quartz / AX top-left coordinates:
        // axY = primaryScreenHeight - (appKitY + height)
        let axY = primaryScreenHeight - (appKitTarget.origin.y + appKitTarget.size.height)
        return CGRect(
            x: appKitTarget.origin.x,
            y: axY,
            width: appKitTarget.size.width,
            height: appKitTarget.size.height
        )
    }
}

// MARK: - Key Chord Parser & UTF-16 Typing Chunker

public struct ParsedKeyChord: Equatable, Sendable {
    public let modifierKeyCodes: [CGKeyCode]
    public let modifierFlags: CGEventFlags
    public let primaryKeyCode: CGKeyCode

    public init(modifierKeyCodes: [CGKeyCode], modifierFlags: CGEventFlags, primaryKeyCode: CGKeyCode) {
        self.modifierKeyCodes = modifierKeyCodes
        self.modifierFlags = modifierFlags
        self.primaryKeyCode = primaryKeyCode
    }
}

public enum KeyChordParser {
    private static let keyMap: [String: CGKeyCode] = [
        "a": CGKeyCode(kVK_ANSI_A), "b": CGKeyCode(kVK_ANSI_B), "c": CGKeyCode(kVK_ANSI_C),
        "d": CGKeyCode(kVK_ANSI_D), "e": CGKeyCode(kVK_ANSI_E), "f": CGKeyCode(kVK_ANSI_F),
        "g": CGKeyCode(kVK_ANSI_G), "h": CGKeyCode(kVK_ANSI_H), "i": CGKeyCode(kVK_ANSI_I),
        "j": CGKeyCode(kVK_ANSI_J), "k": CGKeyCode(kVK_ANSI_K), "l": CGKeyCode(kVK_ANSI_L),
        "m": CGKeyCode(kVK_ANSI_M), "n": CGKeyCode(kVK_ANSI_N), "o": CGKeyCode(kVK_ANSI_O),
        "p": CGKeyCode(kVK_ANSI_P), "q": CGKeyCode(kVK_ANSI_Q), "r": CGKeyCode(kVK_ANSI_R),
        "s": CGKeyCode(kVK_ANSI_S), "t": CGKeyCode(kVK_ANSI_T), "u": CGKeyCode(kVK_ANSI_U),
        "v": CGKeyCode(kVK_ANSI_V), "w": CGKeyCode(kVK_ANSI_W), "x": CGKeyCode(kVK_ANSI_X),
        "y": CGKeyCode(kVK_ANSI_Y), "z": CGKeyCode(kVK_ANSI_Z),
        "0": CGKeyCode(kVK_ANSI_0), "1": CGKeyCode(kVK_ANSI_1), "2": CGKeyCode(kVK_ANSI_2),
        "3": CGKeyCode(kVK_ANSI_3), "4": CGKeyCode(kVK_ANSI_4), "5": CGKeyCode(kVK_ANSI_5),
        "6": CGKeyCode(kVK_ANSI_6), "7": CGKeyCode(kVK_ANSI_7), "8": CGKeyCode(kVK_ANSI_8),
        "9": CGKeyCode(kVK_ANSI_9),
        "return": CGKeyCode(kVK_Return), "enter": CGKeyCode(kVK_Return),
        "tab": CGKeyCode(kVK_Tab),
        "space": CGKeyCode(kVK_Space),
        "backspace": CGKeyCode(kVK_Delete), "delete": CGKeyCode(kVK_ForwardDelete),
        "esc": CGKeyCode(kVK_Escape), "escape": CGKeyCode(kVK_Escape),
        "up": CGKeyCode(kVK_UpArrow), "down": CGKeyCode(kVK_DownArrow),
        "left": CGKeyCode(kVK_LeftArrow), "right": CGKeyCode(kVK_RightArrow),
        "home": CGKeyCode(kVK_Home), "end": CGKeyCode(kVK_End),
        "pageup": CGKeyCode(kVK_PageUp), "pagedown": CGKeyCode(kVK_PageDown),
        "page_up": CGKeyCode(kVK_PageUp), "page_down": CGKeyCode(kVK_PageDown),
        "minus": CGKeyCode(kVK_ANSI_Minus), "-": CGKeyCode(kVK_ANSI_Minus),
        "equal": CGKeyCode(kVK_ANSI_Equal), "=": CGKeyCode(kVK_ANSI_Equal),
        "plus": CGKeyCode(kVK_ANSI_Equal),
        "[": CGKeyCode(kVK_ANSI_LeftBracket), "]": CGKeyCode(kVK_ANSI_RightBracket),
        ",": CGKeyCode(kVK_ANSI_Comma), ".": CGKeyCode(kVK_ANSI_Period),
        "/": CGKeyCode(kVK_ANSI_Slash), ";": CGKeyCode(kVK_ANSI_Semicolon),
        "'": CGKeyCode(kVK_ANSI_Quote), "\\": CGKeyCode(kVK_ANSI_Backslash),
        "`": CGKeyCode(kVK_ANSI_Grave),
        "f1": CGKeyCode(kVK_F1), "f2": CGKeyCode(kVK_F2), "f3": CGKeyCode(kVK_F3),
        "f4": CGKeyCode(kVK_F4), "f5": CGKeyCode(kVK_F5), "f6": CGKeyCode(kVK_F6),
        "f7": CGKeyCode(kVK_F7), "f8": CGKeyCode(kVK_F8), "f9": CGKeyCode(kVK_F9),
        "f10": CGKeyCode(kVK_F10), "f11": CGKeyCode(kVK_F11), "f12": CGKeyCode(kVK_F12),
    ]

    public static func parse(_ chord: String) -> ParsedKeyChord? {
        let parts = chord
            .lowercased()
            .split(separator: "+")
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }

        guard !parts.isEmpty else { return nil }

        var flags: CGEventFlags = []
        var modKeyCodes: [CGKeyCode] = []
        var primary: CGKeyCode?

        for part in parts {
            switch part {
            case "cmd", "command", "meta", "super":
                flags.insert(.maskCommand)
                modKeyCodes.append(CGKeyCode(kVK_Command))
            case "shift":
                flags.insert(.maskShift)
                modKeyCodes.append(CGKeyCode(kVK_Shift))
            case "alt", "opt", "option":
                flags.insert(.maskAlternate)
                modKeyCodes.append(CGKeyCode(kVK_Option))
            case "ctrl", "control":
                flags.insert(.maskControl)
                modKeyCodes.append(CGKeyCode(kVK_Control))
            case "fn":
                flags.insert(.maskSecondaryFn)
                modKeyCodes.append(CGKeyCode(kVK_Function))
            default:
                guard primary == nil, let code = keyMap[part] else {
                    return nil
                }
                primary = code
            }
        }

        guard let primaryKeyCode = primary else { return nil }
        return ParsedKeyChord(
            modifierKeyCodes: modKeyCodes,
            modifierFlags: flags,
            primaryKeyCode: primaryKeyCode
        )
    }
}

public enum TextTypingChunk: Equatable, Sendable {
    case unicode([UniChar])
    case returnKey
    case tabKey
}

public enum UnicodeTypingPlanner {
    public static let maxChunkUTF16Units = 16
    public static let pasteThresholdChars = 80

    /// Splits short strings into `<= 16` UTF-16 code unit chunks while separating Return and Tab keycodes.
    public static func planChunks(for text: String) -> [TextTypingChunk] {
        var chunks: [TextTypingChunk] = []
        var buffer: [UniChar] = []

        func flushBuffer() {
            if !buffer.isEmpty {
                chunks.append(.unicode(buffer))
                buffer.removeAll(keepingCapacity: true)
            }
        }

        for scalar in text.unicodeScalars {
            if scalar == "\n" || scalar == "\r" {
                flushBuffer()
                chunks.append(.returnKey)
                continue
            }
            if scalar == "\t" {
                flushBuffer()
                chunks.append(.tabKey)
                continue
            }
            let units = Array(String(scalar).utf16)
            if buffer.count + units.count > maxChunkUTF16Units {
                flushBuffer()
            }
            buffer.append(contentsOf: units)
        }
        flushBuffer()
        return chunks
    }
}

// MARK: - ControlCenter DND Fallback Helper (Pure, Unit-Tested)

public struct ControlCenterMenuBarItem: Equatable, Sendable {
    public let identifier: String
    public let title: String
    public let description: String
    public let value: String
    public let frame: CGRect

    public init(
        identifier: String = "",
        title: String = "",
        description: String = "",
        value: String = "",
        frame: CGRect = .zero
    ) {
        self.identifier = identifier
        self.title = title
        self.description = description
        self.value = value
        self.frame = frame
    }
}

public enum ControlCenterDNDAction: Equatable, Sendable {
    case alreadyInDesiredState(active: Bool)
    case toggle(targetActive: Bool)

    public var targetActive: Bool {
        switch self {
        case .alreadyInDesiredState(let active):
            return active
        case .toggle(let targetActive):
            return targetActive
        }
    }

    public var detail: String {
        switch self {
        case .alreadyInDesiredState(let active):
            return active ? "dnd -> on (already active)" : "dnd -> off (already inactive)"
        case .toggle(let targetActive):
            return targetActive ? "dnd -> on (control_center_option_click)" : "dnd -> off (control_center_option_click)"
        }
    }
}

public enum ControlCenterDNDHelper {
    /// Returns true if the menu bar item represents the Focus / Do Not Disturb menu bar extra.
    public static func isFocusMenuBarItem(_ item: ControlCenterMenuBarItem) -> Bool {
        let fields = [item.identifier, item.title, item.description, item.value]
        for raw in fields {
            let lower = raw.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            if lower.isEmpty { continue }
            if lower.contains("do not disturb") || lower.contains("donotdisturb") {
                return true
            }
            let tokens = lower.split { !$0.isLetter && !$0.isNumber }
            if tokens.contains("focus") || tokens.contains("dnd") {
                return true
            }
        }
        return false
    }

    /// Returns true when a Focus / DND menu bar extra is already present in ControlCenter's menu bar.
    public static func isFocusActive(in items: [ControlCenterMenuBarItem]) -> Bool {
        items.contains { isFocusMenuBarItem($0) }
    }

    /// Plans the ControlCenter DND state transition for `requestedState` (`"on"`, `"off"`, or `"toggle"`).
    public static func planAction(
        requestedState: String,
        isFocusActive: Bool
    ) -> ControlCenterDNDAction {
        let normalized = requestedState.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        switch normalized {
        case "on":
            return isFocusActive ? .alreadyInDesiredState(active: true) : .toggle(targetActive: true)
        case "off":
            return isFocusActive ? .toggle(targetActive: false) : .alreadyInDesiredState(active: false)
        default:
            return .toggle(targetActive: !isFocusActive)
        }
    }

    /// Locates the Clock / date-time menu bar extra in ControlCenter's menu bar children.
    ///
    /// Priority:
    /// 1. Identifier matching `"Clock"` (case-insensitive, e.g. `"Clock"`, `"com.apple.menuextra.clock"`),
    ///    preferring an item on the primary display (`0 <= x < primaryScreenWidth`).
    /// 2. Description, title, or value containing `"Clock"` or a time/date string with `":"` (excluding Focus items),
    ///    preferring an item on the primary display.
    /// 3. Fallback: rightmost non-Focus menu bar item on the primary screen with `x > primaryScreenWidth * 0.75`.
    public static func findClockMenuBarItemIndex(
        in items: [ControlCenterMenuBarItem],
        primaryScreenWidth: CGFloat
    ) -> Int? {
        guard !items.isEmpty else { return nil }

        func isOnPrimaryScreen(_ item: ControlCenterMenuBarItem) -> Bool {
            guard primaryScreenWidth > 0 else { return true }
            guard item.frame.width > 0 && item.frame.height > 0 else { return false }
            return item.frame.origin.x >= 0 && item.frame.origin.x < primaryScreenWidth
        }

        // Tier 1: Identifier matches "Clock"
        var tier1Matches: [Int] = []
        for (idx, item) in items.enumerated() {
            if isFocusMenuBarItem(item) { continue }
            let idLower = item.identifier.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            if idLower == "clock" || idLower.contains("clock") {
                tier1Matches.append(idx)
            }
        }
        if let primaryMatch = tier1Matches.first(where: { isOnPrimaryScreen(items[$0]) }) {
            return primaryMatch
        }
        if let firstMatch = tier1Matches.first {
            return firstMatch
        }

        // Tier 2a: Description / title / value contains "clock" or a time token (`\d:\d`)
        // Tier 2b: Description / title / value contains ":" (broader date/time fallback)
        var tier2TimeMatches: [Int] = []
        var tier2ColonMatches: [Int] = []
        for (idx, item) in items.enumerated() {
            if isFocusMenuBarItem(item) { continue }
            let fields = [item.description, item.title, item.value]
            let matchesClockOrTime = fields.contains { raw in
                let lower = raw.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
                return lower.contains("clock") || containsTimeColon(lower)
            }
            if matchesClockOrTime {
                tier2TimeMatches.append(idx)
                continue
            }
            if fields.contains(where: { $0.contains(":") }) {
                tier2ColonMatches.append(idx)
            }
        }

        if let primaryMatch = tier2TimeMatches.first(where: { isOnPrimaryScreen(items[$0]) }) {
            return primaryMatch
        }
        if let firstMatch = tier2TimeMatches.first {
            return firstMatch
        }
        if let primaryMatch = tier2ColonMatches.first(where: { isOnPrimaryScreen(items[$0]) }) {
            return primaryMatch
        }
        if let firstMatch = tier2ColonMatches.first {
            return firstMatch
        }

        // Tier 3: Rightmost non-Focus menu bar item on the primary screen with x > primaryScreenWidth * 0.75
        guard primaryScreenWidth > 0 else { return nil }
        let thresholdX = primaryScreenWidth * 0.75
        var bestIdx: Int?
        var bestX: CGFloat = -CGFloat.greatestFiniteMagnitude

        for (idx, item) in items.enumerated() {
            if isFocusMenuBarItem(item) { continue }
            let x = item.frame.origin.x
            guard item.frame.width > 0,
                  item.frame.height > 0,
                  x > thresholdX,
                  x < primaryScreenWidth else {
                continue
            }
            if x > bestX {
                bestX = x
                bestIdx = idx
            }
        }
        return bestIdx
    }

    /// Computes the click center (`AXPosition + AXSize / 2`) for a menu bar item.
    public static func clickCenter(for item: ControlCenterMenuBarItem) -> CGPoint? {
        guard item.frame.width > 0, item.frame.height > 0 else {
            return nil
        }
        return CGPoint(
            x: item.frame.origin.x + item.frame.size.width / 2.0,
            y: item.frame.origin.y + item.frame.size.height / 2.0
        )
    }

    private static func containsTimeColon(_ text: String) -> Bool {
        let chars = Array(text)
        guard chars.count >= 3 else { return false }
        for i in 1..<(chars.count - 1) {
            if chars[i] == ":", chars[i - 1].isNumber, chars[i + 1].isNumber {
                return true
            }
        }
        return false
    }
}

// MARK: - Target Stability Checker (Pure, Unit-Tested)

public enum TargetStabilityChecker {
    public static let defaultTolerance: CGFloat = 2.0

    /// Returns `true` when `rect` has finite origin/size and strictly positive width & height.
    public static func isValidNonZeroRect(_ rect: CGRect) -> Bool {
        guard !rect.isNull, !rect.isInfinite else { return false }
        let x = rect.origin.x
        let y = rect.origin.y
        let w = rect.size.width
        let h = rect.size.height
        return x.isFinite && y.isFinite && w.isFinite && h.isFinite && w > 0 && h > 0
    }

    /// Returns `true` when both rectangles are finite non-zero and `x`, `y`, `width`, `height`
    /// changed by at most `tolerance` points (default `2.0pt`) between consecutive readings.
    public static func isStable(
        previous: CGRect,
        current: CGRect,
        tolerance: CGFloat = defaultTolerance
    ) -> Bool {
        guard tolerance.isFinite, tolerance >= 0 else { return false }
        guard isValidNonZeroRect(previous), isValidNonZeroRect(current) else { return false }
        return abs(current.origin.x - previous.origin.x) <= tolerance
            && abs(current.origin.y - previous.origin.y) <= tolerance
            && abs(current.size.width - previous.size.width) <= tolerance
            && abs(current.size.height - previous.size.height) <= tolerance
    }
}

// MARK: - Scroll Target & Smooth Chunk Planner (Pure, Unit-Tested)

public enum ScrollTargetPlanner {
    public static let defaultFallbackBounds = CGRect(x: 0, y: 0, width: 1440, height: 900)
    public static let pixelsPerAmountUnit = 200

    public struct TargetResult: Equatable, Sendable {
        public let point: CGPoint
        public let shouldMoveCursor: Bool
        public let region: String

        public init(point: CGPoint, shouldMoveCursor: Bool, region: String) {
            self.point = point
            self.shouldMoveCursor = shouldMoveCursor
            self.region = region
        }
    }

    /// Computes the target screen point and whether the cursor should move for a scroll operation.
    ///
    /// - Supported regions:
    ///   - `"main"` (default): aims at `(0.58, 0.50)` of the window frame (pane x in `[0.30, 0.94]`, y in `[0.12, 0.92]`)
    ///   - `"sidebar"` / `"left"`: aims at `(0.18, 0.50)` (pane x in `[0.04, 0.34]`, y in `[0.12, 0.92]`)
    ///   - `"right"`: aims at `(0.78, 0.50)` (pane x in `[0.62, 0.96]`, y in `[0.12, 0.92]`)
    ///   - `"center"`: aims at `(0.50, 0.50)` (pane x in `[0.20, 0.80]`, y in `[0.12, 0.92]`)
    /// - Only moves the cursor if `currentCursor` is outside the target pane or an explicit `region` was requested.
    public static func computeTargetPoint(
        windowFrame: CGRect?,
        region: String? = nil,
        currentCursor: CGPoint? = nil,
        fallbackBounds: CGRect = defaultFallbackBounds
    ) -> TargetResult {
        let frame: CGRect
        if let wf = windowFrame, TargetStabilityChecker.isValidNonZeroRect(wf) {
            frame = wf
        } else if TargetStabilityChecker.isValidNonZeroRect(fallbackBounds) {
            frame = fallbackBounds
        } else {
            frame = defaultFallbackBounds
        }

        let trimmed = region?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        let explicitRegionRequested = (trimmed != nil && !(trimmed?.isEmpty ?? true))

        let normalizedRegion: String
        let targetFracX: CGFloat
        let targetFracY: CGFloat
        let paneMinFracX: CGFloat
        let paneMaxFracX: CGFloat

        switch trimmed {
        case "sidebar", "left":
            normalizedRegion = "sidebar"
            targetFracX = 0.18
            targetFracY = 0.50
            paneMinFracX = 0.04
            paneMaxFracX = 0.34
        case "right":
            normalizedRegion = "right"
            targetFracX = 0.78
            targetFracY = 0.50
            paneMinFracX = 0.62
            paneMaxFracX = 0.96
        case "center":
            normalizedRegion = "center"
            targetFracX = 0.50
            targetFracY = 0.50
            paneMinFracX = 0.20
            paneMaxFracX = 0.80
        default:
            normalizedRegion = "main"
            targetFracX = 0.58
            targetFracY = 0.50
            paneMinFracX = 0.30
            paneMaxFracX = 0.94
        }

        let paneRect = CGRect(
            x: frame.minX + frame.width * paneMinFracX,
            y: frame.minY + frame.height * 0.12,
            width: frame.width * (paneMaxFracX - paneMinFracX),
            height: frame.height * 0.80
        )

        if !explicitRegionRequested,
           let cursor = currentCursor,
           cursor.x.isFinite,
           cursor.y.isFinite,
           paneRect.contains(cursor) {
            return TargetResult(
                point: cursor,
                shouldMoveCursor: false,
                region: normalizedRegion
            )
        }

        let targetPoint = CGPoint(
            x: (frame.minX + frame.width * targetFracX).rounded(),
            y: (frame.minY + frame.height * targetFracY).rounded()
        )
        return TargetResult(
            point: targetPoint,
            shouldMoveCursor: true,
            region: normalizedRegion
        )
    }

    /// Maps clamped scroll amount (`1...10`) to `6...10` smooth incremental scroll ticks.
    public static func recommendedSteps(forAmount amount: Int) -> Int {
        let clamped = max(1, min(10, amount))
        return min(10, max(6, 5 + clamped))
    }

    /// Splits `totalPixels` (signed) into `steps` smooth ease-out pixel deltas whose sum equals `totalPixels` exactly.
    ///
    /// Uses a quadratic ease-out curve (`1 - (1 - t)^2`) so early ticks carry larger deltas and later ticks taper smoothly,
    /// avoiding single-large-tick drops in Telegram, WhatsApp, Chromium, and Electron scroll containers.
    public static func chunkDeltas(totalPixels: Int, steps: Int = 8) -> [Int32] {
        guard totalPixels != 0 else { return [] }
        let sign: Int32 = totalPixels > 0 ? 1 : -1
        let absTotal = abs(totalPixels)
        let clampedSteps = max(1, min(steps, 20))
        let effectiveSteps = min(clampedSteps, absTotal)

        if effectiveSteps == 1 {
            return [sign * Int32(clamping: absTotal)]
        }

        var deltas: [Int32] = []
        deltas.reserveCapacity(effectiveSteps)
        var prevCumulative = 0

        for idx in 1...effectiveSteps {
            let cumulative: Int
            if idx == effectiveSteps {
                cumulative = absTotal
            } else {
                let t = Double(idx) / Double(effectiveSteps)
                let eased = 1.0 - (1.0 - t) * (1.0 - t)
                let remainingSteps = effectiveSteps - idx
                // Keep at least 1px available for each remaining step so every chunk stays non-zero.
                let maxAllowed = absTotal - remainingSteps
                let minAllowed = prevCumulative + 1
                let raw = Int((Double(absTotal) * eased).rounded())
                cumulative = max(minAllowed, min(maxAllowed, raw))
            }
            let mag = cumulative - prevCumulative
            prevCumulative = cumulative
            deltas.append(sign * Int32(clamping: mag))
        }
        return deltas
    }
}

// MARK: - In-Memory Countdown Timer Manager

public final class TimerManager: @unchecked Sendable {
    private let lock = NSLock()
    private let queue = DispatchQueue(label: "dev.plovhack.bip.timers", qos: .userInitiated)
    private var timers: [String: DispatchSourceTimer] = [:]
    private var counter = 0
    private let onEvent: @Sendable (TimerUpdateEvent) -> Void
    private let playSoundOnComplete: Bool

    public init(
        playSoundOnComplete: Bool = true,
        onEvent: @escaping @Sendable (TimerUpdateEvent) -> Void
    ) {
        self.playSoundOnComplete = playSoundOnComplete
        self.onEvent = onEvent
    }

    public func startTimer(durationSec: Int, label: String?) -> String {
        let clamped = max(1, min(durationSec, 86_400))
        let displayLabel = (label?.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty == false)
            ? label!.trimmingCharacters(in: .whitespacesAndNewlines)
            : "Timer"

        lock.lock()
        counter += 1
        let timerId = "tm_\(counter)"
        lock.unlock()

        let remainingBox = LockedInt(clamped)
        let source = DispatchSource.makeTimerSource(queue: queue)
        source.schedule(deadline: .now() + 1.0, repeating: 1.0, leeway: .milliseconds(20))

        // Emit immediate start event
        onEvent(TimerUpdateEvent(timerId: timerId, label: displayLabel, remainingSec: clamped, state: "running"))

        source.setEventHandler { [weak self] in
            guard let self else { return }
            let nextVal = remainingBox.decrement()
            if nextVal <= 0 {
                self.cancelInternal(timerId: timerId, emitCancelled: false)
                self.onEvent(TimerUpdateEvent(timerId: timerId, label: displayLabel, remainingSec: 0, state: "done"))
                if self.playSoundOnComplete {
                    DispatchQueue.main.async {
                        NSSound(named: NSSound.Name("Glass"))?.play()
                    }
                }
            } else {
                self.onEvent(TimerUpdateEvent(timerId: timerId, label: displayLabel, remainingSec: nextVal, state: "running"))
            }
        }

        lock.lock()
        timers[timerId] = source
        lock.unlock()
        source.resume()
        return timerId
    }

    public func cancelTimer(timerId: String, label: String = "Timer") {
        if cancelInternal(timerId: timerId, emitCancelled: true) {
            onEvent(TimerUpdateEvent(timerId: timerId, label: label, remainingSec: 0, state: "cancelled"))
        }
    }

    public func cancelAll() {
        lock.lock()
        let active = timers.values
        timers.removeAll()
        lock.unlock()
        for src in active {
            src.cancel()
        }
    }

    @discardableResult
    private func cancelInternal(timerId: String, emitCancelled: Bool) -> Bool {
        lock.lock()
        let removed = timers.removeValue(forKey: timerId)
        lock.unlock()
        removed?.cancel()
        return removed != nil && emitCancelled
    }
}

private final class LockedInt: @unchecked Sendable {
    private let lock = NSLock()
    private var value: Int
    init(_ initial: Int) { self.value = initial }
    func decrement() -> Int {
        lock.lock()
        defer { lock.unlock() }
        value -= 1
        return value
    }
}

// MARK: - Safe Subprocess Runner (Direct argv only, no shell)

public struct ProcessRunResult: Sendable {
    public let exitCode: Int32
    public let stdout: String
    public let stderr: String
}

public enum SafeProcessRunner {
    /// Executes an explicit binary path with argv array. Never invokes a shell.
    public static func run(
        executablePath: String,
        arguments: [String],
        timeoutSec: TimeInterval = 5.0
    ) throws -> ProcessRunResult {
        guard FileManager.default.isExecutableFile(atPath: executablePath) else {
            throw NSError(
                domain: "BipNative.SafeProcessRunner",
                code: 127,
                userInfo: [NSLocalizedDescriptionKey: "Executable not found: \(executablePath)"]
            )
        }

        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: executablePath)
        proc.arguments = arguments

        let outPipe = Pipe()
        let errPipe = Pipe()
        proc.standardOutput = outPipe
        proc.standardError = errPipe

        let done = DispatchSemaphore(value: 0)
        proc.terminationHandler = { _ in done.signal() }

        try proc.run()
        let waitResult = done.wait(timeout: .now() + timeoutSec)
        if waitResult == .timedOut {
            proc.terminate()
            // Full detail goes to the log only; the surfaced error stays a plain category word.
            fputs("SafeProcessRunner: command timed out after \(timeoutSec)s: \(executablePath)\n", stderr)
            throw timeoutError
        }

        let outData = outPipe.fileHandleForReading.readDataToEndOfFile()
        let errData = errPipe.fileHandleForReading.readDataToEndOfFile()
        return ProcessRunResult(
            exitCode: proc.terminationStatus,
            stdout: String(data: outData, encoding: .utf8) ?? "",
            stderr: String(data: errData, encoding: .utf8) ?? ""
        )
    }

    /// Surfaced error for a timed-out command: code 124, description exactly `timeout`.
    public static let timeoutDescription = "timeout"
    public static let timeoutError = NSError(
        domain: "BipNative.SafeProcessRunner",
        code: 124,
        userInfo: [NSLocalizedDescriptionKey: timeoutDescription]
    )

    public static func firstExecutable(in candidates: [String]) -> String? {
        candidates.first { FileManager.default.isExecutableFile(atPath: $0) }
    }
}

// MARK: - AXPress No-Op Detection (Pure, Unit-Tested)

/// Cheap snapshot of observable UI state around a pressed element, taken before and after AXPress.
/// `nil` fields are attributes that could not be read; they compare like any other value.
public struct ClickFingerprint: Equatable, Sendable {
    public var appWindowCount: Int?
    public var focusedWindowTitle: String?
    public var focusedWindowChildCount: Int?
    /// Focused element identity: role, title and the AX element hash.
    public var focusedElement: String?
    public var elementValue: String?
    public var elementEnabled: Bool?
    /// Selected rows (AXSelectedRows) of the nearest AXTable/AXOutline ancestor: count and element hashes.
    public var selectedRows: String?

    public init(
        appWindowCount: Int? = nil,
        focusedWindowTitle: String? = nil,
        focusedWindowChildCount: Int? = nil,
        focusedElement: String? = nil,
        elementValue: String? = nil,
        elementEnabled: Bool? = nil,
        selectedRows: String? = nil
    ) {
        self.appWindowCount = appWindowCount
        self.focusedWindowTitle = focusedWindowTitle
        self.focusedWindowChildCount = focusedWindowChildCount
        self.focusedElement = focusedElement
        self.elementValue = elementValue
        self.elementEnabled = elementEnabled
        self.selectedRows = selectedRows
    }

    /// True when nothing at all could be read, so a comparison says nothing.
    public var isEmpty: Bool { self == ClickFingerprint() }
}

public enum AXPressNoOpPolicy {
    /// Roles where AXPress may report success without doing anything (live case: Photo Booth "take photo").
    /// Rows, cells, texts, images and groups too: a sidebar row (Slack "Threads", Finder, Settings) may
    /// accept AXPress and do nothing. Any other role qualifies when it lists AXPress among its actions.
    public static let verifiedRoles: Set<String> = [
        "AXButton", "AXMenuButton", "AXCheckBox", "AXRadioButton", "AXLink",
        "AXRow", "AXCell", "AXStaticText", "AXImage", "AXGroup", "AXOutlineRow",
    ]

    /// True when a successful AXPress on this element is checked for a no-op.
    public static func verifies(role: String, hasPressAction: Bool) -> Bool {
        verifiedRoles.contains(role) || hasPressAction
    }

    /// Apps where a pointer click after a successful AXPress must never happen. Starts empty.
    public static let pointerFallbackDenylist: Set<String> = []

    /// Delays (ms after AXPress) at which the fingerprint is re-read; any change stops the check.
    public static let settleSamplesMs: [UInt32] = [250, 450]

    /// Decides whether one pointer click should follow an AXPress that reported success.
    /// Fires only when the UI is provably unchanged; any doubt means no second fire.
    public static func shouldPointerFallback(
        before: ClickFingerprint,
        after: ClickFingerprint,
        elementVanished: Bool,
        role: String,
        bundleId: String?,
        pointHitsTargetApp: Bool = true,
        hasPressAction: Bool = false,
        denylist: Set<String> = pointerFallbackDenylist
    ) -> Bool {
        guard verifies(role: role, hasPressAction: hasPressAction) else { return false }
        if let bundleId, denylist.contains(bundleId) { return false }
        if elementVanished { return false }
        if before.isEmpty { return false }
        guard pointHitsTargetApp else { return false }
        return before == after
    }
}

// MARK: - Chromium / Electron Click Routing (Pure, Unit-Tested)

/// Chromium's AXPress on div-based rows (Slack's sidebar, Chrome pages) reports success and does nothing,
/// so Electron / CEF apps and anything inside an AXWebArea get ONE real pointer click as the primary action.
public enum ChromiumClickPolicy {
    /// Max ancestors walked to find an AXWebArea or the nearest AXTable/AXOutline.
    public static let maxAncestorDepth = 40

    /// True when the app bundle's Contents/Frameworks holds Electron or the Chromium Embedded Framework.
    public static func isChromiumBundle(frameworks: [String]) -> Bool {
        frameworks.contains { name in
            name == "Electron Framework.framework" || name.contains("Chromium Embedded")
        }
    }

    /// True when the element itself or one of its ancestors (nearest first) is an AXWebArea.
    public static func isInsideWebArea(role: String, ancestorRoles: [String]) -> Bool {
        role == "AXWebArea" || ancestorRoles.prefix(maxAncestorDepth).contains("AXWebArea")
    }

    /// Pointer click first (instead of AXPress) only for Chromium targets with a visible point on the
    /// target app; otherwise the AXPress path runs (with its own no-op fallback).
    public static func pointerIsPrimary(
        isChromiumApp: Bool,
        insideWebArea: Bool,
        hasVisibleRect: Bool,
        pointHitsTargetApp: Bool
    ) -> Bool {
        (isChromiumApp || insideWebArea) && hasVisibleRect && pointHitsTargetApp
    }

    private static let cacheLock = NSLock()
    nonisolated(unsafe) private static var cache: [String: Bool] = [:]

    /// Cached per bundle path: does this app ship Electron / CEF?
    public static func isChromiumApp(bundleURL: URL?) -> Bool {
        guard let bundleURL else { return false }
        let key = bundleURL.path
        cacheLock.lock()
        if let hit = cache[key] { cacheLock.unlock(); return hit }
        cacheLock.unlock()
        let fw = bundleURL.appendingPathComponent("Contents/Frameworks").path
        let names = (try? FileManager.default.contentsOfDirectory(atPath: fw)) ?? []
        let result = isChromiumBundle(frameworks: names)
        cacheLock.lock(); cache[key] = result; cacheLock.unlock()
        return result
    }
}

// MARK: - Focused-Element Fallback & Readback Verification (Pure, Unit-Tested)

public struct FocusedElementInfo: Equatable, Sendable {
    public let role: String
    public let subrole: String
    public let label: String
    public let rect: RectDTO?

    public init(
        role: String,
        subrole: String = "",
        label: String = "",
        rect: RectDTO? = nil
    ) {
        self.role = role
        self.subrole = subrole
        self.label = label
        self.rect = rect
    }

    public var isSecure: Bool {
        role == "AXSecureTextField" || subrole == "AXSecureTextField"
    }
}

public enum TextReadbackVerifier {
    /// Returns `true` when `readback` confirms `typedText` was inserted:
    /// - contains `typedText` (or its trimmed form), OR
    /// - is non-empty and changed relative to `beforeValue` (covers fields that format/normalize input).
    public static func isVerified(
        typedText: String,
        readback: String?,
        beforeValue: String? = nil
    ) -> Bool {
        guard let readback else { return false }
        let trimmedTyped = typedText.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmedTyped.isEmpty {
            return true
        }
        if readback.contains(typedText) || readback.contains(trimmedTyped) {
            return true
        }
        guard !readback.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            return false
        }
        if let beforeValue, readback == beforeValue {
            return false
        }
        return true
    }

    /// Returns `true` when a readable field remained empty or completely unchanged after typing
    /// (e.g. Electron/Chrome/Slack/Telegram `AXTextArea` where `AXSetValue` / `AXFocused` silently no-oped).
    /// Returns `false` when `afterValue` is `nil` (unreadable) so we never double-paste into opaque controls.
    public static func shouldRetryViaPaste(
        typedText: String,
        beforeValue: String?,
        afterValue: String?
    ) -> Bool {
        let trimmedTyped = typedText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmedTyped.isEmpty else { return false }
        guard let afterValue else { return false }

        if afterValue.contains(typedText) || afterValue.contains(trimmedTyped) {
            return false
        }
        if afterValue.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            return true
        }
        if let beforeValue, afterValue == beforeValue {
            return true
        }
        return false
    }
}

/// Injectable I/O hooks for `type_text` so unit tests can exercise focused-element fallback,
/// secure-field blocking, and readback-driven paste retry without sending live HID events.
public struct TypeTextIO: Sendable {
    public struct FocusedTarget: Sendable {
        public let info: FocusedElementInfo
        public let readValue: @Sendable () -> String?
        public let focusElement: @Sendable () -> Void

        public init(
            info: FocusedElementInfo,
            readValue: @escaping @Sendable () -> String?,
            focusElement: @escaping @Sendable () -> Void = {}
        ) {
            self.info = info
            self.readValue = readValue
            self.focusElement = focusElement
        }
    }

    public let getFocusedTarget: @Sendable () -> FocusedTarget?
    public let typeText: @Sendable (_ text: String) -> String
    public let pasteText: @Sendable (_ text: String) -> Void
    public let sendReturn: @Sendable () -> Void
    public let clickPoint: @Sendable (_ point: CGPoint) -> Void
    public let sleepMs: @Sendable (_ ms: Int) -> Void
    public let readElementValue: (@Sendable (_ ref: String) -> String?)?

    public init(
        getFocusedTarget: @escaping @Sendable () -> FocusedTarget?,
        typeText: @escaping @Sendable (_ text: String) -> String,
        pasteText: @escaping @Sendable (_ text: String) -> Void,
        sendReturn: @escaping @Sendable () -> Void,
        clickPoint: @escaping @Sendable (_ point: CGPoint) -> Void = { _ in },
        sleepMs: @escaping @Sendable (_ ms: Int) -> Void = { _ in },
        readElementValue: (@Sendable (_ ref: String) -> String?)? = nil
    ) {
        self.getFocusedTarget = getFocusedTarget
        self.typeText = typeText
        self.pasteText = pasteText
        self.sendReturn = sendReturn
        self.clickPoint = clickPoint
        self.sleepMs = sleepMs
        self.readElementValue = readElementValue
    }

    /// Deterministic test helper representing an environment with no focused UI element.
    public static var noFocusedTargetForTesting: TypeTextIO {
        TypeTextIO(
            getFocusedTarget: { nil },
            typeText: { _ in "cgevent_unicode" },
            pasteText: { _ in },
            sendReturn: {}
        )
    }
}

// MARK: - Native macOS 26 Actions Engine

public final class MacActions: @unchecked Sendable {
    public let axReader: AXReader
    public let timerManager: TimerManager
    private let typeTextIO: TypeTextIO?
    private let dndLock = NSLock()
    private var lastDNDState = false

    public init(
        axReader: AXReader,
        timerManager: TimerManager,
        typeTextIO: TypeTextIO? = nil
    ) {
        self.axReader = axReader
        self.timerManager = timerManager
        self.typeTextIO = typeTextIO
    }

    /// Dispatches any of the 19 local native tools by name + JSON args.
    public func execute(
        tool: String,
        args: [String: JSONValue],
        snapshotId: String? = nil
    ) async -> ToolExecutionResult {
        let start = CFAbsoluteTimeGetCurrent()
        switch tool {
        case "open_app":
            guard let app = args["app"]?.stringValue, !app.isEmpty else {
                return fail(tool, start, "Missing required argument: app")
            }
            return openApp(app: app, start: start)

        case "quit_app":
            guard let app = args["app"]?.stringValue, !app.isEmpty else {
                return fail(tool, start, "Missing required argument: app")
            }
            return quitApp(app: app, start: start)

        case "arrange_window":
            guard let layout = args["layout"]?.stringValue, !layout.isEmpty else {
                return fail(tool, start, "Missing required argument: layout")
            }
            return arrangeWindow(layout: layout, app: args["app"]?.stringValue, start: start)

        case "set_volume":
            return setVolume(level: args["level"]?.intValue, muted: args["muted"]?.boolValue, start: start)

        case "system_toggle":
            guard let setting = args["setting"]?.stringValue,
                  let state = args["state"]?.stringValue else {
                return fail(tool, start, "Missing required arguments: setting, state")
            }
            return systemToggle(setting: setting, state: state, start: start)

        case "media_control":
            guard let action = args["action"]?.stringValue else {
                return fail(tool, start, "Missing required argument: action")
            }
            return mediaControl(action: action, start: start)

        case "find_files":
            guard let query = args["query"]?.stringValue, !query.isEmpty else {
                return fail(tool, start, "Missing required argument: query")
            }
            return findFiles(query: query, folder: args["folder"]?.stringValue, start: start)

        case "open_file":
            guard let path = args["path"]?.stringValue, !path.isEmpty else {
                return fail(tool, start, "Missing required argument: path")
            }
            return openFile(path: path, start: start)

        case "create_reminder":
            guard let title = args["title"]?.stringValue, !title.isEmpty else {
                return fail(tool, start, "Missing required argument: title")
            }
            return await createReminder(title: title, dueISO: args["due_iso"]?.stringValue, start: start)

        case "create_event":
            guard let title = args["title"]?.stringValue, !title.isEmpty,
                  let startISO = args["start_iso"]?.stringValue, !startISO.isEmpty else {
                return fail(tool, start, "Missing required arguments: title, start_iso")
            }
            let duration = args["duration_min"]?.intValue ?? 30
            return await createEvent(title: title, startISO: startISO, durationMin: duration, start: start)

        case "create_note":
            guard let title = args["title"]?.stringValue,
                  let body = args["body"]?.stringValue else {
                return fail(tool, start, "Missing required arguments: title, body")
            }
            return createNote(title: title, body: body, start: start)

        case "start_timer":
            guard let durationSec = args["duration_sec"]?.intValue, durationSec >= 1 else {
                return fail(tool, start, "Missing or invalid duration_sec")
            }
            let label = args["label"]?.stringValue
            let timerId = timerManager.startTimer(durationSec: durationSec, label: label)
            return ToolExecutionResult(
                ok: true,
                tool: tool,
                ms: elapsedMs(since: start),
                detail: "Started timer \(label ?? "Timer") for \(durationSec)s",
                data: ["timer_id": .string(timerId), "duration_sec": .int(durationSec)]
            )

        case "open_url":
            guard let url = args["url"]?.stringValue else {
                return fail(tool, start, "Missing required argument: url")
            }
            return openURL(rawURL: url, start: start)

        case "web_search":
            guard let site = args["site"]?.stringValue,
                  let query = args["query"]?.stringValue else {
                return fail(tool, start, "Missing required arguments: site, query")
            }
            return webSearch(site: site, query: query, start: start)

        case "click":
            guard let ref = args["ref"]?.stringValue else {
                return fail(tool, start, "Missing required argument: ref")
            }
            return click(ref: ref, snapshotId: snapshotId, start: start)

        case "type_text":
            if let refused = refuseIfUserAppStaysBehindRemoteChrome(tool, start) { return refused }
            guard let ref = args["ref"]?.stringValue,
                  let text = args["text"]?.stringValue else {
                return fail(tool, start, "Missing required arguments: ref, text")
            }
            let submit = args["submit"]?.boolValue ?? false
            let allowSecure = args["confirmed_secure"]?.boolValue ?? false
            return typeText(ref: ref, text: text, submit: submit, snapshotId: snapshotId, allowSecure: allowSecure, start: start)

        case "press_keys":
            if let refused = refuseIfUserAppStaysBehindRemoteChrome(tool, start) { return refused }
            guard let keys = args["keys"]?.stringValue, !keys.isEmpty else {
                return fail(tool, start, "Missing required argument: keys")
            }
            return pressKeys(chord: keys, start: start)

        case "scroll":
            guard let direction = args["direction"]?.stringValue else {
                return fail(tool, start, "Missing required argument: direction")
            }
            let amount = args["amount"]?.intValue ?? 3
            let region = args["region"]?.stringValue
            let rawX = args["x"]?.doubleValue ?? args["target_x"]?.doubleValue
            let rawY = args["y"]?.doubleValue ?? args["target_y"]?.doubleValue
            let targetPoint: CGPoint?
            if rawX != nil || rawY != nil {
                guard let tx = rawX,
                      let ty = rawY,
                      let validated = Self.validateScreenPoint(x: tx, y: ty) else {
                    return fail(tool, start, "Invalid or out-of-bounds scroll coordinates")
                }
                targetPoint = validated
            } else {
                targetPoint = nil
            }
            return scroll(
                direction: direction,
                amount: amount,
                region: region,
                targetPoint: targetPoint,
                start: start
            )

        case "invoke_menu":
            guard let path = args["path"]?.stringArrayValue, path.count >= 2 else {
                return fail(tool, start, "Missing or invalid menu path")
            }
            return axReader.invokeMenu(app: args["app"]?.stringValue, path: path)

        case "drag_points":
            guard let fromX = args["from_x"]?.doubleValue,
                  let fromY = args["from_y"]?.doubleValue,
                  let toX = args["to_x"]?.doubleValue,
                  let toY = args["to_y"]?.doubleValue else {
                return fail(tool, start, "Missing required arguments: from_x, from_y, to_x, to_y")
            }
            let steps = args["steps"]?.intValue ?? 18
            let durationMs = args["duration_ms"]?.intValue ?? 180
            return dragPoints(
                fromX: fromX,
                fromY: fromY,
                toX: toX,
                toY: toY,
                steps: steps,
                durationMs: durationMs,
                start: start
            )

        case "click_point":
            guard let x = args["x"]?.doubleValue,
                  let y = args["y"]?.doubleValue else {
                return fail(tool, start, "Missing required arguments: x, y")
            }
            let button = args["button"]?.stringValue ?? "left"
            return clickPoint(x: x, y: y, button: button, start: start)

        case "type_raw":
            if let refused = refuseIfUserAppStaysBehindRemoteChrome(tool, start) { return refused }
            guard let text = args["text"]?.stringValue else {
                return fail(tool, start, "Missing required argument: text")
            }
            let submit = args["submit"]?.boolValue ?? false
            return typeRaw(text: text, submit: submit, start: start)

        default:
            return fail(tool, start, "Unsupported native tool: \(tool)")
        }
    }

    // MARK: - Coordinate Validation & Drag Path Interpolation (Pure Helpers)

    /// Validates that `(x, y)` is finite, non-negative, and within screen bounds.
    public static func validateScreenPoint(
        x: Double,
        y: Double,
        bounds: CGRect? = nil
    ) -> CGPoint? {
        guard x.isFinite, y.isFinite, x >= 0, y >= 0 else {
            return nil
        }
        let limit: CGRect
        if let bounds {
            limit = bounds
        } else {
            let screens = NSScreen.screens
            if screens.isEmpty {
                limit = CGRect(x: 0, y: 0, width: 7680, height: 4320)
            } else {
                let maxW = screens.map { $0.frame.maxX }.max() ?? 7680
                let maxH = screens.map { $0.frame.maxY }.max() ?? 4320
                limit = CGRect(x: 0, y: 0, width: max(1, maxW), height: max(1, maxH))
            }
        }
        guard x <= Double(limit.maxX), y <= Double(limit.maxY) else {
            return nil
        }
        return CGPoint(x: x, y: y)
    }

    /// Generates a smooth linearly interpolated sequence of drag points from `from` to `to`.
    /// Clamps `steps` to `1...120` and returns `clampedSteps + 1` points starting at `from` and ending at `to`.
    public static func interpolateDragPoints(
        from: CGPoint,
        to: CGPoint,
        steps: Int = 18
    ) -> [CGPoint] {
        let clampedSteps = max(1, min(steps, 120))
        var points: [CGPoint] = []
        points.reserveCapacity(clampedSteps + 1)
        for idx in 0...clampedSteps {
            let t = CGFloat(idx) / CGFloat(clampedSteps)
            let px = from.x + (to.x - from.x) * t
            let py = from.y + (to.y - from.y) * t
            points.append(CGPoint(x: px, y: py))
        }
        return points
    }

    // MARK: - The user's Chrome (personal profile, main process; never Default, never a --user-data-dir Chrome)

    /// 29.11 live: the T3 remote window (a --user-data-dir Chrome) can hold keyboard focus while the user's real
    /// app is right behind it; keys and text then landed in T3. Before any keyboard tool, bring the user's app
    /// (the same one the snapshot reports) to the front. No-op in every other case.
    /// 29.11 13:00: `activate` alone was ignored on macOS 26 (cooperative activation) and the keys still went to
    /// T3; now the move is verified (FrontActivation: activate + AXFrontmost, focus polled) and the keyboard tool
    /// is refused when the user's app does not come forward.
    private func refuseIfUserAppStaysBehindRemoteChrome(_ tool: String, _ start: CFAbsoluteTime) -> ToolExecutionResult? {
        let focusedPid = AXReader.systemWideFocusedAppPid() ?? NSWorkspace.shared.frontmostApplication?.processIdentifier
        guard let focusedPid, let focused = NSRunningApplication(processIdentifier: focusedPid),
              focused.bundleIdentifier == ChromeProfile.bundleId else { return nil }
        let ps = chromePsOutput()
        let isRemote = ChromeProfile.mainPid(psOutput: ps) != nil && !ChromeProfile.isMainChrome(pid: focusedPid, psOutput: ps)
        let decision = RemoteChromeKeyGuard.decide(
            focusedIsRemoteChrome: isRemote,
            userAppPid: isRemote ? axReader.resolveFrontmostUserApp()?.app.processIdentifier : nil,
            focusedPid: focusedPid,
            activation: .live
        )
        if case .refuse = decision {
            return fail(tool, start, "The user's app did not come to the front; keys not sent")
        }
        return nil
    }

    private func chromePsOutput() -> String {
        (try? SafeProcessRunner.run(executablePath: "/bin/ps", arguments: ["-axo", "pid=,command="], timeoutSec: 2.0))?.stdout ?? ""
    }

    private func launchProfileChrome(url: String?) -> Bool {
        let res = try? SafeProcessRunner.run(
            executablePath: "/usr/bin/open", arguments: ChromeProfile.openArguments(url: url), timeoutSec: 5.0
        )
        return res?.exitCode == 0
    }

    private func defaultBrowserIsChrome(for url: URL) -> Bool {
        guard let appURL = NSWorkspace.shared.urlForApplication(toOpen: url) else { return false }
        return Bundle(url: appURL)?.bundleIdentifier == ChromeProfile.bundleId
    }

    /// "open chrome": activate the MAIN Chrome by pid (never by bundle id: LaunchServices may pick a T3 temp
    /// instance); no window -> a new one in the personal profile; not running -> launch it with the profile.
    private func openMainChrome(start: CFAbsoluteTime) -> ToolExecutionResult {
        let profile = ChromeProfile.profileDirectory()
        if let pid = ChromeProfile.mainPid(psOutput: chromePsOutput()),
           let running = NSRunningApplication(processIdentifier: pid) {
            if running.isHidden { running.unhide() }
            running.activate(options: [.activateAllWindows])
            let appEl = AXUIElementCreateApplication(pid)
            AXUIElementSetMessagingTimeout(appEl, AXReader.perElementTimeout)
            var win = firstVisibleWindow(for: appEl)
            var opened = false
            if win == nil {
                opened = launchProfileChrome(url: nil)
                win = waitForVisibleWindow(for: appEl, maxWaitMs: 800, pollIntervalMs: 40)
            }
            if let win { raiseWindow(win) }
            // 29.11: 'open Chrome' reported ok while Chrome stayed behind the T3 window; verify it holds focus.
            let front = FrontActivation.live.bringToFront(pid)
            return ToolExecutionResult(
                ok: front, tool: "open_app", ms: elapsedMs(since: start),
                detail: !front ? "Google Chrome did not come to the front"
                    : opened ? "Opened a Google Chrome window (\(profile))" : "Activated Google Chrome (window brought forward)",
                data: ["app": .string(ChromeProfile.appName), "pid": .int(Int(pid)), "profile": .string(profile),
                       "window_brought_forward": .bool(win != nil), "frontmost": .bool(front)],
                error: front ? nil : "not_frontmost"
            )
        }
        let ok = launchProfileChrome(url: nil)
        return ToolExecutionResult(
            ok: ok, tool: "open_app", ms: elapsedMs(since: start),
            detail: ok ? "Opened Google Chrome (\(profile))" : "Failed to open Google Chrome",
            data: ["app": .string(ChromeProfile.appName), "profile": .string(profile), "launching": .bool(true)],
            error: ok ? nil : "chrome_launch_failed"
        )
    }

    /// Window chords in Chrome go to the MAIN Chrome: a temp (--user-data-dir) Chrome in front -> the main pid
    /// first, or a profile launch when there is none. Returns a result when the chord must not be posted.
    private func ensureMainChromeFront(chord: String, start: CFAbsoluteTime) -> ToolExecutionResult? {
        // 29.11 live: NSWorkspace.frontmostApplication lagged behind a just-activated Photo Booth, so its cmd+t
        // (Take Photo) was taken for a Chrome "new tab" and opened Chrome. Use the live front app (AX focus ->
        // topmost window -> NSWorkspace), the same source the snapshot's front_app comes from.
        guard ChromeProfile.isWindowChord(chord),
              let front = axReader.resolveFrontmostUserApp()?.app ?? NSWorkspace.shared.frontmostApplication,
              front.bundleIdentifier == ChromeProfile.bundleId else { return nil }
        let ps = chromePsOutput()
        if ChromeProfile.isMainChrome(pid: front.processIdentifier, psOutput: ps) { return nil }
        if let pid = ChromeProfile.mainPid(psOutput: ps), NSRunningApplication(processIdentifier: pid) != nil {
            if FrontActivation.live.bringToFront(pid) { return nil }
            return fail("press_keys", start, "Google Chrome did not come to the front; keys not sent")
        }
        let c = chord.lowercased()
        if c.hasSuffix("+w") {
            return fail("press_keys", start, "Not the user's Chrome")
        }
        let ok = launchProfileChrome(url: nil)
        return ToolExecutionResult(ok: ok, tool: "press_keys", ms: elapsedMs(since: start),
                                   detail: ok ? "Opened Google Chrome (\(ChromeProfile.profileDirectory()))" : chord)
    }

    // MARK: - 1. open_app & 2. quit_app

    private func openApp(app: String, start: CFAbsoluteTime) -> ToolExecutionResult {
        let resolvedName = AppAliasMap.resolve(app)
        if resolvedName == ChromeProfile.appName || resolvedName.lowercased() == ChromeProfile.bundleId.lowercased() {
            return openMainChrome(start: start)
        }

        // 1. Prefer an exact running app match (strictly prefers .regular over background helpers)
        if let running = findRunningApp(named: resolvedName, allowFuzzy: false) {
            return activateAndReopenRunningApp(running, fallbackName: resolvedName, start: start)
        }

        // 2. If not running by exact name, prefer launching an exact installed .app bundle
        //    so e.g. "Notes" launches /System/Applications/Notes.app instead of fuzzy-matching another app.
        if let appURL = findApplicationURL(named: resolvedName) {
            let openRes = openApplicationViaWorkspace(at: appURL, timeoutSec: 5.0)
            if let err = openRes.error {
                // Slow launchers (VS Code) miss the 5 s registration cap but come up later: if the process
                // already exists, report success with detail "launching" instead of a timeout error.
                let nsErr = err as NSError
                if nsErr.domain == "BipNative.MacActions" && nsErr.code == 124,
                   let pid = findLaunchingProcess(appURL: appURL) {
                    let launchingName = appURL.deletingPathExtension().lastPathComponent
                    return ToolExecutionResult(
                        ok: true,
                        tool: "open_app",
                        ms: elapsedMs(since: start),
                        detail: "launching",
                        data: [
                            "app": .string(launchingName),
                            "path": .string(appURL.path),
                            "pid": .int(Int(pid)),
                            "launching": .bool(true),
                            "window_brought_forward": .bool(false),
                        ]
                    )
                }
                return fail("open_app", start, "Failed to open \(resolvedName): \(err.localizedDescription)")
            }

            let launchedApp = openRes.app ?? findRunningApp(named: resolvedName, allowFuzzy: false)
            let actualName = launchedApp?.localizedName ?? appURL.deletingPathExtension().lastPathComponent
            var windowBroughtForward = false
            if let launchedApp {
                let appEl = AXUIElementCreateApplication(launchedApp.processIdentifier)
                AXUIElementSetMessagingTimeout(appEl, AXReader.perElementTimeout)
                if let win = waitForVisibleWindow(for: appEl, maxWaitMs: 500, pollIntervalMs: 25) {
                    raiseWindow(win)
                    windowBroughtForward = true
                }
            }

            var data: [String: JSONValue] = [
                "app": .string(actualName),
                "path": .string(appURL.path),
                "window_brought_forward": .bool(windowBroughtForward),
            ]
            if let pid = launchedApp?.processIdentifier {
                data["pid"] = .int(Int(pid))
            }
            let detail = windowBroughtForward
                ? "Opened \(actualName) (window brought forward)"
                : "Opened \(actualName) (no visible window yet)"
            return ToolExecutionResult(
                ok: true,
                tool: "open_app",
                ms: elapsedMs(since: start),
                detail: detail,
                data: data
            )
        }

        // 3. Fallback: fuzzy match against running .regular GUI apps (never background XPC services)
        if let running = findRunningApp(named: resolvedName, allowFuzzy: true) {
            return activateAndReopenRunningApp(running, fallbackName: resolvedName, start: start)
        }

        return fail("open_app", start, "Application not found: \(resolvedName)")
    }

    private func activateAndReopenRunningApp(
        _ running: NSRunningApplication,
        fallbackName: String,
        start: CFAbsoluteTime
    ) -> ToolExecutionResult {
        let actualName = running.localizedName ?? fallbackName
        let appEl = AXUIElementCreateApplication(running.processIdentifier)
        AXUIElementSetMessagingTimeout(appEl, AXReader.perElementTimeout)

        if running.isHidden {
            running.unhide()
        }

        let hadVisibleBefore = firstVisibleWindow(for: appEl) != nil
        let unminimizedCount = unminimizeWindows(for: appEl)

        let bundleURL = resolveBundleURL(for: running, fallbackName: fallbackName)
        var reopened = false
        if let bundleURL {
            // Sends kAEReopenApplication (Dock click / `open -a` semantics), reopening closed/minimized windows.
            let openRes = openApplicationViaWorkspace(at: bundleURL, timeoutSec: 5.0)
            reopened = (openRes.error == nil)
        }
        running.activate(options: [.activateAllWindows])

        let visibleWin = waitForVisibleWindow(for: appEl, maxWaitMs: 500, pollIntervalMs: 25)
        if let visibleWin {
            raiseWindow(visibleWin)
        }
        let windowBroughtForward = (visibleWin != nil)

        let verb: String
        if !hadVisibleBefore && reopened && windowBroughtForward {
            verb = "Reopened"
        } else {
            verb = "Activated"
        }

        let statusSuffix: String
        if windowBroughtForward {
            statusSuffix = unminimizedCount > 0 ? "(unminimized, window brought forward)" : "(window brought forward)"
        } else {
            statusSuffix = "(no visible window)"
        }

        var data: [String: JSONValue] = [
            "app": .string(actualName),
            "pid": .int(Int(running.processIdentifier)),
            "window_brought_forward": .bool(windowBroughtForward),
            "reopened": .bool(reopened),
            "unminimized": .bool(unminimizedCount > 0),
        ]
        if let path = bundleURL?.path {
            data["path"] = .string(path)
        }

        return ToolExecutionResult(
            ok: true,
            tool: "open_app",
            ms: elapsedMs(since: start),
            detail: "\(verb) \(actualName) \(statusSuffix)",
            data: data
        )
    }

    private func quitApp(app: String, start: CFAbsoluteTime) -> ToolExecutionResult {
        let resolvedName = AppAliasMap.resolve(app)
        guard let running = findRunningApp(named: resolvedName) else {
            return fail("quit_app", start, "Application not running: \(resolvedName)")
        }
        let ok = running.terminate()
        return ToolExecutionResult(
            ok: ok,
            tool: "quit_app",
            ms: elapsedMs(since: start),
            detail: ok ? "Requested quit for \(running.localizedName ?? resolvedName)" : "Terminate refused for \(resolvedName)",
            error: ok ? nil : "terminate_refused"
        )
    }

    private func findRunningApp(named name: String, allowFuzzy: Bool = true) -> NSRunningApplication? {
        let entries = AXReader.copyOnScreenWindowEntries()
        let axFocused = AXReader.systemWideFocusedAppPid()
        let withWindows = Set(entries.filter(FrontmostUserAppFilter.isEligibleUserWindow).map(\.pid))
        let front = AXReader.liveFrontPid(
            entries: entries,
            workspaceFront: NSWorkspace.shared.frontmostApplication,
            precomputedAXFocusedPid: axFocused
        )
        let apps = AXReader.liveRunningApplications(
            matchingQuery: name,
            windowEntries: entries,
            axFocusedPid: axFocused
        )
        return AppMatcher.selectBestRunningApp(
            named: name,
            from: apps,
            allowFuzzy: allowFuzzy,
            frontmostPid: front,
            pidsWithWindows: withWindows
        )
    }

    private func resolveBundleURL(for running: NSRunningApplication, fallbackName: String?) -> URL? {
        if let url = running.bundleURL {
            return url
        }
        if let bid = running.bundleIdentifier,
           let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: bid) {
            return url
        }
        if let name = fallbackName ?? running.localizedName {
            return findApplicationURL(named: name)
        }
        return nil
    }

    private func findApplicationURL(named name: String) -> URL? {
        let fm = FileManager.default
        let searchDirs = [
            "/Applications",
            "/System/Applications",
            "/System/Applications/Utilities",
            "/System/Library/CoreServices",
            (NSHomeDirectory() as NSString).appendingPathComponent("Applications"),
        ]
        let exactName = name.hasSuffix(".app") ? name : "\(name).app"
        for dir in searchDirs {
            let direct = (dir as NSString).appendingPathComponent(exactName)
            if fm.fileExists(atPath: direct) {
                return URL(fileURLWithPath: direct)
            }
        }
        // Case-insensitive directory scan
        let lowerTarget = exactName.lowercased()
        for dir in searchDirs {
            if let entries = try? fm.contentsOfDirectory(atPath: dir) {
                if let match = entries.first(where: { $0.lowercased() == lowerTarget }) {
                    return URL(fileURLWithPath: (dir as NSString).appendingPathComponent(match))
                }
            }
        }
        return NSWorkspace.shared.urlForApplication(withBundleIdentifier: name)
    }

    /// A running process (pid) for the bundle at `appURL`, matched by bundle id or by bundle path.
    private func findLaunchingProcess(appURL: URL) -> pid_t? {
        let bundleId = Bundle(url: appURL)?.bundleIdentifier
        let candidates = NSWorkspace.shared.runningApplications.map {
            LaunchingProcessMatcher.Candidate(
                pid: $0.processIdentifier,
                bundleId: $0.bundleIdentifier,
                bundlePath: $0.bundleURL?.path,
                terminated: $0.isTerminated
            )
        }
        if let pid = LaunchingProcessMatcher.match(bundleId: bundleId, bundlePath: appURL.path, in: candidates) {
            return pid
        }
        if let bundleId,
           let app = NSRunningApplication.runningApplications(withBundleIdentifier: bundleId).first(where: { !$0.isTerminated }) {
            return app.processIdentifier
        }
        return nil
    }

    private func openApplicationViaWorkspace(
        at appURL: URL,
        timeoutSec: TimeInterval = 5.0
    ) -> (app: NSRunningApplication?, error: Error?) {
        let config = NSWorkspace.OpenConfiguration()
        config.activates = true
        config.hides = false
        config.createsNewApplicationInstance = false

        let sem = DispatchSemaphore(value: 0)
        let box = LockedOpenResult()
        NSWorkspace.shared.openApplication(at: appURL, configuration: config) { app, error in
            box.set(app: app, error: error)
            sem.signal()
        }
        let waitResult = sem.wait(timeout: .now() + timeoutSec)
        if waitResult == .timedOut {
            return (nil, NSError(
                domain: "BipNative.MacActions",
                code: 124,
                userInfo: [NSLocalizedDescriptionKey: "Timed out opening \(appURL.lastPathComponent)"]
            ))
        }
        return box.get()
    }

    private func copyAppWindows(for appEl: AXUIElement) -> (focused: AXUIElement?, all: [AXUIElement]) {
        var focusedRef: CFTypeRef?
        var focused: AXUIElement?
        if AXUIElementCopyAttributeValue(appEl, kAXFocusedWindowAttribute as CFString, &focusedRef) == .success,
           let obj = focusedRef,
           CFGetTypeID(obj) == AXUIElementGetTypeID() {
            focused = (obj as! AXUIElement)
        }

        var windowsRef: CFTypeRef?
        var all: [AXUIElement] = []
        if AXUIElementCopyAttributeValue(appEl, kAXWindowsAttribute as CFString, &windowsRef) == .success,
           let arr = windowsRef as? [AXUIElement] {
            all = arr
        }
        if all.isEmpty {
            var childrenRef: CFTypeRef?
            if AXUIElementCopyAttributeValue(appEl, kAXChildrenAttribute as CFString, &childrenRef) == .success,
               let children = childrenRef as? [AXUIElement] {
                let roles = children.map { child -> String in
                    AXUIElementSetMessagingTimeout(child, AXReader.perElementTimeout)
                    var roleRef: CFTypeRef?
                    if AXUIElementCopyAttributeValue(child, kAXRoleAttribute as CFString, &roleRef) == .success,
                       let role = roleRef as? String {
                        return role
                    }
                    return ""
                }
                all = AXWindowSelector.windowIndices(inChildRoles: roles).map { children[$0] }
            }
        }
        return (focused, all)
    }

    private func isWindowMinimized(_ window: AXUIElement) -> Bool {
        var minimizedRef: CFTypeRef?
        guard AXUIElementCopyAttributeValue(window, kAXMinimizedAttribute as CFString, &minimizedRef) == .success,
              let obj = minimizedRef else {
            return false
        }
        if let b = obj as? Bool { return b }
        if let num = obj as? NSNumber, CFGetTypeID(num) == CFBooleanGetTypeID() {
            return num.boolValue
        }
        return false
    }

    private func windowPosition(_ window: AXUIElement) -> CGPoint? {
        var posRef: CFTypeRef?
        guard AXUIElementCopyAttributeValue(window, kAXPositionAttribute as CFString, &posRef) == .success,
              let obj = posRef,
              CFGetTypeID(obj) == AXValueGetTypeID() else {
            return nil
        }
        let axVal = obj as! AXValue
        guard AXValueGetType(axVal) == .cgPoint else { return nil }
        var pt = CGPoint.zero
        return AXValueGetValue(axVal, .cgPoint, &pt) ? pt : nil
    }

    private func windowSize(_ window: AXUIElement) -> CGSize? {
        var sizeRef: CFTypeRef?
        guard AXUIElementCopyAttributeValue(window, kAXSizeAttribute as CFString, &sizeRef) == .success,
              let obj = sizeRef,
              CFGetTypeID(obj) == AXValueGetTypeID() else {
            return nil
        }
        let axVal = obj as! AXValue
        guard AXValueGetType(axVal) == .cgSize else { return nil }
        var sz = CGSize.zero
        return AXValueGetValue(axVal, .cgSize, &sz) ? sz : nil
    }

    private func windowFrame(_ window: AXUIElement) -> CGRect? {
        if let pos = windowPosition(window), let sz = windowSize(window) {
            return CGRect(origin: pos, size: sz)
        }
        var frameRef: CFTypeRef?
        if AXUIElementCopyAttributeValue(window, "AXFrame" as CFString, &frameRef) == .success,
           let obj = frameRef,
           CFGetTypeID(obj) == AXValueGetTypeID() {
            let axVal = obj as! AXValue
            if AXValueGetType(axVal) == .cgRect {
                var rect = CGRect.zero
                if AXValueGetValue(axVal, .cgRect, &rect) {
                    return rect
                }
            }
        }
        return nil
    }

    private func isWindowFullScreen(_ window: AXUIElement) -> Bool {
        var fsRef: CFTypeRef?
        guard AXUIElementCopyAttributeValue(window, "AXFullScreen" as CFString, &fsRef) == .success,
              let obj = fsRef else {
            return false
        }
        if let b = obj as? Bool { return b }
        if let num = obj as? NSNumber, CFGetTypeID(num) == CFBooleanGetTypeID() {
            return num.boolValue
        }
        return false
    }

    private func exitFullScreenIfNeeded(_ window: AXUIElement, maxWaitMs: Int = 500, pollIntervalMs: Int = 25) {
        guard isWindowFullScreen(window) else { return }
        let err = AXUIElementSetAttributeValue(window, "AXFullScreen" as CFString, kCFBooleanFalse)
        guard err == .success else { return }
        let deadline = CFAbsoluteTimeGetCurrent() + (Double(maxWaitMs) / 1000.0)
        let sleepUs = UInt32(max(5, pollIntervalMs) * 1000)
        while CFAbsoluteTimeGetCurrent() < deadline {
            usleep(sleepUs)
            if !isWindowFullScreen(window) {
                usleep(40_000) // Allow Space transition to finish before applying AXPosition/AXSize
                return
            }
        }
    }

    private func isVisibleUsableWindow(_ window: AXUIElement) -> Bool {
        AXUIElementSetMessagingTimeout(window, AXReader.perElementTimeout)
        if isWindowMinimized(window) {
            return false
        }
        if let sz = windowSize(window), (sz.width < 20 || sz.height < 20) {
            return false
        }
        return true
    }

    private func firstVisibleWindow(for appEl: AXUIElement) -> AXUIElement? {
        let (focused, all) = copyAppWindows(for: appEl)
        if let focused, isVisibleUsableWindow(focused) {
            return focused
        }
        for win in all where isVisibleUsableWindow(win) {
            return win
        }
        return nil
    }

    @discardableResult
    private func unminimizeWindows(for appEl: AXUIElement) -> Int {
        let (focused, all) = copyAppWindows(for: appEl)
        var candidates: [AXUIElement] = []
        if let focused {
            candidates.append(focused)
        }
        for win in all where !candidates.contains(where: { CFEqual($0, win) }) {
            candidates.append(win)
        }

        var restoredCount = 0
        for win in candidates {
            AXUIElementSetMessagingTimeout(win, AXReader.perElementTimeout)
            if isWindowMinimized(win) {
                let err = AXUIElementSetAttributeValue(win, kAXMinimizedAttribute as CFString, kCFBooleanFalse)
                if err == .success {
                    restoredCount += 1
                    _ = AXUIElementPerformAction(win, kAXRaiseAction as CFString)
                }
            }
        }
        return restoredCount
    }

    private func waitForVisibleWindow(
        for appEl: AXUIElement,
        maxWaitMs: Int = 500,
        pollIntervalMs: Int = 25
    ) -> AXUIElement? {
        if let win = firstVisibleWindow(for: appEl) {
            return win
        }
        let deadline = CFAbsoluteTimeGetCurrent() + (Double(maxWaitMs) / 1000.0)
        let sleepUs = UInt32(max(5, pollIntervalMs) * 1000)
        while CFAbsoluteTimeGetCurrent() < deadline {
            usleep(sleepUs)
            _ = unminimizeWindows(for: appEl)
            if let win = firstVisibleWindow(for: appEl) {
                return win
            }
        }
        return firstVisibleWindow(for: appEl)
    }

    private func raiseWindow(_ window: AXUIElement) {
        AXUIElementSetMessagingTimeout(window, AXReader.perElementTimeout)
        if isWindowMinimized(window) {
            _ = AXUIElementSetAttributeValue(window, kAXMinimizedAttribute as CFString, kCFBooleanFalse)
        }
        _ = AXUIElementSetAttributeValue(window, kAXMainAttribute as CFString, kCFBooleanTrue)
        _ = AXUIElementPerformAction(window, kAXRaiseAction as CFString)
    }

    // MARK: - 3. arrange_window (Multi-display aware + AXFullScreen exit + 3-step AXPosition -> AXSize -> AXPosition)

    private func arrangeWindow(layout: String, app: String?, start: CFAbsoluteTime) -> ToolExecutionResult {
        guard WindowLayoutCalculator.isSupportedLayout(layout) else {
            return fail("arrange_window", start, "Unknown layout: \(layout)")
        }

        let screens = NSScreen.screens
        guard let primary = screens.first else {
            return fail("arrange_window", start, "No displays available")
        }
        let metrics = screens.map { ScreenMetrics(fullFrame: $0.frame, visibleFrame: $0.visibleFrame) }
        let fallbackScreen = NSScreen.main ?? primary
        let fallbackMetrics = ScreenMetrics(fullFrame: fallbackScreen.frame, visibleFrame: fallbackScreen.visibleFrame)

        let resolvedAppName = app.flatMap { name -> String? in
            let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
            return trimmed.isEmpty ? nil : AppAliasMap.resolve(trimmed)
        }
        let targetApp: NSRunningApplication?
        if let resolvedAppName {
            targetApp = findRunningApp(named: resolvedAppName)
        } else {
            targetApp = axReader.resolveFrontmostUserApp()?.app ?? NSWorkspace.shared.frontmostApplication
        }

        guard let running = targetApp else {
            if let resolvedAppName {
                return fail("arrange_window", start, "No target application available (\(resolvedAppName) not running)")
            }
            return fail("arrange_window", start, "No target application available")
        }

        let appEl = AXUIElementCreateApplication(running.processIdentifier)
        AXUIElementSetMessagingTimeout(appEl, AXReader.perElementTimeout)

        var winEl = firstVisibleWindow(for: appEl)
        if winEl == nil {
            // Unminimize minimized windows and/or reopen the app (bounded 500ms wait) before giving up.
            if running.isHidden {
                running.unhide()
            }
            _ = unminimizeWindows(for: appEl)
            winEl = firstVisibleWindow(for: appEl)

            if winEl == nil {
                if let bundleURL = resolveBundleURL(for: running, fallbackName: resolvedAppName) {
                    _ = openApplicationViaWorkspace(at: bundleURL, timeoutSec: 1.5)
                }
                running.activate(options: [.activateAllWindows])
                winEl = waitForVisibleWindow(for: appEl, maxWaitMs: 500, pollIntervalMs: 25)
            }
        }

        guard let window = winEl else {
            return fail("arrange_window", start, "No accessible window for \(running.localizedName ?? "app")")
        }
        raiseWindow(window)

        // Exit native macOS fullscreen before resizing/moving across frames or displays.
        let normalizedLayout = layout.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if normalizedLayout != "maximize" {
            exitFullScreenIfNeeded(window)
        }

        // Detect exact display and current AX frame of target window (supports multi-display + relative layouts).
        let currentAXFrame = windowFrame(window)
        let currentMetrics: ScreenMetrics
        if let axFrame = currentAXFrame,
           let detected = WindowLayoutCalculator.screenContaining(
               axWindowFrame: axFrame,
               screens: metrics,
               primaryScreenHeight: primary.frame.height
           ) {
            currentMetrics = detected
        } else {
            currentMetrics = fallbackMetrics
        }

        guard let targetFrame = WindowLayoutCalculator.targetAXFrame(
            layout: normalizedLayout,
            currentScreen: currentMetrics,
            primaryScreenHeight: primary.frame.height,
            allScreens: metrics,
            currentAXFrame: currentAXFrame
        ) else {
            return fail("arrange_window", start, "Unknown layout: \(layout)")
        }

        // Dual-pass AX protocol: AXPosition -> AXSize -> AXPosition
        let dualPass = WindowLayoutCalculator.applyDualPassAXFrame(
            targetFrame,
            setPosition: { pt in
                var mutablePt = pt
                guard let posVal = AXValueCreate(.cgPoint, &mutablePt) else {
                    return .failure
                }
                return AXUIElementSetAttributeValue(window, kAXPositionAttribute as CFString, posVal)
            },
            setSize: { sz in
                var mutableSz = sz
                guard let sizeVal = AXValueCreate(.cgSize, &mutableSz) else {
                    return .failure
                }
                return AXUIElementSetAttributeValue(window, kAXSizeAttribute as CFString, sizeVal)
            }
        )

        let ok = dualPass.ok
        let rectDTO = RectDTO(cgRect: targetFrame)
        return ToolExecutionResult(
            ok: ok,
            tool: "arrange_window",
            ms: elapsedMs(since: start),
            detail: "\(running.localizedName ?? "Window") -> \(normalizedLayout)",
            targetRect: rectDTO,
            error: ok
                ? nil
                : "ax_arrange_failed_\(dualPass.positionPass1.rawValue)_\(dualPass.sizePass.rawValue)_\(dualPass.positionPass2.rawValue)"
        )
    }

    // MARK: - 4. set_volume (CoreAudio VirtualMainVolume + Mute)

    private func setVolume(level: Int?, muted: Bool?, start: CFAbsoluteTime) -> ToolExecutionResult {
        guard level != nil || muted != nil else {
            return fail("set_volume", start, "Provide level (0-100) and/or muted (bool)")
        }

        var deviceID = AudioDeviceID(kAudioObjectUnknown)
        var size = UInt32(MemoryLayout<AudioDeviceID>.size)
        var defaultAddr = AudioObjectPropertyAddress(
            mSelector: kAudioHardwarePropertyDefaultOutputDevice,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )

        let devStatus = AudioObjectGetPropertyData(
            AudioObjectID(kAudioObjectSystemObject),
            &defaultAddr,
            0,
            nil,
            &size,
            &deviceID
        )
        guard devStatus == noErr, deviceID != kAudioObjectUnknown else {
            return fail("set_volume", start, "Default audio output device unavailable (OSStatus=\(devStatus))")
        }

        var details: [String] = []
        if let lvl = level {
            let clamped = max(0, min(100, lvl))
            var scalar = Float32(clamped) / 100.0
            var volAddr = AudioObjectPropertyAddress(
                mSelector: kAudioHardwareServiceDeviceProperty_VirtualMainVolume,
                mScope: kAudioDevicePropertyScopeOutput,
                mElement: kAudioObjectPropertyElementMain
            )
            let status = AudioObjectSetPropertyData(
                deviceID,
                &volAddr,
                0,
                nil,
                UInt32(MemoryLayout<Float32>.size),
                &scalar
            )
            if status != noErr {
                return fail("set_volume", start, "CoreAudio set VirtualMainVolume failed (OSStatus=\(status))")
            }
            details.append("volume=\(clamped)%")
        }

        if let isMuted = muted {
            var muteVal: UInt32 = isMuted ? 1 : 0
            var muteAddr = AudioObjectPropertyAddress(
                mSelector: kAudioDevicePropertyMute,
                mScope: kAudioDevicePropertyScopeOutput,
                mElement: kAudioObjectPropertyElementMain
            )
            var status = AudioObjectSetPropertyData(
                deviceID,
                &muteAddr,
                0,
                nil,
                UInt32(MemoryLayout<UInt32>.size),
                &muteVal
            )
            if status != noErr {
                // Fallback for devices exposing mute on channels 1 & 2 instead of main element
                for ch: UInt32 in [1, 2] {
                    muteAddr.mElement = ch
                    status = AudioObjectSetPropertyData(
                        deviceID,
                        &muteAddr,
                        0,
                        nil,
                        UInt32(MemoryLayout<UInt32>.size),
                        &muteVal
                    )
                }
            }
            if status != noErr {
                return fail("set_volume", start, "CoreAudio set mute failed (OSStatus=\(status))")
            }
            details.append("muted=\(isMuted)")
        }

        return ToolExecutionResult(
            ok: true,
            tool: "set_volume",
            ms: elapsedMs(since: start),
            detail: details.joined(separator: ", ")
        )
    }

    // MARK: - 5. system_toggle (Dark Mode, Focus DND, Wi-Fi, Bluetooth, Night Shift)

    private func systemToggle(setting: String, state: String, start: CFAbsoluteTime) -> ToolExecutionResult {
        switch setting.lowercased() {
        case "dark_mode":
            // Static AppleScript with `-- <state>` argv (zero string interpolation)
            let script = """
            on run argv
                set desired to item 1 of argv
                tell application "System Events"
                    tell appearance preferences
                        if desired is "on" then
                            set dark mode to true
                        else if desired is "off" then
                            set dark mode to false
                        else
                            set dark mode to not dark mode
                        end if
                        return dark mode as text
                    end tell
                end tell
            end run
            """
            do {
                let res = try SafeProcessRunner.run(
                    executablePath: "/usr/bin/osascript",
                    arguments: ["-e", script, "--", state.lowercased()]
                )
                guard res.exitCode == 0 else {
                    return fail("system_toggle", start, "Dark mode osascript failed: \(res.stderr.trimmingCharacters(in: .whitespacesAndNewlines))")
                }
                let outState = res.stdout.trimmingCharacters(in: .whitespacesAndNewlines)
                return ToolExecutionResult(
                    ok: true,
                    tool: "system_toggle",
                    ms: elapsedMs(since: start),
                    detail: "dark_mode -> \(outState.isEmpty ? state : outState)"
                )
            } catch {
                return fail("system_toggle", start, error.localizedDescription)
            }

        case "dnd":
            let normalizedState = state.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            let targetOn: Bool
            dndLock.lock()
            if normalizedState == "on" {
                targetOn = true
            } else if normalizedState == "off" {
                targetOn = false
            } else {
                targetOn = !lastDNDState
            }
            dndLock.unlock()

            let shortcutName = targetOn ? "Focus DND On" : "Focus DND Off"
            var shortcutFailure = "Shortcut '\(shortcutName)' unavailable"
            do {
                let res = try SafeProcessRunner.run(
                    executablePath: "/usr/bin/shortcuts",
                    arguments: ["run", shortcutName],
                    timeoutSec: 2.5
                )
                if res.exitCode == 0 {
                    dndLock.lock()
                    lastDNDState = targetOn
                    dndLock.unlock()
                    return ToolExecutionResult(
                        ok: true,
                        tool: "system_toggle",
                        ms: elapsedMs(since: start),
                        detail: "dnd -> \(targetOn ? "on" : "off")",
                        data: [
                            "method": .string("shortcut"),
                            "state": .string(targetOn ? "on" : "off"),
                        ]
                    )
                }
                let stderrText = res.stderr.trimmingCharacters(in: .whitespacesAndNewlines)
                shortcutFailure = "Shortcut '\(shortcutName)' failed: \(stderrText.isEmpty ? "exit \(res.exitCode)" : stderrText)"
            } catch {
                shortcutFailure = "Shortcut '\(shortcutName)' failed: \(error.localizedDescription)"
            }

            return toggleDNDViaControlCenter(
                requestedState: normalizedState,
                shortcutFailure: shortcutFailure,
                start: start
            )

        case "wifi":
            guard let iface = CWWiFiClient.shared().interface() else {
                return fail("system_toggle", start, "No CoreWLAN Wi-Fi interface found")
            }
            let current = iface.powerOn()
            let desired: Bool = (state == "on") ? true : (state == "off" ? false : !current)
            do {
                try iface.setPower(desired)
                return ToolExecutionResult(
                    ok: true,
                    tool: "system_toggle",
                    ms: elapsedMs(since: start),
                    detail: "wifi -> \(desired ? "on" : "off")"
                )
            } catch {
                return fail("system_toggle", start, "CoreWLAN setPower failed: \(error.localizedDescription)")
            }

        case "bluetooth":
            guard let bin = SafeProcessRunner.firstExecutable(in: [
                "/opt/homebrew/bin/blueutil",
                "/usr/local/bin/blueutil",
            ]) else {
                return fail("system_toggle", start, "blueutil not installed (install via: brew install blueutil)")
            }
            let arg = (state == "on") ? "1" : (state == "off" ? "0" : "toggle")
            do {
                let res = try SafeProcessRunner.run(executablePath: bin, arguments: ["-p", arg])
                guard res.exitCode == 0 else {
                    return fail("system_toggle", start, "blueutil failed: \(res.stderr.trimmingCharacters(in: .whitespacesAndNewlines))")
                }
                return ToolExecutionResult(
                    ok: true,
                    tool: "system_toggle",
                    ms: elapsedMs(since: start),
                    detail: "bluetooth -> \(state)"
                )
            } catch {
                return fail("system_toggle", start, error.localizedDescription)
            }

        case "night_shift":
            if let bin = SafeProcessRunner.firstExecutable(in: [
                "/opt/homebrew/bin/nightlight",
                "/usr/local/bin/nightlight",
            ]) {
                do {
                    let res = try SafeProcessRunner.run(executablePath: bin, arguments: [state.lowercased()])
                    guard res.exitCode == 0 else {
                        return fail("system_toggle", start, "nightlight failed: \(res.stderr.trimmingCharacters(in: .whitespacesAndNewlines))")
                    }
                    return ToolExecutionResult(
                        ok: true,
                        tool: "system_toggle",
                        ms: elapsedMs(since: start),
                        detail: "night_shift -> \(state)"
                    )
                } catch {
                    return fail("system_toggle", start, error.localizedDescription)
                }
            }
            // Fallback to private CoreBrightness CBBlueLightClient dynamically
            if toggleNightShiftViaCoreBrightness(state: state.lowercased()) {
                return ToolExecutionResult(
                    ok: true,
                    tool: "system_toggle",
                    ms: elapsedMs(since: start),
                    detail: "night_shift -> \(state) (CoreBrightness)"
                )
            }
            return fail("system_toggle", start, "nightlight not installed and CoreBrightness unavailable")

        default:
            return fail("system_toggle", start, "Unsupported setting: \(setting)")
        }
    }

    private func toggleDNDViaControlCenter(
        requestedState: String,
        shortcutFailure: String,
        start: CFAbsoluteTime
    ) -> ToolExecutionResult {
        guard let controlCenter = NSRunningApplication.runningApplications(
            withBundleIdentifier: "com.apple.controlcenter"
        ).first else {
            return fail(
                "system_toggle",
                start,
                "\(shortcutFailure); ControlCenter fallback failed: ControlCenter not running"
            )
        }

        let items = readControlCenterMenuBarItems(for: controlCenter)
        guard !items.isEmpty else {
            return fail(
                "system_toggle",
                start,
                "\(shortcutFailure); ControlCenter fallback failed: unable to read ControlCenter menu bar items"
            )
        }

        let focusActive = ControlCenterDNDHelper.isFocusActive(in: items)
        let action = ControlCenterDNDHelper.planAction(
            requestedState: requestedState,
            isFocusActive: focusActive
        )

        switch action {
        case .alreadyInDesiredState(let active):
            dndLock.lock()
            lastDNDState = active
            dndLock.unlock()
            return ToolExecutionResult(
                ok: true,
                tool: "system_toggle",
                ms: elapsedMs(since: start),
                detail: action.detail,
                data: [
                    "method": .string("control_center_noop"),
                    "state": .string(active ? "on" : "off"),
                    "already_in_state": .bool(true),
                ]
            )

        case .toggle(let targetActive):
            let primaryWidth = NSScreen.screens.first?.frame.width ?? 0
            guard let clockIndex = ControlCenterDNDHelper.findClockMenuBarItemIndex(
                in: items,
                primaryScreenWidth: primaryWidth
            ),
            let clickPoint = ControlCenterDNDHelper.clickCenter(for: items[clockIndex]) else {
                return fail(
                    "system_toggle",
                    start,
                    "\(shortcutFailure); ControlCenter fallback failed: Clock menu bar extra not found"
                )
            }

            performOptionClick(at: clickPoint)
            dndLock.lock()
            lastDNDState = targetActive
            dndLock.unlock()

            return ToolExecutionResult(
                ok: true,
                tool: "system_toggle",
                ms: elapsedMs(since: start),
                detail: action.detail,
                targetRect: RectDTO(cgRect: items[clockIndex].frame),
                data: [
                    "method": .string("control_center_option_click"),
                    "state": .string(targetActive ? "on" : "off"),
                ]
            )
        }
    }

    private func readControlCenterMenuBarItems(for app: NSRunningApplication) -> [ControlCenterMenuBarItem] {
        let appEl = AXUIElementCreateApplication(app.processIdentifier)
        AXUIElementSetMessagingTimeout(appEl, AXReader.perElementTimeout)

        var collectedElements: [AXUIElement] = []
        for barAttr in [kAXExtrasMenuBarAttribute, kAXMenuBarAttribute] {
            var barRef: CFTypeRef?
            guard AXUIElementCopyAttributeValue(appEl, barAttr as CFString, &barRef) == .success,
                  let barObj = barRef,
                  CFGetTypeID(barObj) == AXUIElementGetTypeID() else {
                continue
            }
            let barEl = barObj as! AXUIElement
            AXUIElementSetMessagingTimeout(barEl, AXReader.perElementTimeout)

            var childrenRef: CFTypeRef?
            guard AXUIElementCopyAttributeValue(barEl, kAXChildrenAttribute as CFString, &childrenRef) == .success,
                  let children = childrenRef as? [AXUIElement] else {
                continue
            }
            for child in children where !collectedElements.contains(where: { CFEqual($0, child) }) {
                collectedElements.append(child)
            }
        }

        var items: [ControlCenterMenuBarItem] = []
        items.reserveCapacity(collectedElements.count)
        for child in collectedElements {
            AXUIElementSetMessagingTimeout(child, AXReader.perElementTimeout)
            let identifier = axStringAttribute(child, kAXIdentifierAttribute)
            let title = axStringAttribute(child, kAXTitleAttribute)
            let description = axStringAttribute(child, kAXDescriptionAttribute)
            let value = axStringAttribute(child, kAXValueAttribute)
            let frame = windowFrame(child) ?? .zero
            items.append(ControlCenterMenuBarItem(
                identifier: identifier,
                title: title,
                description: description,
                value: value,
                frame: frame
            ))
        }
        return items
    }

    private func axStringAttribute(_ element: AXUIElement, _ attribute: String) -> String {
        var ref: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, attribute as CFString, &ref) == .success,
              let obj = ref else {
            return ""
        }
        if let s = obj as? String {
            return s
        }
        if let num = obj as? NSNumber {
            return num.stringValue
        }
        return ""
    }

    private func performOptionClick(at point: CGPoint) {
        let savedCursor = CGEvent(source: nil)?.location

        CGWarpMouseCursorPosition(point)
        CGAssociateMouseAndMouseCursorPosition(1)
        if let move = CGEvent(mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: point, mouseButton: .left) {
            move.flags = .maskAlternate
            move.post(tap: .cghidEventTap)
        }
        usleep(6_000)

        let optKey = CGKeyCode(kVK_Option)
        if let optDown = CGEvent(keyboardEventSource: nil, virtualKey: optKey, keyDown: true) {
            optDown.flags = .maskAlternate
            optDown.post(tap: .cghidEventTap)
        }
        usleep(6_000)

        if let down = CGEvent(mouseEventSource: nil, mouseType: .leftMouseDown, mouseCursorPosition: point, mouseButton: .left) {
            down.flags = .maskAlternate
            down.post(tap: .cghidEventTap)
        }
        usleep(20_000)
        if let up = CGEvent(mouseEventSource: nil, mouseType: .leftMouseUp, mouseCursorPosition: point, mouseButton: .left) {
            up.flags = .maskAlternate
            up.post(tap: .cghidEventTap)
        }
        usleep(6_000)

        if let optUp = CGEvent(keyboardEventSource: nil, virtualKey: optKey, keyDown: false) {
            optUp.flags = []
            optUp.post(tap: .cghidEventTap)
        }
        usleep(6_000)

        if let savedCursor {
            CGWarpMouseCursorPosition(savedCursor)
            CGAssociateMouseAndMouseCursorPosition(1)
            if let restoreMove = CGEvent(mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: savedCursor, mouseButton: .left) {
                restoreMove.post(tap: .cghidEventTap)
            }
        }
    }

    private func toggleNightShiftViaCoreBrightness(state: String) -> Bool {
        let frameworkPath = "/System/Library/PrivateFrameworks/CoreBrightness.framework/CoreBrightness"
        guard dlopen(frameworkPath, RTLD_LAZY) != nil,
              let cls = NSClassFromString("CBBlueLightClient") as? NSObject.Type else {
            return false
        }
        let client = cls.init()
        let setEnabledSel = NSSelectorFromString("setEnabled:")
        guard client.responds(to: setEnabledSel) else { return false }

        let targetEnabled: Bool
        if state == "on" {
            targetEnabled = true
        } else if state == "off" {
            targetEnabled = false
        } else {
            // Without status struct inspection, default toggle flips to true safely
            targetEnabled = true
        }

        typealias SetEnabledIMP = @convention(c) (AnyObject, Selector, Bool) -> Bool
        guard let method = class_getInstanceMethod(cls, setEnabledSel) else { return false }
        let imp = unsafeBitCast(method_getImplementation(method), to: SetEnabledIMP.self)
        return imp(client, setEnabledSel, targetEnabled)
    }

    // MARK: - 6. media_control (`media-control` CLI + HID NX_KEYTYPE_* fallback)

    private func mediaControl(action: String, start: CFAbsoluteTime) -> ToolExecutionResult {
        let lower = action.lowercased()
        let cliArg: String
        let nxKeyType: Int32
        switch lower {
        case "play":
            cliArg = "play"
            nxKeyType = 16 // NX_KEYTYPE_PLAY
        case "pause":
            cliArg = "pause"
            nxKeyType = 16 // NX_KEYTYPE_PLAY
        case "toggle":
            cliArg = "toggle-play-pause"
            nxKeyType = 16 // NX_KEYTYPE_PLAY
        case "next":
            cliArg = "next-track"
            nxKeyType = 17 // NX_KEYTYPE_NEXT
        case "previous":
            cliArg = "previous-track"
            nxKeyType = 18 // NX_KEYTYPE_PREVIOUS
        default:
            return fail("media_control", start, "Unsupported media action: \(action)")
        }

        if let bin = SafeProcessRunner.firstExecutable(in: [
            "/opt/homebrew/bin/media-control",
            "/usr/local/bin/media-control",
        ]) {
            if let res = try? SafeProcessRunner.run(executablePath: bin, arguments: [cliArg]), res.exitCode == 0 {
                return ToolExecutionResult(
                    ok: true,
                    tool: "media_control",
                    ms: elapsedMs(since: start),
                    detail: "media-control \(cliArg)"
                )
            }
        }

        // Fallback: HID media key event (NX_KEYTYPE_PLAY=16, NEXT=17, PREVIOUS=18)
        let okDown = postHIDMediaKey(keyType: nxKeyType, isKeyDown: true)
        usleep(10_000)
        let okUp = postHIDMediaKey(keyType: nxKeyType, isKeyDown: false)
        return ToolExecutionResult(
            ok: okDown && okUp,
            tool: "media_control",
            ms: elapsedMs(since: start),
            detail: "HID media key \(lower)",
            error: (okDown && okUp) ? nil : "hid_media_key_failed"
        )
    }

    private func postHIDMediaKey(keyType: Int32, isKeyDown: Bool) -> Bool {
        let flags: UInt = isKeyDown ? 0xA00 : 0xB00
        let data1 = Int((keyType << 16) | Int32(flags))
        guard let event = NSEvent.otherEvent(
            with: .systemDefined,
            location: .zero,
            modifierFlags: NSEvent.ModifierFlags(rawValue: flags),
            timestamp: 0,
            windowNumber: 0,
            context: nil,
            subtype: 8,
            data1: data1,
            data2: -1
        )?.cgEvent else {
            return false
        }
        event.post(tap: .cghidEventTap)
        return true
    }

    // MARK: - 7. find_files & 8. open_file

    private func findFiles(query: String, folder: String?, start: CFAbsoluteTime) -> ToolExecutionResult {
        let baseDir: String
        if let folder, !folder.isEmpty {
            guard let validated = PathValidator.validateHomePath(folder) else {
                return fail("find_files", start, "Folder outside home allowlist: \(folder)")
            }
            baseDir = validated.path
        } else {
            baseDir = NSHomeDirectory()
        }

        let scope = URL(fileURLWithPath: baseDir, isDirectory: true).standardizedFileURL.resolvingSymlinksInPath()
        let prefix = scope.path.hasSuffix("/") ? scope.path : scope.path + "/"
        func existingScopedPath(_ path: String) -> Bool {
            guard let url = PathValidator.validateHomePath(path), url.path.hasPrefix(prefix) else { return false }
            return FileManager.default.fileExists(atPath: url.path)
        }
        // A freshly saved or renamed file may not have reached Spotlight yet.
        var exact: [String] = []
        if folder?.isEmpty == false, !query.contains("/"), !query.contains("\0"), query != ".", query != ".." {
            let path = scope.appendingPathComponent(query).path
            if existingScopedPath(path) { exact.append(path) }
        }
        func found(_ paths: [String]) -> ToolExecutionResult {
            ToolExecutionResult(
                ok: true,
                tool: "find_files",
                ms: elapsedMs(since: start),
                detail: "Found \(paths.count) file(s) matching '\(query)'",
                data: ["files": .array(paths.map { .string($0) })]
            )
        }

        do {
            let res = try SafeProcessRunner.run(
                executablePath: "/usr/bin/mdfind",
                arguments: ["-onlyin", baseDir, query],
                timeoutSec: 5.0
            )
            guard res.exitCode == 0 else {
                if !exact.isEmpty { return found(exact) }
                return fail("find_files", start, "mdfind failed: \(res.stderr.trimmingCharacters(in: .whitespacesAndNewlines))")
            }

            let rawPaths = res.stdout
                .split(separator: "\n")
                .map(String.init)
                .filter { !$0.isEmpty }
                .prefix(200)

            var seen = Set(exact)
            let sorted = rawPaths
                .compactMap { path -> (String, Date)? in
                    guard seen.insert(path).inserted, existingScopedPath(path) else { return nil }
                    let url = URL(fileURLWithPath: path)
                    let vals = try? url.resourceValues(forKeys: [.contentModificationDateKey])
                    return (path, vals?.contentModificationDate ?? .distantPast)
                }
                .sorted { $0.1 > $1.1 }
                .prefix(20 - exact.count)
                .map { $0.0 }

            return found(exact + sorted)
        } catch {
            if !exact.isEmpty { return found(exact) }
            return fail("find_files", start, error.localizedDescription)
        }
    }

    private func openFile(path: String, start: CFAbsoluteTime) -> ToolExecutionResult {
        guard let safeURL = PathValidator.validateHomePath(path) else {
            return ToolExecutionResult(
                ok: false,
                tool: "open_file",
                status: "denied",
                ms: elapsedMs(since: start),
                detail: "Path rejected outside home allowlist",
                error: "path_outside_allowlist"
            )
        }
        guard FileManager.default.fileExists(atPath: safeURL.path) else {
            return fail("open_file", start, "File does not exist: \(safeURL.path)")
        }
        let opened = NSWorkspace.shared.open(safeURL)
        return ToolExecutionResult(
            ok: opened,
            tool: "open_file",
            ms: elapsedMs(since: start),
            detail: opened ? "Opened \(safeURL.lastPathComponent)" : "Failed to open \(safeURL.path)",
            data: ["path": .string(safeURL.path)],
            error: opened ? nil : "workspace_open_failed"
        )
    }

    // MARK: - 9. create_reminder & 10. create_event (EventKit Full Access)

    private func createReminder(title: String, dueISO: String?, start: CFAbsoluteTime) async -> ToolExecutionResult {
        let store = EKEventStore()
        do {
            let granted = try await store.requestFullAccessToReminders()
            guard granted else {
                return fail("create_reminder", start, "Reminders TCC permission denied")
            }
            let reminder = EKReminder(eventStore: store)
            reminder.title = title
            reminder.calendar = store.defaultCalendarForNewReminders()
            if let dueISO, !dueISO.isEmpty {
                guard let dueDate = LocalISODateParser.parse(dueISO) else {
                    return fail("create_reminder", start, "Invalid due_iso format (expected YYYY-MM-DDTHH:MM): \(dueISO)")
                }
                reminder.dueDateComponents = Calendar.current.dateComponents(
                    [.year, .month, .day, .hour, .minute],
                    from: dueDate
                )
                reminder.addAlarm(EKAlarm(absoluteDate: dueDate))
            }
            try store.save(reminder, commit: true)
            return ToolExecutionResult(
                ok: true,
                tool: "create_reminder",
                ms: elapsedMs(since: start),
                detail: "Created reminder '\(title)'",
                data: ["identifier": .string(reminder.calendarItemIdentifier)]
            )
        } catch {
            return fail("create_reminder", start, "EventKit reminder failed: \(error.localizedDescription)")
        }
    }

    private func createEvent(title: String, startISO: String, durationMin: Int, start: CFAbsoluteTime) async -> ToolExecutionResult {
        guard let startDate = LocalISODateParser.parse(startISO) else {
            return fail("create_event", start, "Invalid start_iso format (expected YYYY-MM-DDTHH:MM): \(startISO)")
        }
        let clampedDuration = max(5, min(480, durationMin))
        let store = EKEventStore()
        do {
            let granted = try await store.requestFullAccessToEvents()
            guard granted else {
                return fail("create_event", start, "Calendar TCC permission denied")
            }
            let event = EKEvent(eventStore: store)
            event.title = title
            event.startDate = startDate
            event.endDate = startDate.addingTimeInterval(Double(clampedDuration) * 60.0)
            event.calendar = store.defaultCalendarForNewEvents
            try store.save(event, span: .thisEvent, commit: true)
            return ToolExecutionResult(
                ok: true,
                tool: "create_event",
                ms: elapsedMs(since: start),
                detail: "Created event '\(title)' (\(clampedDuration)m)",
                data: ["identifier": .string(event.eventIdentifier ?? "")]
            )
        } catch {
            return fail("create_event", start, "EventKit event failed: \(error.localizedDescription)")
        }
    }

    // MARK: - 11. create_note (Static osascript `--` argv + HTML escaping)

    private func createNote(title: String, body: String, start: CFAbsoluteTime) -> ToolExecutionResult {
        let escapedTitle = HTMLSanitizer.escape(title)
        let escapedBody = HTMLSanitizer.escape(body)
        let htmlContent = "<h1>\(escapedTitle)</h1><p>\(escapedBody)</p>"

        let staticScript = """
        on run argv
            set noteTitle to item 1 of argv
            set noteHTML to item 2 of argv
            tell application "Notes"
                tell default account
                    make new note at folder "Notes" with properties {name:noteTitle, body:noteHTML}
                end tell
            end tell
        end run
        """
        do {
            let res = try SafeProcessRunner.run(
                executablePath: "/usr/bin/osascript",
                arguments: ["-e", staticScript, "--", title, htmlContent],
                timeoutSec: 6.0
            )
            guard res.exitCode == 0 else {
                return fail("create_note", start, "Apple Notes osascript failed: \(res.stderr.trimmingCharacters(in: .whitespacesAndNewlines))")
            }
            return ToolExecutionResult(
                ok: true,
                tool: "create_note",
                ms: elapsedMs(since: start),
                detail: "Created note '\(title)'"
            )
        } catch {
            return fail("create_note", start, error.localizedDescription)
        }
    }

    // MARK: - 13. open_url & 14. web_search

    private func openURL(rawURL: String, start: CFAbsoluteTime) -> ToolExecutionResult {
        guard let url = URLValidator.validateHTTPURL(rawURL) else {
            return ToolExecutionResult(
                ok: false,
                tool: "open_url",
                status: "denied",
                ms: elapsedMs(since: start),
                detail: "Blocked non-http(s) URL",
                error: "invalid_url_scheme"
            )
        }
        let opened = defaultBrowserIsChrome(for: url)
            ? launchProfileChrome(url: url.absoluteString)
            : NSWorkspace.shared.open(url)
        return ToolExecutionResult(
            ok: opened,
            tool: "open_url",
            ms: elapsedMs(since: start),
            detail: opened ? "Opened \(url.absoluteString)" : "Failed to open \(url.absoluteString)",
            data: ["url": .string(url.absoluteString)],
            error: opened ? nil : "open_url_failed"
        )
    }

    private func webSearch(site: String, query: String, start: CFAbsoluteTime) -> ToolExecutionResult {
        guard let url = WebSearchTemplates.buildURL(site: site, query: query) else {
            return fail("web_search", start, "Unsupported site or empty query: \(site)")
        }
        let opened = defaultBrowserIsChrome(for: url)
            ? launchProfileChrome(url: url.absoluteString)
            : NSWorkspace.shared.open(url)
        return ToolExecutionResult(
            ok: opened,
            tool: "web_search",
            ms: elapsedMs(since: start),
            detail: "Searched \(site): \(query)",
            data: ["url": .string(url.absoluteString)],
            error: opened ? nil : "web_search_open_failed"
        )
    }

    // MARK: - Auto-Wait Stability & Stale-Ref Self-Healing Helpers

    private enum ElementFrameProbe {
        case valid(CGRect)
        case missingOrZero
        case stale(AXError)
    }

    private enum StabilityWaitResult {
        case ready(CGRect)
        case timedOut(CGRect?)
        case stale(AXError)
    }

    /// Returns `true` for AX errors indicating a detached, invalidated, or gone UI element.
    public static func isStaleAXError(_ error: AXError) -> Bool {
        error == .invalidUIElement || error == .cannotComplete || error == .noValue
    }

    /// Waits for `el` to become enabled and spatially stable (`<= 2.0pt` delta across two consecutive readings).
    ///
    /// - Fast path: if already enabled with a valid non-zero frame, performs a single quick stability check
    ///   (`<= pollIntervalMs`, default `20ms`) and returns immediately when static.
    /// - Loading/animating path: polls up to `maxWaitMs` (default `1200ms`) until enabled and frame stabilizes.
    /// - Stale path: returns `nil` immediately on `.invalidUIElement` / `.cannotComplete` / `.noValue`.
    public func waitForStableElement(
        _ el: AXUIElement,
        maxWaitMs: Int = 1200,
        pollIntervalMs: Int = 20
    ) -> CGRect? {
        switch waitForStableElementDetailed(el, maxWaitMs: maxWaitMs, pollIntervalMs: pollIntervalMs) {
        case .ready(let rect):
            return rect
        case .timedOut(let lastRect):
            return lastRect
        case .stale:
            return nil
        }
    }

    private func waitForStableElementDetailed(
        _ el: AXUIElement,
        maxWaitMs: Int = 1200,
        pollIntervalMs: Int = 20
    ) -> StabilityWaitResult {
        AXUIElementSetMessagingTimeout(el, AXReader.perElementTimeout)
        let clampedPollMs = max(10, min(pollIntervalMs, 200))
        let pollUs = UInt32(clampedPollMs * 1000)
        let deadline = CFAbsoluteTimeGetCurrent() + (Double(max(0, maxWaitMs)) / 1000.0)

        let firstProbe = probeElementFrame(el)
        if case .stale(let err) = firstProbe {
            return .stale(err)
        }

        var previousRect: CGRect? = nil
        if case .valid(let rect) = firstProbe, isElementEnabled(el) {
            // Fast path: element is already enabled and visible — verify stability with a single <=40ms check.
            let remainingSec = deadline - CFAbsoluteTimeGetCurrent()
            if remainingSec <= 0 {
                return .ready(rect)
            }
            let waitUs = min(pollUs, UInt32(max(1_000, remainingSec * 1_000_000.0)))
            usleep(waitUs)

            let secondProbe = probeElementFrame(el)
            switch secondProbe {
            case .stale(let err):
                return .stale(err)
            case .valid(let nextRect):
                if isElementEnabled(el) {
                    if TargetStabilityChecker.isStable(previous: rect, current: nextRect) {
                        return .ready(nextRect)
                    }
                    previousRect = nextRect
                } else {
                    previousRect = nil
                }
            case .missingOrZero:
                previousRect = nil
            }
        }

        // Loading / animating path: poll until AXEnabled != false and consecutive frames stabilize within 2.0pt.
        while CFAbsoluteTimeGetCurrent() < deadline {
            let remainingSec = deadline - CFAbsoluteTimeGetCurrent()
            if remainingSec <= 0 { break }
            let waitUs = min(pollUs, UInt32(max(1_000, remainingSec * 1_000_000.0)))
            usleep(waitUs)

            let probe = probeElementFrame(el)
            switch probe {
            case .stale(let err):
                return .stale(err)
            case .valid(let currRect):
                if isElementEnabled(el) {
                    if let prev = previousRect,
                       TargetStabilityChecker.isStable(previous: prev, current: currRect) {
                        return .ready(currRect)
                    }
                    previousRect = currRect
                } else {
                    previousRect = nil
                }
            case .missingOrZero:
                previousRect = nil
            }
        }

        return .timedOut(previousRect)
    }

    private func isElementEnabled(_ element: AXUIElement) -> Bool {
        var enabledRef: CFTypeRef?
        let err = AXUIElementCopyAttributeValue(element, kAXEnabledAttribute as CFString, &enabledRef)
        guard err == .success, let obj = enabledRef else {
            // Treat missing/unsupported AXEnabled as enabled (`AXEnabled != false`).
            return true
        }
        if let b = obj as? Bool { return b }
        if let num = obj as? NSNumber, CFGetTypeID(num) == CFBooleanGetTypeID() {
            return num.boolValue
        }
        return true
    }

    private func probeElementFrame(_ element: AXUIElement) -> ElementFrameProbe {
        var frameRef: CFTypeRef?
        let frameErr = AXUIElementCopyAttributeValue(element, "AXFrame" as CFString, &frameRef)
        if frameErr == .success,
           let obj = frameRef,
           CFGetTypeID(obj) == AXValueGetTypeID() {
            let axVal = obj as! AXValue
            if AXValueGetType(axVal) == .cgRect {
                var rect = CGRect.zero
                if AXValueGetValue(axVal, .cgRect, &rect) {
                    return TargetStabilityChecker.isValidNonZeroRect(rect) ? .valid(rect) : .missingOrZero
                }
            }
        } else if frameErr == .invalidUIElement || frameErr == .cannotComplete {
            return .stale(frameErr)
        }

        var posRef: CFTypeRef?
        let posErr = AXUIElementCopyAttributeValue(element, kAXPositionAttribute as CFString, &posRef)
        if posErr == .invalidUIElement || posErr == .cannotComplete {
            return .stale(posErr)
        }

        var sizeRef: CFTypeRef?
        let sizeErr = AXUIElementCopyAttributeValue(element, kAXSizeAttribute as CFString, &sizeRef)
        if sizeErr == .invalidUIElement || sizeErr == .cannotComplete {
            return .stale(sizeErr)
        }

        if posErr == .success,
           sizeErr == .success,
           let pObj = posRef, CFGetTypeID(pObj) == AXValueGetTypeID(),
           let sObj = sizeRef, CFGetTypeID(sObj) == AXValueGetTypeID() {
            let pVal = pObj as! AXValue
            let sVal = sObj as! AXValue
            var pt = CGPoint.zero
            var sz = CGSize.zero
            if AXValueGetType(pVal) == .cgPoint,
               AXValueGetType(sVal) == .cgSize,
               AXValueGetValue(pVal, .cgPoint, &pt),
               AXValueGetValue(sVal, .cgSize, &sz) {
                let rect = CGRect(origin: pt, size: sz)
                return TargetStabilityChecker.isValidNonZeroRect(rect) ? .valid(rect) : .missingOrZero
            }
        }

        // Confirm element liveness via kAXRoleAttribute so detached elements fail fast as `.stale`.
        var roleRef: CFTypeRef?
        let roleErr = AXUIElementCopyAttributeValue(element, kAXRoleAttribute as CFString, &roleRef)
        if Self.isStaleAXError(roleErr) {
            return .stale(roleErr)
        }

        return .missingOrZero
    }

    private func regroundElement(role: String, label: String, domId: String?) -> StoredAXElement? {
        let freshSnap = axReader.captureSnapshot()
        let freshElements = axReader.snapshotStore.allElements(for: freshSnap.snapshotId)
        return ElementRegrounder.findMatch(
            role: role,
            label: label,
            domId: domId,
            in: freshElements
        )
    }

    private func staleRefFailure(
        _ tool: String,
        ref: String,
        start: CFAbsoluteTime
    ) -> ToolExecutionResult {
        fail(tool, start, "STALE_REF: Element \(ref) no longer present in active window")
    }

    // MARK: - 15. click(ref) — Auto-Wait Stable Target + AXPress first + STALE_REF 1-shot Self-Healing

    private func click(ref: String, snapshotId: String?, start: CFAbsoluteTime) -> ToolExecutionResult {
        if let stored = axReader.snapshotStore.lookup(ref: ref, snapshotId: snapshotId) {
            return performClick(on: stored, originalRef: ref, regrounded: false, start: start)
        }

        // Expired snapshotId: attempt automatic 1-shot re-grounding from retained element metadata.
        if let sid = snapshotId,
           let evicted = axReader.snapshotStore.lookupExpired(ref: ref, snapshotId: sid),
           let fresh = regroundElement(role: evicted.role, label: evicted.label, domId: evicted.domId) {
            return performClick(on: fresh, originalRef: ref, regrounded: true, start: start)
        }

        return staleRefFailure("click", ref: ref, start: start)
    }

    private func performClick(
        on stored: StoredAXElement,
        originalRef: String,
        regrounded: Bool,
        start: CFAbsoluteTime
    ) -> ToolExecutionResult {
        var fallbackRect = stored.rect
        let baseDetail = stored.label.isEmpty ? originalRef : stored.label
        let finalDetail = regrounded ? "\(baseDetail) (regrounded)" : baseDetail

        if let el = stored.elementBox?.element {
            AXUIElementSetMessagingTimeout(el, AXReader.perElementTimeout)

            switch waitForStableElementDetailed(el) {
            case .stale:
                if !regrounded,
                   let fresh = regroundElement(role: stored.role, label: stored.label, domId: stored.domId) {
                    return performClick(on: fresh, originalRef: originalRef, regrounded: true, start: start)
                }
                return staleRefFailure("click", ref: originalRef, start: start)

            case .ready(let stableRect):
                fallbackRect = RectDTO(cgRect: stableRect)

            case .timedOut(let lastRect):
                if let lastRect {
                    fallbackRect = RectDTO(cgRect: lastRect)
                }
            }

            // Chromium / Electron targets: ONE real pointer click is the primary action (AXPress is a no-op there).
            let ancestry = readClickAncestry(el)
            var pid: pid_t = 0
            _ = AXUIElementGetPid(el, &pid)
            let app = pid > 0 ? NSRunningApplication(processIdentifier: pid) : nil
            let chromiumApp = ChromiumClickPolicy.isChromiumApp(bundleURL: app?.bundleURL)
            let inWebArea = ChromiumClickPolicy.isInsideWebArea(role: stored.role, ancestorRoles: ancestry.roles)
            if chromiumApp || inWebArea,
               let pointerResult = chromiumPointerClick(
                   el, pid: pid, rect: fallbackRect, detail: finalDetail,
                   regrounded: regrounded, start: start
               ) {
                return pointerResult
            }

            // Try AX-native focus-free AXPress FIRST (works without stealing focus or fighting mouse movement).
            let verifyNoOp = AXPressNoOpPolicy.verifies(role: stored.role, hasPressAction: Self.hasPressAction(el))
            let before = verifyNoOp ? readClickFingerprint(el, table: ancestry.table) : ClickFingerprint()
            let pressErr = AXUIElementPerformAction(el, kAXPressAction as CFString)
            if pressErr == .success {
                if verifyNoOp,
                   let pointerResult = pointerFallbackIfNoOp(
                       el, stored: stored, before: before, table: ancestry.table, rect: fallbackRect,
                       detail: finalDetail, regrounded: regrounded, start: start
                   ) {
                    return pointerResult
                }
                return ToolExecutionResult(
                    ok: true,
                    tool: "click",
                    ms: elapsedMs(since: start),
                    detail: finalDetail,
                    targetRect: fallbackRect,
                    data: [
                        "method": .string("ax_press"),
                        "regrounded": .bool(regrounded),
                    ]
                )
            }

            if Self.isStaleAXError(pressErr) {
                if !regrounded,
                   let fresh = regroundElement(role: stored.role, label: stored.label, domId: stored.domId) {
                    return performClick(on: fresh, originalRef: originalRef, regrounded: true, start: start)
                }
                return staleRefFailure("click", ref: originalRef, start: start)
            }

            // AXPress unsupported: scroll element into view and refresh rect before CGEvent fallback.
            _ = AXUIElementPerformAction(el, "AXScrollToVisible" as CFString)
            switch probeElementFrame(el) {
            case .stale:
                if !regrounded,
                   let fresh = regroundElement(role: stored.role, label: stored.label, domId: stored.domId) {
                    return performClick(on: fresh, originalRef: originalRef, regrounded: true, start: start)
                }
                return staleRefFailure("click", ref: originalRef, start: start)

            case .valid(let liveFrame):
                fallbackRect = RectDTO(cgRect: liveFrame)

            case .missingOrZero:
                break
            }

            guard fallbackRect.w > 0 && fallbackRect.h > 0 else {
                return fail("click", start, "AXPress failed (AXError=\(pressErr.rawValue)) and element has empty rect")
            }
        } else {
            guard fallbackRect.w > 0 && fallbackRect.h > 0 else {
                return fail("click", start, "OCR element '\(originalRef)' has empty rect")
            }
        }

        // Fallback (or direct OCR click): synthetic CGEvent click at element center with 28 ms down/up gap
        let center = fallbackRect.center
        performSyntheticClick(at: center)
        return ToolExecutionResult(
            ok: true,
            tool: "click",
            ms: elapsedMs(since: start),
            detail: finalDetail,
            targetRect: fallbackRect,
            data: [
                "method": .string(stored.elementBox == nil ? "cgevent_click_ocr" : "cgevent_click"),
                "regrounded": .bool(regrounded),
            ]
        )
    }

    /// Reads the cheap no-op fingerprint for `el` and its app; every AX call runs under the per-element timeout.
    private func readClickFingerprint(_ el: AXUIElement, table: AXUIElement? = nil) -> ClickFingerprint {
        var pid: pid_t = 0
        guard AXUIElementGetPid(el, &pid) == .success, pid > 0 else { return ClickFingerprint() }
        let app = AXUIElementCreateApplication(pid)
        AXUIElementSetMessagingTimeout(app, AXReader.perElementTimeout)

        func count(_ e: AXUIElement, _ attr: String) -> Int? {
            var n: CFIndex = 0
            return AXUIElementGetAttributeValueCount(e, attr as CFString, &n) == .success ? Int(n) : nil
        }
        func attr(_ e: AXUIElement, _ name: String) -> CFTypeRef? {
            var ref: CFTypeRef?
            return AXUIElementCopyAttributeValue(e, name as CFString, &ref) == .success ? ref : nil
        }
        func element(_ ref: CFTypeRef?) -> AXUIElement? {
            guard let ref, CFGetTypeID(ref) == AXUIElementGetTypeID() else { return nil }
            return (ref as! AXUIElement)
        }
        func text(_ ref: CFTypeRef?) -> String? {
            guard let ref else { return nil }
            if CFGetTypeID(ref) == CFStringGetTypeID() { return ref as? String }
            if CFGetTypeID(ref) == CFBooleanGetTypeID() { return CFBooleanGetValue((ref as! CFBoolean)) ? "1" : "0" }
            if CFGetTypeID(ref) == CFNumberGetTypeID() { return (ref as? NSNumber)?.stringValue }
            return String(describing: ref)
        }

        var fp = ClickFingerprint()
        fp.appWindowCount = count(app, kAXWindowsAttribute)
        if let win = element(attr(app, kAXFocusedWindowAttribute)) {
            AXUIElementSetMessagingTimeout(win, AXReader.perElementTimeout)
            fp.focusedWindowTitle = text(attr(win, kAXTitleAttribute)) ?? ""
            fp.focusedWindowChildCount = count(win, kAXChildrenAttribute)
        }
        if let focused = element(attr(app, kAXFocusedUIElementAttribute)) {
            AXUIElementSetMessagingTimeout(focused, AXReader.perElementTimeout)
            let role = text(attr(focused, kAXRoleAttribute)) ?? ""
            let title = text(attr(focused, kAXTitleAttribute)) ?? ""
            fp.focusedElement = "\(role)|\(title)|\(CFHash(focused))"
        }
        fp.elementValue = text(attr(el, kAXValueAttribute))
        if let enabled = attr(el, kAXEnabledAttribute), CFGetTypeID(enabled) == CFBooleanGetTypeID() {
            fp.elementEnabled = CFBooleanGetValue((enabled as! CFBoolean))
        }
        if let table {
            AXUIElementSetMessagingTimeout(table, AXReader.perElementTimeout)
            if let rows = attr(table, kAXSelectedRowsAttribute) as? [AXUIElement] {
                fp.selectedRows = "\(rows.count)|" + rows.prefix(16).map { String(CFHash($0)) }.joined(separator: ",")
            }
        }
        return fp
    }

    /// Ancestor roles (nearest first, capped) and the nearest AXTable/AXOutline, under the per-element timeout.
    private func readClickAncestry(_ el: AXUIElement) -> (roles: [String], table: AXUIElement?) {
        var roles: [String] = []
        var table: AXUIElement?
        var current = el
        for _ in 0..<ChromiumClickPolicy.maxAncestorDepth {
            var ref: CFTypeRef?
            guard AXUIElementCopyAttributeValue(current, kAXParentAttribute as CFString, &ref) == .success,
                  let ref, CFGetTypeID(ref) == AXUIElementGetTypeID() else { break }
            let parent = ref as! AXUIElement
            AXUIElementSetMessagingTimeout(parent, AXReader.perElementTimeout)
            var roleRef: CFTypeRef?
            let role = AXUIElementCopyAttributeValue(parent, kAXRoleAttribute as CFString, &roleRef) == .success
                ? (roleRef as? String ?? "") : ""
            if role == "AXApplication" { break }
            roles.append(role)
            if table == nil, role == "AXTable" || role == "AXOutline" { table = parent }
            if role == "AXWebArea" { break }
            current = parent
        }
        return (roles, table)
    }

    private static func hasPressAction(_ el: AXUIElement) -> Bool {
        var names: CFArray?
        guard AXUIElementCopyActionNames(el, &names) == .success, let list = names as? [String] else { return false }
        return list.contains(kAXPressAction as String)
    }

    /// True when the topmost AX element at `point` belongs to `pid` (no other window covers it).
    private func pointHits(pid: pid_t, at point: CGPoint) -> Bool {
        guard pid > 0 else { return false }
        let systemWide = AXUIElementCreateSystemWide()
        AXUIElementSetMessagingTimeout(systemWide, AXReader.perElementTimeout)
        var hit: AXUIElement?
        var hitPid: pid_t = 0
        guard AXUIElementCopyElementAtPosition(systemWide, Float(point.x), Float(point.y), &hit) == .success,
              let hit, AXUIElementGetPid(hit, &hitPid) == .success else { return false }
        return hitPid == pid
    }

    /// Chromium / Electron primary click: exactly one pointer click at the visible centre, or nil (the
    /// AXPress path runs) when the element has no visible point on its own app.
    private func chromiumPointerClick(
        _ el: AXUIElement,
        pid: pid_t,
        rect: RectDTO,
        detail: String,
        regrounded: Bool,
        start: CFAbsoluteTime
    ) -> ToolExecutionResult? {
        var liveRect = rect
        if case .valid(let frame) = probeElementFrame(el) { liveRect = RectDTO(cgRect: frame) }
        var visible = liveRect.w > 0 && liveRect.h > 0
        var hits = visible && pointHits(pid: pid, at: liveRect.center)
        if !hits {
            _ = AXUIElementPerformAction(el, "AXScrollToVisible" as CFString)
            if case .valid(let frame) = probeElementFrame(el) { liveRect = RectDTO(cgRect: frame) }
            visible = liveRect.w > 0 && liveRect.h > 0
            hits = visible && pointHits(pid: pid, at: liveRect.center)
        }
        guard ChromiumClickPolicy.pointerIsPrimary(
            isChromiumApp: true, insideWebArea: true, hasVisibleRect: visible, pointHitsTargetApp: hits
        ) else { return nil }
        performSyntheticClick(at: liveRect.center)
        return ToolExecutionResult(
            ok: true,
            tool: "click",
            ms: elapsedMs(since: start),
            detail: detail,
            targetRect: liveRect,
            data: [
                "method": .string("cgevent_click_chromium"),
                "regrounded": .bool(regrounded),
            ]
        )
    }

    /// After a successful AXPress on a button-like role: if the UI did not change at all, sends exactly one
    /// pointer click at the element's visible centre. Returns nil when no fallback ran (the AXPress result stands).
    private func pointerFallbackIfNoOp(
        _ el: AXUIElement,
        stored: StoredAXElement,
        before: ClickFingerprint,
        table: AXUIElement?,
        rect: RectDTO,
        detail: String,
        regrounded: Bool,
        start: CFAbsoluteTime
    ) -> ToolExecutionResult? {
        let pressable = Self.hasPressAction(el)
        var pid: pid_t = 0
        _ = AXUIElementGetPid(el, &pid)
        let bundleId = pid > 0 ? NSRunningApplication(processIdentifier: pid)?.bundleIdentifier : nil
        // Cheap pre-checks so the settle wait is spent only where a fallback is possible.
        guard AXPressNoOpPolicy.shouldPointerFallback(
            before: before, after: before, elementVanished: false,
            role: stored.role, bundleId: bundleId, hasPressAction: pressable
        ) else { return nil }

        var elapsed: UInt32 = 0
        var after = before
        var vanished = false
        var liveRect = rect
        for sampleMs in AXPressNoOpPolicy.settleSamplesMs {
            usleep((sampleMs - elapsed) * 1_000)
            elapsed = sampleMs
            switch probeElementFrame(el) {
            case .stale:
                vanished = true
            case .valid(let frame):
                liveRect = RectDTO(cgRect: frame)
            case .missingOrZero:
                break
            }
            if vanished { break }
            after = readClickFingerprint(el, table: table)
            if after != before { break }
        }

        guard liveRect.w > 0 && liveRect.h > 0 else { return nil }
        let center = liveRect.center
        var hitsTarget = false
        if !vanished, after == before {
            hitsTarget = pointHits(pid: pid, at: center)
        }
        guard AXPressNoOpPolicy.shouldPointerFallback(
            before: before, after: after, elementVanished: vanished,
            role: stored.role, bundleId: bundleId, pointHitsTargetApp: hitsTarget, hasPressAction: pressable
        ) else { return nil }

        fputs("click: AXPress on \(stored.role) '\(stored.label)' changed nothing; one pointer click at \(center)\n", stderr)
        performSyntheticClick(at: center)
        return ToolExecutionResult(
            ok: true,
            tool: "click",
            ms: elapsedMs(since: start),
            detail: "pressed (pointer fallback)",
            targetRect: liveRect,
            data: [
                "method": .string("ax_press_pointer_fallback"),
                "label": .string(detail),
                "regrounded": .bool(regrounded),
            ]
        )
    }

    private func performSyntheticClick(at point: CGPoint, button: String = "left") {
        CGWarpMouseCursorPosition(point)
        CGAssociateMouseAndMouseCursorPosition(1)

        if let move = CGEvent(mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: point, mouseButton: .left) {
            move.post(tap: .cghidEventTap)
        }
        usleep(6_000)

        switch button.lowercased() {
        case "right":
            if let down = CGEvent(mouseEventSource: nil, mouseType: .rightMouseDown, mouseCursorPosition: point, mouseButton: .right) {
                down.post(tap: .cghidEventTap)
            }
            usleep(20_000)
            if let up = CGEvent(mouseEventSource: nil, mouseType: .rightMouseUp, mouseCursorPosition: point, mouseButton: .right) {
                up.post(tap: .cghidEventTap)
            }

        case "double":
            for clickCount in Int64(1)...Int64(2) {
                if let down = CGEvent(mouseEventSource: nil, mouseType: .leftMouseDown, mouseCursorPosition: point, mouseButton: .left) {
                    down.setIntegerValueField(.mouseEventClickState, value: clickCount)
                    down.post(tap: .cghidEventTap)
                }
                usleep(18_000)
                if let up = CGEvent(mouseEventSource: nil, mouseType: .leftMouseUp, mouseCursorPosition: point, mouseButton: .left) {
                    up.setIntegerValueField(.mouseEventClickState, value: clickCount)
                    up.post(tap: .cghidEventTap)
                }
                if clickCount == 1 {
                    usleep(30_000)
                }
            }

        default:
            if let down = CGEvent(mouseEventSource: nil, mouseType: .leftMouseDown, mouseCursorPosition: point, mouseButton: .left) {
                down.post(tap: .cghidEventTap)
            }
            usleep(22_000) // >1 frame down/up gap for Electron & Chromium hit testing
            if let up = CGEvent(mouseEventSource: nil, mouseType: .leftMouseUp, mouseCursorPosition: point, mouseButton: .left) {
                up.post(tap: .cghidEventTap)
            }
        }
    }

    // MARK: - 16. type_text(ref, text, submit) — Auto-Wait + Readback Verify + Focused-Element Fallback

    private func typeText(
        ref: String,
        text: String,
        submit: Bool,
        snapshotId: String?,
        allowSecure: Bool,
        start: CFAbsoluteTime
    ) -> ToolExecutionResult {
        if let stored = axReader.snapshotStore.lookup(ref: ref, snapshotId: snapshotId) {
            return performTypeText(
                on: stored,
                originalRef: ref,
                text: text,
                submit: submit,
                allowSecure: allowSecure,
                regrounded: false,
                start: start
            )
        }

        // Expired snapshotId: attempt automatic 1-shot re-grounding while preserving secure-field guard.
        if let sid = snapshotId,
           let evicted = axReader.snapshotStore.lookupExpired(ref: ref, snapshotId: sid) {
            if evicted.isSecure && !allowSecure {
                return securePasswordFieldBlocked(
                    targetRect: nil,
                    fallback: nil,
                    role: evicted.role,
                    subrole: nil,
                    start: start
                )
            }
            if let fresh = regroundElement(role: evicted.role, label: evicted.label, domId: evicted.domId) {
                return performTypeText(
                    on: fresh,
                    originalRef: ref,
                    text: text,
                    submit: submit,
                    allowSecure: allowSecure,
                    regrounded: true,
                    start: start
                )
            }
        }

        // Stale/empty snapshot fallback: type into the system's currently focused UI element
        // (e.g. Telegram, Slack, Mail "Add Account" modal sheet) with strict secure-field guard.
        if let fallbackResult = performFocusedElementFallbackTypeText(
            originalRef: ref,
            text: text,
            submit: submit,
            allowSecure: allowSecure,
            start: start
        ) {
            return fallbackResult
        }

        return staleRefFailure("type_text", ref: ref, start: start)
    }

    private func securePasswordFieldBlocked(
        targetRect: RectDTO?,
        fallback: String?,
        role: String?,
        subrole: String?,
        start: CFAbsoluteTime
    ) -> ToolExecutionResult {
        var data: [String: JSONValue] = [:]
        if let fallback { data["fallback"] = .string(fallback) }
        if let role, !role.isEmpty { data["role"] = .string(role) }
        if let subrole, !subrole.isEmpty { data["subrole"] = .string(subrole) }
        return ToolExecutionResult(
            ok: false,
            tool: "type_text",
            status: "blocked",
            ms: elapsedMs(since: start),
            detail: "Refused typing into secure password field (AXSecureTextField) without explicit confirmation",
            targetRect: targetRect,
            data: data.isEmpty ? nil : data,
            error: "Refused typing into secure password field (AXSecureTextField)"
        )
    }

    private func performFocusedElementFallbackTypeText(
        originalRef: String,
        text: String,
        submit: Bool,
        allowSecure: Bool,
        start: CFAbsoluteTime
    ) -> ToolExecutionResult? {
        guard let focusedTarget = resolveFocusedTarget() else {
            return nil
        }

        let info = focusedTarget.info
        // CRITICAL SECURITY: never type into AXSecureTextField without explicit confirmation.
        if info.isSecure && !allowSecure {
            return securePasswordFieldBlocked(
                targetRect: info.rect,
                fallback: "focused_element",
                role: info.role,
                subrole: info.subrole,
                start: start
            )
        }

        let beforeValue: String? = info.isSecure ? nil : focusedTarget.readValue()

        // Type via CGEvent unicode keystrokes / clipboard-preserving paste (never AXSetValue-only).
        var method = dispatchTypeText(text)
        var retriedPaste = false
        sleepMilliseconds(30)

        var afterValue: String? = info.isSecure ? nil : focusedTarget.readValue()
        if !info.isSecure,
           method != "pasteboard_cmd_v",
           TextReadbackVerifier.shouldRetryViaPaste(
               typedText: text,
               beforeValue: beforeValue,
               afterValue: afterValue
           ) {
            focusedTarget.focusElement()
            dispatchPasteText(text)
            retriedPaste = true
            method = "pasteboard_cmd_v_retry"
            sleepMilliseconds(30)
            afterValue = focusedTarget.readValue()
        }

        var verified = info.isSecure
            ? false
            : TextReadbackVerifier.isVerified(
                typedText: text,
                readback: afterValue,
                beforeValue: beforeValue
            )

        if submit {
            sleepMilliseconds(8)
            dispatchSendReturn()
            if !verified && !info.isSecure {
                sleepMilliseconds(30)
                let postSubmitValue = focusedTarget.readValue()
                verified = TextReadbackVerifier.isVerified(
                    typedText: text,
                    readback: postSubmitValue,
                    beforeValue: beforeValue
                )
            }
        }

        let targetName = !info.label.isEmpty ? info.label : (!info.role.isEmpty ? info.role : originalRef)
        let detail = "Typed \(text.count) chars into focused element \(targetName)\(submit ? " + Return" : "") (fallback=focused_element, verified=\(verified))"

        return ToolExecutionResult(
            ok: true,
            tool: "type_text",
            ms: elapsedMs(since: start),
            detail: detail,
            targetRect: info.rect,
            data: [
                "method": .string(method),
                "chars": .int(text.count),
                "fallback": .string("focused_element"),
                "verified": .bool(verified),
                "retried_paste": .bool(retriedPaste),
                "role": .string(info.role),
            ]
        )
    }

    private func performTypeText(
        on stored: StoredAXElement,
        originalRef: String,
        text: String,
        submit: Bool,
        allowSecure: Bool,
        regrounded: Bool,
        start: CFAbsoluteTime
    ) -> ToolExecutionResult {
        var isSecureTarget = stored.isSecure
        if let el = stored.elementBox?.element {
            let liveRole = axStringAttribute(el, kAXRoleAttribute)
            let liveSubrole = axStringAttribute(el, kAXSubroleAttribute)
            if liveRole == "AXSecureTextField" || liveSubrole == "AXSecureTextField" {
                isSecureTarget = true
            }
        }

        if isSecureTarget && !allowSecure {
            return securePasswordFieldBlocked(
                targetRect: stored.rect,
                fallback: nil,
                role: stored.role,
                subrole: nil,
                start: start
            )
        }

        var targetRect = stored.rect
        let elementRef = stored.elementBox?.element

        if let el = elementRef {
            AXUIElementSetMessagingTimeout(el, AXReader.perElementTimeout)

            switch waitForStableElementDetailed(el) {
            case .stale:
                if !regrounded,
                   let fresh = regroundElement(role: stored.role, label: stored.label, domId: stored.domId) {
                    return performTypeText(
                        on: fresh,
                        originalRef: originalRef,
                        text: text,
                        submit: submit,
                        allowSecure: allowSecure,
                        regrounded: true,
                        start: start
                    )
                }
                if let fallbackResult = performFocusedElementFallbackTypeText(
                    originalRef: originalRef,
                    text: text,
                    submit: submit,
                    allowSecure: allowSecure,
                    start: start
                ) {
                    return fallbackResult
                }
                return staleRefFailure("type_text", ref: originalRef, start: start)

            case .ready(let stableRect):
                targetRect = RectDTO(cgRect: stableRect)

            case .timedOut(let lastRect):
                if let lastRect {
                    targetRect = RectDTO(cgRect: lastRect)
                }
            }

            _ = AXUIElementPerformAction(el, "AXScrollToVisible" as CFString)

            // Focus element via AXFocused or synthetic click
            let focusErr = AXUIElementSetAttributeValue(el, kAXFocusedAttribute as CFString, kCFBooleanTrue)
            if Self.isStaleAXError(focusErr) {
                if !regrounded,
                   let fresh = regroundElement(role: stored.role, label: stored.label, domId: stored.domId) {
                    return performTypeText(
                        on: fresh,
                        originalRef: originalRef,
                        text: text,
                        submit: submit,
                        allowSecure: allowSecure,
                        regrounded: true,
                        start: start
                    )
                }
                if let fallbackResult = performFocusedElementFallbackTypeText(
                    originalRef: originalRef,
                    text: text,
                    submit: submit,
                    allowSecure: allowSecure,
                    start: start
                ) {
                    return fallbackResult
                }
                return staleRefFailure("type_text", ref: originalRef, start: start)
            }

            if focusErr != .success {
                switch probeElementFrame(el) {
                case .stale:
                    if !regrounded,
                       let fresh = regroundElement(role: stored.role, label: stored.label, domId: stored.domId) {
                        return performTypeText(
                            on: fresh,
                            originalRef: originalRef,
                            text: text,
                            submit: submit,
                            allowSecure: allowSecure,
                            regrounded: true,
                            start: start
                        )
                    }
                    if let fallbackResult = performFocusedElementFallbackTypeText(
                        originalRef: originalRef,
                        text: text,
                        submit: submit,
                        allowSecure: allowSecure,
                        start: start
                    ) {
                        return fallbackResult
                    }
                    return staleRefFailure("type_text", ref: originalRef, start: start)

                case .valid(let liveFrame):
                    targetRect = RectDTO(cgRect: liveFrame)

                case .missingOrZero:
                    break
                }

                if targetRect.w > 0 && targetRect.h > 0 {
                    dispatchClick(at: targetRect.center)
                    sleepMilliseconds(15)
                }
            }
        } else if targetRect.w > 0 && targetRect.h > 0 {
            dispatchClick(at: targetRect.center)
            sleepMilliseconds(15)
            // Defense-in-depth for OCR-targeted clicks: if click landed in a secure field, refuse.
            if let focused = resolveFocusedTarget(), focused.info.isSecure && !allowSecure {
                return securePasswordFieldBlocked(
                    targetRect: targetRect,
                    fallback: nil,
                    role: focused.info.role,
                    subrole: focused.info.subrole,
                    start: start
                )
            }
        }

        func readCurrentValue() -> String? {
            if isSecureTarget { return nil }
            if let el = elementRef {
                return readAXValueString(el)
            }
            if let reader = typeTextIO?.readElementValue {
                return reader(originalRef)
            }
            return resolveFocusedTarget()?.readValue()
        }

        let beforeValue = readCurrentValue()
        var method = dispatchTypeText(text)
        var retriedPaste = false
        sleepMilliseconds(30)

        var afterValue = readCurrentValue()
        // If typing/AXSetValue returned success on an Electron/web AXTextArea yet readback is still
        // empty or unchanged, retry via focused click + clipboard-preserving paste.
        if !isSecureTarget,
           TextReadbackVerifier.shouldRetryViaPaste(
               typedText: text,
               beforeValue: beforeValue,
               afterValue: afterValue
           ) {
            if let el = elementRef {
                if case .valid(let liveFrame) = probeElementFrame(el) {
                    targetRect = RectDTO(cgRect: liveFrame)
                }
            }
            if targetRect.w > 0 && targetRect.h > 0 {
                dispatchClick(at: targetRect.center)
                sleepMilliseconds(20)
            }
            if let el = elementRef {
                _ = AXUIElementSetAttributeValue(el, kAXFocusedAttribute as CFString, kCFBooleanTrue)
            }
            dispatchPasteText(text)
            retriedPaste = true
            method = "pasteboard_cmd_v_retry"
            sleepMilliseconds(30)
            afterValue = readCurrentValue()
        }

        var verified = isSecureTarget
            ? false
            : TextReadbackVerifier.isVerified(
                typedText: text,
                readback: afterValue,
                beforeValue: beforeValue
            )

        if submit {
            sleepMilliseconds(8)
            dispatchSendReturn()
            if !verified && !isSecureTarget {
                sleepMilliseconds(30)
                let postSubmitValue = readCurrentValue()
                verified = TextReadbackVerifier.isVerified(
                    typedText: text,
                    readback: postSubmitValue,
                    beforeValue: beforeValue
                )
            }
        }

        let targetName = stored.label.isEmpty ? originalRef : stored.label
        let detail = "Typed \(text.count) chars into \(targetName)\(submit ? " + Return" : "")\(regrounded ? " (regrounded)" : "")"

        return ToolExecutionResult(
            ok: true,
            tool: "type_text",
            ms: elapsedMs(since: start),
            detail: detail,
            targetRect: targetRect,
            data: [
                "method": .string(method),
                "chars": .int(text.count),
                "regrounded": .bool(regrounded),
                "verified": .bool(verified),
                "retried_paste": .bool(retriedPaste),
            ]
        )
    }

    private func resolveFocusedTarget() -> TypeTextIO.FocusedTarget? {
        if let io = typeTextIO {
            return io.getFocusedTarget()
        }
        guard let focusedEl = systemFocusedUIElement() else {
            return nil
        }
        let role = axStringAttribute(focusedEl, kAXRoleAttribute)
        let subrole = axStringAttribute(focusedEl, kAXSubroleAttribute)
        let labelCandidates = [
            axStringAttribute(focusedEl, kAXTitleAttribute),
            axStringAttribute(focusedEl, kAXDescriptionAttribute),
            axStringAttribute(focusedEl, kAXPlaceholderValueAttribute),
        ]
        let label = labelCandidates.first(where: { !$0.isEmpty }) ?? ""
        let rect = windowFrame(focusedEl).map { RectDTO(cgRect: $0) }
        let info = FocusedElementInfo(role: role, subrole: subrole, label: label, rect: rect)
        let box = AXElementBox(focusedEl)
        return TypeTextIO.FocusedTarget(
            info: info,
            readValue: { [weak self] in
                self?.readAXValueString(box.element)
            },
            focusElement: {
                _ = AXUIElementSetAttributeValue(box.element, kAXFocusedAttribute as CFString, kCFBooleanTrue)
            }
        )
    }

    private func systemFocusedUIElement() -> AXUIElement? {
        let systemWide = AXUIElementCreateSystemWide()
        AXUIElementSetMessagingTimeout(systemWide, AXReader.perElementTimeout)
        var focusedRef: CFTypeRef?
        let sysErr = AXUIElementCopyAttributeValue(
            systemWide,
            kAXFocusedUIElementAttribute as CFString,
            &focusedRef
        )
        if sysErr == .success,
           let obj = focusedRef,
           CFGetTypeID(obj) == AXUIElementGetTypeID() {
            let el = obj as! AXUIElement
            AXUIElementSetMessagingTimeout(el, AXReader.perElementTimeout)
            return el
        }

        // Fallback: query focused UI element directly on the frontmost user application
        // (covers modal sheets / Electron apps when system-wide returns kAXErrorNoValue).
        guard AXIsProcessTrusted(),
              let frontApp = axReader.resolveFrontmostUserApp()?.app ?? NSWorkspace.shared.frontmostApplication else {
            return nil
        }
        let appEl = AXUIElementCreateApplication(frontApp.processIdentifier)
        AXUIElementSetMessagingTimeout(appEl, AXReader.perElementTimeout)
        var appFocusedRef: CFTypeRef?
        let appErr = AXUIElementCopyAttributeValue(
            appEl,
            kAXFocusedUIElementAttribute as CFString,
            &appFocusedRef
        )
        guard appErr == .success,
              let obj = appFocusedRef,
              CFGetTypeID(obj) == AXUIElementGetTypeID() else {
            return nil
        }
        let el = obj as! AXUIElement
        AXUIElementSetMessagingTimeout(el, AXReader.perElementTimeout)
        return el
    }

    private func readAXValueString(_ element: AXUIElement) -> String? {
        var ref: CFTypeRef?
        let err = AXUIElementCopyAttributeValue(element, kAXValueAttribute as CFString, &ref)
        guard err == .success, let obj = ref else {
            return nil
        }
        if let s = obj as? String {
            return s
        }
        if let attr = obj as? NSAttributedString {
            return attr.string
        }
        if let num = obj as? NSNumber {
            return num.stringValue
        }
        return nil
    }

    private func dispatchTypeText(_ text: String) -> String {
        if let io = typeTextIO {
            return io.typeText(text)
        }
        return typeIntoFocusedElement(text, submit: false)
    }

    private func dispatchPasteText(_ text: String) {
        if let io = typeTextIO {
            io.pasteText(text)
            return
        }
        pasteViaPreservedPasteboard(text)
    }

    private func dispatchSendReturn() {
        if let io = typeTextIO {
            io.sendReturn()
            return
        }
        postSingleKey(CGKeyCode(kVK_Return))
    }

    private func dispatchClick(at point: CGPoint) {
        if let io = typeTextIO {
            io.clickPoint(point)
            return
        }
        performSyntheticClick(at: point)
    }

    private func sleepMilliseconds(_ ms: Int) {
        if let io = typeTextIO {
            io.sleepMs(ms)
            return
        }
        guard ms > 0 else { return }
        usleep(UInt32(ms * 1000))
    }

    private func typeIntoFocusedElement(_ text: String, submit: Bool) -> String {
        let method: String
        if text.count <= UnicodeTypingPlanner.pasteThresholdChars {
            method = "cgevent_unicode"
            let chunks = UnicodeTypingPlanner.planChunks(for: text)
            for chunk in chunks {
                switch chunk {
                case .unicode(var units):
                    if let keyDown = CGEvent(keyboardEventSource: nil, virtualKey: 0, keyDown: true),
                       let keyUp = CGEvent(keyboardEventSource: nil, virtualKey: 0, keyDown: false) {
                        keyDown.flags = []
                        keyUp.flags = []
                        keyDown.keyboardSetUnicodeString(stringLength: units.count, unicodeString: &units)
                        keyUp.keyboardSetUnicodeString(stringLength: units.count, unicodeString: &units)
                        keyDown.post(tap: .cghidEventTap)
                        usleep(3_000)
                        keyUp.post(tap: .cghidEventTap)
                    }
                case .returnKey:
                    postSingleKey(CGKeyCode(kVK_Return))
                case .tabKey:
                    postSingleKey(CGKeyCode(kVK_Tab))
                }
                usleep(3_000)
            }
        } else {
            method = "pasteboard_cmd_v"
            pasteViaPreservedPasteboard(text)
        }

        if submit {
            usleep(8_000)
            postSingleKey(CGKeyCode(kVK_Return))
        }
        return method
    }

    // MARK: - U1b Coordinate Actions (`drag_points`, `click_point`, `type_raw`)

    private func dragPoints(
        fromX: Double,
        fromY: Double,
        toX: Double,
        toY: Double,
        steps: Int,
        durationMs: Int,
        start: CFAbsoluteTime
    ) -> ToolExecutionResult {
        guard let fromPt = Self.validateScreenPoint(x: fromX, y: fromY),
              let toPt = Self.validateScreenPoint(x: toX, y: toY) else {
            return fail("drag_points", start, "Invalid or out-of-bounds drag coordinates")
        }

        let clampedSteps = max(2, min(steps, 120))
        let clampedDurationMs = max(20, min(durationMs, 5_000))
        let points = Self.interpolateDragPoints(from: fromPt, to: toPt, steps: clampedSteps)
        let perStepUs = UInt32((clampedDurationMs * 1000) / max(1, points.count - 1))

        CGWarpMouseCursorPosition(fromPt)
        CGAssociateMouseAndMouseCursorPosition(1)

        if let move = CGEvent(mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: fromPt, mouseButton: .left) {
            move.post(tap: .cghidEventTap)
        }
        usleep(6_000)

        if let down = CGEvent(mouseEventSource: nil, mouseType: .leftMouseDown, mouseCursorPosition: fromPt, mouseButton: .left) {
            down.post(tap: .cghidEventTap)
        }
        usleep(10_000)

        for pt in points.dropFirst() {
            if let drag = CGEvent(mouseEventSource: nil, mouseType: .leftMouseDragged, mouseCursorPosition: pt, mouseButton: .left) {
                drag.post(tap: .cghidEventTap)
            }
            usleep(perStepUs)
        }

        usleep(8_000)
        if let up = CGEvent(mouseEventSource: nil, mouseType: .leftMouseUp, mouseCursorPosition: toPt, mouseButton: .left) {
            up.post(tap: .cghidEventTap)
        }

        let targetRect = RectDTO(
            x: max(0.0, (toX - 16.0).rounded()),
            y: max(0.0, (toY - 16.0).rounded()),
            w: 32.0,
            h: 32.0
        )
        return ToolExecutionResult(
            ok: true,
            tool: "drag_points",
            ms: elapsedMs(since: start),
            detail: "Dragged (\(Int(fromX)), \(Int(fromY))) -> (\(Int(toX)), \(Int(toY))) in \(clampedSteps) steps",
            targetRect: targetRect,
            data: [
                "from_x": .double(fromX),
                "from_y": .double(fromY),
                "to_x": .double(toX),
                "to_y": .double(toY),
                "steps": .int(clampedSteps),
            ]
        )
    }

    private func clickPoint(
        x: Double,
        y: Double,
        button: String,
        start: CFAbsoluteTime
    ) -> ToolExecutionResult {
        guard let point = Self.validateScreenPoint(x: x, y: y) else {
            return fail("click_point", start, "Invalid or out-of-bounds click coordinates")
        }
        let normalizedButton = button.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard normalizedButton == "left" || normalizedButton == "right" || normalizedButton == "double" else {
            return fail("click_point", start, "Unsupported mouse button: \(button)")
        }

        performSyntheticClick(at: point, button: normalizedButton)

        let targetRect = RectDTO(
            x: max(0.0, (x - 12.0).rounded()),
            y: max(0.0, (y - 12.0).rounded()),
            w: 24.0,
            h: 24.0
        )
        return ToolExecutionResult(
            ok: true,
            tool: "click_point",
            ms: elapsedMs(since: start),
            detail: "Clicked (\(Int(x)), \(Int(y))) [\(normalizedButton)]",
            targetRect: targetRect,
            data: [
                "x": .double(x),
                "y": .double(y),
                "button": .string(normalizedButton),
            ]
        )
    }

    private func typeRaw(
        text: String,
        submit: Bool,
        start: CFAbsoluteTime
    ) -> ToolExecutionResult {
        let method = typeIntoFocusedElement(text, submit: submit)
        return ToolExecutionResult(
            ok: true,
            tool: "type_raw",
            ms: elapsedMs(since: start),
            detail: "Typed \(text.count) raw chars\(submit ? " + Return" : "")",
            data: [
                "method": .string(method),
                "chars": .int(text.count),
                "submit": .bool(submit),
            ]
        )
    }

    private func pasteViaPreservedPasteboard(_ text: String) {
        let pb = NSPasteboard.general
        // Save all existing pasteboard items (types + raw data)
        var savedItems: [[NSPasteboard.PasteboardType: Data]] = []
        if let existing = pb.pasteboardItems {
            for item in existing {
                var dict: [NSPasteboard.PasteboardType: Data] = [:]
                for type in item.types {
                    if let data = item.data(forType: type) {
                        dict[type] = data
                    }
                }
                if !dict.isEmpty {
                    savedItems.append(dict)
                }
            }
        }

        pb.clearContents()
        pb.setString(text, forType: .string)
        usleep(10_000)

        // Post Cmd+V
        if let chord = KeyChordParser.parse("cmd+v") {
            postKeyChord(chord)
        }

        // Give target app a short window to read the clipboard before restoring
        usleep(70_000)

        pb.clearContents()
        if !savedItems.isEmpty {
            let restored: [NSPasteboardItem] = savedItems.map { dict in
                let item = NSPasteboardItem()
                for (type, data) in dict {
                    item.setData(data, forType: type)
                }
                return item
            }
            pb.writeObjects(restored)
        }
    }

    // MARK: - 17. press_keys (full modifier down -> key down/up -> modifier up on cghidEventTap)

    private func pressKeys(chord: String, start: CFAbsoluteTime) -> ToolExecutionResult {
        guard let parsed = KeyChordParser.parse(chord) else {
            return fail("press_keys", start, "Invalid key chord: \(chord)")
        }
        if let handled = ensureMainChromeFront(chord: chord, start: start) {
            return handled
        }
        postKeyChord(parsed)
        return ToolExecutionResult(
            ok: true,
            tool: "press_keys",
            ms: elapsedMs(since: start),
            detail: chord
        )
    }

    private func postKeyChord(_ parsed: ParsedKeyChord) {
        // 1. Modifier down events
        var activeFlags: CGEventFlags = []
        for modKey in parsed.modifierKeyCodes {
            activeFlags.insert(flagForModifierKey(modKey))
            if let modDown = CGEvent(keyboardEventSource: nil, virtualKey: modKey, keyDown: true) {
                modDown.flags = activeFlags
                modDown.post(tap: .cghidEventTap)
            }
            usleep(5_000)
        }

        // 2. Primary key down + up with full modifier flags
        if let keyDown = CGEvent(keyboardEventSource: nil, virtualKey: parsed.primaryKeyCode, keyDown: true) {
            keyDown.flags = parsed.modifierFlags
            keyDown.post(tap: .cghidEventTap)
        }
        usleep(7_000)
        if let keyUp = CGEvent(keyboardEventSource: nil, virtualKey: parsed.primaryKeyCode, keyDown: false) {
            keyUp.flags = parsed.modifierFlags
            keyUp.post(tap: .cghidEventTap)
        }
        if !parsed.modifierKeyCodes.isEmpty {
            usleep(5_000)
        }

        // 3. Modifier up events in reverse order
        let reversedMods = Array(parsed.modifierKeyCodes.reversed())
        for (idx, modKey) in reversedMods.enumerated() {
            activeFlags.remove(flagForModifierKey(modKey))
            if let modUp = CGEvent(keyboardEventSource: nil, virtualKey: modKey, keyDown: false) {
                modUp.flags = activeFlags
                modUp.post(tap: .cghidEventTap)
            }
            if idx + 1 < reversedMods.count {
                usleep(5_000)
            }
        }
    }

    private func postSingleKey(_ keyCode: CGKeyCode) {
        if let down = CGEvent(keyboardEventSource: nil, virtualKey: keyCode, keyDown: true) {
            down.flags = []
            down.post(tap: .cghidEventTap)
        }
        usleep(6_000)
        if let up = CGEvent(keyboardEventSource: nil, virtualKey: keyCode, keyDown: false) {
            up.flags = []
            up.post(tap: .cghidEventTap)
        }
    }

    private func flagForModifierKey(_ keyCode: CGKeyCode) -> CGEventFlags {
        switch Int(keyCode) {
        case kVK_Command: return .maskCommand
        case kVK_Shift: return .maskShift
        case kVK_Option: return .maskAlternate
        case kVK_Control: return .maskControl
        case kVK_Function: return .maskSecondaryFn
        default: return []
        }
    }

    // MARK: - 18. scroll (Region-Targeted + Smooth Ease-Out Chunked Pixel Ticks + Top/Bottom)

    private func scroll(
        direction: String,
        amount: Int = 3,
        region: String? = nil,
        targetPoint: CGPoint? = nil,
        start: CFAbsoluteTime
    ) -> ToolExecutionResult {
        let normalizedDirection = direction.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()

        // Fast-path jump to top/bottom via safe macOS Cmd+Up / Cmd+Down chords
        if normalizedDirection == "top" || normalizedDirection == "bottom" {
            let chordName = (normalizedDirection == "top") ? "cmd+up" : "cmd+down"
            guard let chord = KeyChordParser.parse(chordName) else {
                return fail("scroll", start, "Failed to parse \(chordName) chord")
            }
            postKeyChord(chord)
            return ToolExecutionResult(
                ok: true,
                tool: "scroll",
                ms: elapsedMs(since: start),
                detail: "Scrolled to \(normalizedDirection)",
                data: [
                    "direction": .string(normalizedDirection),
                    "method": .string("key_chord"),
                    "chord": .string(chordName),
                ]
            )
        }

        let isVertical: Bool
        let sign: Int
        switch normalizedDirection {
        case "up":
            isVertical = true; sign = 1
        case "down":
            isVertical = true; sign = -1
        case "left":
            isVertical = false; sign = 1
        case "right":
            isVertical = false; sign = -1
        default:
            return fail("scroll", start, "Unsupported scroll direction: \(direction)")
        }

        let clampedAmount = max(1, min(10, amount))
        let totalPixels = clampedAmount * ScrollTargetPlanner.pixelsPerAmountUnit
        let steps = ScrollTargetPlanner.recommendedSteps(forAmount: clampedAmount)
        let chunks = ScrollTargetPlanner.chunkDeltas(totalPixels: sign * totalPixels, steps: steps)

        let plan: ScrollTargetPlanner.TargetResult
        if let explicitPoint = targetPoint {
            plan = ScrollTargetPlanner.TargetResult(
                point: explicitPoint,
                shouldMoveCursor: true,
                region: region?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() ?? "custom"
            )
        } else {
            let activeFrame = axReader.resolveFrontmostUserWindowFrame()
            let mainBounds = NSScreen.main?.frame ?? NSScreen.screens.first?.frame ?? ScrollTargetPlanner.defaultFallbackBounds
            let currentCursor = CGEvent(source: nil)?.location
            plan = ScrollTargetPlanner.computeTargetPoint(
                windowFrame: activeFrame,
                region: region,
                currentCursor: currentCursor,
                fallbackBounds: mainBounds
            )
        }

        if plan.shouldMoveCursor {
            CGWarpMouseCursorPosition(plan.point)
            CGAssociateMouseAndMouseCursorPosition(1)
            if let move = CGEvent(
                mouseEventSource: nil,
                mouseType: .mouseMoved,
                mouseCursorPosition: plan.point,
                mouseButton: .left
            ) {
                move.post(tap: .cghidEventTap)
            }
            usleep(8_000)
        }

        for (idx, delta) in chunks.enumerated() {
            let dy: Int32 = isVertical ? delta : 0
            let dx: Int32 = isVertical ? 0 : delta
            guard let event = CGEvent(
                scrollWheelEvent2Source: nil,
                units: .pixel,
                wheelCount: 2,
                wheel1: dy,
                wheel2: dx,
                wheel3: 0
            ) else {
                return fail("scroll", start, "Failed to create CGEvent scroll wheel event")
            }
            event.location = plan.point
            event.post(tap: .cghidEventTap)
            if idx + 1 < chunks.count {
                usleep(6_000)
            }
        }

        let targetRect = RectDTO(
            x: max(0.0, (Double(plan.point.x) - 16.0).rounded()),
            y: max(0.0, (Double(plan.point.y) - 16.0).rounded()),
            w: 32.0,
            h: 32.0
        )
        return ToolExecutionResult(
            ok: true,
            tool: "scroll",
            ms: elapsedMs(since: start),
            detail: "Scrolled \(normalizedDirection) (\(clampedAmount), \(plan.region))",
            targetRect: targetRect,
            data: [
                "direction": .string(normalizedDirection),
                "amount": .int(clampedAmount),
                "region": .string(plan.region),
                "total_pixels": .int(totalPixels),
                "steps": .int(chunks.count),
                "target_x": .double(Double(plan.point.x)),
                "target_y": .double(Double(plan.point.y)),
                "cursor_moved": .bool(plan.shouldMoveCursor),
            ]
        )
    }

    // MARK: - Helpers

    private func fail(_ tool: String, _ start: CFAbsoluteTime, _ message: String) -> ToolExecutionResult {
        ToolExecutionResult(
            ok: false,
            tool: tool,
            ms: elapsedMs(since: start),
            detail: message,
            error: message
        )
    }

    private func elapsedMs(since start: CFAbsoluteTime) -> Double {
        ((CFAbsoluteTimeGetCurrent() - start) * 1000.0).rounded(toPlaces: 2)
    }
}

private final class LockedOpenResult: @unchecked Sendable {
    private let lock = NSLock()
    private var app: NSRunningApplication?
    private var error: Error?

    func set(app: NSRunningApplication?, error: Error?) {
        lock.lock()
        self.app = app
        self.error = error
        lock.unlock()
    }

    func get() -> (app: NSRunningApplication?, error: Error?) {
        lock.lock()
        defer { lock.unlock() }
        return (app, error)
    }
}

/// Pure matching of a just-launched app against running processes (bundle id first, then bundle path).
public enum LaunchingProcessMatcher {
    public struct Candidate: Equatable, Sendable {
        public var pid: pid_t
        public var bundleId: String?
        public var bundlePath: String?
        public var terminated: Bool

        public init(pid: pid_t, bundleId: String?, bundlePath: String?, terminated: Bool = false) {
            self.pid = pid
            self.bundleId = bundleId
            self.bundlePath = bundlePath
            self.terminated = terminated
        }
    }

    private static func normalizedPath(_ path: String) -> String {
        let std = (path as NSString).standardizingPath
        return std.hasSuffix("/") ? String(std.dropLast()) : std
    }

    public static func match(bundleId: String?, bundlePath: String, in candidates: [Candidate]) -> pid_t? {
        let live = candidates.filter { !$0.terminated }
        if let bundleId, !bundleId.isEmpty,
           let hit = live.first(where: { $0.bundleId?.caseInsensitiveCompare(bundleId) == .orderedSame }) {
            return hit.pid
        }
        let target = normalizedPath(bundlePath)
        return live.first(where: { $0.bundlePath.map(normalizedPath) == target })?.pid
    }
}
