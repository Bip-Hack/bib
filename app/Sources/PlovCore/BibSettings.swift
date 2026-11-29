import Foundation

// MARK: - Navigation Tabs (Handy-inspired compact sidebar)

public enum BibSettingsTab: String, CaseIterable, Identifiable, Sendable, Equatable {
    case general
    case voice
    case models
    case personality
    case safety
    case privacyPartners
    case history
    case info

    public var id: String { rawValue }

    public var title: String {
        switch self {
        case .general: "General"
        case .voice: "Voice"
        case .models: "Brain & Models"
        case .personality: "Personality"
        case .safety: "Safety"
        case .privacyPartners: "Privacy & Partners"
        case .history: "History"
        case .info: "About BIP"
        }
    }

    public var symbolName: String {
        switch self {
        case .general: "slider.horizontal.3"
        case .voice: "waveform"
        case .models: "cpu"
        case .personality: "flame"
        case .safety: "shield.lefthalf.filled"
        case .privacyPartners: "lock.shield"
        case .history: "clock.arrow.circlepath"
        case .info: "info.circle"
        }
    }
}

// MARK: - Hotkey Combo & Behavior

/// Portable representation of a macOS keyboard shortcut stored in `UserDefaults`.
/// Modifier bits match `NSEvent.ModifierFlags` raw bit positions (`control`, `option`, `shift`, `command`)
/// normalized into a compact `Sendable` mask so `PlovCore` stays AppKit-free.
public struct BibHotkeyCombo: Codable, Equatable, Sendable {
    public struct Modifiers: OptionSet, Codable, Equatable, Sendable {
        public let rawValue: UInt8

        public init(rawValue: UInt8) {
            self.rawValue = rawValue
        }

        public static let control = Modifiers(rawValue: 1 << 0)
        public static let option = Modifiers(rawValue: 1 << 1)
        public static let shift = Modifiers(rawValue: 1 << 2)
        public static let command = Modifiers(rawValue: 1 << 3)
    }

    public var keyCode: UInt16
    public var modifiers: Modifiers
    public var keyLabel: String

    public init(keyCode: UInt16, modifiers: Modifiers, keyLabel: String) {
        self.keyCode = keyCode
        self.modifiers = modifiers
        self.keyLabel = keyLabel
    }

    public var displayString: String {
        var prefix = ""
        if modifiers.contains(.control) { prefix += "⌃" }
        if modifiers.contains(.option) { prefix += "⌥" }
        if modifiers.contains(.shift) { prefix += "⇧" }
        if modifiers.contains(.command) { prefix += "⌘" }
        return prefix + keyLabel
    }

    public func matches(keyCode: UInt16, modifiers: Modifiers) -> Bool {
        self.keyCode == keyCode && self.modifiers == modifiers
    }

    // Defaults aligned with Bib's existing macOS hotkeys.
    public static let defaultPushToTalk = BibHotkeyCombo(keyCode: 49, modifiers: [.option], keyLabel: "Space")
    public static let defaultCommandHUD = BibHotkeyCombo(keyCode: 35, modifiers: [.option, .command], keyLabel: "P")
    public static let defaultDictation = BibHotkeyCombo(keyCode: 49, modifiers: [.control, .option], keyLabel: "Space")
    public static let defaultCancel = BibHotkeyCombo(keyCode: 53, modifiers: [], keyLabel: "Esc")

    /// Maps common macOS virtual key codes to readable labels for the Shortcut Recorder.
    public static func label(forKeyCode keyCode: UInt16, fallbackCharacters: String? = nil) -> String {
        switch keyCode {
        case 49: return "Space"
        case 53: return "Esc"
        case 36: return "↩"
        case 48: return "⇥"
        case 51: return "⌫"
        case 123: return "←"
        case 124: return "→"
        case 125: return "↓"
        case 126: return "↑"
        case 122: return "F1"
        case 120: return "F2"
        case 99: return "F3"
        case 118: return "F4"
        case 96: return "F5"
        case 97: return "F6"
        case 98: return "F7"
        case 100: return "F8"
        case 101: return "F9"
        case 109: return "F10"
        case 103: return "F11"
        case 111: return "F12"
        default:
            if let chars = fallbackCharacters?.trimmingCharacters(in: .whitespacesAndNewlines), !chars.isEmpty {
                return chars.uppercased()
            }
            return "Key \(keyCode)"
        }
    }
}

