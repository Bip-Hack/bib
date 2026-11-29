import CoreGraphics
import Foundation

/// Coordinate rectangle serialized for IPC_CONTRACT.md `target_rect`.
public struct RectDTO: Codable, Equatable, Sendable {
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

    public init(cgRect: CGRect) {
        self.x = Double(cgRect.origin.x.rounded())
        self.y = Double(cgRect.origin.y.rounded())
        self.w = Double(cgRect.size.width.rounded())
        self.h = Double(cgRect.size.height.rounded())
    }

    public var cgRect: CGRect {
        CGRect(x: x, y: y, width: w, height: h)
    }

    public var center: CGPoint {
        CGPoint(x: x + w / 2.0, y: y + h / 2.0)
    }

    public var area: Double {
        max(0.0, w) * max(0.0, h)
    }
}

/// Raw accessibility node extracted before pruning (pure value type for unit testing).
public struct RawAXNode: Equatable, Sendable {
    public let id: Int
    public let role: String
    public let subrole: String?
    public let label: String
    public let value: String?
    public let placeholder: String?
    public let enabled: Bool
    public let focused: Bool
    public let isSecure: Bool
    public let rect: RectDTO
    public let depth: Int
    public let actions: [String]
    public let domId: String?
    public let childCount: Int?

    public init(
        id: Int,
        role: String,
        subrole: String? = nil,
        label: String,
        value: String? = nil,
        placeholder: String? = nil,
        enabled: Bool = true,
        focused: Bool = false,
        isSecure: Bool = false,
        rect: RectDTO,
        depth: Int = 0,
        actions: [String] = [],
        domId: String? = nil,
        childCount: Int? = nil
    ) {
        self.id = id
        self.role = role
        self.subrole = subrole
        self.label = label
        self.value = value
        self.placeholder = placeholder
        self.enabled = enabled
        self.focused = focused
        self.isSecure = isSecure
        self.rect = rect
        self.depth = depth
        self.actions = actions
        self.domId = domId
        self.childCount = (childCount ?? 0) > 0 ? childCount : nil
    }
}

/// Pruned element returned over IPC with ref ID (`e1..e40`) and screen rectangle.
public struct AXElementDTO: Codable, Equatable, Sendable {
    public let ref: String
    public let role: String
    public let compactRole: String
    public let label: String
    public let value: String?
    public let focused: Bool
    public let enabled: Bool
    public let isSecure: Bool
    public let targetRect: RectDTO
    public let score: Double
    public let domId: String?
    public let childCount: Int?

    enum CodingKeys: String, CodingKey {
        case ref
        case role
        case compactRole = "compact_role"
        case label
        case value
        case focused
        case enabled
        case isSecure = "is_secure"
        case targetRect = "target_rect"
        case score
        case domId = "dom_id"
        case childCount = "child_count"
    }

    public init(
        ref: String,
        role: String,
        compactRole: String,
        label: String,
        value: String?,
        focused: Bool,
        enabled: Bool,
        isSecure: Bool,
        targetRect: RectDTO,
        score: Double,
        domId: String? = nil,
        childCount: Int? = nil
    ) {
        self.ref = ref
        self.role = role
        self.compactRole = compactRole
        self.label = label
        self.value = value
        self.focused = focused
        self.enabled = enabled
        self.isSecure = isSecure
        self.targetRect = targetRect
        self.score = score
        self.domId = domId
        self.childCount = (childCount ?? 0) > 0 ? childCount : nil
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        self.ref = try container.decode(String.self, forKey: .ref)
        self.role = try container.decode(String.self, forKey: .role)
        self.compactRole = try container.decode(String.self, forKey: .compactRole)
        self.label = try container.decode(String.self, forKey: .label)
        self.value = try container.decodeIfPresent(String.self, forKey: .value)
        self.focused = try container.decode(Bool.self, forKey: .focused)
        self.enabled = try container.decode(Bool.self, forKey: .enabled)
        self.isSecure = try container.decode(Bool.self, forKey: .isSecure)
        self.targetRect = try container.decode(RectDTO.self, forKey: .targetRect)
        self.score = try container.decode(Double.self, forKey: .score)
        self.domId = try container.decodeIfPresent(String.self, forKey: .domId)
        let decodedChildCount = try container.decodeIfPresent(Int.self, forKey: .childCount)
        self.childCount = (decodedChildCount ?? 0) > 0 ? decodedChildCount : nil
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(ref, forKey: .ref)
        try container.encode(role, forKey: .role)
        try container.encode(compactRole, forKey: .compactRole)
        try container.encode(label, forKey: .label)
        try container.encodeIfPresent(value, forKey: .value)
        try container.encode(focused, forKey: .focused)
        try container.encode(enabled, forKey: .enabled)
        try container.encode(isSecure, forKey: .isSecure)
        try container.encode(targetRect, forKey: .targetRect)
        try container.encode(score, forKey: .score)
        try container.encodeIfPresent(domId, forKey: .domId)
        if let count = childCount, count > 0 {
            try container.encode(count, forKey: .childCount)
        }
    }

