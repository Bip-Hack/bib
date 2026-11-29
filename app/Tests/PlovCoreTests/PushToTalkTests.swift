import PlovCore
import Testing

@Suite("PushToTalkStateMachine")
struct PushToTalkTests {
    @Test("Quick Option+Space tap (<220ms) opens CommandHUD without listening")
    func quickTapOpensCommandHUD() {
        var machine = PushToTalkStateMachine(holdThresholdMs: 220)

        let downEffects = machine.handle(.hotkeyDown(atMs: 1_000, isBibSpeaking: false))
        #expect(downEffects.isEmpty)
        #expect(machine.phase == .pressingHotkey(startedAtMs: 1_000))

        // Key-repeat events while pressing must be ignored cleanly.
        let repeatEffects = machine.handle(.hotkeyDown(atMs: 1_080, isBibSpeaking: false))
        #expect(repeatEffects.isEmpty)

        // Release at 120ms (<220ms threshold) opens CommandHUD.
        let upEffects = machine.handle(.hotkeyUp(atMs: 1_120))
        #expect(upEffects == [.openCommandHUD])
        #expect(machine.phase == .idle)
    }

    @Test("Hold Option+Space (>=220ms) starts Push-to-Talk and finalizes on release")
    func holdStartsPushToTalkAndSubmitsOnRelease() {
        var machine = PushToTalkStateMachine(holdThresholdMs: 220)

        #expect(machine.handle(.hotkeyDown(atMs: 2_000, isBibSpeaking: false)).isEmpty)

        // Firing before 220ms does not enter listening prematurely.
        #expect(machine.handle(.hotkeyHoldTimerFired(atMs: 2_150, isBibSpeaking: false)).isEmpty)
        #expect(machine.phase == .pressingHotkey(startedAtMs: 2_000))

        // At 220ms, Push-to-Talk listening starts immediately.
        let startEffects = machine.handle(.hotkeyHoldTimerFired(atMs: 2_220, isBibSpeaking: false))
        #expect(startEffects == [.startListening(source: .hotkeyHold)])
        #expect(machine.phase == .listening(source: .hotkeyHold, transcript: ""))

        // Live partial transcripts update state without side effects.
        #expect(machine.handle(.partialTranscript("Hey Bib what is the weather")).isEmpty)
        #expect(machine.phase == .listening(source: .hotkeyHold, transcript: "Hey Bib what is the weather"))

        // Key release immediately finalizes.
        let releaseEffects = machine.handle(.hotkeyUp(atMs: 3_100))
        #expect(releaseEffects == [.stopListeningAndFinalize])
        #expect(machine.phase == .finalizing(transcript: "Hey Bib what is the weather"))

        // Final transcript triggers streaming voice turn submission.
        let submitEffects = machine.handle(.finalTranscriptReady("Hey Bib, what is the weather?"))
        #expect(submitEffects == [.submitVoiceTurn(transcript: "Hey Bib, what is the weather?")])
        #expect(machine.phase == .idle)
    }

    @Test("Barge-in immediately stops active Bib Phonon playback before listening")
    func bargeInCancelsPlaybackBeforeListening() {
        var machine = PushToTalkStateMachine(holdThresholdMs: 220)
        _ = machine.handle(.playbackStarted)
        #expect(machine.phase == .speaking)

        // Mic button tap while Bib is speaking must emit .stopPlayback BEFORE .startListening.
        let micEffects = machine.handle(.micButtonTapped(isBibSpeaking: true))
        #expect(micEffects == [.stopPlayback, .startListening(source: .micButton)])
        #expect(machine.phase == .listening(source: .micButton, transcript: ""))

        // Reset and verify Option+Space hold barge-in as well.
        _ = machine.handle(.cancel)
        _ = machine.handle(.playbackStarted)
        _ = machine.handle(.hotkeyDown(atMs: 5_000, isBibSpeaking: true))
        let holdBargeIn = machine.handle(.hotkeyHoldTimerFired(atMs: 5_240, isBibSpeaking: true))
        #expect(holdBargeIn == [.stopPlayback, .startListening(source: .hotkeyHold)])
        #expect(machine.phase == .listening(source: .hotkeyHold, transcript: ""))
    }

    @Test("Silence endpointing finalizes only after speech is captured")
    func silenceEndpointRequiresNonEmptyTranscript() {
        var machine = PushToTalkStateMachine(holdThresholdMs: 220)
        _ = machine.handle(.micButtonTapped(isBibSpeaking: false))

        // Silence before any words were heard does not stop listening.
        #expect(machine.handle(.silenceEndpointReached).isEmpty)
        #expect(machine.phase == .listening(source: .micButton, transcript: ""))

        // Once partial transcript exists, silence finalizes immediately.
        _ = machine.handle(.partialTranscript("Tell me a short joke"))
        let endpointEffects = machine.handle(.silenceEndpointReached)
        #expect(endpointEffects == [.stopListeningAndFinalize])

        // Empty final callback falls back to the captured partial transcript.
        let submitEffects = machine.handle(.finalTranscriptReady(""))
        #expect(submitEffects == [.submitVoiceTurn(transcript: "Tell me a short joke")])
    }

