import AppKit
import Foundation
import os
import PlovCore

/// End-to-end local Whisper dictation orchestrator ported from Handy's architecture
/// (MIT License, Copyright (c) 2025 CJ Pais):
///
/// Hotkey -> `DictationCoordinatorStateMachine` (PTT / Toggle / Hold-or-Toggle)
/// -> `DictationAudioCapture` (reused mic permission + realtime-safe `AVAudioEngine`)
/// -> `DictationVADProcessor` (Handy smoothed VAD with pre-roll + hangover)
/// -> `DictationWhisperEngine` (supervised `whisper-server` running `ggml-large-v3-turbo` on Metal)
/// -> `DictationTextProcessor` (artifact/stutter/filler/custom-word cleanup + wake-word check)
/// -> `ReliablePasteController` (NSPasteboard lazy promise + Cmd-V + guarded restore)
/// -> `DictationHistoryStore` (persisted local history).
///
/// Zero LLM calls are made during dictation unless the user explicitly prefixes the
/// utterance with a configured Bib wake phrase (e.g., `"Hey Bib, ..."`).
@MainActor
final class DictationController: DictationSettingsHook {
    private let logger = Logger(subsystem: "dev.plov.app", category: "Dictation")

    private let state: PlovAppState
    let settingsStore: DictationSettingsStore
    let historyStore: DictationHistoryStore
    let modelManager: DictationModelManager

    private let audioCapture: DictationAudioCapture
    private let whisperEngine = DictationWhisperEngine()
    private let pasteController = ReliablePasteController()
    private let hudController: DictationHUDPanelController

    private let onCancelVoiceAgent: @MainActor () -> Void
    private let onSubmitBibCommand: @MainActor (String, Int32?, String?) -> Void
    private let onVoicePermissionIssue: @MainActor (VoicePermissionIssue) -> Void
    private let isOfflineOnlyProvider: @MainActor () -> Bool

    private var coordinator = DictationCoordinatorStateMachine()
    private var releaseGraceTask: Task<Void, Never>?
    private var activeTranscriptionTask: Task<Void, Never>?
    private var completionFadeTask: Task<Void, Never>?

    private var capturedTargetAppName: String?
    private var capturedTargetPID: Int32?
    private var recordingStartMs: Int64 = 0

    // MARK: - DictationSettingsHook Properties

    var settings: DictationSettings { settingsStore.settings }
    var modelStatus: DictationModelStatus { modelManager.status }
    var phase: DictationPhase { state.dictationPhase }
    var history: [DictationHistoryEntry] { historyStore.entries }

    init(
        state: PlovAppState,
        settingsStore: DictationSettingsStore = DictationSettingsStore(),
        historyStore: DictationHistoryStore? = nil,
        modelManager: DictationModelManager = DictationModelManager(),
        onCancelVoiceAgent: @escaping @MainActor () -> Void,
        onSubmitBibCommand: @escaping @MainActor (String, Int32?, String?) -> Void,
        onVoicePermissionIssue: @escaping @MainActor (VoicePermissionIssue) -> Void,
        isOfflineOnlyProvider: @escaping @MainActor () -> Bool = { false }
    ) {
        self.state = state
        self.settingsStore = settingsStore
        let resolvedHistory = historyStore ?? DictationHistoryStore(maxEntries: settingsStore.settings.historyLimit)
        self.historyStore = resolvedHistory
        self.modelManager = modelManager
        self.audioCapture = DictationAudioCapture(level: state.dictationInputLevel)
        self.onCancelVoiceAgent = onCancelVoiceAgent
        self.onSubmitBibCommand = onSubmitBibCommand
        self.onVoicePermissionIssue = onVoicePermissionIssue
        self.isOfflineOnlyProvider = isOfflineOnlyProvider

        var cancelDictationAction: (@MainActor () -> Void)?
        var cancelDownloadAction: (@MainActor () -> Void)?
        self.hudController = DictationHUDPanelController(
            state: state,
            onCancelDictation: { cancelDictationAction?() },
            onCancelDownload: { cancelDownloadAction?() }
        )
        cancelDictationAction = { [weak self] in self?.cancel() }
        cancelDownloadAction = { [weak self] in self?.cancelModelDownload() }

        syncSettingsSnapshotToState()
        modelManager.refreshStatus(for: settingsStore.settings.modelVariant)
        state.dictationModelStatus = modelManager.status

        settingsStore.addObserver { [weak self] updated in
            guard let self else { return }
            self.historyStore.updateLimit(updated.historyLimit)
            self.syncSettingsSnapshotToState()
            self.modelManager.refreshStatus(for: updated.modelVariant)
            self.state.dictationModelStatus = self.modelManager.status
        }
    }