    /// Formats a single compact line for the `[screen]` prompt section (no coordinates).
    public func formattedScreenLine() -> String {
        var parts: [String] = [ref, compactRole]
        let escapedLabel = label
            .replacingOccurrences(of: "\"", with: "'")
            .replacingOccurrences(of: "\n", with: " ")
        if !escapedLabel.isEmpty {
            parts.append("\"\(escapedLabel)\"")
        }
        if isSecure {
            parts.append("secure")
        } else if let val = value, !val.isEmpty, val != label {
            let trimmedVal = val.prefix(64)
                .replacingOccurrences(of: "\"", with: "'")
                .replacingOccurrences(of: "\n", with: " ")
            parts.append("value=\"\(trimmedVal)\"")
        }
        if focused {
            parts.append("focused")
        }
        if !enabled {
            parts.append("disabled")
        }
        return parts.joined(separator: " ")
    }
}

/// Full response for the `snapshot` RPC call.
public struct AXSnapshotResponse: Codable, Equatable, Sendable {
    public let snapshotId: String
    public let frontApp: String
    public let bundleId: String
    public let pid: Int32
    public let windowId: UInt32?
    public let windowTitle: String
    public let windowRect: RectDTO?
    public let windowFrame: RectDTO?
    public let activeUrl: String?
    public let elements: [AXElementDTO]
    public let screenLines: [String]
    public let screenBlock: String
    public let axMs: Double
    public let electronEnabled: Bool
    public let redactedCount: Int
    public let quarantinedCount: Int

    enum CodingKeys: String, CodingKey {
        case snapshotId = "snapshot_id"
        case frontApp = "front_app"
        case bundleId = "bundle_id"
        case pid
        case windowId = "window_id"
        case windowTitle = "window_title"
        case windowRect = "window_rect"
        case windowFrame = "window_frame"
        case activeUrl = "active_url"
        case elements
        case screenLines = "screen_lines"
        case screenBlock = "screen_block"
        case axMs = "ax_ms"
        case electronEnabled = "electron_enabled"
        case redactedCount = "redacted_count"
        case quarantinedCount = "quarantined_count"
    }

    public init(
        snapshotId: String,
        frontApp: String,
        bundleId: String,
        pid: Int32,
        windowId: UInt32?,
        windowTitle: String,
        windowRect: RectDTO?,
        windowFrame: RectDTO? = nil,
        activeUrl: String? = nil,
        elements: [AXElementDTO],
        screenLines: [String],
        screenBlock: String,
        axMs: Double,
        electronEnabled: Bool,
        redactedCount: Int,
        quarantinedCount: Int
    ) {
        self.snapshotId = snapshotId
        self.frontApp = frontApp
        self.bundleId = bundleId
        self.pid = pid
        self.windowId = windowId
        self.windowTitle = windowTitle
        self.windowRect = windowRect
        self.windowFrame = windowFrame
        self.activeUrl = activeUrl
        self.elements = elements
        self.screenLines = screenLines
        self.screenBlock = screenBlock
        self.axMs = axMs
        self.electronEnabled = electronEnabled
        self.redactedCount = redactedCount
        self.quarantinedCount = quarantinedCount
    }
}

/// Backward-compatible alias for `AXSnapshotResponse`.
public typealias AXSnapshotDTO = AXSnapshotResponse

/// Standardized tool execution response returned over `execute_tool`.
public struct ToolExecutionResult: Codable, Equatable, Sendable {
    public let ok: Bool
    public let tool: String
    public let status: String
    public let ms: Double
    public let detail: String
    public let targetRect: RectDTO?
    public let data: [String: JSONValue]?
    public let error: String?

    enum CodingKeys: String, CodingKey {
        case ok
        case tool
        case status
        case ms
        case detail
        case targetRect = "target_rect"
        case data
        case error
    }

