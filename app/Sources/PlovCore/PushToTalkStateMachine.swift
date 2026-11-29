import Foundation

/// Authorization posture for microphone or speech recognition permissions.
public enum SpeechPermissionStatus: String, Sendable, Equatable {
    case notDetermined
    case authorized
    case denied
    case restricted
}

/// Active local speech-to-text backend selected from device capabilities and permissions.
public enum SpeechRecognitionBackend: Sendable, Equatable {
    case appleOnDevice
    case whisperCLI
    case appleServerFallback
    case unavailable(reason: String)
}

/// Snapshot of macOS voice input permissions and offline STT capabilities.
public struct SpeechPermissionState: Sendable, Equatable {
    public var microphone: SpeechPermissionStatus
    public var speechRecognition: SpeechPermissionStatus
    public var onDeviceSupported: Bool
    public var whisperFallbackAvailable: Bool

    public init(
        microphone: SpeechPermissionStatus,
        speechRecognition: SpeechPermissionStatus,
        onDeviceSupported: Bool,
        whisperFallbackAvailable: Bool
    ) {
        self.microphone = microphone
        self.speechRecognition = speechRecognition
        self.onDeviceSupported = onDeviceSupported
        self.whisperFallbackAvailable = whisperFallbackAvailable
    }

    public var effectiveBackend: SpeechRecognitionBackend {
        switch microphone {
        case .denied, .restricted:
            return .unavailable(
                reason: "Microphone access is disabled. Enable Microphone in System Settings > Privacy & Security."
            )
        case .notDetermined, .authorized:
            break
        }

        switch speechRecognition {
        case .authorized:
            if onDeviceSupported {
                return .appleOnDevice
            }
            if whisperFallbackAvailable {
                return .whisperCLI
            }
            return .appleServerFallback
        case .denied, .restricted:
            if whisperFallbackAvailable {
                return .whisperCLI
            }
            return .unavailable(
                reason: "Speech Recognition is disabled and local whisper-cli is unavailable. Enable Speech Recognition in System Settings."
            )
        case .notDetermined:
            if onDeviceSupported {
                return .appleOnDevice
            }
            if whisperFallbackAvailable {
                return .whisperCLI
            }
            return .appleServerFallback
        }
    }

    public var canStartCapture: Bool {
        guard microphone == .authorized else { return false }
        if case .unavailable = effectiveBackend {
            return false
        }
        return true
    }

    public var needsAuthorizationPrompt: Bool {
        if microphone == .notDetermined {
            return true
        }
        if speechRecognition == .notDetermined && !whisperFallbackAvailable {
            return true
        }
        return false
    }

    public var guidanceMessage: String? {
        if case .unavailable(let reason) = effectiveBackend {
            return reason
        }
        return nil
    }

    /// The single macOS privacy switch that blocks voice capture, or `nil` when capture can start.
    public var blockingIssue: VoicePermissionIssue? {
        guard !canStartCapture else { return nil }
        if microphone != .authorized {
            return .microphone
        }
        return .speechRecognition
    }
}

/// A macOS privacy permission the user must turn on before Bib can listen or act.
public enum VoicePermissionIssue: String, Sendable, Equatable {
    case microphone
    case speechRecognition
    /// Reading the screen and pressing buttons for the user.
    case accessibility

    /// The System Settings > Privacy & Security pane that holds BIP's switch.
    public var paneName: String {
        switch self {
        case .microphone: "Microphone"
        case .speechRecognition: "Speech Recognition"
        case .accessibility: "Accessibility"
        }
    }

    /// Deep link into the matching System Settings > Privacy & Security pane.
    public var settingsURLString: String {
        switch self {
        case .microphone:
            "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone"
        case .speechRecognition:
            "x-apple.systempreferences:com.apple.preference.security?Privacy_SpeechRecognition"
        case .accessibility:
            "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"
        }
    }

    public var symbolName: String {
        switch self {
        case .microphone: "mic.slash.fill"
        case .speechRecognition: "waveform.badge.exclamationmark"
        case .accessibility: "hand.tap"
        }
    }