    // MARK: - DictationSettingsHook Methods (exposed for bib-settings-cloud)

    func updateSettings(_ mutate: (inout DictationSettings) -> Void) {
        settingsStore.update(mutate)
    }

    func applySettings(_ newSettings: DictationSettings) {
        settingsStore.apply(newSettings)
    }

    func resetSettingsToDefaults() {
        settingsStore.resetToDefaults()
    }

    func exportSettingsJSON() throws -> Data {
        try settingsStore.exportJSONData()
    }

    func importSettingsJSON(_ data: Data) throws {
        try settingsStore.importJSONData(data)
    }

    @discardableResult
    func addSettingsObserver(_ observer: @escaping @MainActor (DictationSettings) -> Void) -> UUID {
        settingsStore.addObserver(observer)
    }

    func removeSettingsObserver(_ token: UUID) {
        settingsStore.removeObserver(token)
    }

    func availableModels() -> [DictationModelDescriptor] {
        modelManager.availableModels()
    }

    @discardableResult
    func ensureSelectedModelDownloaded() async throws -> URL {
        let variant = settings.modelVariant
        if let installed = modelManager.locateInstalledModel(for: variant) {
            return installed
        }
        if isOfflineOnlyProvider() {
            throw DictationModelError.downloadFailed(
                "Offline-Only Mode is active. Turn it off in Settings to download \(variant.shortLabel)."
            )
        }
        let url = try await modelManager.downloadModel(variant: variant) { [weak self] progress, received, total in
            guard let self else { return }
            self.state.dictationModelStatus = self.modelManager.status
            self.setPhase(.downloadingModel(
                variant: variant,
                progress: progress,
                bytesReceived: received,
                totalBytes: total
            ))
        }
        state.dictationModelStatus = modelManager.status
        if case .downloadingModel = state.dictationPhase {
            setPhase(.completed(summary: "\(variant.shortLabel) ready", latencyMs: 0), autoFadeAfter: 2.0)
        }
        return url
    }

    func cancelModelDownload() {
        modelManager.cancelDownload()
        state.dictationModelStatus = modelManager.status
        if case .downloadingModel = state.dictationPhase {
            setPhase(.idle)
        }
    }

    func deleteInstalledModel(_ variant: WhisperModelVariant) throws {
        try modelManager.deleteInstalledModel(variant)
        state.dictationModelStatus = modelManager.status
    }

    func unloadWhisperEngine() async {
        await whisperEngine.unload()
    }

    func copyHistoryEntry(_ id: UUID) {
        historyStore.copyToClipboard(id: id)
    }

    func deleteHistoryEntry(_ id: UUID) {
        historyStore.delete(id: id)
    }

    func clearHistory() {
        historyStore.clear()
    }

    // MARK: - Hotkey & Menu Triggers

    var isActivelyRecording: Bool {
        if case .recording = coordinator.stage { return true }
        return false
    }

    func handleHotkeyEdge(isPressed: Bool, external: Bool = false) {
        guard settings.isEnabled else { return }
        let now = Self.nowMs()
        let effects = coordinator.handle(.keyEdge(
            isPressed: isPressed,
            atMs: now,
            mode: settings.activationMode,
            holdThresholdMs: settings.holdThresholdMs,
            external: external
        ))
        apply(effects: effects)
    }

    /// Menu bar toggle action (behaves like an external toggle press so clicking the menu item
    /// starts or stops dictation regardless of whether the user uses Push-to-Talk).
    func handleMenuToggle() {
        guard settings.isEnabled else { return }
        let now = Self.nowMs()
        let effects = coordinator.handle(.keyEdge(
            isPressed: true,
            atMs: now,
            mode: .toggle,
            holdThresholdMs: settings.holdThresholdMs,
            external: true
        ))
        apply(effects: effects)
    }

    func cancel() {
        releaseGraceTask?.cancel()
        releaseGraceTask = nil
        activeTranscriptionTask?.cancel()
        activeTranscriptionTask = nil
        audioCapture.stopAndDiscard()
        if modelManager.status.isDownloading {
            modelManager.cancelDownload()
            state.dictationModelStatus = modelManager.status
        }
        let effects = coordinator.handle(.cancel)
        apply(effects: effects)
        setPhase(.idle)
    }

