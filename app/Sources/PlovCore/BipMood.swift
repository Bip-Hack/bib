import Foundation

/// BIP's eye-state vocabulary (shared with the website). Eyes do all the acting:
/// each mood maps to one eye shape and one body behaviour in `design/BIP_DESIGN.md`.
public enum BipMood: String, Sendable, Equatable, CaseIterable {
    case idle
    case listening
    case thinking
    case pointing
    case speaking
    case approval
    case danger
    case happy
    /// Deadpan with attitude: right lid lower, lids tilted ~4 degrees (spicy answers).
    case smug
    /// Paused / napping: lids almost closed, dim.
    case sleeping

    /// Resolves the single mood the notch and HUD should show from live app state.
    /// Priority mirrors urgency: a safety hold always wins, then anything waiting on the user.
    public static func resolve(
        buddyState: BuddyActivityState,
        beamMode: BeamMode,
        isVoiceListening: Bool = false,
        isVoiceSpeaking: Bool = false,
        isPaused: Bool = false,
        isSubmitting: Bool = false,
        action: String? = nil,
        hasTarget: Bool = false,
        hasPendingApproval: Bool = false,
        approvalRequiresConfirmation: Bool = false
    ) -> BipMood {
        if beamMode == .alert || (hasPendingApproval && approvalRequiresConfirmation) {
            return .danger
        }
        if hasPendingApproval {
            return .approval
        }
        if isVoiceListening {
            return .listening
        }
        if beamMode == .done {
            return .happy
        }
        if isPaused || buddyState == .sleeping {
            return .sleeping
        }

        let normalizedAction = (action ?? "").lowercased()
        let isPointingVerb = normalizedAction.contains("point")
            || normalizedAction.contains("highlight")
            || normalizedAction.contains("click")
            || normalizedAction.contains("press")
            || normalizedAction.contains("axbutton")
            || normalizedAction.contains("step")
        if hasTarget && (isPointingVerb || beamMode == .active || beamMode == .base) {
            return .pointing
        }
        if isVoiceSpeaking {
            return .speaking
        }
        if isSubmitting || buddyState == .working || beamMode == .active || beamMode == .base {
            return .thinking
        }
        return .idle
    }

    /// Whether the mood counts as "BIP is doing something" (drives the eye-color breath under the notch).
    public var isActive: Bool {
        switch self {
        case .listening, .thinking, .pointing, .speaking, .approval: true
        case .idle, .danger, .happy, .smug, .sleeping: false
        }
    }

    /// Short status word shown on the notch's right wing.
    public var statusWord: String {
        switch self {
        case .idle: "Ready"
        case .listening: "Listening"
        case .thinking: "Thinking"
        case .pointing: "Pointing"
        case .speaking: "Speaking"
        case .approval: "Approve?"
        case .danger: "Hold"
        case .happy: "Done"
        case .smug: "Sure."
        case .sleeping: "Paused"
        }
    }
}

/// User-selectable color of BIP's eye light, persisted in `UserDefaults`.
public enum BipEyeTheme: String, Sendable, Equatable, CaseIterable {
    /// Warm white light behind black smoked glass (the mascot's own eyes).
    case porcelain
    case ice
    case ember

    public static let defaultsKey = "bip.eyeTheme"
    public static let `default`: BipEyeTheme = .porcelain

    public var displayName: String {
        switch self {
        case .porcelain: "Porcelain"
        case .ice: "Ice"
        case .ember: "Ember"
        }
    }

    public static func load(from defaults: UserDefaults = .standard) -> BipEyeTheme {
        guard let raw = defaults.string(forKey: defaultsKey), let theme = BipEyeTheme(rawValue: raw) else {
            return .default
        }
        return theme
    }

    public func save(to defaults: UserDefaults = .standard) {
        defaults.set(rawValue, forKey: Self.defaultsKey)
    }
}
