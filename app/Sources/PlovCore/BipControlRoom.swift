import Foundation

// Pure logic behind the native control room (the window that replaced the browser "Full HUD").
// Everything here is UI-free so it stays testable: phase resolution, local stats parsing and
// formatting, the safety-hold code, the conversation log, and compare verdict math.

// MARK: - Phase

/// What BIP is doing right now, as one word for the control room's header and layout.
/// Mirrors `buddy-ui/src/bip/mood.ts` so the web and native rooms agree.
public enum BipRoomPhase: String, Sendable, Equatable, CaseIterable {
    case idle
    case listening
    case thinking
    case speaking
    case approval
    case danger
    case done
    case error
    case sleep

    /// Priority: a safety hold beats everything, then the user's turn, then BIP's work.
    public static func resolve(
        hasSafetyHold: Bool,
        hasPendingApproval: Bool,
        beamMode: BeamMode,
        isError: Bool,
        isListening: Bool,
        isWorking: Bool,
        isSpeaking: Bool,
        isPaused: Bool
    ) -> BipRoomPhase {
        if hasSafetyHold { return .danger }
        if beamMode == .alert { return isError ? .error : .danger }
        if hasPendingApproval { return .approval }
        if isListening { return .listening }
        if isWorking { return .thinking }
        if isSpeaking { return .speaking }
        if isError { return .error }
        if isPaused { return .sleep }
        if beamMode == .done { return .done }
        return .idle
    }

    /// Short human status for the header.
    public var label: String {
        switch self {
        case .idle: "Ready"
        case .listening: "Listening"
        case .thinking: "Thinking"
        case .speaking: "Speaking"
        case .approval: "Waiting for you"
        case .danger: "On hold"
        case .done: "Done"
        case .error: "Something broke"
        case .sleep: "Napping"
        }
    }
}

// MARK: - Model names

public enum BipModelName {
    /// Strips paths, `.gguf` and quantisation suffixes so a model reads as a name, not a filename.
    public static func display(_ raw: String?) -> String {
        guard let raw else { return "" }
        var name = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        if let slash = name.lastIndex(of: "/") {
            name = String(name[name.index(after: slash)...])
        }
        let lower = name.lowercased()
        if lower.contains("distil") {
            if lower.contains("2b") { return "BIP 2B · Distil" }
            if lower.contains("8b") { return "BIP 8B · Distil" }
            if lower.contains("4b") { return "BIP 4B · Distil" }
            if lower.contains("0.8b") { return "BIP 0.8B · Distil" }
        }
        if name.lowercased().hasSuffix(".gguf") {
            name = String(name.dropLast(5))
        }
        let suffixPattern = #"-(?:IQ\d+_[A-Za-z0-9_]+|Q\d+_[A-Za-z0-9_]+|Q\d+_\d+|BF16|F16|FP16)$"#
        if let range = name.range(of: suffixPattern, options: [.regularExpression, .caseInsensitive]) {
            name.removeSubrange(range)
        }
        for tail in [" · Metal", " (Local Metal)"] where name.hasSuffix(tail) {
            name = String(name.dropLast(tail.count))
        }
        if let range = name.range(of: #"^bib(?=[\s\-]|$)"#, options: [.regularExpression, .caseInsensitive]) {
            name.replaceSubrange(range, with: "BIP")
        }
        let trimmed = name.trimmingCharacters(in: .whitespaces)
        return trimmed.isEmpty ? raw : trimmed
    }
}

// MARK: - Local stats ("On this Mac")

public struct BipAppUsage: Sendable, Equatable, Identifiable {
    public var appName: String
    public var actions: Int
    public var sharePct: Double
    public var topAction: String

    public var id: String { appName }

    public init(appName: String, actions: Int, sharePct: Double, topAction: String) {
        self.appName = appName
        self.actions = actions
        self.sharePct = sharePct
        self.topAction = topAction
    }
}

public struct BipRecentAction: Sendable, Equatable, Identifiable {
    public var timestamp: String
    public var appName: String
    public var prompt: String
    public var action: String
    public var totalMs: Int
    public var online: Bool

