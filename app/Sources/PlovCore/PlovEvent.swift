import CoreGraphics
import Foundation

/// Visual border beam state aligned with libraries.dev/beam color semantics.
public enum BeamMode: String, Sendable, CaseIterable, Equatable {
    /// Clean desktop with zero mounted beam layers.
    case idle
    /// Cobalt-indigo ocean beam while the local distilled AI is acting.
    case active
    /// Warm amber sunset beam for Base-model A/B comparison.
    case base
    /// Urgent crimson breathing wash for 2FA / safety freeze or errors.
    case alert
    /// Crisp emerald completion pulse that fades out automatically.
    case done

    public init(rawWireValue: String?) {
        switch rawWireValue?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() {
        case "active", "working", "ocean", "distil", "running", "acting":
            self = .active
        case "base", "amber", "sunset", "compare", "comparison":
            self = .base
        case "alert", "crimson", "freeze", "2fa", "safety", "danger", "error", "blocked":
            self = .alert
        case "done", "complete", "completed", "success", "emerald":
            self = .done
        default:
            self = .idle
        }
    }

    public var isVisible: Bool {
        self != .idle
    }

    public var label: String {
        switch self {
        case .idle: "Idle"
        case .active: "Local AI Active"
        case .base: "Base Model Compare"
        case .alert: "Safety Freeze"
        case .done: "Action Complete"
        }
    }
}

/// Companion buddy activity state broadcast by the local engine.
public enum BuddyActivityState: String, Sendable, Equatable {
    case `default`
    case working
    case sleeping

    public init(rawWireValue: String?) {
        switch rawWireValue?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() {
        case "working", "thinking", "acting", "busy":
            self = .working
        case "sleeping", "paused", "offline":
            self = .sleeping
        default:
            self = .default
        }
    }
}

/// CoreGraphics global top-left rectangle emitted by AXUIElement capture.
public struct TargetRect: Sendable, Equatable, Codable {
    public var x: Double
    public var y: Double
    public var width: Double
    public var height: Double

    public init(x: Double, y: Double, width: Double, height: Double) {
        self.x = x
        self.y = y
        self.width = width
        self.height = height
    }

    public var cgRect: CGRect {
        CGRect(x: x, y: y, width: width, height: height)
    }

    public var isNonEmpty: Bool {
        width > 0 && height > 0
    }

    private enum CodingKeys: String, CodingKey {
        case x, y, w, h, width, height
    }

    public init(from decoder: Decoder) throws {
        if var arrayContainer = try? decoder.unkeyedContainer(), arrayContainer.count == 4 {
            self.x = try arrayContainer.decode(Double.self)
            self.y = try arrayContainer.decode(Double.self)
            self.width = try arrayContainer.decode(Double.self)
            self.height = try arrayContainer.decode(Double.self)
            return
        }

        let container = try decoder.container(keyedBy: CodingKeys.self)
        self.x = try container.decode(Double.self, forKey: .x)
        self.y = try container.decode(Double.self, forKey: .y)
        if let w = try container.decodeIfPresent(Double.self, forKey: .w) {
            self.width = w
        } else {
            self.width = try container.decode(Double.self, forKey: .width)
        }
        if let h = try container.decodeIfPresent(Double.self, forKey: .h) {
            self.height = h
        } else {
            self.height = try container.decode(Double.self, forKey: .height)
        }
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(x, forKey: .x)
        try container.encode(y, forKey: .y)
        try container.encode(width, forKey: .w)
        try container.encode(height, forKey: .h)
    }
}

/// Live event broadcast over `ws://127.0.0.1:8765/ws` by `engine/server.py`.
public struct PlovEvent: Sendable, Equatable, Decodable {
    public var state: BuddyActivityState
    public var beam: BeamMode
    public var action: String?
    public var targetRect: TargetRect?
    public var windowRect: TargetRect?
    public var targetLabel: String?
    public var latencyMs: Int?
    public var speech: String?
    public var model: String?
    public var risk: String?

    public init(
        state: BuddyActivityState = .default,
        beam: BeamMode = .idle,
        action: String? = nil,
        targetRect: TargetRect? = nil,
        windowRect: TargetRect? = nil,
        targetLabel: String? = nil,
        latencyMs: Int? = nil,
        speech: String? = nil,
        model: String? = nil,
        risk: String? = nil
    ) {
        self.state = state
        self.beam = beam
        self.action = action
        self.targetRect = targetRect
        self.windowRect = windowRect
        self.targetLabel = targetLabel
        self.latencyMs = latencyMs
        self.speech = speech
        self.model = model
        self.risk = risk
    }

    private enum CodingKeys: String, CodingKey {
        case state
        case beam
        case action
        case targetRect = "target_rect"
        case windowRect = "window_rect"
        case targetLabel = "target_label"
        case latencyMs = "latency_ms"
        case speech
        case model
        case risk
        case x
        case y
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let rawState = try container.decodeIfPresent(String.self, forKey: .state)
        let rawBeam = try container.decodeIfPresent(String.self, forKey: .beam)

        self.state = BuddyActivityState(rawWireValue: rawState)
        self.model = try container.decodeIfPresent(String.self, forKey: .model)
        self.risk = try container.decodeIfPresent(String.self, forKey: .risk)

        var resolvedBeam = BeamMode(rawWireValue: rawBeam)
        if rawBeam == nil, self.state == .working {
            resolvedBeam = .active
        }
        if resolvedBeam == .active, let model = self.model?.lowercased(), model.contains("base") {
            resolvedBeam = .base
        }
        if let risk = self.risk?.lowercased(), risk == "high" || risk == "critical", resolvedBeam == .active {
            resolvedBeam = .alert
        }
        self.beam = resolvedBeam

        self.action = try container.decodeIfPresent(String.self, forKey: .action)
        self.windowRect = try container.decodeIfPresent(TargetRect.self, forKey: .windowRect)
        self.targetLabel = try container.decodeIfPresent(String.self, forKey: .targetLabel)
        self.speech = try container.decodeIfPresent(String.self, forKey: .speech)

        if let intLatency = try? container.decodeIfPresent(Int.self, forKey: .latencyMs) {
            self.latencyMs = intLatency
        } else if let doubleLatency = try? container.decodeIfPresent(Double.self, forKey: .latencyMs) {
            self.latencyMs = Int(doubleLatency.rounded())
        } else {
            self.latencyMs = nil
        }

        if let decodedTarget = try container.decodeIfPresent(TargetRect.self, forKey: .targetRect),
           decodedTarget.isNonEmpty {
            self.targetRect = decodedTarget
        } else if let pointX = try container.decodeIfPresent(Double.self, forKey: .x),
                  let pointY = try container.decodeIfPresent(Double.self, forKey: .y) {
            // Synthesize a crisp 48x48 highlight around bare CGEvent click coordinates.
            self.targetRect = TargetRect(x: pointX - 24, y: pointY - 24, width: 48, height: 48)
        } else {
            self.targetRect = nil
        }
    }
}