public enum BibHotkeyBehavior: String, CaseIterable, Codable, Sendable, Equatable {
    case auto
    case hold
    case toggle

    public var title: String {
        switch self {
        case .auto: "Auto"
        case .hold: "Hold"
        case .toggle: "Toggle"
        }
    }

    public var subtitle: String {
        switch self {
        case .auto: "Tap for Command HUD, hold to talk"
        case .hold: "Always hold to talk, release to send"
        case .toggle: "Tap once to start talking, tap again to stop"
        }
    }
}

public enum BibPlacement: String, CaseIterable, Codable, Sendable, Equatable {
    case notch
    case screenEdge = "screen_edge"
    case menuBarOnly = "menu_bar_only"

    public var title: String {
        switch self {
        case .notch: "Notch"
        case .screenEdge: "Screen Edge"
        case .menuBarOnly: "Menu Bar Only"
        }
    }

    public var subtitle: String {
        switch self {
        case .notch: "Lives in the MacBook notch or top pill"
        case .screenEdge: "Docked floating buddy along screen edge"
        case .menuBarOnly: "Minimal status item & hotkeys only"
        }
    }

    public var symbolName: String {
        switch self {
        case .notch: "macbook"
        case .screenEdge: "sidebar.right"
        case .menuBarOnly: "menubar.rectangle"
        }
    }
}

// MARK: - Voice & Language

public enum BibLanguage: String, CaseIterable, Codable, Sendable, Equatable, Identifiable {
    case de
    case en
    case tr

    public var id: String { rawValue }

    public var chipLabel: String { rawValue.uppercased() }

    public var displayName: String {
        switch self {
        case .de: "Deutsch"
        case .en: "English"
        case .tr: "Türkçe"
        }
    }

    public var localeIdentifier: String {
        switch self {
        case .de: "de-DE"
        case .en: "en-US"
        case .tr: "tr-TR"
        }
    }
}

// MARK: - Top-Level Brain Mode (Offline / Gemini / Auto)

public enum BibBrainMode: String, CaseIterable, Codable, Sendable, Equatable, Identifiable {
    case offline
    case gemini
    case auto

    public var id: String { rawValue }

    public var title: String {
        switch self {
        case .offline: "Offline"
        case .gemini: "Gemini"
        case .auto: "Auto"
        }
    }

    public var subtitle: String {
        switch self {
        case .offline: "Local 2B/4B only"
        case .gemini: "Online · 3.5 Flash + Neon"
        case .auto: "Local first · Gemini on hard tasks"
        }
    }

    public var detailDescription: String {
        switch self {
        case .offline:
            "Local Distil 2B/4B models on this Mac only (default, ≤4B, zero cloud egress)."
        case .gemini:
            "Online: Gemini 3.5 Flash for decisions & answers, Gemini 4 Neon for hard cases. Falls back to Offline automatically without network."
        case .auto:
            "Local first on Distil 2B/4B; escalates to Gemini when Wi-Fi is on and the task is hard or local confidence is low."
        }
    }

    public var menuTitle: String {
        switch self {
        case .offline: "Offline — Local 2B/4B only"
        case .gemini: "Gemini — Online (Flash + Neon)"
        case .auto: "Auto — Local first, Gemini when hard"
        }
    }

    public var symbolName: String {
        switch self {
        case .offline: "lock.fill"
        case .gemini: "sparkles"
        case .auto: "wand.and.stars"
        }
    }
}

// MARK: - Local & Cloud Models

public enum BibLocalModelTier: String, CaseIterable, Codable, Sendable, Equatable, Identifiable {
    case distil2B = "distil_2b"
    case fast08B = "fast_08b"
    case thinking4B = "thinking_4b"

