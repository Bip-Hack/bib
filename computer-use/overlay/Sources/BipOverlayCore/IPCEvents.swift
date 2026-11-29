import CoreGraphics
import Foundation

// MARK: - Geometry Primitives

/// Top-left origin rectangle matching macOS Accessibility / CGWindow / IPC_CONTRACT.md coordinates.
public struct RectPayload: Sendable, Equatable, Codable {
    public let x: Double
    public let y: Double
    public let w: Double
    public let h: Double

    public init(x: Double, y: Double, w: Double, h: Double) {
        self.x = x
        self.y = y
        self.w = w
        self.h = h
    }

    public var center: PointPayload {
        PointPayload(x: x + w / 2.0, y: y + h / 2.0)
    }

    public var cgRect: CGRect {
        CGRect(x: x, y: y, width: w, height: h)
    }

    public var isValid: Bool {
        x.isFinite && y.isFinite && w.isFinite && h.isFinite && w > 0 && h > 0
    }
}

/// Top-left origin 2D point matching macOS Accessibility / CGWindow / SwiftUI overlay coordinates.
public struct PointPayload: Sendable, Equatable, Codable {
    public let x: Double
    public let y: Double

    public init(x: Double, y: Double) {
        self.x = x
        self.y = y
    }

    public var cgPoint: CGPoint {
        CGPoint(x: x, y: y)
    }

    public var isValid: Bool {
        x.isFinite && y.isFinite
    }

    public func interpolated(to target: PointPayload, progress: Double) -> PointPayload {
        let clamped = min(max(progress, 0.0), 1.0)
        return PointPayload(
            x: x + (target.x - x) * clamped,
            y: y + (target.y - y) * clamped
        )
    }
}

// MARK: - Dynamic JSON Value

public enum JSONValue: Sendable, Equatable, Codable {
    case string(String)
    case int(Int)
    case double(Double)
    case bool(Bool)
    case array([JSONValue])
    case object([String: JSONValue])
    case null

    public init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if container.decodeNil() {
            self = .null
        } else if let boolVal = try? container.decode(Bool.self) {
            self = .bool(boolVal)
        } else if let intVal = try? container.decode(Int.self) {
            self = .int(intVal)
        } else if let doubleVal = try? container.decode(Double.self) {
            self = .double(doubleVal)
        } else if let stringVal = try? container.decode(String.self) {
            self = .string(stringVal)
        } else if let arrayVal = try? container.decode([JSONValue].self) {
            self = .array(arrayVal)
        } else if let objectVal = try? container.decode([String: JSONValue].self) {
            self = .object(objectVal)
        } else {
            throw DecodingError.typeMismatch(
                JSONValue.self,
                DecodingError.Context(
                    codingPath: decoder.codingPath,
                    debugDescription: "Unsupported JSON value"
                )
            )
        }
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        switch self {
        case let .string(value): try container.encode(value)
        case let .int(value): try container.encode(value)
        case let .double(value): try container.encode(value)
        case let .bool(value): try container.encode(value)
        case let .array(value): try container.encode(value)
        case let .object(value): try container.encode(value)
        case .null: try container.encodeNil()
        }
    }

    public var stringValue: String? {
        switch self {
        case let .string(value): return value
        case let .int(value): return String(value)
        case let .double(value):
            return value.rounded() == value ? String(Int(value)) : String(value)
        case let .bool(value): return value ? "true" : "false"
        default: return nil
        }
    }

    public var intValue: Int? {
        switch self {
        case let .int(value): return value
        case let .double(value): return Int(value.rounded())
        case let .string(value): return Int(value)
        default: return nil
        }
    }

    public var doubleValue: Double? {
        switch self {
        case let .double(value): return value
        case let .int(value): return Double(value)
        case let .string(value): return Double(value)
        default: return nil
        }
    }

    public var boolValue: Bool? {
        switch self {
        case let .bool(value): return value
        case let .string(value):
            switch value.lowercased() {
            case "true", "on", "yes", "1", "enabled": return true
            case "false", "off", "no", "0", "disabled": return false
            default: return nil
            }
        case let .int(value): return value != 0
        default: return nil
        }
    }

    public var arrayValue: [JSONValue]? {
        if case let .array(values) = self { return values }
        return nil
    }
}

