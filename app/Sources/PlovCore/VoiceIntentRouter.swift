import Foundation

/// Destination for a finalized voice transcript.
///
/// Local-first deterministic routing ensures spoken Mac control commands (click, point,
/// type, hotkey, scroll, teach, chDB memory) enter the live Accessibility + Approval Card
/// pipeline while conversational questions keep the <1s streaming voice-chat loop.
public enum VoiceRoute: Equatable, Sendable {
    /// Approve a pending low-risk action card hands-free ("do it", "yes", "ja").
    case approvePending
    /// Decline/cancel any pending approval card hands-free ("nah", "cancel", "nein").
    case declinePending
    /// Multi-step visual Teach Mode guide (`/api/teach`).
    case teachCommand
    /// Desktop Accessibility control, pointing, chDB memory, or Base-vs-Bib compare (`/api/command`).
    case desktopCommand
    /// Low-latency streaming conversational voice reply (`/api/voice/stream-turn`).
    case streamingVoiceChat
}

/// Current app state needed to classify a spoken transcript accurately and safely.
public struct VoiceRoutingContext: Equatable, Sendable {
    public var hasPendingApproval: Bool
    public var pendingApprovalRequiresConfirmation: Bool
    public var isTeachModeEnabled: Bool
    public var isCompareModeEnabled: Bool
    public var hasLassoSelection: Bool

    public init(
        hasPendingApproval: Bool = false,
        pendingApprovalRequiresConfirmation: Bool = false,
        isTeachModeEnabled: Bool = false,
        isCompareModeEnabled: Bool = false,
        hasLassoSelection: Bool = false
    ) {
        self.hasPendingApproval = hasPendingApproval
        self.pendingApprovalRequiresConfirmation = pendingApprovalRequiresConfirmation
        self.isTeachModeEnabled = isTeachModeEnabled
        self.isCompareModeEnabled = isCompareModeEnabled
        self.hasLassoSelection = hasLassoSelection
    }
}

/// Pure, zero-latency bilingual (English + German) voice intent router.
public enum VoiceIntentRouter {
    private static let wakeAndPolitePrefixes: [String] = [
        "hey bib", "hi bib", "ok bib", "okay bib", "bib",
        "hey plov", "plov",
        "could you please", "can you please", "would you please",
        "could you", "can you", "would you", "will you",
        "go ahead and", "please", "just",
        "könntest du bitte", "koenntest du bitte", "kannst du bitte", "würdest du bitte", "wuerdest du bitte",
        "könntest du", "koenntest du", "kannst du", "würdest du", "wuerdest du",
        "bitte", "mal", "einfach"
    ]

    private static let germanModalTriggers: [String] = [
        "kannst du", "könntest du", "koenntest du", "würdest du", "wuerdest du", "bitte"
    ]

    private static let declinePhrases: Set<String> = [
        "no", "nah", "nope", "cancel", "stop", "abort", "never mind", "nevermind",
        "leave it", "leave it alone", "don't", "do not", "don't do it", "skip", "dismiss",
        "nein", "nee", "abbrechen", "stopp", "lass es", "lass das", "nicht", "nicht machen"
    ]

    private static let approvePhrases: Set<String> = [
        "yes", "yeah", "yep", "yup", "sure", "do it", "go ahead", "confirm", "approve",
        "approved", "click it", "press it", "run it", "execute", "proceed", "ok", "okay",
        "yes do it", "yes, do it", "yeah do it", "yeah, do it", "ok do it", "ok, do it",
        "okay do it", "okay, do it", "yes go ahead", "yes, go ahead", "okay go ahead",
        "ja", "klar", "mach es", "machs", "mach das", "los", "bestätigen", "bestaetigen",
        "bestätige", "bestaetige", "ausführen", "ausfuehren", "tu es",
        "ja mach es", "ja, mach es", "ja bitte", "ja, bitte", "okay mach es", "ok mach es"
    ]

    private static let teachPrefixes: [String] = [
        "how do i ", "how can i ", "how to ",
        "show me how ", "walk me through ", "guide me ", "teach me ", "step by step ",
        "wie kann ich ", "wie mache ich ", "wie geht ", "zeig mir wie ", "zeige mir wie ",
        "schritt für schritt ", "schritt fuer schritt "
    ]

    private static let memorySubstrings: [String] = [
        "what did i do", "what have i done", "action history", "my history",
        "show stats", "usage stats", "how many actions",
        "was habe ich heute", "was hab ich heute", "aktionsverlauf", "was habe ich gemacht"
    ]