    public init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        let raw = try container.decode(String.self)
        if raw == "thinking_8b" {
            self = .thinking4B
            return
        }
        self = BibLocalModelTier(rawValue: raw) ?? .distil2B
    }

    public var id: String { rawValue }

    public var title: String {
        switch self {
        case .distil2B: "Distil 2B"
        case .fast08B: "0.8B Fast"
        case .thinking4B: "Distil 4B Deep"
        }
    }

    public var shortBadge: String {
        switch self {
        case .distil2B: "2B Distil"
        case .fast08B: "0.8B"
        case .thinking4B: "4B Distil"
        }
    }

    public var subtitle: String {
        switch self {
        case .distil2B: "Default local model · fast computer use & chat"
        case .fast08B: "Ultra-lightweight · minimal RAM footprint"
        case .thinking4B: "Lazy deep local reasoning (BIP R3 4B · 99%) · auto-unloads idle"
        }
    }
}

public enum BibCloudProvider: String, CaseIterable, Codable, Sendable, Equatable, Identifiable {
    case anthropic
    case gemini

    public var id: String { rawValue }

    public var displayName: String {
        switch self {
        case .anthropic: "Anthropic"
        case .gemini: "Google Gemini"
        }
    }

    public var defaultModel: String {
        switch self {
        case .anthropic: "claude-opus-5-5"
        case .gemini: "gemini-3.5-flash"
        }
    }

    public var availableModels: [(id: String, label: String)] {
        switch self {
        case .anthropic:
            [
                ("claude-opus-5-5", "Claude Opus 5.5"),
                ("claude-sonnet-4-5", "Claude Sonnet 4.5")
            ]
        case .gemini:
            [
                ("gemini-3.5-flash", "Gemini 3.5 Flash + Neon"),
                ("gemini-4-neon", "Gemini 4 Neon"),
                ("gemini-3.1-flash-lite", "Gemini 3.1 Flash-Lite")
            ]
        }
    }

    public func shortLabel(forModel modelId: String) -> String {
        switch modelId {
        case "gemini-3.5-flash": "Gemini 3.5 Flash"
        case "gemini-4-neon": "Gemini 4 Neon"
        case "gemini-3.1-flash-lite": "Gemini 3.1 Flash-Lite"
        case "claude-opus-5-5": "Claude Opus 5.5"
        case "claude-sonnet-4-5": "Claude Sonnet 4.5"
        default: label(forModel: modelId)
        }
    }

    public func label(forModel modelId: String) -> String {
        availableModels.first(where: { $0.id == modelId })?.label ?? modelId
    }
}

public enum BibCloudRoutingMode: String, CaseIterable, Codable, Sendable, Equatable {
    case autoReasoning = "auto_reasoning"
    case explicitOnly = "explicit_only"

    public var title: String {
        switch self {
        case .autoReasoning: "Long reasoning & explicit ask"
        case .explicitOnly: "Explicit ask only (\"Ask Claude...\")"
        }
    }
}

/// Live state of the offline/online Cloud Brain handoff (the demo story).
public enum BibCloudHandoffStatus: String, Codable, Sendable, Equatable {
    case disabled
    case unconfigured
    case cloudReady = "cloud_ready"
    case cloudOnline = "cloud_online"
    case offlineFallback = "offline_fallback"
    case resumedOnline = "resumed_online"

    public init(rawWireValue: String?) {
        switch rawWireValue?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() {
        case "unconfigured": self = .unconfigured
        case "cloud_ready": self = .cloudReady
        case "cloud_online": self = .cloudOnline
        case "offline_fallback": self = .offlineFallback
        case "resumed_online": self = .resumedOnline
        default: self = .disabled
        }
    }

    public var badgeTitle: String {
        switch self {
        case .disabled: "100% Local"
        case .unconfigured: "Add API Key"
        case .cloudReady: "Cloud Ready"
        case .cloudOnline: "Online"
        case .offlineFallback: "Offline Fallback · Local"
        case .resumedOnline: "Cloud Resumed · Online"
        }
    }