// MARK: - Enums

public enum AgentState: String, Sendable, Equatable, Codable, CaseIterable {
    case idle
    case wakeArmed = "wake_armed"
    case listening
    case prefilling
    case thinking
    case acting
    case speaking
    case confirm
    case error

    public var displayLabel: String {
        switch self {
        case .idle: return "idle"
        case .wakeArmed: return "wake armed"
        case .listening: return "listening"
        case .prefilling: return "prefilling"
        case .thinking: return "thinking"
        case .acting: return "acting"
        case .speaking: return "speaking"
        case .confirm: return "confirm"
        case .error: return "error"
        }
    }
}

public enum VisualMode: Sendable, Equatable, Codable {
    case click
    case type
    case scroll
    case snap
    case badge
    case geminiClick
    case geminiDrag
    case custom(String)

    public init(rawValue: String) {
        switch rawValue.lowercased() {
        case "click": self = .click
        case "type": self = .type
        case "scroll": self = .scroll
        case "snap": self = .snap
        case "badge": self = .badge
        case "gemini_click": self = .geminiClick
        case "gemini_drag": self = .geminiDrag
        default: self = .custom(rawValue)
        }
    }

    public var rawValue: String {
        switch self {
        case .click: return "click"
        case .type: return "type"
        case .scroll: return "scroll"
        case .snap: return "snap"
        case .badge: return "badge"
        case .geminiClick: return "gemini_click"
        case .geminiDrag: return "gemini_drag"
        case let .custom(value): return value
        }
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        let raw = try container.decode(String.self)
        self.init(rawValue: raw)
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        try container.encode(rawValue)
    }
}

public enum ScrollDirection: String, Sendable, Equatable, Codable, CaseIterable {
    case up
    case down
    case left
    case right

    public init(fromString raw: String?) {
        switch raw?.lowercased().trimmingCharacters(in: .whitespacesAndNewlines) {
        case "up", "u": self = .up
        case "left", "l": self = .left
        case "right", "r": self = .right
        default: self = .down
        }
    }

    public var arrowGlyph: String {
        switch self {
        case .up: return "↑"
        case .down: return "↓"
        case .left: return "←"
        case .right: return "→"
        }
    }

    public var symbolName: String {
        switch self {
        case .up: return "chevron.up"
        case .down: return "chevron.down"
        case .left: return "chevron.left"
        case .right: return "chevron.right"
        }
    }
}

// MARK: - Core -> UI IPC Event Payloads

/// Decodes an integer field cleanly even when Python emits a JSON float (e.g. `28.42` ms).
private func decodeFlexInt<K: CodingKey>(
    from container: KeyedDecodingContainer<K>,
    forKey key: K
) -> Int? {
    if let intVal = try? container.decodeIfPresent(Int.self, forKey: key) {
        return intVal
    }
    if let doubleVal = try? container.decodeIfPresent(Double.self, forKey: key), doubleVal.isFinite {
        return Int(doubleVal.rounded())
    }
    return nil
}

public struct StatusEvent: Sendable, Equatable, Codable {
    public let state: AgentState
    public let offline: Bool
    public let wakeWordEnabled: Bool
    public let audioRMS: Double

    /// Additive, optional: the exact line Bip speaks (shown verbatim in the mascot's speech bubble).
    public let say: String?

    /// Additive, optional: reflects whether Hands-Free Mode (`always_listen`) is currently active.
    public let alwaysListen: Bool?

