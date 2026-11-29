import AppKit
@preconcurrency import AVFoundation
import Foundation
import os
import PlovCore
@preconcurrency import Speech

/// Thread-safe accumulator for 16 kHz mono PCM16 audio used by the local `whisper-cli` fallback.
final class WhisperPCMBuffer: Sendable {
    private let storage = OSAllocatedUnfairLock(initialState: [Int16]())

    func append(buffer: AVAudioPCMBuffer) {
        guard let channelData = buffer.floatChannelData else { return }
        let frameCount = Int(buffer.frameLength)
        guard frameCount > 0 else { return }
        let sourceRate = buffer.format.sampleRate
        guard sourceRate > 0 else { return }

        let samples = UnsafeBufferPointer(start: channelData[0], count: frameCount)
        let targetRate = 16_000.0
        let ratio = sourceRate / targetRate
        let outCount = max(1, Int(Double(frameCount) / ratio))

        var resampled = [Int16]()
        resampled.reserveCapacity(outCount)
        for index in 0..<outCount {
            let srcPos = min(frameCount - 1, Int(Double(index) * ratio))
            let clamped = max(-1.0, min(1.0, samples[srcPos]))
            resampled.append(Int16(clamped * 32767.0))
        }

        let samplesToAppend = resampled
        storage.withLock { pcm in
            // Cap buffer at ~45 seconds of 16 kHz mono audio to keep memory bounded.
            if pcm.count < 16_000 * 45 {
                pcm.append(contentsOf: samplesToAppend)
            }
        }
    }

    func reset() {
        storage.withLock { $0.removeAll(keepingCapacity: false) }
    }

    func buildWAVData() -> Data {
        let pcm = storage.withLock { $0 }
        guard !pcm.isEmpty else { return Data() }

        let sampleRate: UInt32 = 16_000
        let numChannels: UInt16 = 1
        let bitsPerSample: UInt16 = 16
        let byteRate: UInt32 = sampleRate * UInt32(numChannels) * UInt32(bitsPerSample / 8)
        let blockAlign: UInt16 = numChannels * (bitsPerSample / 8)
        let dataByteCount = UInt32(pcm.count * MemoryLayout<Int16>.size)
        let riffChunkSize = 36 + dataByteCount

        var data = Data(capacity: Int(44 + dataByteCount))
        data.append(contentsOf: "RIFF".utf8)
        data.append(contentsOf: withUnsafeBytes(of: riffChunkSize.littleEndian) { Array($0) })
        data.append(contentsOf: "WAVE".utf8)
        data.append(contentsOf: "fmt ".utf8)
        data.append(contentsOf: withUnsafeBytes(of: UInt32(16).littleEndian) { Array($0) })
        data.append(contentsOf: withUnsafeBytes(of: UInt16(1).littleEndian) { Array($0) })
        data.append(contentsOf: withUnsafeBytes(of: numChannels.littleEndian) { Array($0) })
        data.append(contentsOf: withUnsafeBytes(of: sampleRate.littleEndian) { Array($0) })
        data.append(contentsOf: withUnsafeBytes(of: byteRate.littleEndian) { Array($0) })
        data.append(contentsOf: withUnsafeBytes(of: blockAlign.littleEndian) { Array($0) })
        data.append(contentsOf: withUnsafeBytes(of: bitsPerSample.littleEndian) { Array($0) })
        data.append(contentsOf: "data".utf8)
        data.append(contentsOf: withUnsafeBytes(of: dataByteCount.littleEndian) { Array($0) })
        pcm.withUnsafeBytes { raw in
            data.append(raw.bindMemory(to: UInt8.self))
        }
        return data
    }
}

/// Live microphone level shared between the realtime audio tap (writer) and the
/// listening meter (reader). A lock instead of `@MainActor` state keeps the tap from
/// hopping to the main thread ~40 times per second just to animate bars.
final class VoiceInputLevel: Sendable {
    private let storage = OSAllocatedUnfairLock(initialState: Float(0))

    /// Normalized 0...1 loudness of the most recent buffer.
    var current: Float {
        storage.withLock { $0 }
    }

    /// Maps buffer RMS onto a perceptual 0...1 scale (-50 dBFS -> 0, -10 dBFS -> 1).
    func update(rms: Float) {
        let decibels = 20 * log10f(max(rms, 0.000_01))
        let normalized = min(1, max(0, (decibels + 50) / 40))
        storage.withLock { $0 = normalized }
    }

    func reset() {
        storage.withLock { $0 = 0 }
    }
}

/// On-device streaming Push-to-Talk & Click-to-Talk controller for Bib.
///
/// - Hold `Option+Space` (>= 220ms) or click the Mic button to speak.
/// - Immediately cancels any playing Phonon utterance (barge-in) before opening the mic.
/// - Streams live partial transcripts via Apple `SFSpeechRecognizer` with
///   `requiresOnDeviceRecognition = true` whenever supported, with fast silence
///   endpointing and graceful offline fallback to local `whisper-cli`.
/// - Submits the finalized transcript directly to `POST /api/voice/stream-turn`
///   so Bib responds on the very first sentence (<1s end-of-speech -> first audio).
///
/// Concurrency: AVFoundation and Speech invoke their callbacks on private realtime or
/// background queues. A closure written inline in this `@MainActor` class inherits
/// MainActor isolation, and the Swift 6 runtime traps (`_dispatch_assert_queue_fail`)
/// the moment such a closure runs off the main thread. Every callback handed to those
/// frameworks is therefore built in a `nonisolated static` helper that only touches
/// `Sendable` state and hops back with `Task { @MainActor in ... }`.
@MainActor
final class SpeechInputController {
    private let logger = Logger(subsystem: "dev.plov.app", category: "SpeechInput")
    private let state: PlovAppState
    private let onOpenCommandHUD: @MainActor () -> Void
    private let onPresentVoicePanel: @MainActor () -> Void
    private let onDismissVoicePanel: @MainActor () -> Void
    /// Whether the glass panel was already open when this voice turn started, so an empty
    /// turn returns to the previous state instead of closing a panel the user opened.
    private var panelWasOpenBeforeVoice: Bool = false
    private let onSyncOverlay: @MainActor () -> Void
    private let onVoicePermissionIssue: @MainActor (VoicePermissionIssue) -> Void
    private let settingsProvider: @MainActor () -> BibSettings
    private var previousSystemMutedBeforeRecording: Bool?