    public init(
        ok: Bool,
        tool: String,
        status: String? = nil,
        ms: Double,
        detail: String,
        targetRect: RectDTO? = nil,
        data: [String: JSONValue]? = nil,
        error: String? = nil
    ) {
        self.ok = ok
        self.tool = tool
        self.status = status ?? (ok ? "ok" : "error")
        self.ms = ms
        self.detail = detail
        self.targetRect = targetRect
        self.data = data
        self.error = error
    }
}

/// Result of single-window ScreenCaptureKit capture for approved `escalate` turns.
public struct WindowCaptureResult: Codable, Equatable, Sendable {
    public let ok: Bool
    public let windowId: UInt32
    public let appName: String
    public let windowTitle: String
    public let width: Int
    public let height: Int
    public let pngBase64: String?
    public let path: String?
    public let ms: Double
    public let redactedPiiBoxes: Int
    public let redactionMs: Double
    public let error: String?

    enum CodingKeys: String, CodingKey {
        case ok
        case windowId = "window_id"
        case appName = "app_name"
        case windowTitle = "window_title"
        case width
        case height
        case pngBase64 = "png_base64"
        case path
        case ms
        case redactedPiiBoxes = "redacted_pii_boxes"
        case redactionMs = "redaction_ms"
        case error
    }

    public init(
        ok: Bool,
        windowId: UInt32,
        appName: String,
        windowTitle: String,
        width: Int,
        height: Int,
        pngBase64: String?,
        path: String?,
        ms: Double,
        redactedPiiBoxes: Int = 0,
        redactionMs: Double = 0.0,
        error: String? = nil
    ) {
        self.ok = ok
        self.windowId = windowId
        self.appName = appName
        self.windowTitle = windowTitle
        self.width = width
        self.height = height
        self.pngBase64 = pngBase64
        self.path = path
        self.ms = ms
        self.redactedPiiBoxes = redactedPiiBoxes
        self.redactionMs = redactionMs
        self.error = error
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        self.ok = try container.decode(Bool.self, forKey: .ok)
        self.windowId = try container.decode(UInt32.self, forKey: .windowId)
        self.appName = try container.decode(String.self, forKey: .appName)
        self.windowTitle = try container.decode(String.self, forKey: .windowTitle)
        self.width = try container.decode(Int.self, forKey: .width)
        self.height = try container.decode(Int.self, forKey: .height)
        self.pngBase64 = try container.decodeIfPresent(String.self, forKey: .pngBase64)
        self.path = try container.decodeIfPresent(String.self, forKey: .path)
        self.ms = try container.decode(Double.self, forKey: .ms)
        self.redactedPiiBoxes = try container.decodeIfPresent(Int.self, forKey: .redactedPiiBoxes) ?? 0
        self.redactionMs = try container.decodeIfPresent(Double.self, forKey: .redactionMs) ?? 0.0
        self.error = try container.decodeIfPresent(String.self, forKey: .error)
    }
}

/// TCC & runtime health payload for `health` RPC.
public struct HealthStatus: Codable, Equatable, Sendable {
    public let ok: Bool
    public let macosVersion: String
    public let macos26Available: Bool
    public let accessibilityTrusted: Bool
    public let microphoneStatus: String
    public let remindersStatus: String
    public let calendarStatus: String
    public let screenRecordingTrusted: Bool
    public let appNapBlocked: Bool
    public let offline: Bool
    public let interfaceType: String
    public let pid: Int32

    enum CodingKeys: String, CodingKey {
        case ok
        case macosVersion = "macos_version"
        case macos26Available = "macos26_available"
        case accessibilityTrusted = "accessibility_trusted"
        case microphoneStatus = "microphone_status"
        case remindersStatus = "reminders_status"
        case calendarStatus = "calendar_status"
        case screenRecordingTrusted = "screen_recording_trusted"
        case appNapBlocked = "app_nap_blocked"
        case offline
        case interfaceType = "interface_type"
        case pid
    }

    public init(
        ok: Bool,
        macosVersion: String,
        macos26Available: Bool,
        accessibilityTrusted: Bool,
        microphoneStatus: String,
        remindersStatus: String,
        calendarStatus: String,
        screenRecordingTrusted: Bool,
        appNapBlocked: Bool,
        offline: Bool,
        interfaceType: String,
        pid: Int32
    ) {
        self.ok = ok
        self.macosVersion = macosVersion
        self.macos26Available = macos26Available
        self.accessibilityTrusted = accessibilityTrusted
        self.microphoneStatus = microphoneStatus
        self.remindersStatus = remindersStatus
        self.calendarStatus = calendarStatus
        self.screenRecordingTrusted = screenRecordingTrusted
        self.appNapBlocked = appNapBlocked
        self.offline = offline
        self.interfaceType = interfaceType
        self.pid = pid
    }
}

