import AppKit
@preconcurrency import AVFoundation
import Foundation
import os
import PlovCore
@preconcurrency import Speech

/// Thread-safe accumulator for 16 kHz mono PCM16 audio used by the local `whisper-cli` fallback.
private final class WhisperPCMBuffer: Sendable {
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

/// On-device streaming Push-to-Talk & Click-to-Talk controller for Bib.
///
/// - Hold `Option+Space` (>= 220ms) or click the Mic button to speak.
/// - Immediately cancels any playing Phonon utterance (barge-in) before opening the mic.
/// - Streams live partial transcripts via Apple `SFSpeechRecognizer` with
///   `requiresOnDeviceRecognition = true` whenever supported, with fast silence
///   endpointing and graceful offline fallback to local `whisper-cli`.
/// - Submits the finalized transcript directly to `POST /api/voice/stream-turn`
///   so Bib responds on the very first sentence (<1s end-of-speech -> first audio).
@MainActor
final class SpeechInputController {
    private let logger = Logger(subsystem: "dev.plov.app", category: "SpeechInput")
    private let state: PlovAppState
    private let onOpenCommandHUD: @MainActor () -> Void
    private let onSyncOverlay: @MainActor () -> Void

    private var stateMachine = PushToTalkStateMachine(holdThresholdMs: 220)
    private var holdTimerTask: Task<Void, Never>?
    private var silenceTimerTask: Task<Void, Never>?
    private var finalizeTimeoutTask: Task<Void, Never>?
    private var streamTurnTask: Task<Void, Never>?

    private var audioEngine: AVAudioEngine?
    private var speechRecognizer: SFSpeechRecognizer?
    private var recognitionRequest: SFSpeechAudioBufferRecognitionRequest?
    private var recognitionTask: SFSpeechRecognitionTask?
    private var activeSessionID: UUID?
    private var activeBackend: SpeechRecognitionBackend = .appleOnDevice
    private var activeSource: PushToTalkSource = .hotkeyHold
    private var latestTranscript: String = ""
    private var didHearSpeechActivity: Bool = false
    private let whisperPCMBuffer = WhisperPCMBuffer()

    private let silenceEndpointMs: Int = 750
    private let releaseFinalizationCapMs: Int = 140

    init(
        state: PlovAppState,
        onOpenCommandHUD: @escaping @MainActor () -> Void,
        onSyncOverlay: @escaping @MainActor () -> Void
    ) {
        self.state = state
        self.onOpenCommandHUD = onOpenCommandHUD
        self.onSyncOverlay = onSyncOverlay
    }

    // MARK: - Hotkey & Mic Entry Points

    func handleOptionSpaceDown() {
        let now = Self.nowMs()
        let effects = stateMachine.handle(.hotkeyDown(atMs: now, isBibSpeaking: state.isVoiceSpeaking))
        apply(effects: effects)

        guard case .pressingHotkey = stateMachine.phase else { return }
        holdTimerTask?.cancel()
        let delayMs = stateMachine.holdThresholdMs
        holdTimerTask = Task { @MainActor [weak self] in
            try? await Task.sleep(for: .milliseconds(delayMs))
            guard !Task.isCancelled, let self else { return }
            let fired = self.stateMachine.handle(
                .hotkeyHoldTimerFired(atMs: Self.nowMs(), isBibSpeaking: self.state.isVoiceSpeaking)
            )
            self.apply(effects: fired)
        }
    }

    func handleOptionSpaceUp() {
        holdTimerTask?.cancel()
        holdTimerTask = nil
        let effects = stateMachine.handle(.hotkeyUp(atMs: Self.nowMs()))
        apply(effects: effects)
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

    func cancel() {
        holdTimerTask?.cancel()
        holdTimerTask = nil
        let effects = stateMachine.handle(.cancel)
        apply(effects: effects)
    }

    func stop() {
        cancel()
        streamTurnTask?.cancel()
        streamTurnTask = nil
        teardownAudioCapture()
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
                submitStreamingVoiceTurn(transcript: transcript)
            case .cancelListening:
                teardownAudioCapture()
                state.isVoiceListening = false
                state.liveTranscript = ""
                state.syncNotchActivity()
                onSyncOverlay()
            }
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
        state.isVoiceListening = true
        state.isPaused = false
        state.speech = "Bib is listening..."
        state.actionLabel = source == .hotkeyHold ? "Hold ⌥Space · Listening" : "Listening"
        state.syncNotchActivity()
        onSyncOverlay()

        Task { @MainActor [weak self] in
            guard let self, self.activeSessionID == sessionID else { return }
            let permission = await self.resolveAndRequestPermissions()
            guard self.activeSessionID == sessionID, self.stateMachine.phase.isListening else {
                return
            }

            if !permission.canStartCapture {
                let message = permission.guidanceMessage
                    ?? "Microphone permission is required to talk to Bib."
                self.state.voiceErrorMessage = message
                self.state.speech = message
                let denyEffects = self.stateMachine.handle(.permissionDenied(message: message))
                self.apply(effects: denyEffects)
                return
            }

            self.activeBackend = permission.effectiveBackend
            self.startAudioCapture(sessionID: sessionID, backend: permission.effectiveBackend)
        }
    }