    func stop() {
        cancel()
        pasteController.flushPendingTransaction()
        hudController.stop()
        Task {
            await whisperEngine.unload()
        }
    }

    // MARK: - Effect Execution

    private func apply(effects: [DictationCoordinatorEffect]) {
        for effect in effects {
            switch effect {
            case .scheduleReleaseGrace(let deadlineMs):
                scheduleReleaseGrace(deadlineMs: deadlineMs)

            case .clearReleaseGrace:
                releaseGraceTask?.cancel()
                releaseGraceTask = nil

            case .startRecording(let locked):
                beginRecording(locked: locked)

            case .lockRecording:
                if case .recording = state.dictationPhase {
                    setPhase(.recording(locked: true))
                }

            case .stopRecording:
                finishRecordingAndTranscribe()

            case .cancelRecording:
                audioCapture.stopAndDiscard()
                setPhase(.idle)
            }
        }
    }

    private func scheduleReleaseGrace(deadlineMs: Int64) {
        releaseGraceTask?.cancel()
        let delayMs = max(1, deadlineMs - Self.nowMs())
        releaseGraceTask = Task { @MainActor [weak self] in
            try? await Task.sleep(for: .milliseconds(delayMs))
            guard !Task.isCancelled, let self else { return }
            let effects = self.coordinator.handle(.releaseGraceExpired(atMs: Self.nowMs()))
            self.apply(effects: effects)
        }
    }

    // MARK: - Recording -> VAD -> Whisper -> Paste Pipeline

    private func beginRecording(locked: Bool) {
        completionFadeTask?.cancel()
        completionFadeTask = nil

        // Ensure Bib's voice agent isn't simultaneously holding the microphone or speaking.
        onCancelVoiceAgent()

        // Capture focused app before any UI change.
        let myPID = ProcessInfo.processInfo.processIdentifier
        if let frontApp = NSWorkspace.shared.frontmostApplication, frontApp.processIdentifier != myPID {
            capturedTargetPID = frontApp.processIdentifier
            capturedTargetAppName = frontApp.localizedName
        } else {
            capturedTargetPID = nil
            capturedTargetAppName = nil
        }

        recordingStartMs = Self.nowMs()
        setPhase(.recording(locked: locked))

        Task { @MainActor [weak self] in
            guard let self else { return }
            let micStatus = await self.audioCapture.ensureMicrophonePermission { [weak self] in
                self?.state.speech = "Allow BIP to use the microphone"
            }
            guard case .recording = self.coordinator.stage else {
                // User released or cancelled while the permission dialog was showing.
                return
            }

            guard micStatus == .authorized else {
                self.state.voicePermissionIssue = .microphone
                self.onVoicePermissionIssue(.microphone)
                _ = self.coordinator.handle(.cancel)
                self.setPhase(.error(message: "Microphone permission required for dictation."), autoFadeAfter: 3.5)
                return
            }
            self.state.voicePermissionIssue = nil

            // Pre-warm whisper-server while the user speaks so inference is instant on release.
            let currentSettings = self.settings
            if let existingModel = self.modelManager.locateInstalledModel(for: currentSettings.modelVariant)
                ?? self.modelManager.locateAnyInstalledTurboModel()?.url {
                Task {
                    await self.whisperEngine.warmUp(
                        modelURL: existingModel,
                        port: currentSettings.whisperServerPort,
                        useGPU: currentSettings.useGPU,
                        idleUnloadSeconds: currentSettings.modelIdleUnloadSeconds
                    )
                }
            }

            do {
                try self.audioCapture.start()
            } catch {
                self.logger.error("Dictation audio start failed: \(error.localizedDescription, privacy: .public)")
                _ = self.coordinator.handle(.cancel)
                self.setPhase(.error(message: "Mic failed: \(error.localizedDescription)"), autoFadeAfter: 3.5)
            }
        }
    }