    /// Direct pointing/highlighting intents that always target an on-screen control.
    private static let directPointPrefixes: [String] = [
        "point to ", "point at ", "highlight ", "show me where ", "locate ",
        "zeig auf ", "zeige auf ", "zeig mir wo ", "zeige mir wo ", "markiere ", "markier "
    ]

    /// "Where is..." / "Wo ist..." queries only route to desktop AX when paired with a UI or deictic cue
    /// so geography questions like "Where is Paris?" stay on fast voice chat.
    private static let whereIsPrefixes: [String] = [
        "where is ", "where's ", "where are ", "find the ", "wo ist ", "wo sind ", "finde "
    ]

    private static let uiLocationCues: Set<String> = [
        "the", "my", "this", "that", "here", "screen", "window", "app",
        "button", "icon", "menu", "tab", "tabs", "bar", "sidebar", "toolbar", "field",
        "input", "box", "search", "settings", "preferences", "downloads", "inbox",
        "send", "export", "share", "save", "close", "compose", "reply", "delete",
        "trash", "toggle", "switch", "slider", "link", "checkbox", "dropdown", "panel",
        "der", "die", "das", "den", "dem", "mein", "meine", "meinen", "hier", "bildschirm",
        "knopf", "taste", "menü", "menue", "leiste", "feld", "einstellungen", "suche",
        "senden", "speichern", "exportieren", "teilen", "schließen", "schliessen", "ordner"
    ]

    /// Multi-word imperative action prefixes (checked before single-word verbs).
    private static let multiWordActionPrefixes: [String] = [
        "switch to ", "go to ", "go back", "go forward", "new tab", "close tab",
        "search for ", "empty trash", "next track", "previous track",
        "volume up", "volume down", "turn up", "turn down", "zoom in", "zoom out",
        "wechsle zu ", "geh zu ", "gehe zu ", "neuer tab", "tab schließen", "tab schliessen",
        "suche nach ", "füge ein", "fuege ein", "papierkorb leeren"
    ]

    /// Single-word imperative verbs starting a Mac desktop command.
    private static let imperativeFirstWords: Set<String> = [
        "click", "press", "tap", "hit", "open", "close", "quit", "focus",
        "scroll", "type", "enter", "write", "fill", "select", "choose",
        "toggle", "mute", "unmute", "save", "copy", "paste", "undo", "redo",
        "refresh", "reload", "minimize", "maximize", "delete", "remove", "erase",
        "play", "pause", "submit", "send", "export", "print", "lock",
        "klick", "klicke", "drück", "drueck", "drücke", "druecke", "tipp", "tippe",
        "öffne", "oeffne", "schließ", "schliess", "schließe", "schliesse", "beende",
        "scrolle", "schreib", "schreibe", "wähl", "waehl", "wähle", "waehle",
        "speicher", "speichere", "kopier", "kopiere", "aktualisier", "aktualisiere",
        "lösch", "loesch", "lösche", "loesche", "entfern", "entferne", "sende", "drucke"
    ]

    /// German clause-final infinitives used after modal prefixes ("Kannst du Downloads öffnen?").
    private static let germanFinalActionVerbs: Set<String> = [
        "klicken", "anklicken", "drücken", "druecken", "öffnen", "oeffnen",
        "schließen", "schliessen", "scrollen", "tippen", "eingeben", "auswählen", "auswaehlen",
        "speichern", "kopieren", "einfügen", "einfuegen", "aktualisieren", "löschen", "loeschen",
        "entfernen", "markieren", "senden", "abschicken", "exportieren", "drucken", "wechseln",
        "beenden", "minimieren", "maximieren", "stummschalten"
    ]