    /// Additive, optional: the turn's outcome (`ok`, `denied`, `incomplete`...). `denied` = a guardrail blocked it.
    public let turnStatus: String?

    public init(
        state: AgentState,
        offline: Bool = true,
        wakeWordEnabled: Bool = true,
        audioRMS: Double = 0.0,
        say: String? = nil,
        alwaysListen: Bool? = nil,
        turnStatus: String? = nil
    ) {
        self.state = state
        self.offline = offline
        self.wakeWordEnabled = wakeWordEnabled
        self.audioRMS = audioRMS
        self.say = say
        self.alwaysListen = alwaysListen
        self.turnStatus = turnStatus
    }

    private enum CodingKeys: String, CodingKey {
        case state
        case offline
        case wakeWordEnabled = "wake_word_enabled"
        case audioRMS = "audio_rms"
        case say
        case alwaysListen = "always_listen"
        case turnStatus = "status"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let rawState = try container.decodeIfPresent(String.self, forKey: .state) ?? "idle"
        self.state = AgentState(rawValue: rawState) ?? .idle
        self.offline = try container.decodeIfPresent(Bool.self, forKey: .offline) ?? true
        self.wakeWordEnabled = try container.decodeIfPresent(Bool.self, forKey: .wakeWordEnabled) ?? true
        self.audioRMS = try container.decodeIfPresent(Double.self, forKey: .audioRMS) ?? 0.0
        self.say = try? container.decodeIfPresent(String.self, forKey: .say)
        self.alwaysListen = try? container.decodeIfPresent(Bool.self, forKey: .alwaysListen)
        self.turnStatus = try? container.decodeIfPresent(String.self, forKey: .turnStatus)
    }
}

public struct TranscriptEvent: Sendable, Equatable, Codable {
    public let turnId: String
    public let text: String
    public let isFinal: Bool
    public let sttMs: Int?

    public init(turnId: String, text: String, isFinal: Bool = true, sttMs: Int? = nil) {
        self.turnId = turnId
        self.text = text
        self.isFinal = isFinal
        self.sttMs = sttMs
    }

    private enum CodingKeys: String, CodingKey {
        case turnId = "turn_id"
        case text
        case isFinal = "is_final"
        case sttMs = "stt_ms"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        self.turnId = try container.decodeIfPresent(String.self, forKey: .turnId) ?? ""
        self.text = try container.decodeIfPresent(String.self, forKey: .text) ?? ""
        self.isFinal = try container.decodeIfPresent(Bool.self, forKey: .isFinal) ?? true
        self.sttMs = decodeFlexInt(from: container, forKey: .sttMs)
    }
}

public struct ToolEvent: Sendable, Equatable, Codable {
    public let turnId: String
    public let step: Int
    public let tool: String
    public let args: [String: JSONValue]
    public let targetRect: RectPayload?
    public let status: String
    public let ms: Int?
    public let detail: String?

    // Additive visual choreography fields
    public let badgeText: String?
    public let visualMode: VisualMode?
    public let dragFrom: PointPayload?
    public let dragTo: PointPayload?
    public let redactedPIIBoxes: Int?

    public init(
        turnId: String = "",
        step: Int = 1,
        tool: String,
        args: [String: JSONValue] = [:],
        targetRect: RectPayload? = nil,
        status: String = "running",
        ms: Int? = nil,
        detail: String? = nil,
        badgeText: String? = nil,
        visualMode: VisualMode? = nil,
        dragFrom: PointPayload? = nil,
        dragTo: PointPayload? = nil,
        redactedPIIBoxes: Int? = nil
    ) {
        self.turnId = turnId
        self.step = step
        self.tool = tool
        self.args = args
        self.targetRect = targetRect
        self.status = status
        self.ms = ms
        self.detail = detail
        self.badgeText = badgeText
        self.visualMode = visualMode
        self.dragFrom = dragFrom
        self.dragTo = dragTo
        self.redactedPIIBoxes = redactedPIIBoxes
    }