/// Network reachability snapshot / push event.
public struct NetworkStateDTO: Codable, Equatable, Sendable {
    public let type: String
    public let offline: Bool
    public let interfaceType: String
    public let isExpensive: Bool
    public let isConstrained: Bool
    public let updatedAtIso: String

    enum CodingKeys: String, CodingKey {
        case type
        case offline
        case interfaceType = "interface_type"
        case isExpensive = "is_expensive"
        case isConstrained = "is_constrained"
        case updatedAtIso = "updated_at_iso"
    }

    public init(
        offline: Bool,
        interfaceType: String,
        isExpensive: Bool,
        isConstrained: Bool,
        updatedAtIso: String
    ) {
        self.type = "network_state"
        self.offline = offline
        self.interfaceType = interfaceType
        self.isExpensive = isExpensive
        self.isConstrained = isConstrained
        self.updatedAtIso = updatedAtIso
    }
}

/// Countdown timer push event matching IPC_CONTRACT.md `timer_update`.
public struct TimerUpdateEvent: Codable, Equatable, Sendable {
    public let type: String
    public let timerId: String
    public let label: String
    public let remainingSec: Int
    public let state: String

    enum CodingKeys: String, CodingKey {
        case type
        case timerId = "timer_id"
        case label
        case remainingSec = "remaining_sec"
        case state
    }

    public init(timerId: String, label: String, remainingSec: Int, state: String) {
        self.type = "timer_update"
        self.timerId = timerId
        self.label = label
        self.remainingSec = remainingSec
        self.state = state
    }
}

/// Type-safe Sendable JSON value for RPC params and generic tool outputs.
public enum JSONValue: Codable, Equatable, Sendable {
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
        } else if let b = try? container.decode(Bool.self) {
            self = .bool(b)
        } else if let i = try? container.decode(Int.self) {
            self = .int(i)
        } else if let d = try? container.decode(Double.self) {
            self = .double(d)
        } else if let s = try? container.decode(String.self) {
            self = .string(s)
        } else if let a = try? container.decode([JSONValue].self) {
            self = .array(a)
        } else if let o = try? container.decode([String: JSONValue].self) {
            self = .object(o)
        } else {
            throw DecodingError.dataCorruptedError(in: container, debugDescription: "Unsupported JSON value")
        }
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        switch self {
        case .string(let s): try container.encode(s)
        case .int(let i): try container.encode(i)
        case .double(let d): try container.encode(d)
        case .bool(let b): try container.encode(b)
        case .array(let a): try container.encode(a)
        case .object(let o): try container.encode(o)
        case .null: try container.encodeNil()
        }
    }

    public var stringValue: String? {
        if case .string(let s) = self { return s }
        return nil
    }

    public var intValue: Int? {
        switch self {
        case .int(let i): return i
        case .double(let d): return Int(d)
        default: return nil
        }
    }

    public var doubleValue: Double? {
        switch self {
        case .double(let d): return d
        case .int(let i): return Double(i)
        default: return nil
        }
    }

    public var boolValue: Bool? {
        if case .bool(let b) = self { return b }
        return nil
    }

    public var arrayValue: [JSONValue]? {
        if case .array(let a) = self { return a }
        return nil
    }

    public var stringArrayValue: [String]? {
        guard case .array(let a) = self else { return nil }
        return a.compactMap { $0.stringValue }
    }

    public var objectValue: [String: JSONValue]? {
        if case .object(let o) = self { return o }
        return nil
    }
}

/// NDJSON RPC request envelope.
public struct RPCRequest: Codable, Sendable {
    public let id: String?
    public let method: String
    public let params: [String: JSONValue]?

    public init(id: String? = nil, method: String, params: [String: JSONValue]? = nil) {
        self.id = id
        self.method = method
        self.params = params
    }
}

/// NDJSON RPC response envelope.
public struct RPCResponse: Codable, Sendable {
    public let id: String?
    public let ok: Bool
    public let result: JSONValue?
    public let error: String?

    public init(id: String?, ok: Bool, result: JSONValue? = nil, error: String? = nil) {
        self.id = id
        self.ok = ok
        self.result = result
        self.error = error
    }
}

/// Helper to convert any Encodable struct into JSONValue.
public func encodeToJSONValue<T: Encodable>(_ value: T) throws -> JSONValue {
    let data = try JSONEncoder().encode(value)
    return try JSONDecoder().decode(JSONValue.self, from: data)
}
