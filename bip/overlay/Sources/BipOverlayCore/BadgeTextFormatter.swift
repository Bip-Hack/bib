import Foundation

/// Derives crisp, scannable dark-glass badge text for all 21 tools and escalation/cache events.
public struct BadgeTextFormatter: Sendable, Equatable {
    public init() {}

    public func badge(for event: ToolEvent) -> String {
        if let explicit = event.badgeText?.trimmingCharacters(in: .whitespacesAndNewlines),
           !explicit.isEmpty
        {
            return explicit
        }

        let tool = event.tool.lowercased()
        let args = event.args
        let detail = event.detail?.trimmingCharacters(in: .whitespacesAndNewlines)

        switch tool {
        case "click":
            if let detail, !detail.isEmpty {
                return "Clicking \(detail)"
            }
            if let ref = args["ref"]?.stringValue {
                return "Clicking \(ref)"
            }
            return "Clicking"

        case "type_text":
            if let detail, !detail.isEmpty {
                return "Typing in \(detail)"
            }
            return "Typing..."

        case "press_keys":
            if let keys = args["keys"]?.stringValue, !keys.isEmpty {
                return "Keys · \(keys)"
            }
            if let list = args["keys"]?.arrayValue {
                let joined = list.compactMap(\.stringValue).joined(separator: "+")
                if !joined.isEmpty { return "Keys · \(joined)" }
            }
            return detail.flatMap { $0.isEmpty ? nil : "Keys · \($0)" } ?? "Shortcut"

        case "scroll":
            let dir = ScrollDirection(fromString: args["direction"]?.stringValue)
            return "Scroll \(dir.arrowGlyph)"

        case "arrange_window":
            let layout = (args["layout"]?.stringValue ?? "maximize").lowercased()
            let layoutLabel: String
            switch layout {
            case "left_half", "left": layoutLabel = "Snap Left Half"
            case "right_half", "right": layoutLabel = "Snap Right Half"
            case "maximize", "full": layoutLabel = "Maximize"
            case "center": layoutLabel = "Center Window"
            case "next_display": layoutLabel = "Next Display"
            default: layoutLabel = "Arrange \(layout)"
            }
            if let app = args["app"]?.stringValue, !app.isEmpty {
                return "\(layoutLabel) · \(app)"
            }
            return layoutLabel

        case "invoke_menu":
            if let path = args["path"]?.stringValue, !path.isEmpty {
                return "Menu · \(path)"
            }
            if let arr = args["path"]?.arrayValue {
                let joined = arr.compactMap(\.stringValue).joined(separator: " ▸ ")
                if !joined.isEmpty { return "Menu · \(joined)" }
            }
            return detail.flatMap { $0.isEmpty ? nil : "Menu · \($0)" } ?? "Menu Action"

        case "system_toggle":
            let target = (args["target"]?.stringValue
                ?? args["setting"]?.stringValue
                ?? args["name"]?.stringValue
                ?? detail
                ?? "System").lowercased()
            let prettyTarget: String
            switch target {
            case "dark_mode": prettyTarget = "Dark Mode"
            case "dnd": prettyTarget = "Do Not Disturb"
            case "wifi": prettyTarget = "Wi-Fi"
            case "bluetooth": prettyTarget = "Bluetooth"
            case "night_shift": prettyTarget = "Night Shift"
            default: prettyTarget = target.replacingOccurrences(of: "_", with: " ").capitalized
            }
            if let enabled = args["state"]?.boolValue ?? args["enabled"]?.boolValue ?? args["value"]?.boolValue {
                return "\(prettyTarget) \(enabled ? "ON" : "OFF")"
            }
            if let stateStr = args["state"]?.stringValue?.uppercased(), !stateStr.isEmpty {
                return "\(prettyTarget) \(stateStr)"
            }
            return "\(prettyTarget) Toggle"

        case "set_volume":
            if args["muted"]?.boolValue == true {
                return "Volume Muted"
            }
            if let level = args["level"]?.intValue {
                return "Volume \(level)%"
            }
            return detail.flatMap { $0.isEmpty ? nil : $0 } ?? "Volume"

        case "media_control":
            let action = (args["action"]?.stringValue ?? args["command"]?.stringValue ?? "toggle").lowercased()
            switch action {
            case "play": return "Media Play"
            case "pause": return "Media Pause"
            case "next": return "Next Track"
            case "previous", "prev": return "Previous Track"
            default: return "Play / Pause"
            }

        case "open_app":
            let app = args["app"]?.stringValue ?? args["name"]?.stringValue ?? detail ?? "App"
            return "Opening \(app)"

        case "quit_app":
            let app = args["app"]?.stringValue ?? args["name"]?.stringValue ?? detail ?? "App"
            return "Quitting \(app)"

        case "create_reminder":
            if let time = args["time"]?.stringValue ?? args["due"]?.stringValue, !time.isEmpty {
                return "Reminder \(time)"
            }
            if let title = args["title"]?.stringValue, !title.isEmpty {
                return "Reminder · \(truncate(title, max: 24))"
            }
            return detail.flatMap { $0.isEmpty ? nil : "Reminder \($0)" } ?? "Reminder Created"

        case "create_event":
            if let title = args["title"]?.stringValue, !title.isEmpty {
                return "Event · \(truncate(title, max: 24))"
            }
            return detail.flatMap { $0.isEmpty ? nil : "Event · \($0)" } ?? "Event Created"

        case "create_note":
            if let title = args["title"]?.stringValue, !title.isEmpty {
                return "Note · \(truncate(title, max: 24))"
            }
            return detail.flatMap { $0.isEmpty ? nil : "Note · \($0)" } ?? "Note Created"

        case "start_timer":
            if let secs = args["seconds"]?.intValue ?? args["duration_sec"]?.intValue {
                return "Timer \(Self.formatDuration(seconds: secs))"
            }
            if let mins = args["minutes"]?.intValue {
                return "Timer \(Self.formatDuration(seconds: mins * 60))"
            }
            return detail.flatMap { $0.isEmpty ? nil : "Timer \($0)" } ?? "Timer Started"

        case "find_files":
            let query = args["query"]?.stringValue ?? detail ?? "Files"
            return "Find · \(truncate(query, max: 22))"

        case "open_file":
            let rawPath = args["path"]?.stringValue ?? args["file"]?.stringValue ?? detail ?? "File"
            let fileName = (rawPath as NSString).lastPathComponent
            return "Open · \(truncate(fileName.isEmpty ? rawPath : fileName, max: 22))"

        case "open_url":
            if let raw = args["url"]?.stringValue, let host = URL(string: raw)?.host {
                return "Open · \(host)"
            }
            return detail.flatMap { $0.isEmpty ? nil : "Open · \($0)" } ?? "Opening URL"

        case "web_search":
            let site = args["site"]?.stringValue?.capitalized ?? "Web"
            if let q = args["query"]?.stringValue, !q.isEmpty {
                return "\(site) · \(truncate(q, max: 20))"
            }
            return "Search \(site)"

        case "web_answer":
            if let detail, !detail.isEmpty {
                return detail
            }
            if let ms = event.ms, ms <= 15 {
                return "Tavily Cache · \(ms) ms"
            }
            return "Web Answer"

        case "escalate":
            return geminiBadge(redactedPIIBoxes: event.redactedPIIBoxes, detail: detail)

        default:
            if let detail, !detail.isEmpty {
                return detail
            }
            return tool.replacingOccurrences(of: "_", with: " ").capitalized
        }
    }

