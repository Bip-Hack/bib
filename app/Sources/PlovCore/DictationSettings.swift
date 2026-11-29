import Foundation

/// Configurable global hotkey for offline Whisper dictation, intentionally distinct
/// from Bib's Option+Space voice-agent shortcut and Control+Option lasso gesture.
public enum DictationHotkey: String, Codable, Sendable, Equatable, CaseIterable, Identifiable {
    case rightOption
    case fnGlobe
    case rightCommand
    case optionD
    case controlShiftSpace

    public var id: String { rawValue }

    public var displayName: String {
        switch self {
        case .rightOption: "Right Option (Right ⌥)"
        case .fnGlobe: "Fn / Globe Key"
        case .rightCommand: "Right Command (Right ⌘)"
        case .optionD: "Option + D (⌥D)"
        case .controlShiftSpace: "Control + Shift + Space (⌃⇧Space)"
        }
    }

    public var shortBadge: String {
        switch self {
        case .rightOption: "Right ⌥"
        case .fnGlobe: "Fn / 🌐"
        case .rightCommand: "Right ⌘"
        case .optionD: "⌥D"
        case .controlShiftSpace: "⌃⇧Space"
        }
    }

    /// Modifier-only bindings continue receiving `flagsChanged` events even while macOS
    /// Secure Event Input is active (matching Handy's macOS shortcut insight).
    public var isModifierOnly: Bool {
        switch self {
        case .rightOption, .fnGlobe, .rightCommand: true
        case .optionD, .controlShiftSpace: false
        }
    }

    /// Hardware macOS virtual key code.
    public var keyCode: UInt16 {
        switch self {
        case .rightOption: 61
        case .fnGlobe: 63
        case .rightCommand: 54
        case .optionD: 2
        case .controlShiftSpace: 49
        }
    }
}

/// How the dictation hotkey starts and stops recording (ported from Handy's `ShortcutActivation`).
public enum DictationActivationMode: String, Codable, Sendable, Equatable, CaseIterable, Identifiable {
    case pushToTalk
    case toggle
    case holdOrToggle

    public var id: String { rawValue }

    public var displayName: String {
        switch self {
        case .pushToTalk: "Push to Talk (Hold)"
        case .toggle: "Toggle (Press to Start / Stop)"
        case .holdOrToggle: "Hold or Tap-to-Toggle"
        }
    }
}

/// Spoken language passed to `whisper.cpp`.
public enum DictationLanguage: String, Codable, Sendable, Equatable, CaseIterable, Identifiable {
    case auto = "auto"
    case german = "de"
    case english = "en"
    case turkish = "tr"

    public var id: String { rawValue }

    public var whisperCode: String { rawValue }

    public var displayName: String {
        switch self {
        case .auto: "Auto-detect"
        case .german: "Deutsch (DE)"
        case .english: "English (EN)"
        case .turkish: "Türkçe (TR)"
        }
    }

    public var shortBadge: String {
        switch self {
        case .auto: "AUTO"
        case .german: "DE"
        case .english: "EN"
        case .turkish: "TR"
        }
    }
}

/// Supported `ggml-large-v3-turbo` quantizations from `ggerganov/whisper.cpp`.
public enum WhisperModelVariant: String, Codable, Sendable, Equatable, CaseIterable, Identifiable {
    case largeV3TurboQ5_0 = "ggml-large-v3-turbo-q5_0"
    case largeV3TurboQ8_0 = "ggml-large-v3-turbo-q8_0"
    case largeV3TurboF16 = "ggml-large-v3-turbo"

    public var id: String { rawValue }

    public var filename: String {
        "\(rawValue).bin"
    }

    public var displayName: String {
        switch self {
        case .largeV3TurboQ5_0: "Whisper Large v3 Turbo · Q5_0 (547 MB, Recommended)"
        case .largeV3TurboQ8_0: "Whisper Large v3 Turbo · Q8_0 (834 MB, High Accuracy)"
        case .largeV3TurboF16: "Whisper Large v3 Turbo · F16 (1.51 GB, Full Precision)"
        }
    }

    public var shortLabel: String {
        switch self {
        case .largeV3TurboQ5_0: "Turbo Q5_0"
        case .largeV3TurboQ8_0: "Turbo Q8_0"
        case .largeV3TurboF16: "Turbo F16"
        }
    }

    public var expectedBytes: Int64 {
        switch self {
        case .largeV3TurboQ5_0: 574_041_195
        case .largeV3TurboQ8_0: 874_188_075
        case .largeV3TurboF16: 1_624_555_275
        }
    }

    public var downloadURL: URL {
        URL(string: "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/\(filename)")!
    }
}

/// Strategy used to insert dictated text into the focused macOS application.
public enum DictationPasteMethod: String, Codable, Sendable, Equatable, CaseIterable, Identifiable {
    case clipboardCmdV
    case directTyping
    case clipboardOnly

    public var id: String { rawValue }

    public var displayName: String {
        switch self {
        case .clipboardCmdV: "Clipboard + Cmd-V (Restore Clipboard)"
        case .directTyping: "Direct Keystroke Typing"
        case .clipboardOnly: "Copy to Clipboard Only"
        }
    }
}

/// Post-paste clipboard behavior (ported from Handy's `ClipboardHandling`).
public enum DictationClipboardHandling: String, Codable, Sendable, Equatable, CaseIterable, Identifiable {
    case restorePrevious
    case keepTranscript

    public var id: String { rawValue }

    public var displayName: String {
        switch self {
        case .restorePrevious: "Restore Previous Clipboard"
        case .keepTranscript: "Keep Transcript on Clipboard"
        }
    }
}