    private enum CodingKeys: String, CodingKey {
        case turnId = "turn_id"
        case step
        case tool
        case args
        case targetRect = "target_rect"
        case status
        case ms
        case detail
        case badgeText = "badge_text"
        case visualMode = "visual_mode"
        case dragFrom = "drag_from"
        case dragTo = "drag_to"
        case redactedPIIBoxes = "redacted_pii_boxes"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        self.turnId = try container.decodeIfPresent(String.self, forKey: .turnId) ?? ""
        self.step = decodeFlexInt(from: container, forKey: .step) ?? 1
        self.tool = try container.decode(String.self, forKey: .tool)
        self.args = try container.decodeIfPresent([String: JSONValue].self, forKey: .args) ?? [:]
        self.targetRect = try container.decodeIfPresent(RectPayload.self, forKey: .targetRect)
        self.status = try container.decodeIfPresent(String.self, forKey: .status) ?? "running"
        self.ms = decodeFlexInt(from: container, forKey: .ms)
        self.detail = try container.decodeIfPresent(String.self, forKey: .detail)
        self.badgeText = try container.decodeIfPresent(String.self, forKey: .badgeText)
        self.visualMode = try container.decodeIfPresent(VisualMode.self, forKey: .visualMode)
        self.dragFrom = try container.decodeIfPresent(PointPayload.self, forKey: .dragFrom)
        self.dragTo = try container.decodeIfPresent(PointPayload.self, forKey: .dragTo)
        self.redactedPIIBoxes = decodeFlexInt(from: container, forKey: .redactedPIIBoxes)
    }
}

public struct LatencyEvent: Sendable, Equatable, Codable {
    public let turnId: String
    public let model: String
    public let offline: Bool
    public let axMs: Int
    public let prefillHiddenMs: Int
    public let sttMs: Int
    public let llmMs: Int
    public let execMs: Int
    public let ttsTtfbMs: Int
    public let totalPostReleaseMs: Int
    public let redactedPIIBoxes: Int?
    public let bytesUploaded: Int?
    /// Additive, optional: the turn's outcome; `denied` = a guardrail blocked it.
    public let status: String?

    public init(
        turnId: String = "",
        model: String = "distil-qwen35-2b-q4",
        offline: Bool = true,
        axMs: Int = 0,
        prefillHiddenMs: Int = 0,
        sttMs: Int = 0,
        llmMs: Int = 0,
        execMs: Int = 0,
        ttsTtfbMs: Int = 0,
        totalPostReleaseMs: Int,
        redactedPIIBoxes: Int? = nil,
        bytesUploaded: Int? = nil,
        status: String? = nil
    ) {
        self.status = status
        self.turnId = turnId
        self.model = model
        self.offline = offline
        self.axMs = axMs
        self.prefillHiddenMs = prefillHiddenMs
        self.sttMs = sttMs
        self.llmMs = llmMs
        self.execMs = execMs
        self.ttsTtfbMs = ttsTtfbMs
        self.totalPostReleaseMs = totalPostReleaseMs
        self.redactedPIIBoxes = redactedPIIBoxes
        self.bytesUploaded = bytesUploaded
    }