    public var detailText: String {
        switch self {
        case .disabled:
            "Local Apple Silicon models handle everything offline (0 cloud bytes)."
        case .unconfigured:
            "Cloud Brain is enabled — add your API key in macOS Keychain to connect."
        case .cloudReady:
            "Online & ready for long reasoning or explicit cloud asks. Voice & computer use stay local."
        case .cloudOnline:
            "Cloud Brain answered online. Private tasks, voice & computer use remain local."
        case .offlineFallback:
            "Wi-Fi offline — seamlessly handed off to local models. Cloud Brain will auto-resume when Wi-Fi returns."
        case .resumedOnline:
            "Wi-Fi is back — Cloud Brain automatically resumed for complex reasoning."
        }
    }

    public var isCloudAvailableNow: Bool {
        self == .cloudReady || self == .cloudOnline || self == .resumedOnline
    }
}

/// Pure, testable state machine governing offline/online Cloud Brain handoff transitions.
public enum BibCloudHandoffStateMachine {
    public static func resolve(
        previous: BibCloudHandoffStatus,
        cloudEnabled: Bool,
        offlineOnly: Bool,
        hasAPIKey: Bool,
        isNetworkOnline: Bool
    ) -> BibCloudHandoffStatus {
        guard cloudEnabled && !offlineOnly else {
            return .disabled
        }
        guard hasAPIKey else {
            return .unconfigured
        }
        if !isNetworkOnline {
            return .offlineFallback
        }
        if previous == .offlineFallback {
            return .resumedOnline
        }
        if previous == .cloudOnline || previous == .resumedOnline {
            return previous
        }
        return .cloudReady
    }
}

// MARK: - Personality & Safety

public enum BibRoastLevel: Int, CaseIterable, Codable, Sendable, Equatable, Identifiable {
    case mild = 1
    case medium = 2
    case extraSpicy = 3

    public var id: Int { rawValue }

    public var title: String {
        switch self {
        case .mild: "Mild"
        case .medium: "Medium"
        case .extraSpicy: "Extra Spicy"
        }
    }

    public var sampleLine: String {
        switch self {
        case .mild: "\"File, Export, done. Two clicks, zero cloud, try to keep up.\""
        case .medium: "\"File, Export, done. Bold damn strategy calling it v14_FINAL when we both know v15 is coming.\""
        case .extraSpicy: "\"Read the first compiler error, not the last fifty. Chill, I've seen worse shit ship to production.\""
        }
    }
}

public enum BibApprovalPolicy: String, CaseIterable, Codable, Sendable, Equatable {
    case always
    case riskyOnly = "risky_only"

    public var title: String {
        switch self {
        case .always: "Always ask"
        case .riskyOnly: "Risky actions only"
        }
    }

    public var subtitle: String {
        switch self {
        case .always: "Show an Approval Card before every click or typing action"
        case .riskyOnly: "Require confirmation & 2FA only for destructive or high-risk actions"
        }
    }
}

// MARK: - Unified Settings Model (Persisted in UserDefaults; ZERO API Keys)

public struct BibSettings: Codable, Equatable, Sendable {
    // General
    public var pushToTalkHotkey: BibHotkeyCombo = .defaultPushToTalk
    public var commandHUDHotkey: BibHotkeyCombo = .defaultCommandHUD
    public var dictationHotkey: BibHotkeyCombo = .defaultDictation
    public var cancelHotkey: BibHotkeyCombo = .defaultCancel
    public var hotkeyBehavior: BibHotkeyBehavior = .auto
    public var launchAtLogin: Bool = false
    public var placement: BibPlacement = .notch
    public var screenEdgeGlowEnabled: Bool = true

    // Voice
    public var language: BibLanguage = .en
    public var micDeviceUID: String = "system_default"
    public var speakReplies: Bool = true
    public var outputDeviceUID: String = "system_default"
    public var voiceVolume: Double = 0.85
    public var muteDuringRecording: Bool = true