    private func resolveAndRequestPermissions() async -> SpeechPermissionState {
        var micStatus = Self.currentMicrophoneStatus()
        if micStatus == .notDetermined {
            let granted = await AVCaptureDevice.requestAccess(for: .audio)
            micStatus = granted ? .authorized : .denied
        }

        let whisperAvailable = Self.discoverWhisperCLI() != nil
        let recognizer = Self.makeSpeechRecognizer()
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

        switch backend {
        case .appleOnDevice, .appleServerFallback:
            guard let recognizer = Self.makeSpeechRecognizer(), recognizer.isAvailable else {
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

            inputNode.installTap(onBus: 0, bufferSize: 1024, format: format) { [weak self] buffer, _ in
                request.append(buffer)
                let rms = Self.computeRMS(buffer: buffer)
                let normalized = min(1.0, max(0.0, Double(rms) * 8.5))
                Task { @MainActor [weak self] in
                    self?.updateVoiceLevel(normalized, sessionID: sessionID, isSpeechActive: rms > 0.015)
                }
            }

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

            recognitionTask = recognizer.recognitionTask(with: request) { [weak self] result, error in
                let transcript = result?.bestTranscription.formattedString
                let isFinal = result?.isFinal ?? false
                let errorMessage = error?.localizedDescription
                Task { @MainActor [weak self] in
                    self?.handleRecognitionUpdate(
                        sessionID: sessionID,
                        transcript: transcript,
                        isFinal: isFinal,
                        errorMessage: errorMessage
                    )
                }
            }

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
        let pcmSink = whisperPCMBuffer
        inputNode.installTap(onBus: 0, bufferSize: 1024, format: format) { [weak self] buffer, _ in
            pcmSink.append(buffer: buffer)
            let rms = Self.computeRMS(buffer: buffer)
            let normalized = min(1.0, max(0.0, Double(rms) * 8.5))
            Task { @MainActor [weak self] in
                self?.updateVoiceLevel(normalized, sessionID: sessionID, isSpeechActive: rms > 0.015)
            }
        }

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

    private func updateVoiceLevel(_ level: Double, sessionID: UUID, isSpeechActive: Bool) {
        guard activeSessionID == sessionID, stateMachine.phase.isListening else { return }
        // Exponential smoothing for buttery 60fps notch audio waveform bars.
        state.voiceInputLevel = state.voiceInputLevel * 0.55 + level * 0.45
        if isSpeechActive {
            noteAudioActivity(sessionID: sessionID)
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
            _ = stateMachine.handle(.partialTranscript(latestTranscript))
            onSyncOverlay()

            if activeSource == .micButton && stateMachine.phase.isListening {
                resetSilenceTimer(sessionID: sessionID)
            }
        }

        if isFinal {
            finalizeTimeoutTask?.cancel()
            finalizeTimeoutTask = nil
            let finalText = latestTranscript
            teardownAudioCapture()
            state.isVoiceListening = false
            state.syncNotchActivity()
            let effects = stateMachine.handle(.finalTranscriptReady(finalText))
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
                apply(effects: stateMachine.handle(.finalTranscriptReady("")))
                return
            }
            state.speech = "Transcribing locally..."
            onSyncOverlay()

            Task { @MainActor [weak self] in
                guard let self else { return }
                let text = await Self.transcribeWithLocalWhisper(wavData: wavData)
                self.latestTranscript = text
                self.state.liveTranscript = text
                let effects = self.stateMachine.handle(.finalTranscriptReady(text))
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
            let captured = self.latestTranscript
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

    private func submitStreamingVoiceTurn(transcript: String) {
        let cleaned = transcript.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cleaned.isEmpty else { return }

        streamTurnTask?.cancel()
        let speechEndEpochMs = Date().timeIntervalSince1970 * 1000.0
        let baseURL = state.engineBaseURL
        let voiceEnabled = state.isVoiceEnabled

        state.isVoiceListening = false
        state.liveTranscript = cleaned
        state.buddyState = .working
        state.beamMode = .active
        state.actionLabel = "Bib · Speaking"
        state.speech = "“\(cleaned)”"
        state.syncNotchActivity()
        onSyncOverlay()

        streamTurnTask = Task { @MainActor [weak self] in
            guard let self else { return }
            do {
                try await PlovEngineHTTPClient.streamVoiceTurn(
                    baseURL: baseURL,
                    prompt: cleaned,
                    voiceEnabled: voiceEnabled,
                    speechEndEpochMs: speechEndEpochMs
                ) { [weak self] chunk in
                    guard let self, !Task.isCancelled else { return }
                    switch chunk.type {
                    case "delta":
                        if let text = chunk.text, !text.isEmpty {
                            self.state.speech = text
                            self.onSyncOverlay()
                        }
                    case "audio_started":
                        self.state.isVoiceSpeaking = true
                        _ = self.stateMachine.handle(.playbackStarted)
                        if let firstAudioMs = chunk.first_audio_ms {
                            self.state.latencyMs = Int(firstAudioMs.rounded())
                            self.logger.info("Bib voice first audio in \(firstAudioMs, privacy: .public) ms")
                        }
                    case "done":
                        self.state.buddyState = .default
                        self.state.beamMode = .done
                        if let text = chunk.text, !text.isEmpty {
                            self.state.speech = text
                        }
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
                self.onSyncOverlay()
                self.logger.error("Streaming voice turn failed: \(error.localizedDescription, privacy: .public)")
            }
        }
    }

    // MARK: - Static Helpers

    private static func nowMs() -> Int64 {
        Int64(ProcessInfo.processInfo.systemUptime * 1000.0)
    }

    private static func makeSpeechRecognizer() -> SFSpeechRecognizer? {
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

    private static func requestSpeechAuthorization() async -> SpeechPermissionStatus {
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

    private static func computeRMS(buffer: AVAudioPCMBuffer) -> Float {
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

    private static func discoverWhisperCLI() -> (binary: String, model: String)? {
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

    private static func transcribeWithLocalWhisper(wavData: Data) async -> String {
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