    private enum CodingKeys: String, CodingKey {
        case turnId = "turn_id"
        case model
        case offline
        case axMs = "ax_ms"
        case prefillHiddenMs = "prefill_hidden_ms"
        case sttMs = "stt_ms"
        case llmMs = "llm_ms"
        case execMs = "exec_ms"
        case ttsTtfbMs = "tts_ttfb_ms"
        case totalPostReleaseMs = "total_post_release_ms"
        case redactedPIIBoxes = "redacted_pii_boxes"
        case bytesUploaded = "bytes_uploaded"
        case status
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        self.turnId = try container.decodeIfPresent(String.self, forKey: .turnId) ?? ""
        self.model = try container.decodeIfPresent(String.self, forKey: .model) ?? ""
        self.offline = try container.decodeIfPresent(Bool.self, forKey: .offline) ?? true
        self.axMs = decodeFlexInt(from: container, forKey: .axMs) ?? 0
        self.prefillHiddenMs = decodeFlexInt(from: container, forKey: .prefillHiddenMs) ?? 0
        self.sttMs = decodeFlexInt(from: container, forKey: .sttMs) ?? 0
        self.llmMs = decodeFlexInt(from: container, forKey: .llmMs) ?? 0
        self.execMs = decodeFlexInt(from: container, forKey: .execMs) ?? 0
        self.ttsTtfbMs = decodeFlexInt(from: container, forKey: .ttsTtfbMs) ?? 0
        self.totalPostReleaseMs = decodeFlexInt(from: container, forKey: .totalPostReleaseMs) ?? 0
        self.redactedPIIBoxes = decodeFlexInt(from: container, forKey: .redactedPIIBoxes)
        self.bytesUploaded = decodeFlexInt(from: container, forKey: .bytesUploaded)
        self.status = try? container.decodeIfPresent(String.self, forKey: .status)
    }
}

public struct ConfirmRequestEvent: Sendable, Equatable, Codable {
    public let actionId: String
    public let turnId: String
    public let risk: String
    public let tool: String
    public let targetRect: RectPayload?
    public let summary: String
    public let expiresMs: Int
    public let badgeText: String?

    public init(
        actionId: String,
        turnId: String = "",
        risk: String = "DESTRUCTIVE",
        tool: String = "click",
        targetRect: RectPayload? = nil,
        summary: String,
        expiresMs: Int = 15_000,
        badgeText: String? = nil
    ) {
        self.actionId = actionId
        self.turnId = turnId
        self.risk = risk
        self.tool = tool
        self.targetRect = targetRect
        self.summary = summary
        self.expiresMs = expiresMs
        self.badgeText = badgeText
    }

    private enum CodingKeys: String, CodingKey {
        case actionId = "action_id"
        case turnId = "turn_id"
        case risk
        case tool
        case targetRect = "target_rect"
        case summary
        case expiresMs = "expires_ms"
        case badgeText = "badge_text"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        self.actionId = try container.decodeIfPresent(String.self, forKey: .actionId) ?? ""
        self.turnId = try container.decodeIfPresent(String.self, forKey: .turnId) ?? ""
        self.risk = try container.decodeIfPresent(String.self, forKey: .risk) ?? "DESTRUCTIVE"
        self.tool = try container.decodeIfPresent(String.self, forKey: .tool) ?? "click"
        self.targetRect = try container.decodeIfPresent(RectPayload.self, forKey: .targetRect)
        self.summary = try container.decodeIfPresent(String.self, forKey: .summary) ?? "Confirm action"
        self.expiresMs = decodeFlexInt(from: container, forKey: .expiresMs) ?? 15_000
        self.badgeText = try container.decodeIfPresent(String.self, forKey: .badgeText)
    }
}

public struct SecurityAlertEvent: Sendable, Equatable, Codable {
    public let turnId: String
    public let rule: String
    public let summary: String
    public let blocked: Bool
    public let targetRect: RectPayload?
    public let expiresMs: Int?
    public let redactedPIIBoxes: Int?

    public init(
        turnId: String = "",
        rule: String,
        summary: String,
        blocked: Bool = true,
        targetRect: RectPayload? = nil,
        expiresMs: Int? = nil,
        redactedPIIBoxes: Int? = nil
    ) {
        self.turnId = turnId
        self.rule = rule
        self.summary = summary
        self.blocked = blocked
        self.targetRect = targetRect
        self.expiresMs = expiresMs
        self.redactedPIIBoxes = redactedPIIBoxes
    }