    // Models (Brain picker: Offline default, Gemini online, or Auto)
    public var brainMode: BibBrainMode = .offline
    public var localModelTier: BibLocalModelTier = .distil2B
    public var cloudBrainEnabled: Bool = false
    public var cloudProvider: BibCloudProvider = .gemini
    public var cloudModel: String = BibCloudProvider.gemini.defaultModel
    public var cloudRoutingMode: BibCloudRoutingMode = .autoReasoning
    public var allowScreenContextToCloud: Bool = false

    // Personality
    public var spicyMode: Bool = true
    public var roastLevel: BibRoastLevel = .medium

    // Safety
    /// Safe actions (apps, settings, volume, timers, windows, typing) run without asking;
    /// destructive, sending, money and 2FA actions still confirm.
    public var approvalPolicy: BibApprovalPolicy = .riskyOnly
    /// Saves older than revision 2 still carry the old `always` default; they move to `risky_only`
    /// once on load. An explicit choice saved after that is kept.
    public var approvalPolicyRevision: Int = BibSettings.currentApprovalPolicyRevision
    public static let currentApprovalPolicyRevision = 2
    public var vonagePhone: String = ""
    public var dryRun: Bool = false

    // Privacy & Partners
    public var offlineOnly: Bool = false
    public var tavilyEnabled: Bool = false
    public var clickhouseMemoryEnabled: Bool = true

    // Browser mode (Safari + Chrome). Name and email only fill fields after an approval card.
    public var browserModeEnabled: Bool = true
    public var browserProfileName: String = ""
    public var browserProfileEmail: String = ""

    public init() {}