    @Test("Permission handling selects on-device Apple STT, falls back to whisper-cli, and surfaces denied states")
    func speechPermissionResolutionAndErrorHandling() {
        let appleOnDevice = SpeechPermissionState(
            microphone: .authorized,
            speechRecognition: .authorized,
            onDeviceSupported: true,
            whisperFallbackAvailable: true
        )
        #expect(appleOnDevice.effectiveBackend == .appleOnDevice)
        #expect(appleOnDevice.canStartCapture == true)
        #expect(appleOnDevice.guidanceMessage == nil)

        // If Apple Speech Recognition is denied/unavailable, gracefully fall back to offline whisper-cli.
        let whisperFallback = SpeechPermissionState(
            microphone: .authorized,
            speechRecognition: .denied,
            onDeviceSupported: false,
            whisperFallbackAvailable: true
        )
        #expect(whisperFallback.effectiveBackend == .whisperCLI)
        #expect(whisperFallback.canStartCapture == true)

        // If Microphone itself is denied, capture is blocked with actionable guidance.
        let micDenied = SpeechPermissionState(
            microphone: .denied,
            speechRecognition: .authorized,
            onDeviceSupported: true,
            whisperFallbackAvailable: true
        )
        #expect(micDenied.canStartCapture == false)
        #expect(micDenied.guidanceMessage?.contains("Microphone") == true)

        // State machine transitions cleanly to .error and cancels capture on permissionDenied.
        var machine = PushToTalkStateMachine()
        _ = machine.handle(.micButtonTapped(isBibSpeaking: false))
        let denyEffects = machine.handle(.permissionDenied(message: micDenied.guidanceMessage ?? "Denied"))
        #expect(denyEffects == [.cancelListening])
        #expect(machine.phase == .error(message: micDenied.guidanceMessage ?? "Denied"))
    }

    @Test("Blocking permission issue names the exact System Settings pane to open")
    func blockingIssueDeepLinksToMatchingPrivacyPane() {
        let ready = SpeechPermissionState(
            microphone: .authorized,
            speechRecognition: .authorized,
            onDeviceSupported: true,
            whisperFallbackAvailable: false
        )
        #expect(ready.blockingIssue == nil)

        let micDenied = SpeechPermissionState(
            microphone: .denied,
            speechRecognition: .authorized,
            onDeviceSupported: true,
            whisperFallbackAvailable: true
        )
        #expect(micDenied.blockingIssue == .microphone)
        #expect(micDenied.blockingIssue?.settingsURLString.hasSuffix("Privacy_Microphone") == true)

        // A prompt that never resolved (for example a bare binary under a terminal) still blocks on the mic.
        let micUndetermined = SpeechPermissionState(
            microphone: .notDetermined,
            speechRecognition: .notDetermined,
            onDeviceSupported: true,
            whisperFallbackAvailable: false
        )
        #expect(micUndetermined.blockingIssue == .microphone)

        let speechDenied = SpeechPermissionState(
            microphone: .authorized,
            speechRecognition: .denied,
            onDeviceSupported: true,
            whisperFallbackAvailable: false
        )
        #expect(speechDenied.blockingIssue == .speechRecognition)
        #expect(speechDenied.blockingIssue?.settingsURLString.hasSuffix("Privacy_SpeechRecognition") == true)

        // Denied Speech Recognition with local whisper-cli available is not a blocker.
        let speechDeniedWithWhisper = SpeechPermissionState(
            microphone: .authorized,
            speechRecognition: .denied,
            onDeviceSupported: true,
            whisperFallbackAvailable: true
        )
        #expect(speechDeniedWithWhisper.blockingIssue == nil)

        #expect(VoicePermissionIssue.microphone.detail(isRunningFromAppBundle: false).contains("start-sample.sh"))
        #expect(VoicePermissionIssue.microphone.detail(isRunningFromAppBundle: false).contains("BIP"))
        #expect(VoicePermissionIssue.microphone.detail(isRunningFromAppBundle: true).contains("Microphone"))
    }

    @Test("Accessibility is a permission the notch can ask for, pointing at its own pane")
    func accessibilityPermissionIssue() {
        let issue = VoicePermissionIssue.accessibility
        #expect(issue.settingsURLString.hasSuffix("Privacy_Accessibility"))
        #expect(issue.paneName == "Accessibility")
        #expect(issue.detail(isRunningFromAppBundle: true).contains("Accessibility"))
        #expect(VoicePermissionIssue.microphone.paneName == "Microphone")
    }
}