    public func geminiBadge(redactedPIIBoxes: Int?, detail: String? = nil) -> String {
        if let count = redactedPIIBoxes, count > 0 {
            let noun = count == 1 ? "box" : "boxes"
            return "\(count) PII \(noun) redacted locally -> Gemini 4"
        }
        if let detail, !detail.isEmpty {
            return "Gemini 4 · \(truncate(detail, max: 28))"
        }
        return "0 PII boxes redacted locally -> Gemini 4"
    }

    public func answerSourceBadge(for card: AnswerCardEvent) -> String {
        if let explicit = card.badgeText?.trimmingCharacters(in: .whitespacesAndNewlines),
           !explicit.isEmpty
        {
            return explicit
        }
        switch card.source.lowercased() {
        case "tavily_cache":
            let ms = card.ms ?? 4
            return "Tavily Cache · \(ms) ms"
        case "tavily":
            if let ms = card.ms {
                return "Tavily · \(ms) ms"
            }
            return "Tavily"
        case "gemini":
            return "Gemini 4"
        default:
            return "Local"
        }
    }

    public static func formatDuration(seconds: Int) -> String {
        let clamped = max(0, seconds)
        let hours = clamped / 3600
        let minutes = (clamped % 3600) / 60
        let secs = clamped % 60
        if hours > 0 {
            return String(format: "%d:%02d:%02d", hours, minutes, secs)
        }
        return String(format: "%d:%02d", minutes, secs)
    }

    private func truncate(_ text: String, max limit: Int) -> String {
        guard text.count > limit else { return text }
        let idx = text.index(text.startIndex, offsetBy: Swift.max(1, limit - 1))
        return String(text[..<idx]) + "…"
    }
}