    private func finishRecordingAndTranscribe() {
        let stopMs = Self.nowMs()
        let rawSamples = audioCapture.stopAndTakeSamples()
        let audioDurationMs = Int((Double(rawSamples.count) / 16_000.0) * 1000.0)

        guard rawSamples.count >= 1_600 else { // < 100 ms accidental tap
            logger.debug("Ignoring sub-100ms dictation tap (\(rawSamples.count, privacy: .public) samples)")
            setPhase(.idle)
            drainCoordinator()
            return
        }

        let currentSettings = settings
        let targetAppName = capturedTargetAppName
        let targetPID = capturedTargetPID

        setPhase(.transcribing)

        activeTranscriptionTask?.cancel()
        activeTranscriptionTask = Task { @MainActor [weak self] in
            guard let self else { return }
            defer {
                self.drainCoordinator()
            }

            // 1. Run Handy-style smoothed VAD off the main thread to trim silence and skip noise-only clips.
            let vadSamples: [Float]
            if currentSettings.vadEnabled {
                let vadResult = await Task.detached(priority: .userInitiated) {
                    DictationVADProcessor.filterSpeech(samples: rawSamples, sampleRate: 16_000)
                }.value
                guard vadResult.containsSpeech else {
                    self.logger.info("VAD detected no speech in \(audioDurationMs, privacy: .public) ms clip; skipping Whisper")
                    self.setPhase(.idle)
                    return
                }
                vadSamples = vadResult.samples
            } else {
                vadSamples = rawSamples
            }

            let wavData = await Task.detached(priority: .userInitiated) {
                DictationPCMBuffer.encodeWAV(samples: vadSamples)
            }.value
            guard !wavData.isEmpty else {
                self.setPhase(.idle)
                return
            }

            // 2. Ensure Whisper large-v3-turbo model is available (downloads on first use with progress,
            // respecting Settings > Privacy > Offline-Only Mode).
            let resolvedModel: (variant: WhisperModelVariant, url: URL)
            do {
                if let exact = self.modelManager.locateInstalledModel(for: currentSettings.modelVariant) {
                    resolvedModel = (currentSettings.modelVariant, exact)
                } else if let cached = self.modelManager.locateAnyInstalledTurboModel() {
                    resolvedModel = cached
                } else if self.isOfflineOnlyProvider() {
                    throw DictationModelError.downloadFailed(
                        "Offline-Only Mode is active. Turn it off in Settings to download \(currentSettings.modelVariant.shortLabel)."
                    )
                } else {
                    resolvedModel = try await self.modelManager.ensureModelReady(
                        preferredVariant: currentSettings.modelVariant,
                        allowFallbackToCachedTurbo: true
                    ) { [weak self] progress, received, total in
                        guard let self else { return }
                        self.state.dictationModelStatus = self.modelManager.status
                        self.setPhase(.downloadingModel(
                            variant: currentSettings.modelVariant,
                            progress: progress,
                            bytesReceived: received,
                            totalBytes: total
                        ))
                    }
                }
                self.state.dictationModelStatus = self.modelManager.status
            } catch {
                self.logger.error("Whisper model unavailable: \(error.localizedDescription, privacy: .public)")
                self.setPhase(.error(message: error.localizedDescription), autoFadeAfter: 4.5)
                return
            }

            if Task.isCancelled { return }
            self.setPhase(.transcribing)

            // 3. Run local whisper.cpp inference (zero cloud, zero LLM).
            let initialPrompt = currentSettings.customWords.isEmpty
                ? nil
                : currentSettings.customWords.joined(separator: ", ")

            let transcription: WhisperTranscriptionOutput
            do {
                transcription = try await self.whisperEngine.transcribe(
                    wavData: wavData,
                    modelURL: resolvedModel.url,
                    language: currentSettings.language,
                    port: currentSettings.whisperServerPort,
                    useGPU: currentSettings.useGPU,
                    idleUnloadSeconds: currentSettings.modelIdleUnloadSeconds,
                    initialPrompt: initialPrompt
                )
            } catch {
                self.logger.error("Whisper inference failed: \(error.localizedDescription, privacy: .public)")
                self.setPhase(.error(message: error.localizedDescription), autoFadeAfter: 4.5)
                return
            }

            if Task.isCancelled { return }

            // 4. Clean transcript (artifacts, stutters, optional fillers & custom words).
            let cleaned = DictationTextProcessor.cleanWhisperTranscript(
                transcription.text,
                language: currentSettings.language,
                detectedLanguage: transcription.detectedLanguage,
                filterFillers: currentSettings.filterFillerWords,
                customWords: currentSettings.customWords
            )

            // 5. Route: pure dictation (default, zero LLM) vs explicit "Hey Bib, ..." command.
            let route = DictationTextProcessor.route(
                transcript: cleaned,
                wakeWordRoutingEnabled: currentSettings.bibWakeWordRoutingEnabled,
                wakePrefixes: currentSettings.bibWakePrefixes
            )

            switch route {
            case .empty:
                self.logger.info("Whisper returned empty/artifact-only transcript; nothing inserted")
                self.setPhase(.idle)

            case .bibCommand(let command, let original):
                let endToEndMs = max(0, Int(Self.nowMs() - stopMs))
                self.historyStore.record(DictationHistoryEntry(
                    text: original,
                    language: currentSettings.language.whisperCode,
                    detectedLanguage: transcription.detectedLanguage,
                    modelId: resolvedModel.variant.id,
                    audioDurationMs: audioDurationMs,
                    transcriptionMs: transcription.inferenceMs,
                    endToEndMs: endToEndMs,
                    targetAppName: targetAppName,
                    routedToBib: true,
                    pasteMethod: currentSettings.pasteMethod
                ))
                self.state.lastDictationLatencyMs = endToEndMs
                self.setPhase(.completed(summary: "Sent to BIP", latencyMs: endToEndMs), autoFadeAfter: 1.8)
                self.onSubmitBibCommand(command, targetPID, targetAppName)

            case .dictate(let text):
                self.setPhase(.pasting)
                let outcome = self.pasteController.insertText(
                    text,
                    method: currentSettings.pasteMethod,
                    clipboardHandling: currentSettings.clipboardHandling,
                    appendTrailingSpace: currentSettings.appendTrailingSpace,
                    autoSubmitReturn: currentSettings.autoSubmitReturn
                )
                let endToEndMs = max(0, Int(Self.nowMs() - stopMs))
                self.state.lastDictationLatencyMs = endToEndMs

                self.historyStore.record(DictationHistoryEntry(
                    text: text,
                    language: currentSettings.language.whisperCode,
                    detectedLanguage: transcription.detectedLanguage,
                    modelId: resolvedModel.variant.id,
                    audioDurationMs: audioDurationMs,
                    transcriptionMs: transcription.inferenceMs,
                    endToEndMs: endToEndMs,
                    targetAppName: targetAppName,
                    routedToBib: false,
                    pasteMethod: outcome.methodUsed
                ))

                self.logger.info(
                    "Dictated \(text.count, privacy: .public) chars into \(targetAppName ?? "focused app", privacy: .public) via \(outcome.methodUsed.rawValue, privacy: .public) (audio=\(audioDurationMs, privacy: .public)ms, whisper=\(transcription.inferenceMs, privacy: .public)ms, paste=\(outcome.pasteLatencyMs, privacy: .public)ms, e2e=\(endToEndMs, privacy: .public)ms, backend=\(transcription.backend, privacy: .public))"
                )

                if let fallbackReason = outcome.clipboardOnlyFallbackReason {
                    self.setPhase(.error(message: fallbackReason), autoFadeAfter: 3.5)
                } else {
                    let destination = targetAppName.map { "Inserted into \($0)" } ?? "Inserted"
                    let summary = outcome.methodUsed == .clipboardOnly ? "Copied to clipboard" : destination
                    self.setPhase(.completed(summary: summary, latencyMs: endToEndMs), autoFadeAfter: 1.8)
                }
            }
        }
    }

    private func drainCoordinator() {
        let effects = coordinator.handle(.processingFinished(atMs: Self.nowMs()))
        apply(effects: effects)
    }

    private func syncSettingsSnapshotToState() {
        state.dictationSettings = settingsStore.settings
    }

    private func setPhase(_ newPhase: DictationPhase, autoFadeAfter seconds: Double? = nil) {
        completionFadeTask?.cancel()
        completionFadeTask = nil
        state.dictationPhase = newPhase
        state.isDictationRecording = newPhase.isRecording
        hudController.syncVisibility()

        if let seconds {
            completionFadeTask = Task { @MainActor [weak self] in
                try? await Task.sleep(for: .milliseconds(Int(seconds * 1000)))
                guard !Task.isCancelled, let self else { return }
                if !self.state.dictationPhase.isBusy {
                    self.state.dictationPhase = .idle
                    self.state.isDictationRecording = false
                    self.hudController.syncVisibility()
                }
            }
        }
    }

    private static func nowMs() -> Int64 {
        Int64(ProcessInfo.processInfo.systemUptime * 1000.0)
    }
}