    public static func route(
        transcript: String,
        context: VoiceRoutingContext = VoiceRoutingContext()
    ) -> VoiceRoute {
        let rawNormalized = normalizeBase(transcript)
        guard !rawNormalized.isEmpty else { return .streamingVoiceChat }

        let (cleaned, hadGermanModal) = stripLeadingPrefixes(rawNormalized)
        guard !cleaned.isEmpty else { return .streamingVoiceChat }

        // 1. Hands-free approval / decline when an approval card is waiting.
        // Safety rule: voice can ALWAYS decline any approval, and can approve safe actions,
        // but destructive / 2FA actions (`pendingApprovalRequiresConfirmation == true`) stay
        // visually gated so casual speech can never trigger a destructive action.
        if context.hasPendingApproval {
            if declinePhrases.contains(cleaned) || declinePhrases.contains(rawNormalized) {
                return .declinePending
            }
            if !context.pendingApprovalRequiresConfirmation,
               approvePhrases.contains(cleaned) || approvePhrases.contains(rawNormalized) {
                return .approvePending
            }
        }

        // 2. Multi-step visual Teach Mode.
        if context.isTeachModeEnabled || matchesTeachIntent(cleaned) || matchesTeachIntent(rawNormalized) {
            return .teachCommand
        }

        // 3. Compare Mode routes all spoken prompts through `/api/command` so Base vs Bib races live.
        if context.isCompareModeEnabled {
            return .desktopCommand
        }

        // 4. Local ClickHouse chDB memory queries.
        if memorySubstrings.contains(where: { cleaned.contains($0) || rawNormalized.contains($0) }) {
            return .desktopCommand
        }

        // 5. Direct screen pointing / highlighting.
        if directPointPrefixes.contains(where: { cleaned.hasPrefix($0) }) {
            return .desktopCommand
        }

        // 6. "Where is <UI control>?" queries with UI/deictic cues.
        if matchesUILocationQuery(cleaned) {
            return .desktopCommand
        }

        // 7. Imperative Mac app control verbs (EN & DE).
        if matchesImperativeAction(cleaned, hadGermanModal: hadGermanModal) {
            return .desktopCommand
        }

        return .streamingVoiceChat
    }

    // MARK: - Helpers

    private static func normalizeBase(_ raw: String) -> String {
        let lower = raw
            .replacingOccurrences(of: "’", with: "'")
            .replacingOccurrences(of: "‘", with: "'")
            .lowercased()
            .trimmingCharacters(in: .whitespacesAndNewlines)
        let strippedPunct = lower.trimmingCharacters(in: CharacterSet(charactersIn: ".!?,;:"))
        let collapsed = strippedPunct
            .split(whereSeparator: { $0.isWhitespace })
            .joined(separator: " ")
        return collapsed
    }

    private static func stripLeadingPrefixes(_ text: String) -> (cleaned: String, hadGermanModal: Bool) {
        var current = text
        var hadGermanModal = false
        for _ in 0..<4 {
            var matched = false
            for prefix in wakeAndPolitePrefixes {
                if current.hasPrefix(prefix + " ") || current.hasPrefix(prefix + ",") {
                    if germanModalTriggers.contains(where: { prefix.hasPrefix($0) }) {
                        hadGermanModal = true
                    }
                    let remainder = String(current.dropFirst(prefix.count + 1))
                        .trimmingCharacters(in: CharacterSet(charactersIn: ",;: ").union(.whitespaces))
                    if !remainder.isEmpty {
                        current = remainder
                        matched = true
                        break
                    }
                }
            }
            if !matched { break }
        }
        return (current, hadGermanModal)
    }

    private static func matchesTeachIntent(_ text: String) -> Bool {
        teachPrefixes.contains { text.hasPrefix($0) }
    }

    private static func matchesUILocationQuery(_ text: String) -> Bool {
        for prefix in whereIsPrefixes where text.hasPrefix(prefix) {
            let rest = String(text.dropFirst(prefix.count))
            let tokens = rest
                .split { !$0.isLetter && !$0.isNumber }
                .map(String.init)
            if tokens.contains(where: { uiLocationCues.contains($0) }) {
                return true
            }
            // "find the ..." already implies a UI lookup when prefix was "find the ".
            if prefix == "find the " && !tokens.isEmpty {
                return true
            }
        }
        return false
    }

    private static func matchesImperativeAction(_ text: String, hadGermanModal: Bool) -> Bool {
        for phrase in multiWordActionPrefixes {
            if text == phrase.trimmingCharacters(in: .whitespaces) || text.hasPrefix(phrase) {
                return true
            }
        }

        let words = text.split(separator: " ").map(String.init)
        guard let first = words.first else { return false }
        let cleanFirst = first.trimmingCharacters(in: CharacterSet.alphanumerics.inverted)
        if imperativeFirstWords.contains(cleanFirst) {
            return true
        }

        if hadGermanModal, let last = words.last {
            let cleanLast = last.trimmingCharacters(in: CharacterSet.alphanumerics.inverted)
            if germanFinalActionVerbs.contains(cleanLast) {
                return true
            }
        }

        return false
    }
}