    private enum CodingKeys: String, CodingKey {
        case turnId = "turn_id"
        case rule
        case summary
        case blocked
        case targetRect = "target_rect"
        case expiresMs = "expires_ms"
        case redactedPIIBoxes = "redacted_pii_boxes"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        self.turnId = try container.decodeIfPresent(String.self, forKey: .turnId) ?? ""
        self.rule = try container.decodeIfPresent(String.self, forKey: .rule) ?? "security_policy"
        self.summary = try container.decodeIfPresent(String.self, forKey: .summary) ?? "Blocked unsafe action"
        self.blocked = try container.decodeIfPresent(Bool.self, forKey: .blocked) ?? true
        self.targetRect = try container.decodeIfPresent(RectPayload.self, forKey: .targetRect)
        self.expiresMs = decodeFlexInt(from: container, forKey: .expiresMs)
        self.redactedPIIBoxes = decodeFlexInt(from: container, forKey: .redactedPIIBoxes)
    }
}

/// `{"type":"guardrail", ...}`: emitted once per real guardrail block (the safety policy refused an action).
/// Every field is optional on the wire; the mascot only needs the fact that it happened.
public struct GuardrailEvent: Sendable, Equatable, Codable {
    public let turnId: String
    public let rule: String
    public let tool: String
    public let summary: String
    public let blocked: Bool

    public init(turnId: String = "", rule: String = "", tool: String = "", summary: String = "", blocked: Bool = true) {
        self.turnId = turnId
        self.rule = rule
        self.tool = tool
        self.summary = summary
        self.blocked = blocked
    }

    private enum CodingKeys: String, CodingKey {
        case turnId = "turn_id"
        case rule
        case tool
        case summary
        case reason
        case blocked
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        self.turnId = (try? container.decodeIfPresent(String.self, forKey: .turnId)) ?? ""
        self.rule = (try? container.decodeIfPresent(String.self, forKey: .rule)) ?? ""
        self.tool = (try? container.decodeIfPresent(String.self, forKey: .tool)) ?? ""
        let summary = (try? container.decodeIfPresent(String.self, forKey: .summary)) ?? nil
        let reason = (try? container.decodeIfPresent(String.self, forKey: .reason)) ?? nil
        self.summary = summary ?? reason ?? ""
        self.blocked = (try? container.decodeIfPresent(Bool.self, forKey: .blocked)) ?? true
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(turnId, forKey: .turnId)
        try container.encode(rule, forKey: .rule)
        try container.encode(tool, forKey: .tool)
        try container.encode(summary, forKey: .summary)
        try container.encode(blocked, forKey: .blocked)
    }
}

public struct TimerUpdateEvent: Sendable, Equatable, Codable {
    public let timerId: String
    public let label: String
    public let remainingSec: Int
    public let state: String

    public init(timerId: String, label: String, remainingSec: Int, state: String) {
        self.timerId = timerId
        self.label = label
        self.remainingSec = remainingSec
        self.state = state
    }

    private enum CodingKeys: String, CodingKey {
        case timerId = "timer_id"
        case label
        case remainingSec = "remaining_sec"
        case state
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        self.timerId = try container.decodeIfPresent(String.self, forKey: .timerId) ?? "timer"
        self.label = try container.decodeIfPresent(String.self, forKey: .label) ?? "Timer"
        self.remainingSec = decodeFlexInt(from: container, forKey: .remainingSec) ?? 0
        self.state = try container.decodeIfPresent(String.self, forKey: .state) ?? "running"
    }
}

public struct AnswerCitation: Sendable, Equatable, Codable, Identifiable {
    public let title: String
    public let url: String
    public let favicon: String?

    public var id: String { url.isEmpty ? title : url }

    public init(title: String, url: String, favicon: String? = nil) {
        self.title = title
        self.url = url
        self.favicon = favicon
    }
}

public struct AnswerCardEvent: Sendable, Equatable, Codable {
    public let turnId: String
    public let source: String
    public let text: String
    public let cachedAgeSec: Int
    public let citations: [AnswerCitation]
    public let ms: Int?
    public let badgeText: String?