    public var id: String { "\(timestamp)|\(prompt)|\(action)" }

    public init(timestamp: String, appName: String, prompt: String, action: String, totalMs: Int, online: Bool) {
        self.timestamp = timestamp
        self.appName = appName
        self.prompt = prompt
        self.action = action
        self.totalMs = totalMs
        self.online = online
    }
}

/// Local chDB telemetry (`GET /api/stats`), or an estimate from this window while the engine is off.
public struct BipLocalStats: Sendable, Equatable {
    public static let cloudBaselineMs = 3000

    public var p50Ms: Int
    public var cloudMs: Int
    public var speedupX: Double
    public var cloudBytes: Int
    public var blockedHighRisk: Int
    public var totalRuns: Int
    public var actionsToday: Int
    public var secondsSavedToday: Int
    public var savedSummary: String
    public var onlineActions: Int
    public var offlineActions: Int
    public var topApps: [BipAppUsage]
    public var recentActions: [BipRecentAction]
    public var engineLabel: String
    public var isLive: Bool

    public init(
        p50Ms: Int = 0,
        cloudMs: Int = BipLocalStats.cloudBaselineMs,
        speedupX: Double = 0,
        cloudBytes: Int = 0,
        blockedHighRisk: Int = 0,
        totalRuns: Int = 0,
        actionsToday: Int = 0,
        secondsSavedToday: Int = 0,
        savedSummary: String = BipLocalStats.savedSummary(actionsToday: 0, secondsSaved: 0),
        onlineActions: Int = 0,
        offlineActions: Int = 0,
        topApps: [BipAppUsage] = [],
        recentActions: [BipRecentAction] = [],
        engineLabel: String = "chDB",
        isLive: Bool = false
    ) {
        self.p50Ms = p50Ms
        self.cloudMs = cloudMs
        self.speedupX = speedupX
        self.cloudBytes = cloudBytes
        self.blockedHighRisk = blockedHighRisk
        self.totalRuns = totalRuns
        self.actionsToday = actionsToday
        self.secondsSavedToday = secondsSavedToday
        self.savedSummary = savedSummary
        self.onlineActions = onlineActions
        self.offlineActions = offlineActions
        self.topApps = topApps
        self.recentActions = recentActions
        self.engineLabel = engineLabel
        self.isLive = isLive
    }

    /// Nothing measured yet (engine off, nothing asked in this window).
    public static let empty = BipLocalStats()

    /// "BIP saved you 1.5 min today", same wording as the engine.
    public static func savedSummary(actionsToday: Int, secondsSaved: Int) -> String {
        if actionsToday <= 0 || secondsSaved <= 0 { return "Ready to save you time today" }
        if secondsSaved < 60 { return "BIP saved you ~\(secondsSaved)s today" }
        let minutes = (Double(secondsSaved) / 60 * 10).rounded() / 10
        if minutes == minutes.rounded() {
            return "BIP saved you \(Int(minutes)) min today"
        }
        return "BIP saved you \(String(format: "%.1f", minutes)) min today"
    }

    /// Estimate from latencies measured in this window, used while the engine is off.
    /// Honest by construction: zero runs means zero everywhere, never invented apps.
    public static func estimate(samplesMs: [Int], blockedHighRisk: Int) -> BipLocalStats {
        let valid = samplesMs.filter { $0 > 0 }
        let p50 = median(valid)
        let seconds = valid.count * 18
        return BipLocalStats(
            p50Ms: p50,
            speedupX: p50 > 0 ? (Double(cloudBaselineMs) / Double(p50) * 10).rounded() / 10 : 0,
            blockedHighRisk: blockedHighRisk,
            totalRuns: valid.count,
            actionsToday: valid.count,
            secondsSavedToday: seconds,
            savedSummary: savedSummary(actionsToday: valid.count, secondsSaved: seconds),
            offlineActions: valid.count,
            engineLabel: "this window",
            isLive: false
        )
    }