    private var stateMachine = PushToTalkStateMachine(holdThresholdMs: 220)
    private var holdTimerTask: Task<Void, Never>?
    private var lassoHoldTimerTask: Task<Void, Never>?
    private var lassoPollTask: Task<Void, Never>?
    private var silenceTimerTask: Task<Void, Never>?
    private var finalizeTimeoutTask: Task<Void, Never>?
    private var streamTurnTask: Task<Void, Never>?
    private var globalLassoMouseMonitor: Any?
    private var localLassoMouseMonitor: Any?
    private var isLassoHotkeyHeld: Bool = false
    private var pendingLassoRect: TargetRect?
    private var capturedFrontmostPID: Int32?
    private var capturedFrontmostAppName: String?

    private var audioEngine: AVAudioEngine?
    private var speechRecognizer: SFSpeechRecognizer?
    private var recognitionRequest: SFSpeechAudioBufferRecognitionRequest?
    private var recognitionTask: SFSpeechRecognitionTask?
    private var activeSessionID: UUID?
    private var activeBackend: SpeechRecognitionBackend = .appleOnDevice
    private var activeSource: PushToTalkSource = .hotkeyHold
    private var latestTranscript: String = ""
    private var didHearSpeechActivity: Bool = false {
        didSet {
            if didHearSpeechActivity, state.isVoiceInputSilent {
                state.isVoiceInputSilent = false
            }
        }
    }
    private var silenceWarningTask: Task<Void, Never>?
    /// How long an open mic may stay quiet before BIP says it can't hear anything.
    static let silenceWarningDelay: Duration = .seconds(3)
    private let whisperPCMBuffer = WhisperPCMBuffer()

    private let silenceEndpointMs: Int = 750
    private let releaseFinalizationCapMs: Int = 140
    private nonisolated static let speechActivityRMSThreshold: Float = 0.015
    private static let permissionPromptMessage = "Allow BIP to use the microphone"
    private static let listeningMessage = "BIP is listening..."

    init(
        state: PlovAppState,
        onOpenCommandHUD: @escaping @MainActor () -> Void,
        onPresentVoicePanel: @escaping @MainActor () -> Void,
        onDismissVoicePanel: @escaping @MainActor () -> Void,
        onSyncOverlay: @escaping @MainActor () -> Void,
        onVoicePermissionIssue: @escaping @MainActor (VoicePermissionIssue) -> Void,
        settingsProvider: @escaping @MainActor () -> BibSettings = { BibSettings() }
    ) {
        self.state = state
        self.onOpenCommandHUD = onOpenCommandHUD
        self.onPresentVoicePanel = onPresentVoicePanel
        self.onDismissVoicePanel = onDismissVoicePanel
        self.onSyncOverlay = onSyncOverlay
        self.onVoicePermissionIssue = onVoicePermissionIssue
        self.settingsProvider = settingsProvider
    }

    /// `true` when launched as `Bib.app` through LaunchServices, so TCC prompts are attributed to Bib.
    static var isRunningFromAppBundle: Bool {
        Bundle.main.bundleURL.pathExtension == "app"
    }

    // MARK: - Hotkey & Mic Entry Points

    func handleOptionSpaceDown() {
        let behavior = settingsProvider().hotkeyBehavior
        if behavior == .toggle {
            handleMicButtonTap()
            return
        }
        captureForegroundTargetApp()
        pendingLassoRect = nil
        let now = Self.nowMs()
        let effects = stateMachine.handle(.hotkeyDown(atMs: now, isBibSpeaking: state.isVoiceSpeaking))
        apply(effects: effects)

        guard case .pressingHotkey = stateMachine.phase else { return }
        holdTimerTask?.cancel()
        // In explicit Hold mode, start listening immediately instead of waiting for tap threshold.
        let delayMs = behavior == .hold ? 15 : stateMachine.holdThresholdMs
        holdTimerTask = Task { @MainActor [weak self] in
            try? await Task.sleep(for: .milliseconds(delayMs))
            guard !Task.isCancelled, let self else { return }
            let fired = self.stateMachine.handle(
                .hotkeyHoldTimerFired(atMs: Self.nowMs(), isBibSpeaking: self.state.isVoiceSpeaking)
            )
            self.apply(effects: fired)
            if self.stateMachine.phase.isListening {
                self.startLassoCursorTracking()
            }
        }
    }

    func handleOptionSpaceUp() {
        if settingsProvider().hotkeyBehavior == .toggle {
            return
        }
        holdTimerTask?.cancel()
        holdTimerTask = nil
        if let rect = stopLassoCursorTrackingAndFinish() {
            pendingLassoRect = rect
        }
        let effects = stateMachine.handle(.hotkeyUp(atMs: Self.nowMs()))
        apply(effects: effects)
    }