    public var title: String {
        switch self {
        case .microphone: "BIP can't hear you yet"
        case .speechRecognition: "Speech Recognition is off"
        case .accessibility: "BIP can't press buttons yet"
        }
    }

    /// Explains the fix. A bare executable (not launched as `Bib.app`) cannot receive a
    /// TCC prompt of its own: macOS attributes the request to the launching terminal.
    public func detail(isRunningFromAppBundle: Bool) -> String {
        guard isRunningFromAppBundle else {
            return "macOS can only ask BIP for this when launched as an app bundle, not a raw binary. Quit and relaunch with start-sample.sh."
        }
        switch self {
        case .microphone:
            return "Turn on BIP in Privacy & Security > Microphone, then tap the mic again."
        case .speechRecognition:
            return "Turn on BIP in Privacy & Security > Speech Recognition so BIP can transcribe on-device."
        case .accessibility:
            return "Turn on BIP in Privacy & Security > Accessibility so it can read your screen and click for you."
        }
    }
}

/// How the current voice listening session was triggered.
public enum PushToTalkSource: String, Sendable, Equatable {
    case hotkeyHold
    case micButton
    case micHold
}

/// State machine phase for Option+Space tap-vs-hold and Mic push-to-talk.
public enum PushToTalkPhase: Sendable, Equatable {
    case idle
    case pressingHotkey(startedAtMs: Int64)
    case listening(source: PushToTalkSource, transcript: String)
    case finalizing(transcript: String)
    case speaking
    case error(message: String)

    public var isListening: Bool {
        if case .listening = self { return true }
        return false
    }

    public var activeTranscript: String {
        switch self {
        case .listening(_, let transcript), .finalizing(let transcript):
            return transcript
        default:
            return ""
        }
    }
}

/// Inputs driving `PushToTalkStateMachine`.
public enum PushToTalkEvent: Sendable, Equatable {
    case hotkeyDown(atMs: Int64, isBibSpeaking: Bool)
    case hotkeyHoldTimerFired(atMs: Int64, isBibSpeaking: Bool)
    case hotkeyUp(atMs: Int64)
    case micButtonTapped(isBibSpeaking: Bool)
    case micButtonHoldStarted(isBibSpeaking: Bool)
    case micButtonHoldEnded
    case partialTranscript(String)
    case silenceEndpointReached
    case finalTranscriptReady(String)
    case playbackStarted
    case playbackFinished
    case cancel
    case permissionDenied(message: String)
}

/// Side effects emitted deterministically by `PushToTalkStateMachine`.
public enum PushToTalkEffect: Sendable, Equatable {
    case stopPlayback
    case openCommandHUD
    case startListening(source: PushToTalkSource)
    case stopListeningAndFinalize
    case submitVoiceTurn(transcript: String)
    case cancelListening
}

/// Deterministic state machine separating Option+Space quick tap (Command HUD)
/// from Option+Space hold (>= ~220ms Push-to-Talk), click-to-talk Mic toggle,
/// silence endpointing, and immediate barge-in cancellation when Bib is speaking.
public struct PushToTalkStateMachine: Sendable, Equatable {
    public let holdThresholdMs: Int64
    public private(set) var phase: PushToTalkPhase = .idle

    public init(holdThresholdMs: Int64 = 220) {
        self.holdThresholdMs = max(80, holdThresholdMs)
    }