    public static func median(_ values: [Int]) -> Int {
        guard !values.isEmpty else { return 0 }
        let sorted = values.sorted()
        let mid = sorted.count / 2
        if sorted.count.isMultiple(of: 2) {
            return Int((Double(sorted[mid - 1] + sorted[mid]) / 2).rounded())
        }
        return sorted[mid]
    }

    /// Tolerant parse of `/api/stats` (chDB or SQLite backend, flat or nested under `stats`).
    public static func parse(_ raw: [String: Any]) -> BipLocalStats {
        let source = (raw["stats"] as? [String: Any]) ?? raw
        let total = max(0, Int(number(source, ["total_actions", "total_commands", "total_events", "queries", "total_runs", "count"]) ?? 0))
        let p50 = total > 0 ? max(1, Int((number(source, ["p50_ms", "chdb_p50_ms", "local_p50_ms", "latency_p50_ms", "p50"]) ?? 0).rounded())) : 0
        let cloud = max(500, Int((number(source, ["cloud_ms", "cloud_baseline_ms", "cloud_p50_ms"]) ?? Double(cloudBaselineMs)).rounded()))
        let speedRaw = number(source, ["speedup_x", "speedup"]) ?? (p50 > 0 ? Double(cloud) / Double(p50) : 0)
        let today = max(0, Int(number(source, ["actions_today", "actionsToday"]) ?? Double(total)))
        let seconds = max(0, Int((number(source, ["seconds_saved_today", "secondsSavedToday"]) ?? Double(today * 16)).rounded()))
        let online = max(0, Int(number(source, ["online_actions", "onlineActions"]) ?? 0))
        let offline = max(0, Int(number(source, ["offline_actions", "offlineActions"]) ?? Double(max(0, total - online))))
        let summaryRaw = (source["saved_summary"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let engine = (source["engine"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""

        return BipLocalStats(
            p50Ms: p50,
            cloudMs: cloud,
            speedupX: (speedRaw * 10).rounded() / 10,
            cloudBytes: max(0, Int(number(source, ["bytes_sent_cloud", "total_bytes_sent_cloud", "cloud_bytes", "bytes_cloud", "external_bytes"]) ?? 0)),
            blockedHighRisk: max(0, Int(number(source, ["blocked_high_risk", "blocked_count", "high_risk_blocked", "safety_blocks"]) ?? 0)),
            totalRuns: total,
            actionsToday: today,
            secondsSavedToday: seconds,
            savedSummary: summaryRaw.isEmpty ? savedSummary(actionsToday: today, secondsSaved: seconds) : summaryRaw.replacingOccurrences(of: "Bib", with: "BIP"),
            onlineActions: online,
            offlineActions: offline,
            topApps: parseApps(source["top_apps"] ?? source["topApps"]),
            recentActions: parseRecent(source["recent_actions"] ?? source["recentActions"]),
            engineLabel: engine.isEmpty ? "chDB" : engine,
            isLive: true
        )
    }

    private static func number(_ object: [String: Any], _ keys: [String]) -> Double? {
        for key in keys {
            switch object[key] {
            case let value as Double where value.isFinite: return value
            case let value as Int: return Double(value)
            case let value as NSNumber: return value.doubleValue
            case let value as String: if let parsed = Double(value) { return parsed }
            default: continue
            }
        }
        return nil
    }

    private static func parseApps(_ raw: Any?) -> [BipAppUsage] {
        guard let items = raw as? [[String: Any]] else { return [] }
        return items.compactMap { item in
            let name = String(describing: item["app_name"] ?? item["appName"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            guard !name.isEmpty, name != "<null>" else { return nil }
            return BipAppUsage(
                appName: name,
                actions: max(0, Int((number(item, ["actions", "count"]) ?? 0).rounded())),
                sharePct: ((number(item, ["share_pct", "sharePct"]) ?? 0) * 10).rounded() / 10,
                topAction: (item["top_action"] as? String) ?? (item["topAction"] as? String) ?? "point"
            )
        }
    }

    private static func parseRecent(_ raw: Any?) -> [BipRecentAction] {
        guard let items = raw as? [[String: Any]] else { return [] }
        return items.map { item in
            let bytes = max(0, Int(number(item, ["bytes_sent_cloud", "bytesSentCloud"]) ?? 0))
            let onlineFlag = (item["online"] as? Bool) ?? false
            return BipRecentAction(
                timestamp: (item["ts"] as? String) ?? "",
                appName: (item["app_name"] as? String) ?? (item["appName"] as? String) ?? "Mac",
                prompt: (item["prompt"] as? String) ?? "",
                action: (item["action"] as? String) ?? "point",
                totalMs: Int((number(item, ["total_ms", "totalMs"]) ?? 0).rounded()),
                online: onlineFlag || bytes > 0
            )
        }
    }

    // MARK: Formatting

    /// "0 bytes", "812 bytes", "4.2 KB", "1.3 MB".
    public static func formatBytes(_ bytes: Int) -> String {
        if bytes <= 0 { return "0 bytes" }
        if bytes < 1024 { return "\(bytes.formatted(.number.grouping(.automatic).locale(Locale(identifier: "en_US")))) bytes" }
        if bytes < 1024 * 1024 { return String(format: "%.1f KB", Double(bytes) / 1024) }
        return String(format: "%.1f MB", Double(bytes) / (1024 * 1024))
    }

    /// Width of BIP's latency bar relative to the cloud bar (0.025...1).
    public var localBarFraction: Double {
        guard p50Ms > 0 else { return 0.025 }
        return min(1, max(0.025, Double(p50Ms) / Double(max(1, cloudMs))))
    }

    /// "13.4×", or an en dash before anything was measured.
    public var speedupLabel: String {
        speedupX > 0 ? String(format: "%.1f×", speedupX) : "–"
    }

    /// "1,240 ms" for the cloud bar, "224 ms" for BIP's, "–" before any run.
    public static func millisecondsLabel(_ value: Int) -> String {
        guard value > 0 else { return "–" }
        return "\(value.formatted(.number.grouping(.automatic).locale(Locale(identifier: "en_US")))) ms"
    }
}

// MARK: - Safety hold code

/// The 6-digit code that releases a safety hold (Vonage Verify, or the preview gate offline).
public enum BipSafetyCode {
    public static let length = 6
    /// Offline preview code, the same one the web control room accepts.
    public static let previewCode = "281126"

    /// Keeps digits only, at most six.
    public static func sanitize(_ raw: String) -> String {
        String(raw.filter(\.isNumber).prefix(length))
    }

    /// Applies one keypad press ("0"..."9" or "del") to the current code.
    public static func press(_ key: String, on code: String) -> String {
        if key == "del" { return String(code.dropLast()) }
        return sanitize(code + key)
    }

    /// "281 126" for reading, anything else unchanged.
    public static func grouped(_ code: String) -> String {
        guard code.count == length else { return code }
        return "\(code.prefix(3)) \(code.suffix(3))"
    }

    public static func isComplete(_ code: String) -> Bool {
        code.count == length && code.allSatisfy(\.isNumber)
    }

    /// Offline check: the preview code, or a sandbox hint the engine handed out.
    public static func matchesPreview(_ code: String, hint: String?) -> Bool {
        let candidate = sanitize(code)
        guard isComplete(candidate) else { return false }
        if let hint, !hint.isEmpty, candidate == sanitize(hint) { return true }
        return candidate == previewCode
    }

    /// Reads the code the engine exposes in sandbox mode, whatever the key is called.
    public static func sandboxHint(from response: [String: Any]) -> String? {
        for key in ["sandbox_hint", "demo_code", "mock_code", "code"] {
            if let value = response[key] as? String, isComplete(sanitize(value)) {
                return sanitize(value)
            }
            if let value = response[key] as? Int {
                let text = String(value)
                if isComplete(text) { return text }
            }
        }
        return nil
    }
}

// MARK: - Approval copy

public enum BipApprovalCopy {
    /// "Press “Export PDF”?" or "Approve this step?".
    public static func title(targetLabel: String) -> String {
        let target = targetLabel.trimmingCharacters(in: .whitespacesAndNewlines)
        return target.isEmpty ? "Approve this step?" : "Press “\(target)”?"
    }

    public static func verb(for action: String) -> String {
        let lower = action.lowercased()
        if lower.contains("type") || lower.contains("fill") { return "type into" }
        if lower.contains("open") { return "open" }
        if lower.contains("scroll") { return "scroll" }
        if lower.contains("plan") { return "run" }
        return "press"
    }

    /// "Preview. BIP wants to press it for you. I found Export PDF in the File menu."
    public static func subtitle(appName: String, action: String, targetLabel: String, speech: String) -> String {
        let app = appName.trimmingCharacters(in: .whitespacesAndNewlines)
        let appPart = (app.isEmpty || app == "Active App") ? "" : "\(app). "
        let pronoun = targetLabel.trimmingCharacters(in: .whitespaces).isEmpty ? "this" : "it"
        let cleanSpeech = speech.trimmingCharacters(in: .whitespacesAndNewlines)
        let speechPart = (cleanSpeech.isEmpty || cleanSpeech == "Ready to act.") ? "" : " \(cleanSpeech)"
        return "\(appPart)BIP wants to \(verb(for: action)) \(pronoun) for you.\(speechPart)"
    }
}

// MARK: - Compare

public enum BipCompareMath {
    /// "1.9" when BIP was more than 10% faster than Base, otherwise nil.
    public static func fasterFactor(baseMs: Int, bipMs: Int) -> String? {
        guard bipMs > 0, Double(baseMs) > Double(bipMs) * 1.1 else { return nil }
        return String(format: "%.1f", Double(baseMs) / Double(bipMs))
    }

    /// Flips one side's verdict locally (engine offline) and keeps the scoreboard consistent.
    public static func overriding(
        _ comparison: CompareResult,
        scoreboard: CompareScoreboard,
        side: String,
        correct: Bool
    ) -> (CompareResult, CompareScoreboard) {
        var result = comparison
        var board = scoreboard
        let isBase = side == "base"
        let previous = isBase ? result.base.correct : result.bib.correct
        guard previous != correct else { return (comparison, scoreboard) }
        let delta = correct ? 1 : -1
        if isBase {
            result.base.correct = correct
            result.base.verdictSource = "user_override"
            board.baseCorrect = max(0, board.baseCorrect + delta)
            board.baseIncorrect = max(0, board.baseIncorrect - delta)
        } else {
            result.bib.correct = correct
            result.bib.verdictSource = "user_override"
            board.bibCorrect = max(0, board.bibCorrect + delta)
            board.bibIncorrect = max(0, board.bibIncorrect - delta)
        }
        if board.rounds > 0 {
            board.baseAccuracyPct = Double(board.baseCorrect) / Double(board.rounds) * 100
            board.bibAccuracyPct = Double(board.bibCorrect) / Double(board.rounds) * 100
        }
        return (result, board)
    }
}

// MARK: - Conversation log

/// One line of the control room's conversation log.
public struct BipRoomTurn: Sendable, Equatable, Identifiable {
    public enum Speaker: String, Sendable, Equatable {
        case you
        case bip
    }

    public var id: UUID
    public var speaker: Speaker
    public var text: String
    public var isError: Bool

    public init(id: UUID = UUID(), speaker: Speaker, text: String, isError: Bool = false) {
        self.id = id
        self.speaker = speaker
        self.text = text
        self.isError = isError
    }
}

/// The control room keeps its own log so the thread survives the glass panel closing (which
/// resets the panel's session). Turns are mirrored by id: a streaming answer updates in place.
public enum BipConversationLog {
    public static let maxTurns = 40

    public static func merge(_ log: [BipRoomTurn], with turns: [BibPanelTurn]) -> [BipRoomTurn] {
        var result = log
        for turn in turns {
            let text = turn.text.trimmingCharacters(in: .whitespacesAndNewlines)
            let speaker: BipRoomTurn.Speaker = turn.role == .user ? .you : .bip
            if let index = result.firstIndex(where: { $0.id == turn.id }) {
                if text.isEmpty {
                    result.remove(at: index)
                } else {
                    result[index].text = text
                    result[index].isError = turn.isError
                }
                continue
            }
            guard !text.isEmpty else { continue }
            // Same words twice in a row (an engine echo) is one line, not two.
            if let last = result.last, last.speaker == speaker, last.text == text { continue }
            result.append(BipRoomTurn(id: turn.id, speaker: speaker, text: text, isError: turn.isError))
        }
        return Array(result.suffix(maxTurns))
    }

    /// Everything before the most recent question: the part that scrolls away under the stage.
    public static func earlier(_ log: [BipRoomTurn]) -> [BipRoomTurn] {
        guard let index = log.lastIndex(where: { $0.speaker == .you }) else { return log }
        return Array(log[..<index])
    }

    public static func latestQuestion(_ log: [BipRoomTurn]) -> BipRoomTurn? {
        log.last(where: { $0.speaker == .you })
    }
}

// MARK: - Try prompts & offline preview

public struct BipTryPrompt: Sendable, Equatable, Identifiable {
    public var id: String
    public var label: String
    public var prompt: String

    public init(id: String, label: String, prompt: String) {
        self.id = id
        self.label = label
        self.prompt = prompt
    }

    /// Same four as the web room: each one shows a different side of BIP.
    public static let all: [BipTryPrompt] = [
        BipTryPrompt(id: "figma", label: "Find the export button", prompt: "Highlight the Export PNG button in the inspector"),
        BipTryPrompt(id: "chess", label: "Best move on this board", prompt: "Analyze the board and point to the best fork on f7"),
        BipTryPrompt(id: "music", label: "Cue chords in Logic", prompt: "Cue a warm jazz chord progression in Logic"),
        BipTryPrompt(id: "safety", label: "Empty the Trash", prompt: "Delete old build artifacts and empty Trash")
    ]

    /// Reads back today's local chDB memory (matched by `engine/telemetry.py`).
    public static let memoryPrompt = "How much time did BIP save me today?"
}

public enum BipOfflinePreview {
    /// With the engine off, a destructive-sounding ask still shows the safety hold, so the 2FA
    /// gate can be tried end to end with the preview code. Nothing is ever executed.
    public static func isRisky(_ prompt: String) -> Bool {
        let lower = prompt.lowercased()
        let phrases = [
            "delete", "empty trash", "empty the trash", "erase", "wipe", "format disk",
            "remove all", "send money", "transfer", "pay ", "pay the", "rm -rf", "uninstall"
        ]
        return phrases.contains { lower.contains($0) }
    }

    public static func holdReason(for prompt: String) -> String {
        let lower = prompt.lowercased()
        if lower.contains("pay") || lower.contains("money") || lower.contains("transfer") {
            return "This moves money. BIP needs a code from your phone first."
        }
        return "This deletes things and can't be undone. BIP needs a code from your phone first."
    }

    public static let engineOffReply = "My engine is off, so I can't see your screen yet. Run ./start-sample.sh and ask again."
}

// MARK: - Research sources

/// One web source behind an Online Research answer (`search_sources` on the wire).
public struct BipResearchSource: Sendable, Equatable, Decodable, Identifiable {
    public var title: String
    public var url: String
    public var domain: String

    public var id: String { url }

    public init(title: String, url: String, domain: String) {
        self.title = title
        self.url = url
        self.domain = domain
    }

    private enum CodingKeys: String, CodingKey {
        case title, url, domain
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        url = (try? container.decodeIfPresent(String.self, forKey: .url)) ?? ""
        title = (try? container.decodeIfPresent(String.self, forKey: .title)) ?? ""
        let rawDomain = (try? container.decodeIfPresent(String.self, forKey: .domain)) ?? ""
        domain = rawDomain.isEmpty ? (URL(string: url)?.host ?? title) : rawDomain
    }

    /// Only http(s) links open; anything else stays plain text.
    public var safeURL: URL? {
        guard let parsed = URL(string: url), let scheme = parsed.scheme?.lowercased(),
              scheme == "https" || scheme == "http" else { return nil }
        return parsed
    }
}