    public init(
        turnId: String = "",
        source: String,
        text: String,
        cachedAgeSec: Int = 0,
        citations: [AnswerCitation] = [],
        ms: Int? = nil,
        badgeText: String? = nil
    ) {
        self.turnId = turnId
        self.source = source
        self.text = text
        self.cachedAgeSec = cachedAgeSec
        self.citations = citations
        self.ms = ms
        self.badgeText = badgeText
    }

    private enum CodingKeys: String, CodingKey {
        case turnId = "turn_id"
        case source
        case text
        case cachedAgeSec = "cached_age_sec"
        case citations
        case ms
        case badgeText = "badge_text"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        self.turnId = try container.decodeIfPresent(String.self, forKey: .turnId) ?? ""
        self.source = try container.decodeIfPresent(String.self, forKey: .source) ?? "local"
        self.text = try container.decodeIfPresent(String.self, forKey: .text) ?? ""
        self.cachedAgeSec = decodeFlexInt(from: container, forKey: .cachedAgeSec) ?? 0
        self.citations = try container.decodeIfPresent([AnswerCitation].self, forKey: .citations) ?? []
        self.ms = decodeFlexInt(from: container, forKey: .ms)
        self.badgeText = try container.decodeIfPresent(String.self, forKey: .badgeText)
    }
}

public struct TelemetrySnapshotEvent: Sendable, Equatable, Codable {
    public let summary: [JSONValue]
    public let securityEvents: [JSONValue]
    public let redactedPIICount: Int?
    public let bytesUploaded: Int?

    public init(
        summary: [JSONValue] = [],
        securityEvents: [JSONValue] = [],
        redactedPIICount: Int? = nil,
        bytesUploaded: Int? = nil
    ) {
        self.summary = summary
        self.securityEvents = securityEvents
        self.redactedPIICount = redactedPIICount
        self.bytesUploaded = bytesUploaded
    }

    private enum CodingKeys: String, CodingKey {
        case summary
        case securityEvents = "security_events"
        case redactedPIICount = "redacted_pii_count"
        case bytesUploaded = "bytes_uploaded"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        self.summary = try container.decodeIfPresent([JSONValue].self, forKey: .summary) ?? []
        self.securityEvents = try container.decodeIfPresent([JSONValue].self, forKey: .securityEvents) ?? []
        self.redactedPIICount = try container.decodeIfPresent(Int.self, forKey: .redactedPIICount)
        self.bytesUploaded = try container.decodeIfPresent(Int.self, forKey: .bytesUploaded)
    }
}

public struct AlwaysListenStateEvent: Sendable, Equatable, Codable {
    public let enabled: Bool
    public let followupActive: Bool

    public init(enabled: Bool, followupActive: Bool = false) {
        self.enabled = enabled
        self.followupActive = followupActive
    }

    private enum CodingKeys: String, CodingKey {
        case enabled
        case followupActive = "followup_active"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        self.enabled = (try? container.decodeIfPresent(Bool.self, forKey: .enabled)) ?? false
        self.followupActive = (try? container.decodeIfPresent(Bool.self, forKey: .followupActive)) ?? false
    }
}

// MARK: - Unified IPC Event Envelope

public enum IPCEvent: Sendable, Equatable {
    case status(StatusEvent)
    case transcript(TranscriptEvent)
    case toolEvent(ToolEvent)
    case latency(LatencyEvent)
    case confirmRequest(ConfirmRequestEvent)
    case securityAlert(SecurityAlertEvent)
    case timerUpdate(TimerUpdateEvent)
    case answerCard(AnswerCardEvent)
    case telemetrySnapshot(TelemetrySnapshotEvent)
    case alwaysListenState(AlwaysListenStateEvent)
    case guardrail(GuardrailEvent)
}