    /// Tolerant decoding: settings saved by an older build (missing newer keys) keep every value
    /// they do have instead of failing and resetting the whole window to defaults.
    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let defaults = BibSettings()
        func value<T: Decodable>(_ key: CodingKeys, _ fallback: T) -> T {
            (try? container.decodeIfPresent(T.self, forKey: key)) ?? fallback
        }
        pushToTalkHotkey = value(.pushToTalkHotkey, defaults.pushToTalkHotkey)
        commandHUDHotkey = value(.commandHUDHotkey, defaults.commandHUDHotkey)
        dictationHotkey = value(.dictationHotkey, defaults.dictationHotkey)
        cancelHotkey = value(.cancelHotkey, defaults.cancelHotkey)
        hotkeyBehavior = value(.hotkeyBehavior, defaults.hotkeyBehavior)
        launchAtLogin = value(.launchAtLogin, defaults.launchAtLogin)
        placement = value(.placement, defaults.placement)
        screenEdgeGlowEnabled = value(.screenEdgeGlowEnabled, defaults.screenEdgeGlowEnabled)
        language = value(.language, defaults.language)
        micDeviceUID = value(.micDeviceUID, defaults.micDeviceUID)
        speakReplies = value(.speakReplies, defaults.speakReplies)
        outputDeviceUID = value(.outputDeviceUID, defaults.outputDeviceUID)
        voiceVolume = value(.voiceVolume, defaults.voiceVolume)
        muteDuringRecording = value(.muteDuringRecording, defaults.muteDuringRecording)
        localModelTier = value(.localModelTier, defaults.localModelTier)
        let decodedCloudEnabled = value(.cloudBrainEnabled, defaults.cloudBrainEnabled)
        if let decodedBrain = try? container.decodeIfPresent(BibBrainMode.self, forKey: .brainMode) {
            brainMode = decodedBrain
        } else {
            brainMode = decodedCloudEnabled ? .auto : .offline
        }
        cloudBrainEnabled = decodedCloudEnabled || brainMode != .offline
        cloudProvider = value(.cloudProvider, defaults.cloudProvider)
        cloudModel = value(.cloudModel, defaults.cloudModel)
        cloudRoutingMode = value(.cloudRoutingMode, defaults.cloudRoutingMode)
        allowScreenContextToCloud = value(.allowScreenContextToCloud, defaults.allowScreenContextToCloud)
        spicyMode = value(.spicyMode, defaults.spicyMode)
        roastLevel = value(.roastLevel, defaults.roastLevel)
        let decodedPolicy = value(.approvalPolicy, defaults.approvalPolicy)
        let decodedPolicyRevision = value(.approvalPolicyRevision, 1)
        approvalPolicy = decodedPolicyRevision < BibSettings.currentApprovalPolicyRevision && decodedPolicy == .always
            ? .riskyOnly
            : decodedPolicy
        approvalPolicyRevision = BibSettings.currentApprovalPolicyRevision
        vonagePhone = value(.vonagePhone, defaults.vonagePhone)
        dryRun = value(.dryRun, defaults.dryRun)
        offlineOnly = value(.offlineOnly, defaults.offlineOnly)
        tavilyEnabled = value(.tavilyEnabled, defaults.tavilyEnabled)
        clickhouseMemoryEnabled = value(.clickhouseMemoryEnabled, defaults.clickhouseMemoryEnabled)
        browserModeEnabled = value(.browserModeEnabled, defaults.browserModeEnabled)
        browserProfileName = value(.browserProfileName, defaults.browserProfileName)
        browserProfileEmail = value(.browserProfileEmail, defaults.browserProfileEmail)
    }

    public var effectiveBrainMode: BibBrainMode {
        offlineOnly ? .offline : brainMode
    }

    public var effectiveCloudModelLabel: String {
        cloudProvider.shortLabel(forModel: cloudModel)
    }

    public func toEnginePayload(networkOnline: Bool) -> BibSettingsEnginePayload {
        let activeBrain = effectiveBrainMode
        return BibSettingsEnginePayload(
            hotkey_behavior: hotkeyBehavior.rawValue,
            placement: placement.rawValue,
            launch_at_login: launchAtLogin,
            language: language.rawValue,
            voice_enabled: speakReplies,
            voice_volume: voiceVolume,
            mute_during_recording: muteDuringRecording,
            mic_device_uid: micDeviceUID,
            output_device_uid: outputDeviceUID,
            brain_mode: activeBrain.rawValue,
            local_tier: localModelTier.rawValue,
            cloud_enabled: (activeBrain != .offline || cloudBrainEnabled) && !offlineOnly,
            cloud_provider: cloudProvider.rawValue,
            cloud_model: cloudModel,
            cloud_routing_mode: cloudRoutingMode.rawValue,
            allow_screen_context_to_cloud: allowScreenContextToCloud,
            spicy_mode: spicyMode,
            roast_level: roastLevel.rawValue,
            approval_policy: approvalPolicy.rawValue,
            vonage_phone: vonagePhone,
            dry_run: dryRun,
            offline_only: offlineOnly,
            tavily_enabled: tavilyEnabled && !offlineOnly,
            clickhouse_memory_enabled: clickhouseMemoryEnabled,
            network_online: networkOnline,
            browser_mode_enabled: browserModeEnabled,
            browser_profile_name: browserProfileName.trimmingCharacters(in: .whitespacesAndNewlines),
            browser_profile_email: browserProfileEmail.trimmingCharacters(in: .whitespacesAndNewlines)
        )
    }
}

/// Wire payload pushed to `POST /api/settings` on the local Bib engine (`127.0.0.1:8765`).
public struct BibSettingsEnginePayload: Codable, Equatable, Sendable {
    public let hotkey_behavior: String
    public let placement: String
    public let launch_at_login: Bool
    public let language: String
    public let voice_enabled: Bool
    public let voice_volume: Double
    public let mute_during_recording: Bool
    public let mic_device_uid: String
    public let output_device_uid: String
    public let brain_mode: String
    public let local_tier: String
    public let cloud_enabled: Bool
    public let cloud_provider: String
    public let cloud_model: String
    public let cloud_routing_mode: String
    public let allow_screen_context_to_cloud: Bool
    public let spicy_mode: Bool
    public let roast_level: Int
    public let approval_policy: String
    public let vonage_phone: String
    public let dry_run: Bool
    public let offline_only: Bool
    public let tavily_enabled: Bool
    public let clickhouse_memory_enabled: Bool
    public let network_online: Bool
    public let browser_mode_enabled: Bool
    public let browser_profile_name: String
    public let browser_profile_email: String
}