    /// HeyClicky-style Spatial Lasso + Voice gesture: hold Control+Option (`⌃⌥`), glide cursor
    /// to circle any on-screen control while speaking, then release for instant AX match + Bib reply.
    func handleLassoHotkeyDown() {
        guard !isLassoHotkeyHeld else { return }
        isLassoHotkeyHeld = true
        pendingLassoRect = nil
        captureForegroundTargetApp()
        startLassoCursorTracking()

        let now = Self.nowMs()
        let effects = stateMachine.handle(.hotkeyDown(atMs: now, isBibSpeaking: state.isVoiceSpeaking))
        apply(effects: effects)

        // Start voice listening swiftly after 140ms hold so circling + speaking feels seamless.
        lassoHoldTimerTask?.cancel()
        lassoHoldTimerTask = Task { @MainActor [weak self] in
            try? await Task.sleep(for: .milliseconds(140))
            guard !Task.isCancelled, let self, self.isLassoHotkeyHeld else { return }
            if case .pressingHotkey = self.stateMachine.phase {
                let fired = self.stateMachine.handle(
                    .hotkeyHoldTimerFired(atMs: Self.nowMs() + self.stateMachine.holdThresholdMs, isBibSpeaking: self.state.isVoiceSpeaking)
                )
                self.apply(effects: fired)
            }
        }
    }

    func handleLassoHotkeyUp() {
        guard isLassoHotkeyHeld else { return }
        isLassoHotkeyHeld = false
        lassoHoldTimerTask?.cancel()
        lassoHoldTimerTask = nil

        let capturedLasso = stopLassoCursorTrackingAndFinish()
        pendingLassoRect = capturedLasso

        if stateMachine.phase.isListening {
            let effects = stateMachine.handle(.hotkeyUp(atMs: Self.nowMs()))
            apply(effects: effects)
        } else {
            // Reset pressingHotkey without popping Command HUD on a plain ⌃⌥ modifier tap.
            if case .pressingHotkey = stateMachine.phase {
                _ = stateMachine.handle(.cancel)
            }
            if let capturedLasso {
                // Silent lasso circle (user circled something without waiting for mic): ask Bib immediately!
                submitStreamingVoiceTurn(transcript: "What is this?", lassoRectOverride: capturedLasso)
                pendingLassoRect = nil
            }
        }
    }

    func handleMicButtonTap() {
        let effects = stateMachine.handle(.micButtonTapped(isBibSpeaking: state.isVoiceSpeaking))
        apply(effects: effects)
    }

    func handleMicHoldStart() {
        let effects = stateMachine.handle(.micButtonHoldStarted(isBibSpeaking: state.isVoiceSpeaking))
        apply(effects: effects)
    }

    func handleMicHoldEnd() {
        let effects = stateMachine.handle(.micButtonHoldEnded)
        apply(effects: effects)
    }

    func notifyPlaybackStateChanged(isSpeaking: Bool) {
        if isSpeaking {
            _ = stateMachine.handle(.playbackStarted)
        } else {
            _ = stateMachine.handle(.playbackFinished)
        }
    }

    /// Invoked when offline Whisper dictation detects an explicit Bib wake phrase
    /// (e.g. `"Hey Bib, ..."`), routing the command to Bib's local streaming voice turn.
    func submitExternalVoiceCommand(_ command: String, targetPID: Int32?, targetAppName: String?) {
        if let targetPID {
            capturedFrontmostPID = targetPID
            state.capturedTargetPID = targetPID
        }
        if let targetAppName {
            capturedFrontmostAppName = targetAppName
            state.capturedTargetAppName = targetAppName
        }
        submitStreamingVoiceTurn(transcript: command, lassoRectOverride: nil)
    }

    func cancel() {
        holdTimerTask?.cancel()
        holdTimerTask = nil
        lassoHoldTimerTask?.cancel()
        lassoHoldTimerTask = nil
        isLassoHotkeyHeld = false
        stopLassoCursorTracking(clearInk: true)
        pendingLassoRect = nil
        let effects = stateMachine.handle(.cancel)
        apply(effects: effects)
    }

    func stop() {
        cancel()
        streamTurnTask?.cancel()
        streamTurnTask = nil
        teardownAudioCapture()
    }

    // MARK: - Spatial Lasso Cursor Tracking

    private func captureForegroundTargetApp() {
        let myPID = ProcessInfo.processInfo.processIdentifier
        if let frontApp = NSWorkspace.shared.frontmostApplication, frontApp.processIdentifier != myPID {
            capturedFrontmostPID = frontApp.processIdentifier
            capturedFrontmostAppName = frontApp.localizedName
            state.capturedTargetPID = frontApp.processIdentifier
            state.capturedTargetAppName = frontApp.localizedName
        }
    }

    private func currentCursorCGPoint() -> CGPoint? {
        guard let primaryHeight = NSScreen.screens.first?.frame.height else { return nil }
        return ScreenCoordinateMapper.appKitPointToCGGlobal(
            NSEvent.mouseLocation,
            primaryScreenHeight: primaryHeight
        )
    }

