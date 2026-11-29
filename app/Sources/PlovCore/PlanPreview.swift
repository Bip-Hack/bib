import Foundation

/// The plan Bib shows on its notch-docked approval card before it acts:
/// numbered steps, what you get, and the three answers.
///
/// Built from the approval fields the engine already sends, with no model
/// call, so the card appears the instant the action is proposed.
public struct PlanPreview: Sendable, Equatable {
    public var headline: String
    public var steps: [String]
    public var outcome: String
    public var outcomeDetail: String
    /// Risky or 2FA-gated: serious wording, no jokes.
    public var isSerious: Bool

    public var approveLabel: String { isSerious ? "Confirm" : "Do it" }
    public var adjustLabel: String { "Adjust" }
    public var declineLabel: String { isSerious ? "Cancel" : "No" }

    public init(
        headline: String,
        steps: [String],
        outcome: String,
        outcomeDetail: String,
        isSerious: Bool
    ) {
        self.headline = headline
        self.steps = steps
        self.outcome = outcome
        self.outcomeDetail = outcomeDetail
        self.isSerious = isSerious
    }

    public static func build(
        action: String,
        targetLabel: String,
        appName: String,
        text: String?,
        keys: String?,
        query: String?,
        risk: String,
        requiresConfirmation: Bool,
        safetyReason: String?
    ) -> PlanPreview {
        let app = appName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? "this app" : appName
        let trimmedTarget = targetLabel.trimmingCharacters(in: .whitespacesAndNewlines)
        let target = trimmedTarget.isEmpty ? "the right control" : "“\(trimmedTarget)”"
        let lowerRisk = risk.lowercased()
        let isSerious = requiresConfirmation || lowerRisk == "high" || lowerRisk == "danger" || lowerRisk == "destructive"
        let localDetail = "On this Mac · 0 bytes to the cloud"

        var headline: String
        var steps: [String]
        var outcome: String
        var detail = localDetail

        switch action.lowercased() {
        case "type":
            let typed = (text ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            let quoted = typed.isEmpty ? "your text" : "“\(Self.shortened(typed, limit: 42))”"
            headline = "I'll type \(quoted) for you"
            steps = [
                "Find \(target) in \(app)",
                "Type \(quoted)",
                "Leave it there for you to check"
            ]
            outcome = "Text typed, nothing sent"
        case "hotkey":
            let shortcut = (keys ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            let label = shortcut.isEmpty ? "the shortcut" : shortcut
            headline = "I'll press \(label) in \(app)"
            steps = [
                "Bring \(app) to the front",
                "Press \(label) once"
            ]
            outcome = "\(label) sent to \(app)"
        case "scroll":
            let direction = (text ?? "down").trimmingCharacters(in: .whitespacesAndNewlines)
            headline = "I'll scroll \(direction) for you"
            steps = [
                "Find \(target) in \(app)",
                "Scroll \(direction.isEmpty ? "down" : direction)"
            ]
            outcome = "The part you asked for, on screen"
        case "point", "highlight":
            headline = "I'll show you where it is"
            steps = [
                "Find \(target) in \(app)",
                "Point at it on your screen"
            ]
            outcome = "You see exactly where to click"
        case "open_app":
            let appTarget = (text ?? trimmedTarget).trimmingCharacters(in: .whitespacesAndNewlines)
            let named = appTarget.isEmpty ? app : appTarget
            headline = "I'll open \(named)"
            steps = [
                "Locate \(named) on this Mac",
                "Bring \(named) to the front"
            ]
            outcome = "\(named) open and active"
        case "web_search", "search":
            let searchQuery = (query ?? text ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            let quoted = searchQuery.isEmpty ? "it" : "“\(Self.shortened(searchQuery, limit: 40))”"
            headline = "I'll look up \(quoted)"
            steps = [
                "Seal the question",
                "Search the web for \(quoted)",
                "Read the answer back to you"
            ]
            outcome = "A short answer, read out loud"
            detail = "Only the question leaves this Mac"
        default:
            headline = "I'll press \(target) in \(app)"
            steps = [
                "Find \(target) in \(app)",
                "Press it for you",
                "Show you it worked"
            ]
            outcome = "\(trimmedTarget.isEmpty ? "The control" : target) pressed in \(app)"
        }

        if isSerious {
            headline = "This step needs your confirmation"
            detail = Self.readableSafetyReason(safetyReason) ?? "BIP will not act until you confirm"

        }

        return PlanPreview(
            headline: headline,
            steps: steps,
            outcome: outcome,
            outcomeDetail: detail,
            isSerious: isSerious
        )
    }

    /// The engine reports why it paused as `kind:keyword` codes
    /// (`destructive_target:delete`); the card says it in words.
    public static func readableSafetyReason(_ raw: String?) -> String? {
        let reason = (raw ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        guard !reason.isEmpty else { return nil }
        let parts = reason.split(separator: ":", maxSplits: 1).map(String.init)
        let kind = parts[0]
        let keyword = parts.count > 1 ? parts[1].trimmingCharacters(in: .whitespaces) : ""
        let quoted = keyword.isEmpty ? "this" : "“\(keyword)”"
        switch kind {
        case "destructive_target":
            return "\(quoted.prefix(1).uppercased() + quoted.dropFirst()) may not be undoable, so BIP waits for you"
        case "destructive_prompt":
            return "The request mentions \(quoted), so BIP waits for you"
        case "destructive_hotkey":
            return "\(keyword.isEmpty ? "This shortcut" : keyword) can change things, so BIP waits for you"
        case "destructive_text":
            return "The text includes \(quoted), so BIP waits for you"
        default:
            // Already a sentence, or a code we do not know: show it as is.
            return reason.contains("_") && !reason.contains(" ") ? "BIP will not act until you confirm" : reason
        }
    }

    static func shortened(_ value: String, limit: Int) -> String {
        guard value.count > limit else { return value }
        return String(value.prefix(max(1, limit - 1))) + "…"
    }
}