// MARK: - UserDefaults Persistence (Never Stores API Keys)

public enum BibSettingsStorage {
    public static let defaultsKey = "dev.plov.bib.settings.v1"

    public static func load(from defaults: UserDefaults = .standard) -> BibSettings {
        guard let data = defaults.data(forKey: defaultsKey),
              let decoded = try? JSONDecoder().decode(BibSettings.self, from: data) else {
            return BibSettings()
        }
        return decoded
    }

    public static func save(_ settings: BibSettings, to defaults: UserDefaults = .standard) {
        guard let data = try? JSONEncoder().encode(settings) else { return }
        defaults.set(data, forKey: defaultsKey)
    }

    public static func reset(in defaults: UserDefaults = .standard) -> BibSettings {
        defaults.removeObject(forKey: defaultsKey)
        return BibSettings()
    }
}

// MARK: - Engine Response DTOs (Models & History)

public struct BibLocalModelInfo: Codable, Equatable, Sendable, Identifiable {
    public let id: String
    public let name: String
    public let subtitle: String
    public let kind: String
    public let downloaded: Bool
    public let download_state: String
    public let loaded: Bool
    public let active: Bool
    public let file_name: String
    public let size_mb: Double
    public let offline: Bool

    public init(
        id: String,
        name: String,
        subtitle: String,
        kind: String,
        downloaded: Bool,
        download_state: String,
        loaded: Bool,
        active: Bool,
        file_name: String,
        size_mb: Double,
        offline: Bool
    ) {
        self.id = id
        self.name = name
        self.subtitle = subtitle
        self.kind = kind
        self.downloaded = downloaded
        self.download_state = download_state
        self.loaded = loaded
        self.active = active
        self.file_name = file_name
        self.size_mb = size_mb
        self.offline = offline
    }

    public var formattedSize: String {
        if size_mb >= 1024 {
            return String(format: "%.1f GB", size_mb / 1024.0)
        }
        return String(format: "%.0f MB", size_mb)
    }

    public var statusBadge: String {
        if loaded && kind == "llm" { return "Loaded" }
        switch download_state {
        case "ready", "downloaded": return "Downloaded"
        case "fallback_cached": return "Alt Cached"
        default: return "Not Downloaded"
        }
    }
}

public struct BibCloudBrainStatus: Codable, Equatable, Sendable {
    public let brain_mode: String?
    public let enabled: Bool
    public let effective_enabled: Bool
    public let offline_only: Bool
    public let provider: String
    public let model: String
    public let model_label: String
    public let routing_mode: String
    public let allow_screen_context: Bool
    public let has_api_key: Bool
    public let has_anthropic_key: Bool
    public let has_gemini_key: Bool
    public let network_online: Bool
    public let handoff_status: String
    public let last_handoff_reason: String?
    public let fallback_count: Int
    public let cloud_answers_count: Int
}

public struct BibModelsStatusResponse: Codable, Equatable, Sendable {
    public let ok: Bool
    public let active_local_tier: String
    public let local_models: [BibLocalModelInfo]
    public let cloud_brain: BibCloudBrainStatus
}

public struct BibHistoryItem: Codable, Equatable, Sendable, Identifiable {
    public let ts: String
    public let app_name: String
    public let prompt: String
    public let action: String
    public let model_mode: String
    public let source_mode: String
    public let latency_ms: Double
    public let success: Bool
    public let bytes_sent_cloud: Int

    public var id: String { "\(ts)-\(app_name)-\(prompt.prefix(24))" }
    public var isOnline: Bool { source_mode == "online" || bytes_sent_cloud > 0 }
}

public struct BibHistoryResponse: Codable, Equatable, Sendable {
    public let ok: Bool
    public let engine: String
    public let recording_enabled: Bool
    public let total_actions: Int
    public let items: [BibHistoryItem]
}