    private func startLassoCursorTracking() {
        stopLassoCursorTracking(clearInk: false)
        if let startPoint = currentCursorCGPoint() {
            state.beginLasso(atCGPoint: startPoint)
        }

        globalLassoMouseMonitor = NSEvent.addGlobalMonitorForEvents(matching: [.mouseMoved, .leftMouseDragged]) { [weak self] _ in
            Task { @MainActor [weak self] in
                self?.sampleLassoCursor()
            }
        }
        localLassoMouseMonitor = NSEvent.addLocalMonitorForEvents(matching: [.mouseMoved, .leftMouseDragged]) { [weak self] event in
            MainActor.assumeIsolated {
                self?.sampleLassoCursor()
            }
            return event
        }

        // 60Hz fallback sampler ensures buttery ink curves even if an app swallows mouseMoved events.
        lassoPollTask = Task { @MainActor [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(16))
                guard !Task.isCancelled, let self else { return }
                guard self.state.lassoSession.phase == .drawing else { return }
                self.sampleLassoCursor()
            }
        }
    }

    private func sampleLassoCursor() {
        guard state.lassoSession.phase == .drawing, let pt = currentCursorCGPoint() else { return }
        state.appendLasso(cgPoint: pt)
    }

    @discardableResult
    private func stopLassoCursorTrackingAndFinish() -> TargetRect? {
        stopLassoCursorTracking(clearInk: false)
        return state.finishLasso()
    }

    private func stopLassoCursorTracking(clearInk: Bool) {
        lassoPollTask?.cancel()
        lassoPollTask = nil
        if let monitor = globalLassoMouseMonitor {
            NSEvent.removeMonitor(monitor)
            globalLassoMouseMonitor = nil
        }
        if let monitor = localLassoMouseMonitor {
            NSEvent.removeMonitor(monitor)
            localLassoMouseMonitor = nil
        }
        if clearInk {
            state.clearLasso()
        }
    }

    // MARK: - Effect Execution

    private func apply(effects: [PushToTalkEffect]) {
        for effect in effects {
            switch effect {
            case .stopPlayback:
                triggerBargeInStop()
            case .openCommandHUD:
                onOpenCommandHUD()
            case .startListening(let source):
                activeSource = source
                beginListeningFlow(source: source)
            case .stopListeningAndFinalize:
                finalizeListening()
            case .submitVoiceTurn(let transcript):
                let lasso = pendingLassoRect
                pendingLassoRect = nil
                submitStreamingVoiceTurn(transcript: transcript, lassoRectOverride: lasso)
            case .cancelListening:
                teardownAudioCapture()
                state.isVoiceListening = false
                state.liveTranscript = ""
                if let lasso = pendingLassoRect {
                    pendingLassoRect = nil
                    submitStreamingVoiceTurn(transcript: "What is this?", lassoRectOverride: lasso)
                    return
                }
                state.syncNotchActivity()
                onSyncOverlay()
            }
        }
        settleEmptyVoicePanelTurn()
    }

    /// Removes the "Listening…" bubble when a turn ends without words, and closes the panel
    /// again if it was opened only for this voice turn.
    private func settleEmptyVoicePanelTurn() {
        if stateMachine.phase.isListening { return }
        if case .finalizing = stateMachine.phase { return }
        let session = state.panelSession
        session.discardEmptyLiveUserTurn()
        if !session.hasTurns && !session.isAwaitingAnswer && state.isGlassPanelOpen && !panelWasOpenBeforeVoice {
            onDismissVoicePanel()
        }
    }

    private func triggerBargeInStop() {
        streamTurnTask?.cancel()
        streamTurnTask = nil
        state.isVoiceSpeaking = false
        let baseURL = state.engineBaseURL
        Task {
            await PlovEngineHTTPClient.stopVoicePlayback(baseURL: baseURL)
        }
    }

    // MARK: - Permissions & Capture Setup

    private func beginListeningFlow(source: PushToTalkSource) {
        let sessionID = UUID()
        activeSessionID = sessionID
        latestTranscript = ""
        didHearSpeechActivity = false
        state.lastErrorMessage = nil
        state.voiceErrorMessage = nil
        state.liveTranscript = ""
        state.isVoiceInputSilent = false
        state.isVoiceListening = true
        state.isPaused = false
        state.speech = Self.listeningMessage
        state.actionLabel = source == .hotkeyHold ? "Hold ⌥Space · Listening" : "Listening"
        state.syncNotchActivity()
        onSyncOverlay()

        BibAudioLevelMeter.shared.reset()
        panelWasOpenBeforeVoice = state.isGlassPanelOpen
        onPresentVoicePanel()
        state.panelSession.setUserText("", live: true)

        Task { @MainActor [weak self] in
            guard let self, self.activeSessionID == sessionID else { return }
            let permission = await self.resolveAndRequestPermissions()
            guard self.activeSessionID == sessionID, self.stateMachine.phase.isListening else {
                // Released while the macOS prompt was up: drop the stale prompt hint.
                if self.state.speech == Self.permissionPromptMessage {
                    self.state.speech = nil
                    self.onSyncOverlay()
                }
                return
            }

            if let issue = permission.blockingIssue {
                let message = issue.title
                self.logger.notice(
                    "Voice capture blocked by \(issue.rawValue, privacy: .public) permission (mic=\(permission.microphone.rawValue, privacy: .public), speech=\(permission.speechRecognition.rawValue, privacy: .public), appBundle=\(Self.isRunningFromAppBundle, privacy: .public))"
                )
                self.state.voiceErrorMessage = message
                self.state.voicePermissionIssue = issue
                self.state.speech = message
                self.state.panelSession.discardEmptyLiveUserTurn()
                self.state.panelSession.fail(message)
                let denyEffects = self.stateMachine.handle(.permissionDenied(message: message))
                self.apply(effects: denyEffects)
                self.onVoicePermissionIssue(issue)
                return
            }

            self.state.voicePermissionIssue = nil
            if self.state.speech != Self.listeningMessage {
                self.state.speech = Self.listeningMessage
                self.onSyncOverlay()
            }
            self.activeBackend = permission.effectiveBackend
            self.startAudioCapture(sessionID: sessionID, backend: permission.effectiveBackend)
            self.scheduleSilenceWarning(sessionID: sessionID)
        }
    }

    /// After a few quiet seconds on an open mic, flag it so the panel can say BIP hears nothing
    /// and name the mic it is listening on (a muted or wrong input is the usual cause).
    private func scheduleSilenceWarning(sessionID: UUID) {
        silenceWarningTask?.cancel()
        silenceWarningTask = Task { @MainActor [weak self] in
            try? await Task.sleep(for: Self.silenceWarningDelay)
            guard let self, !Task.isCancelled, self.activeSessionID == sessionID,
                  self.stateMachine.phase.isListening, !self.didHearSpeechActivity
            else { return }
            self.state.voiceInputDeviceName = Self.inputDeviceName(uid: self.settingsProvider().micDeviceUID)
            self.state.isVoiceInputSilent = true
        }
    }

    private static func inputDeviceName(uid: String) -> String? {
        let device = uid == "system_default" ? nil : AVCaptureDevice(uniqueID: uid)
        return (device ?? AVCaptureDevice.default(for: .audio))?.localizedName
    }

    private func resolveAndRequestPermissions() async -> SpeechPermissionState {
        var micStatus = Self.currentMicrophoneStatus()
        if micStatus == .notDetermined {
            // First talk ever: the macOS prompt is now on screen, say so instead of "listening".
            state.speech = Self.permissionPromptMessage
            onSyncOverlay()
            let granted = await AVCaptureDevice.requestAccess(for: .audio)
            micStatus = granted ? .authorized : .denied
        }

        let whisperAvailable = Self.discoverWhisperCLI() != nil
        let preferredLocale = settingsProvider().language.localeIdentifier
        let recognizer = Self.makeSpeechRecognizer(preferredLocaleID: preferredLocale)
        let onDeviceSupported = recognizer?.supportsOnDeviceRecognition ?? false

        var speechStatus = Self.currentSpeechStatus()
        if micStatus == .authorized && speechStatus == .notDetermined && recognizer != nil {
            speechStatus = await Self.requestSpeechAuthorization()
        }

        return SpeechPermissionState(
            microphone: micStatus,
            speechRecognition: speechStatus,
            onDeviceSupported: onDeviceSupported,
            whisperFallbackAvailable: whisperAvailable
        )
    }

    private func startAudioCapture(sessionID: UUID, backend: SpeechRecognitionBackend) {
        teardownAudioCapture()
        activeSessionID = sessionID
        whisperPCMBuffer.reset()

        let engine = AVAudioEngine()
        let inputNode = engine.inputNode
        let format = inputNode.outputFormat(forBus: 0)
        guard format.sampleRate > 0, format.channelCount > 0 else {
            let msg = "No audio input device available."
            state.voiceErrorMessage = msg
            state.speech = msg
            apply(effects: stateMachine.handle(.permissionDenied(message: msg)))
            return
        }

        if settingsProvider().muteDuringRecording && previousSystemMutedBeforeRecording == nil {
            previousSystemMutedBeforeRecording = BibAudioDeviceManager.setSystemOutputMuted(true)
        }

        let preferredLocale = settingsProvider().language.localeIdentifier
        switch backend {
        case .appleOnDevice, .appleServerFallback:
            guard let recognizer = Self.makeSpeechRecognizer(preferredLocaleID: preferredLocale), recognizer.isAvailable else {
                if Self.discoverWhisperCLI() != nil {
                    activeBackend = .whisperCLI
                    startWhisperRecording(engine: engine, inputNode: inputNode, format: format, sessionID: sessionID)
                    return
                }
                let msg = "On-device speech recognizer is unavailable."
                state.voiceErrorMessage = msg
                state.speech = msg
                apply(effects: stateMachine.handle(.permissionDenied(message: msg)))
                return
            }

            let request = SFSpeechAudioBufferRecognitionRequest()
            request.shouldReportPartialResults = true
            request.addsPunctuation = true
            if recognizer.supportsOnDeviceRecognition {
                request.requiresOnDeviceRecognition = true
            }
            if #available(macOS 13.0, *) {
                request.taskHint = .dictation
            }

            self.speechRecognizer = recognizer
            self.recognitionRequest = request
            self.audioEngine = engine

            inputNode.installTap(
                onBus: 0,
                bufferSize: 1024,
                format: format,
                block: Self.makeRecognitionTapBlock(
                    request: request,
                    level: state.voiceInputLevel,
                    onSpeechActivity: Self.makeSpeechActivityForwarder(controller: self, sessionID: sessionID)
                )
            )

            do {
                engine.prepare()
                try engine.start()
            } catch {
                logger.error("AVAudioEngine failed to start: \(error.localizedDescription, privacy: .public)")
                teardownAudioCapture()
                state.voiceErrorMessage = "Microphone capture failed: \(error.localizedDescription)"
                state.speech = state.voiceErrorMessage
                apply(effects: stateMachine.handle(.permissionDenied(message: state.voiceErrorMessage ?? "Mic failed")))
                return
            }

            recognitionTask = recognizer.recognitionTask(
                with: request,
                resultHandler: Self.makeRecognitionResultHandler(controller: self, sessionID: sessionID)
            )

            logger.info(
                "Started Apple streaming STT (onDevice=\(recognizer.supportsOnDeviceRecognition, privacy: .public), source=\(self.activeSource.rawValue, privacy: .public))"
            )

        case .whisperCLI:
            startWhisperRecording(engine: engine, inputNode: inputNode, format: format, sessionID: sessionID)

        case .unavailable(let reason):
            state.voiceErrorMessage = reason
            state.speech = reason
            apply(effects: stateMachine.handle(.permissionDenied(message: reason)))
        }
    }

    private func startWhisperRecording(
        engine: AVAudioEngine,
        inputNode: AVAudioInputNode,
        format: AVAudioFormat,
        sessionID: UUID
    ) {
        self.audioEngine = engine
        inputNode.installTap(
            onBus: 0,
            bufferSize: 1024,
            format: format,
            block: Self.makeWhisperTapBlock(
                pcmSink: whisperPCMBuffer,
                level: state.voiceInputLevel,
                onSpeechActivity: Self.makeSpeechActivityForwarder(controller: self, sessionID: sessionID)
            )
        )

        do {
            engine.prepare()
            try engine.start()
            logger.info("Started offline whisper-cli audio capture (source=\(self.activeSource.rawValue, privacy: .public))")
        } catch {
            teardownAudioCapture()
            let msg = "Microphone capture failed: \(error.localizedDescription)"
            state.voiceErrorMessage = msg
            state.speech = msg
            apply(effects: stateMachine.handle(.permissionDenied(message: msg)))
        }
    }

    private func noteAudioActivity(sessionID: UUID) {
        guard activeSessionID == sessionID, stateMachine.phase.isListening else { return }
        didHearSpeechActivity = true
        if activeSource == .micButton {
            resetSilenceTimer(sessionID: sessionID)
        }
    }

    private func handleRecognitionUpdate(
        sessionID: UUID,
        transcript: String?,
        isFinal: Bool,
        errorMessage: String?
    ) {
        guard activeSessionID == sessionID else { return }

        if let transcript, !transcript.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            latestTranscript = transcript.trimmingCharacters(in: .whitespacesAndNewlines)
            didHearSpeechActivity = true
            state.liveTranscript = latestTranscript
            state.speech = latestTranscript
            state.panelSession.setUserText(latestTranscript, live: true)
            _ = stateMachine.handle(.partialTranscript(latestTranscript))
            onSyncOverlay()

            if activeSource == .micButton && stateMachine.phase.isListening {
                resetSilenceTimer(sessionID: sessionID)
            }
        }

        if isFinal {
            finalizeTimeoutTask?.cancel()
            finalizeTimeoutTask = nil
            let finalText = latestTranscript.trimmingCharacters(in: .whitespacesAndNewlines)
            teardownAudioCapture()
            state.isVoiceListening = false
            state.syncNotchActivity()
            let resolvedText = (finalText.isEmpty && pendingLassoRect != nil) ? "What is this?" : finalText
            let effects = stateMachine.handle(.finalTranscriptReady(resolvedText))
            apply(effects: effects)
            return
        }

        if let errorMessage, !stateMachine.phase.isListening {
            logger.debug("Speech recognizer finished with notice: \(errorMessage, privacy: .public)")
        }
    }

    private func resetSilenceTimer(sessionID: UUID) {
        silenceTimerTask?.cancel()
        let timeoutMs = silenceEndpointMs
        silenceTimerTask = Task { @MainActor [weak self] in
            try? await Task.sleep(for: .milliseconds(timeoutMs))
            guard !Task.isCancelled, let self, self.activeSessionID == sessionID else { return }
            guard self.stateMachine.phase.isListening else { return }
            if self.activeBackend == .whisperCLI && self.didHearSpeechActivity {
                self.finalizeListening()
                return
            }
            let effects = self.stateMachine.handle(.silenceEndpointReached)
            self.apply(effects: effects)
        }
    }

    private func finalizeListening() {
        silenceTimerTask?.cancel()
        silenceTimerTask = nil
        state.isVoiceListening = false
        state.syncNotchActivity()

        guard let sessionID = activeSessionID else {
            _ = stateMachine.handle(.finalTranscriptReady(latestTranscript))
            return
        }

        if activeBackend == .whisperCLI {
            stopAudioEngineOnly()
            let wavData = whisperPCMBuffer.buildWAVData()
            whisperPCMBuffer.reset()
            activeSessionID = nil

            guard !wavData.isEmpty else {
                let fallbackText = pendingLassoRect != nil ? "What is this?" : ""
                apply(effects: stateMachine.handle(.finalTranscriptReady(fallbackText)))
                return
            }
            state.speech = "Transcribing locally..."
            onSyncOverlay()

            Task { @MainActor [weak self] in
                guard let self else { return }
                let text = await Self.transcribeWithLocalWhisper(wavData: wavData)
                let resolved = (text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && self.pendingLassoRect != nil)
                    ? "What is this?"
                    : text
                self.latestTranscript = resolved
                self.state.liveTranscript = resolved
                self.state.panelSession.setUserText(resolved, live: true)
                let effects = self.stateMachine.handle(.finalTranscriptReady(resolved))
                self.apply(effects: effects)
            }
            return
        }

        // Apple on-device recognizer: end audio immediately and cap wait at 140ms
        // so release-to-submit latency stays instant using the already-streamed transcript.
        stopAudioEngineOnly()
        recognitionRequest?.endAudio()

        finalizeTimeoutTask?.cancel()
        let capMs = releaseFinalizationCapMs
        finalizeTimeoutTask = Task { @MainActor [weak self] in
            try? await Task.sleep(for: .milliseconds(capMs))
            guard !Task.isCancelled, let self, self.activeSessionID == sessionID else { return }
            let rawCaptured = self.latestTranscript.trimmingCharacters(in: .whitespacesAndNewlines)
            let captured = (rawCaptured.isEmpty && self.pendingLassoRect != nil) ? "What is this?" : rawCaptured
            self.teardownAudioCapture()
            let effects = self.stateMachine.handle(.finalTranscriptReady(captured))
            self.apply(effects: effects)
        }
    }

    private func stopAudioEngineOnly() {
        if let engine = audioEngine {
            engine.inputNode.removeTap(onBus: 0)
            engine.stop()
        }
        audioEngine = nil
        state.voiceInputLevel.reset()
        if let wasMuted = previousSystemMutedBeforeRecording {
            _ = BibAudioDeviceManager.setSystemOutputMuted(wasMuted)
            previousSystemMutedBeforeRecording = nil
        }
    }

    private func teardownAudioCapture() {
        silenceTimerTask?.cancel()
        silenceTimerTask = nil
        finalizeTimeoutTask?.cancel()
        finalizeTimeoutTask = nil
        stopAudioEngineOnly()
        recognitionRequest?.endAudio()
        recognitionRequest = nil
        recognitionTask?.cancel()
        recognitionTask = nil
        activeSessionID = nil
    }

    // MARK: - Streaming Voice Turn to Local Engine

    private func submitStreamingVoiceTurn(transcript: String, lassoRectOverride: TargetRect? = nil) {
        let cleaned = transcript.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cleaned.isEmpty else { return }

        streamTurnTask?.cancel()
        let speechEndEpochMs = Date().timeIntervalSince1970 * 1000.0
        let baseURL = state.engineBaseURL
        let voiceEnabled = state.isVoiceEnabled
        let targetPID = capturedFrontmostPID ?? state.capturedTargetPID
        let lassoRect = lassoRectOverride

        state.isVoiceListening = false
        state.liveTranscript = cleaned
        state.buddyState = .working
        state.beamMode = .active
        state.actionLabel = lassoRect != nil ? "BIP · Matching Circled Region" : "BIP · Speaking"
        state.speech = "“\(cleaned)”"
        state.syncNotchActivity()
        onSyncOverlay()
        state.panelSession.setUserText(cleaned, live: false)
        state.panelSession.beginAwaitingAnswer()

        streamTurnTask = Task { @MainActor [weak self] in
            guard let self else { return }
            var receivedDelta = false
            var spokenSentences: [String] = []
            do {
                try await PlovEngineHTTPClient.streamVoiceTurn(
                    baseURL: baseURL,
                    prompt: cleaned,
                    voiceEnabled: voiceEnabled,
                    speechEndEpochMs: speechEndEpochMs,
                    includeScreen: lassoRect != nil,
                    pid: targetPID,
                    lassoRect: lassoRect
                ) { [weak self] chunk in
                    guard let self, !Task.isCancelled else { return }
                    switch chunk.type {
                    case "lasso_matched":
                        if let matchedRect = chunk.target_rect {
                            self.state.targetRect = matchedRect
                            self.state.beamMode = .active
                            self.state.flightNonce &+= 1
                        }
                        if let label = chunk.target_label, !label.isEmpty {
                            self.state.lassoSession.setMatchedLabel(label)
                            self.state.actionLabel = "Circled · \(label)"
                        }
                        self.state.syncNotchActivity()
                        self.onSyncOverlay()
                    case "delta":
                        receivedDelta = true
                        if let text = chunk.text, !text.isEmpty {
                            self.state.speech = text
                            self.state.panelSession.setBibText(text)
                            self.onSyncOverlay()
                        }
                    case "sentence":
                        if !receivedDelta, let sentence = chunk.sentence?.trimmingCharacters(in: .whitespacesAndNewlines), !sentence.isEmpty {
                            spokenSentences.append(sentence)
                            let joined = spokenSentences.joined(separator: " ")
                            self.state.speech = joined
                            self.state.panelSession.setBibText(joined)
                            self.onSyncOverlay()
                        }
                    case "audio_started":
                        self.state.isVoiceSpeaking = true
                        _ = self.stateMachine.handle(.playbackStarted)
                        if let firstAudioMs = chunk.first_audio_ms {
                            self.state.latencyMs = Int(firstAudioMs.rounded())
                            self.logger.info("BIP voice first audio in \(firstAudioMs, privacy: .public) ms")
                        }
                    case "done":
                        self.state.buddyState = .default
                        self.state.beamMode = .done
                        if let matchedRect = chunk.target_rect {
                            self.state.targetRect = matchedRect
                        }
                        if let text = chunk.text, !text.isEmpty {
                            self.state.speech = text
                            self.state.panelSession.setBibText(text)
                        }
                        self.state.panelSession.finishBibTurn()
                        if let firstAudioMs = chunk.first_audio_ms ?? chunk.total_llm_ms {
                            self.state.latencyMs = Int(firstAudioMs.rounded())
                        }
                        self.state.syncNotchActivity()
                        self.onSyncOverlay()
                    case "error":
                        self.state.buddyState = .default
                        self.state.beamMode = .alert
                        self.state.voiceErrorMessage = chunk.error ?? "Voice stream error."
                        self.state.speech = self.state.voiceErrorMessage
                        self.state.panelSession.fail(self.state.voiceErrorMessage ?? "Voice stream error.")
                        self.onSyncOverlay()
                    default:
                        break
                    }
                }
            } catch is CancellationError {
                // Expected on barge-in.
            } catch {
                self.state.buddyState = .default
                self.state.beamMode = .alert
                self.state.voiceErrorMessage = error.localizedDescription
                self.state.speech = "Voice stream unavailable: \(error.localizedDescription)"
                self.state.panelSession.fail("I couldn't reach my local voice loop. \(error.localizedDescription)")
                self.onSyncOverlay()
                self.logger.error("Streaming voice turn failed: \(error.localizedDescription, privacy: .public)")
            }
        }
    }

    // MARK: - Realtime Callback Builders
    //
    // Closures built inside these `nonisolated` helpers carry no actor isolation, so the
    // Swift 6 runtime never asserts the main queue when AVFoundation runs them on its
    // realtime audio thread or Speech runs them on its result queue.

    private nonisolated static func makeSpeechActivityForwarder(
        controller: SpeechInputController,
        sessionID: UUID
    ) -> @Sendable () -> Void {
        { [weak controller] in
            Task { @MainActor [weak controller] in
                controller?.noteAudioActivity(sessionID: sessionID)
            }
        }
    }

    private nonisolated static func makeRecognitionTapBlock(
        request: SFSpeechAudioBufferRecognitionRequest,
        level: VoiceInputLevel,
        onSpeechActivity: @escaping @Sendable () -> Void
    ) -> AVAudioNodeTapBlock {
        { buffer, _ in
            request.append(buffer)
            let rms = computeRMS(buffer: buffer)
            level.update(rms: rms)
            BibAudioLevelMeter.shared.push(rms: rms)
            if rms > speechActivityRMSThreshold {
                onSpeechActivity()
            }
        }
    }

    private nonisolated static func makeWhisperTapBlock(
        pcmSink: WhisperPCMBuffer,
        level: VoiceInputLevel,
        onSpeechActivity: @escaping @Sendable () -> Void
    ) -> AVAudioNodeTapBlock {
        { buffer, _ in
            pcmSink.append(buffer: buffer)
            let rms = computeRMS(buffer: buffer)
            level.update(rms: rms)
            BibAudioLevelMeter.shared.push(rms: rms)
            if rms > speechActivityRMSThreshold {
                onSpeechActivity()
            }
        }
    }

    private nonisolated static func makeRecognitionResultHandler(
        controller: SpeechInputController,
        sessionID: UUID
    ) -> @Sendable (SFSpeechRecognitionResult?, Error?) -> Void {
        { [weak controller] result, error in
            // Extract Sendable values here; the recognizer result object never crosses actors.
            let transcript = result?.bestTranscription.formattedString
            let isFinal = result?.isFinal ?? false
            let errorMessage = error?.localizedDescription
            Task { @MainActor [weak controller] in
                controller?.handleRecognitionUpdate(
                    sessionID: sessionID,
                    transcript: transcript,
                    isFinal: isFinal,
                    errorMessage: errorMessage
                )
            }
        }
    }

    // MARK: - Static Helpers

    private static func nowMs() -> Int64 {
        Int64(ProcessInfo.processInfo.systemUptime * 1000.0)
    }

    private static func makeSpeechRecognizer(preferredLocaleID: String? = nil) -> SFSpeechRecognizer? {
        if let preferredLocaleID,
           let preferred = SFSpeechRecognizer(locale: Locale(identifier: preferredLocaleID)) {
            return preferred
        }
        if let current = SFSpeechRecognizer(locale: Locale.current), current.supportsOnDeviceRecognition {
            return current
        }
        return SFSpeechRecognizer(locale: Locale(identifier: "en-US")) ?? SFSpeechRecognizer()
    }

    private static func currentMicrophoneStatus() -> SpeechPermissionStatus {
        switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .authorized: return .authorized
        case .denied: return .denied
        case .restricted: return .restricted
        case .notDetermined: return .notDetermined
        @unknown default: return .notDetermined
        }
    }

    private static func currentSpeechStatus() -> SpeechPermissionStatus {
        switch SFSpeechRecognizer.authorizationStatus() {
        case .authorized: return .authorized
        case .denied: return .denied
        case .restricted: return .restricted
        case .notDetermined: return .notDetermined
        @unknown default: return .notDetermined
        }
    }

    /// `requestAuthorization` calls back on an arbitrary background queue, so this helper and its
    /// callback must stay nonisolated (a MainActor-inherited closure traps there).
    private nonisolated static func requestSpeechAuthorization() async -> SpeechPermissionStatus {
        await withCheckedContinuation { continuation in
            SFSpeechRecognizer.requestAuthorization { status in
                let mapped: SpeechPermissionStatus = switch status {
                case .authorized: .authorized
                case .denied: .denied
                case .restricted: .restricted
                case .notDetermined: .notDetermined
                @unknown default: .notDetermined
                }
                continuation.resume(returning: mapped)
            }
        }
    }

    private nonisolated static func computeRMS(buffer: AVAudioPCMBuffer) -> Float {
        guard let data = buffer.floatChannelData else { return 0 }
        let count = Int(buffer.frameLength)
        guard count > 0 else { return 0 }
        let samples = UnsafeBufferPointer(start: data[0], count: count)
        var sum: Float = 0
        for sample in samples {
            sum += sample * sample
        }
        return sqrtf(sum / Float(count))
    }

    private nonisolated static func discoverWhisperCLI() -> (binary: String, model: String)? {
        let env = ProcessInfo.processInfo.environment
        let binaryCandidates = [
            env["PLOV_WHISPER_BIN"],
            "/opt/homebrew/bin/whisper-cli",
            "/usr/local/bin/whisper-cli",
        ].compactMap { $0 }.filter { FileManager.default.isExecutableFile(atPath: $0) }
        guard let binary = binaryCandidates.first else { return nil }

        if let explicitModel = env["PLOV_WHISPER_MODEL"],
           FileManager.default.fileExists(atPath: explicitModel) {
            return (binary, explicitModel)
        }

        let home = FileManager.default.homeDirectoryForCurrentUser.path
        let dirs = [
            "\(home)/.cache/whisper.cpp",
            "\(home)/.cache/whisper",
            "\(home)/.cache/plov-models",
        ]
        var models: [String] = []
        for dir in dirs {
            guard let items = try? FileManager.default.contentsOfDirectory(atPath: dir) else { continue }
            for name in items where name.hasPrefix("ggml-") && name.hasSuffix(".bin") {
                models.append("\(dir)/\(name)")
            }
        }
        guard let model = models.sorted().first else { return nil }
        return (binary, model)
    }

    private nonisolated static func transcribeWithLocalWhisper(wavData: Data) async -> String {
        guard let resolved = discoverWhisperCLI() else { return "" }
        let tmpURL = FileManager.default.temporaryDirectory
            .appendingPathComponent("bib-ptt-\(UUID().uuidString).wav")
        do {
            try wavData.write(to: tmpURL)
        } catch {
            return ""
        }
        defer { try? FileManager.default.removeItem(at: tmpURL) }

        return await withCheckedContinuation { continuation in
            DispatchQueue.global(qos: .userInitiated).async {
                let proc = Process()
                proc.executableURL = URL(fileURLWithPath: resolved.binary)
                proc.arguments = [
                    "-m", resolved.model,
                    "-f", tmpURL.path,
                    "--no-timestamps",
                    "-nt",
                    "-l", "auto",
                ]
                let stdoutPipe = Pipe()
                proc.standardOutput = stdoutPipe
                proc.standardError = Pipe()
                do {
                    try proc.run()
                    proc.waitUntilExit()
                    let raw = stdoutPipe.fileHandleForReading.readDataToEndOfFile()
                    let text = String(data: raw, encoding: .utf8) ?? ""
                    let cleaned = text
                        .split(whereSeparator: \.isNewline)
                        .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
                        .filter { !$0.isEmpty && !($0.hasPrefix("[") && $0.hasSuffix("]")) }
                        .joined(separator: " ")
                    continuation.resume(returning: cleaned)
                } catch {
                    continuation.resume(returning: "")
                }
            }
        }
    }
}