    @discardableResult
    public mutating func handle(_ event: PushToTalkEvent) -> [PushToTalkEffect] {
        switch event {
        case .hotkeyDown(let atMs, let isBibSpeaking):
            switch phase {
            case .pressingHotkey:
                // Ignore repeated keyDown events while holding Option+Space.
                return []
            case .listening:
                // Pressing hotkey while already listening via mic button finalizes cleanly.
                return []
            case .speaking:
                phase = .pressingHotkey(startedAtMs: atMs)
                return isBibSpeaking ? [] : []
            case .idle, .finalizing, .error:
                phase = .pressingHotkey(startedAtMs: atMs)
                return []
            }

        case .hotkeyHoldTimerFired(let atMs, let isBibSpeaking):
            guard case .pressingHotkey(let startedAtMs) = phase else {
                return []
            }
            guard (atMs - startedAtMs) >= holdThresholdMs else {
                return []
            }
            phase = .listening(source: .hotkeyHold, transcript: "")
            if isBibSpeaking {
                return [.stopPlayback, .startListening(source: .hotkeyHold)]
            }
            return [.startListening(source: .hotkeyHold)]

        case .hotkeyUp(let atMs):
            switch phase {
            case .pressingHotkey(let startedAtMs):
                let elapsed = atMs - startedAtMs
                phase = .idle
                if elapsed < holdThresholdMs {
                    return [.openCommandHUD]
                }
                // Release occurred right at threshold without timer firing: treat as quick tap.
                return [.openCommandHUD]

            case .listening(let source, let transcript) where source == .hotkeyHold:
                phase = .finalizing(transcript: transcript)
                return [.stopListeningAndFinalize]

            default:
                return []
            }

        case .micButtonTapped(let isBibSpeaking):
            switch phase {
            case .listening(_, let transcript):
                let trimmed = transcript.trimmingCharacters(in: .whitespacesAndNewlines)
                if trimmed.isEmpty {
                    phase = .idle
                    return [.cancelListening]
                }
                phase = .finalizing(transcript: trimmed)
                return [.stopListeningAndFinalize]

            case .finalizing:
                phase = .idle
                return [.cancelListening]

            case .speaking:
                phase = .listening(source: .micButton, transcript: "")
                return [.stopPlayback, .startListening(source: .micButton)]

            case .idle, .pressingHotkey, .error:
                phase = .listening(source: .micButton, transcript: "")
                if isBibSpeaking {
                    return [.stopPlayback, .startListening(source: .micButton)]
                }
                return [.startListening(source: .micButton)]
            }

        case .micButtonHoldStarted(let isBibSpeaking):
            let shouldBargeIn = isBibSpeaking || phase == .speaking
            phase = .listening(source: .micHold, transcript: "")
            if shouldBargeIn {
                return [.stopPlayback, .startListening(source: .micHold)]
            }
            return [.startListening(source: .micHold)]

        case .micButtonHoldEnded:
            guard case .listening(let source, let transcript) = phase, source == .micHold else {
                return []
            }
            phase = .finalizing(transcript: transcript)
            return [.stopListeningAndFinalize]

        case .partialTranscript(let text):
            guard case .listening(let source, _) = phase else {
                return []
            }
            phase = .listening(source: source, transcript: text)
            return []

        case .silenceEndpointReached:
            guard case .listening(_, let transcript) = phase else {
                return []
            }
            let trimmed = transcript.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !trimmed.isEmpty else {
                return []
            }
            phase = .finalizing(transcript: trimmed)
            return [.stopListeningAndFinalize]

        case .finalTranscriptReady(let text):
            let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
            let fallback: String = switch phase {
            case .listening(_, let current), .finalizing(let current):
                current.trimmingCharacters(in: .whitespacesAndNewlines)
            default:
                ""
            }
            let resolved = trimmed.isEmpty ? fallback : trimmed
            phase = .idle
            guard !resolved.isEmpty else {
                return []
            }
            return [.submitVoiceTurn(transcript: resolved)]

        case .playbackStarted:
            if !phase.isListening {
                phase = .speaking
            }
            return []

        case .playbackFinished:
            if phase == .speaking {
                phase = .idle
            }
            return []

        case .cancel:
            switch phase {
            case .listening, .finalizing:
                phase = .idle
                return [.cancelListening]
            case .speaking:
                phase = .idle
                return [.stopPlayback]
            case .idle, .pressingHotkey, .error:
                phase = .idle
                return []
            }

        case .permissionDenied(let message):
            phase = .error(message: message)
            return [.cancelListening]
        }
    }
}