/// Complete, `Codable` dictation settings contract shared across Bib's dictation pipeline
/// and external settings / cloud-sync surfaces (`bib-settings-cloud`).
public struct DictationSettings: Codable, Sendable, Equatable {
    public static let schemaVersion: Int = 1
    public static let userDefaultsKey: String = "dev.plov.dictation.settings.v1"

    public var schemaVersion: Int
    public var isEnabled: Bool
    public var hotkey: DictationHotkey
    public var activationMode: DictationActivationMode
    public var holdThresholdMs: Int64
    public var language: DictationLanguage
    public var modelVariant: WhisperModelVariant
    public var vadEnabled: Bool
    public var pasteMethod: DictationPasteMethod
    public var clipboardHandling: DictationClipboardHandling
    public var appendTrailingSpace: Bool
    public var autoSubmitReturn: Bool
    public var filterFillerWords: Bool
    public var customWords: [String]
    public var bibWakeWordRoutingEnabled: Bool
    public var bibWakePrefixes: [String]
    public var modelIdleUnloadSeconds: Int
    public var historyLimit: Int
    public var whisperServerPort: Int
    public var useGPU: Bool

    public init(
        schemaVersion: Int = DictationSettings.schemaVersion,
        isEnabled: Bool = true,
        hotkey: DictationHotkey = .rightOption,
        activationMode: DictationActivationMode = .pushToTalk,
        holdThresholdMs: Int64 = 350,
        language: DictationLanguage = .auto,
        modelVariant: WhisperModelVariant = .largeV3TurboQ5_0,
        vadEnabled: Bool = true,
        pasteMethod: DictationPasteMethod = .clipboardCmdV,
        clipboardHandling: DictationClipboardHandling = .restorePrevious,
        appendTrailingSpace: Bool = false,
        autoSubmitReturn: Bool = false,
        filterFillerWords: Bool = false,
        customWords: [String] = [],
        bibWakeWordRoutingEnabled: Bool = true,
        bibWakePrefixes: [String] = ["hey bip", "bip", "hey bib", "bib"],
        modelIdleUnloadSeconds: Int = 300,
        historyLimit: Int = 200,
        whisperServerPort: Int = 8178,
        useGPU: Bool = true
    ) {
        self.schemaVersion = schemaVersion
        self.isEnabled = isEnabled
        self.hotkey = hotkey
        self.activationMode = activationMode
        self.holdThresholdMs = max(120, min(2_000, holdThresholdMs))
        self.language = language
        self.modelVariant = modelVariant
        self.vadEnabled = vadEnabled
        self.pasteMethod = pasteMethod
        self.clipboardHandling = clipboardHandling
        self.appendTrailingSpace = appendTrailingSpace
        self.autoSubmitReturn = autoSubmitReturn
        self.filterFillerWords = filterFillerWords
        self.customWords = customWords
        self.bibWakeWordRoutingEnabled = bibWakeWordRoutingEnabled
        self.bibWakePrefixes = bibWakePrefixes
        self.modelIdleUnloadSeconds = max(0, modelIdleUnloadSeconds)
        self.historyLimit = max(10, min(2_000, historyLimit))
        self.whisperServerPort = (1024...65535).contains(whisperServerPort) ? whisperServerPort : 8178
        self.useGPU = useGPU
    }

    public static let `default` = DictationSettings()

    /// Validates and clamps any untrusted values imported from disk or cloud sync.
    public func normalized() -> DictationSettings {
        DictationSettings(
            schemaVersion: Self.schemaVersion,
            isEnabled: isEnabled,
            hotkey: hotkey,
            activationMode: activationMode,
            holdThresholdMs: holdThresholdMs,
            language: language,
            modelVariant: modelVariant,
            vadEnabled: vadEnabled,
            pasteMethod: pasteMethod,
            clipboardHandling: clipboardHandling,
            appendTrailingSpace: appendTrailingSpace,
            autoSubmitReturn: autoSubmitReturn,
            filterFillerWords: filterFillerWords,
            customWords: customWords
                .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
                .filter { !$0.isEmpty },
            bibWakeWordRoutingEnabled: bibWakeWordRoutingEnabled,
            bibWakePrefixes: bibWakePrefixes
                .map { $0.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() }
                .filter { !$0.isEmpty },
            modelIdleUnloadSeconds: modelIdleUnloadSeconds,
            historyLimit: historyLimit,
            whisperServerPort: whisperServerPort,
            useGPU: useGPU
        )
    }

    public func encodedJSONData() throws -> Data {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        return try encoder.encode(self)
    }

    public static func decoded(from data: Data) throws -> DictationSettings {
        let decoder = JSONDecoder()
        return try decoder.decode(DictationSettings.self, from: data).normalized()
    }
}

/// Download and availability state for the selected Whisper model.
public enum DictationModelStatus: Sendable, Equatable {
    case notDownloaded(variant: WhisperModelVariant)
    case downloading(variant: WhisperModelVariant, progress: Double, bytesReceived: Int64, totalBytes: Int64)
    case ready(variant: WhisperModelVariant, path: String)
    case error(message: String)

    public var isReady: Bool {
        if case .ready = self { return true }
        return false
    }

    public var isDownloading: Bool {
        if case .downloading = self { return true }
        return false
    }
}

/// High-level UI phase for the floating dictation indicator and menu bar.
public enum DictationPhase: Sendable, Equatable {
    case idle
    case downloadingModel(variant: WhisperModelVariant, progress: Double, bytesReceived: Int64, totalBytes: Int64)
    case recording(locked: Bool)
    case transcribing
    case pasting
    case completed(summary: String, latencyMs: Int)
    case error(message: String)

    public var isRecording: Bool {
        if case .recording = self { return true }
        return false
    }

    public var isBusy: Bool {
        switch self {
        case .downloadingModel, .recording, .transcribing, .pasting:
            true
        case .idle, .completed, .error:
            false
        }
    }
}
