import Foundation
import Testing
@testable import PlovCore

@Suite("Dictation")
struct DictationTests {
    // MARK: - Coordinator State Machine (Handy parity)

    @Test("Push-to-Talk starts on press, defers release by grace window, and stops on grace expiry")
    func pushToTalkLifecycleAndAutoRepeatCancel() {
        var sm = DictationCoordinatorStateMachine()

        let startEffects = sm.handle(.keyEdge(
            isPressed: true,
            atMs: 1_000,
            mode: .pushToTalk,
            holdThresholdMs: 350,
            external: false
        ))
        #expect(startEffects == [.startRecording(locked: false)])
        #expect(sm.stage == .recording(locked: false))

        // Key-up schedules a 50 ms release grace.
        let releaseEffects = sm.handle(.keyEdge(
            isPressed: false,
            atMs: 1_400,
            mode: .pushToTalk,
            holdThresholdMs: 350,
            external: false
        ))
        #expect(releaseEffects == [.scheduleReleaseGrace(deadlineMs: 1_450)])

        // Auto-repeat key-down within grace window cancels the deferred release.
        let bounceEffects = sm.handle(.keyEdge(
            isPressed: true,
            atMs: 1_420,
            mode: .pushToTalk,
            holdThresholdMs: 350,
            external: false
        ))
        #expect(bounceEffects == [.clearReleaseGrace])
        #expect(sm.stage == .recording(locked: false))

        // Real release followed by grace expiry stops recording and enters processing.
        _ = sm.handle(.keyEdge(
            isPressed: false,
            atMs: 1_800,
            mode: .pushToTalk,
            holdThresholdMs: 350,
            external: false
        ))
        let stopEffects = sm.handle(.releaseGraceExpired(atMs: 1_850))
        #expect(stopEffects == [.stopRecording])
        #expect(sm.stage == .processing)

        let idleEffects = sm.handle(.processingFinished(atMs: 2_100))
        #expect(idleEffects.isEmpty)
        #expect(sm.stage == .idle)
    }

    @Test("Toggle mode locks on press, ignores release, stops on next press, and keeps busy parity")
    func toggleModeAndBusyParity() {
        var sm = DictationCoordinatorStateMachine()

        let start = sm.handle(.keyEdge(
            isPressed: true,
            atMs: 100,
            mode: .toggle,
            holdThresholdMs: 350,
            external: false
        ))
        #expect(start == [.startRecording(locked: true)])
        #expect(sm.isLocked)

        // Release is ignored in toggle mode.
        let release = sm.handle(.keyEdge(
            isPressed: false,
            atMs: 250,
            mode: .toggle,
            holdThresholdMs: 350,
            external: false
        ))
        #expect(release.isEmpty)
        #expect(sm.stage == .recording(locked: true))

        // Second press stops and moves to processing.
        let stop = sm.handle(.keyEdge(
            isPressed: true,
            atMs: 900,
            mode: .toggle,
            holdThresholdMs: 350,
            external: false
        ))
        #expect(stop == [.clearReleaseGrace, .stopRecording])
        #expect(sm.stage == .processing)

        // Two presses while busy cancel each other out (parity preserved).
        _ = sm.handle(.keyEdge(isPressed: true, atMs: 1_000, mode: .toggle, holdThresholdMs: 350, external: false))
        _ = sm.handle(.keyEdge(isPressed: true, atMs: 1_100, mode: .toggle, holdThresholdMs: 350, external: false))
        let afterCancelDrain = sm.handle(.processingFinished(atMs: 1_300))
        #expect(afterCancelDrain.isEmpty)
        #expect(sm.stage == .idle)

        // One press while busy starts a locked recording immediately on drain.
        _ = sm.handle(.keyEdge(isPressed: true, atMs: 1_500, mode: .toggle, holdThresholdMs: 350, external: false))
        _ = sm.handle(.keyEdge(isPressed: true, atMs: 1_700, mode: .toggle, holdThresholdMs: 350, external: false))
        #expect(sm.stage == .processing)
        _ = sm.handle(.keyEdge(isPressed: true, atMs: 1_800, mode: .toggle, holdThresholdMs: 350, external: false))
        let resumed = sm.handle(.processingFinished(atMs: 2_000))
        #expect(resumed == [.startRecording(locked: true)])
        #expect(sm.stage == .recording(locked: true))
    }

    @Test("Hold-or-Toggle classifies short tap as locked and long hold as stop-on-release")
    func holdOrToggleClassification() {
        var sm = DictationCoordinatorStateMachine()

        // Short tap (120 ms < 350 ms threshold) locks recording.
        _ = sm.handle(.keyEdge(isPressed: true, atMs: 1_000, mode: .holdOrToggle, holdThresholdMs: 350, external: false))
        _ = sm.handle(.keyEdge(isPressed: false, atMs: 1_120, mode: .holdOrToggle, holdThresholdMs: 350, external: false))
        let tapResult = sm.handle(.releaseGraceExpired(atMs: 1_170))
        #expect(tapResult == [.lockRecording])
        #expect(sm.stage == .recording(locked: true))

        // Next press stops locked recording.
        let stopLocked = sm.handle(.keyEdge(isPressed: true, atMs: 2_000, mode: .holdOrToggle, holdThresholdMs: 350, external: false))
        #expect(stopLocked == [.clearReleaseGrace, .stopRecording])
        _ = sm.handle(.processingFinished(atMs: 2_200))

        // Long hold (600 ms >= 350 ms) stops on release.
        _ = sm.handle(.keyEdge(isPressed: true, atMs: 3_000, mode: .holdOrToggle, holdThresholdMs: 350, external: false))
        _ = sm.handle(.keyEdge(isPressed: false, atMs: 3_600, mode: .holdOrToggle, holdThresholdMs: 350, external: false))
        let holdResult = sm.handle(.releaseGraceExpired(atMs: 3_650))
        #expect(holdResult == [.stopRecording])
        #expect(sm.stage == .processing)
    }

    // MARK: - Smoothed VAD (Handy parity)

    private struct ScriptedVAD: FrameVoiceActivityDetector {
        let frameSamples = 4
        var script: [Bool]
        var cursor = 0

        mutating func isVoice(_ frame: [Float]) -> Bool {
            guard cursor < script.count else { return false }
            let val = script[cursor]
            cursor += 1
            return val
        }

        mutating func reset() {
            cursor = 0
        }
    }

    @Test("Smoothed VAD emits pre-roll on onset, sustains hangover, and reports trailing withheld frames")
    func smoothedVADPrefillHangoverAndTailReport() {
        var vad = SmoothedVoiceActivityDetector(
            inner: ScriptedVAD(script: [false, true, true, false, false, false, false]),
            prefillFrames: 2,
            hangoverFrames: 2,
            onsetFrames: 2
        )

        #expect(!vad.pushFrame([0.1, 0.1, 0.1, 0.1]).isSpeech) // silence buffered as pre-roll
        #expect(!vad.pushFrame([0.8, 0.8, 0.8, 0.8]).isSpeech) // onset 1/2

        // Onset 2/2 confirms speech and flushes pre-roll (3 frames = 12 samples).
        if case .speech(let chunk) = vad.pushFrame([0.9, 0.9, 0.9, 0.9]) {
            #expect(chunk.count == 12)
        } else {
            Issue.record("Expected onset confirmation to emit prefill + current frame")
        }

        // Two hangover frames still emit speech; next silence ends speech.
        #expect(vad.pushFrame([0.0, 0.0, 0.0, 0.0]).isSpeech)
        #expect(vad.pushFrame([0.0, 0.0, 0.0, 0.0]).isSpeech)
        #expect(!vad.pushFrame([0.0, 0.0, 0.0, 0.0]).isSpeech)
        #expect(!vad.pushFrame([0.0, 0.0, 0.0, 0.0]).isSpeech)

        let report = vad.tailReport()
        #expect(!report.inSpeech)
        #expect(report.withheldFrames == 2)
        #expect(report.withheldVoicedFrames == 0)
    }

    @Test("DictationVADProcessor skips pure silence and preserves voiced tone bursts")
    func vadProcessorSilenceVsSpeech() {
        // 1 second of silence at 16 kHz.
        let silence = [Float](repeating: 0.0, count: 16_000)
        let silenceResult = DictationVADProcessor.filterSpeech(samples: silence)
        #expect(!silenceResult.containsSpeech)

        // 0.5 s silence + 0.5 s 320 Hz speech-band wave + 0.5 s silence.
        var samples = [Float](repeating: 0.0, count: 8_000)
        for i in 0..<8_000 {
            let t = Float(i) / 16_000.0
            samples.append(0.25 * sinf(2.0 * .pi * 320.0 * t))
        }
        samples.append(contentsOf: [Float](repeating: 0.0, count: 8_000))

        let speechResult = DictationVADProcessor.filterSpeech(samples: samples)
        #expect(speechResult.containsSpeech)
        #expect(speechResult.samples.count >= 8_000)
        #expect(speechResult.samples.count <= samples.count)
    }

    // MARK: - Text Cleanup & Bib Wake-Word Routing

    @Test("Cleans Whisper artifacts, stutters, language-gated fillers, and custom words")
    func transcriptCleanupAndCustomWords() {
        let artifactOnly = DictationTextProcessor.cleanWhisperTranscript(
            " [BLANK_AUDIO] (music) ",
            language: .auto
        )
        #expect(artifactOnly.isEmpty)

        let hallucination = DictationTextProcessor.cleanWhisperTranscript(
            "Thank you for watching.",
            language: .english
        )
        #expect(hallucination.isEmpty)

        let englishCleaned = DictationTextProcessor.cleanWhisperTranscript(
            "Um, I I I think Charge B works great.",
            language: .english,
            filterFillers: true,
            customWords: ["ChargeBee"]
        )
        #expect(englishCleaned == "I think ChargeBee works great.")

        // German "um" is a real word ("um 15 Uhr") and must NOT be stripped; "ähm" IS stripped.
        let germanCleaned = DictationTextProcessor.cleanWhisperTranscript(
            "Ähm, wir treffen uns um 15 Uhr.",
            language: .german,
            filterFillers: true
        )
        #expect(germanCleaned == "Wir treffen uns um 15 Uhr.")
    }

    @Test("Routes pure dictation with zero LLM unless explicit Bib wake prefix is spoken")
    func dictationVsBibCommandRouting() {
        let plain = DictationTextProcessor.route(
            transcript: "Let's meet tomorrow at 3 PM in Berlin.",
            wakeWordRoutingEnabled: true
        )
        #expect(plain == .dictate(text: "Let's meet tomorrow at 3 PM in Berlin."))

        let wordBoundary = DictationTextProcessor.route(
            transcript: "Bible verses are quoted here.",
            wakeWordRoutingEnabled: true
        )
        #expect(wordBoundary == .dictate(text: "Bible verses are quoted here."))

        let heyBip = DictationTextProcessor.route(
            transcript: "Hey BIP, export this canvas as PNG.",
            wakeWordRoutingEnabled: true
        )
        #expect(heyBip == .bibCommand(
            command: "export this canvas as PNG.",
            originalTranscript: "Hey BIP, export this canvas as PNG."
        ))

        let heyBib = DictationTextProcessor.route(
            transcript: "Hey Bib, export this canvas as PNG.",
            wakeWordRoutingEnabled: true
        )
        #expect(heyBib == .bibCommand(
            command: "export this canvas as PNG.",
            originalTranscript: "Hey Bib, export this canvas as PNG."
        ))

        let disabled = DictationTextProcessor.route(
            transcript: "Hey BIP, export this canvas as PNG.",
            wakeWordRoutingEnabled: false
        )
        #expect(disabled == .dictate(text: "Hey BIP, export this canvas as PNG."))
    }

    // MARK: - Reliable Paste Transaction State (Handy parity)

    @Test("PasteTransactionState ignores pre-injection reads, honors quiet window, and guards restore")
    func reliablePasteTransactionTiming() {
        var tx = PasteTransactionState(publishedAtMs: 1_000)

        // Eager clipboard manager reads before Cmd+V is injected -> does not trigger finish.
        tx.recordReceipt(atMs: 1_005)
        tx.injectedAtMs = 1_010
        #expect(!tx.anyReceiptAfterInjection)
        #expect(tx.evaluate(atMs: 1_300) == .keepWaiting)

        // Focused app reads clipboard at 1_040 and again at 1_090 (Chromium probe + read).
        tx.recordReceipt(atMs: 1_040)
        tx.recordReceipt(atMs: 1_090)
        #expect(tx.anyReceiptAfterInjection)
        #expect(tx.evaluate(atMs: 1_250) == .keepWaiting) // only 160 ms since last receipt (< 200 ms)
        #expect(tx.evaluate(atMs: 1_290) == .finish)      // 200 ms quiet period satisfied

        // Concurrent user copy changes pasteboard changeCount -> never clobber.
        #expect(PasteTransactionState.shouldRestorePreviousClipboard(
            ownershipLost: false,
            currentChangeCount: 42,
            expectedChangeCount: 42
        ))
        #expect(!PasteTransactionState.shouldRestorePreviousClipboard(
            ownershipLost: false,
            currentChangeCount: 43,
            expectedChangeCount: 42
        ))
        #expect(!PasteTransactionState.shouldRestorePreviousClipboard(
            ownershipLost: true,
            currentChangeCount: 42,
            expectedChangeCount: 42
        ))
    }

    // MARK: - Settings & History Contracts (bib-settings-cloud)

    @Test("DictationSettings JSON round-trip normalizes values and supports auto/de/en/tr")
    func settingsCodableAndLanguages() throws {
        #expect(Set(DictationLanguage.allCases.map(\.whisperCode)) == Set(["auto", "de", "en", "tr"]))
        #expect(WhisperModelVariant.largeV3TurboQ5_0.filename == "ggml-large-v3-turbo-q5_0.bin")
        #expect(WhisperModelVariant.largeV3TurboQ8_0.filename == "ggml-large-v3-turbo-q8_0.bin")

        var settings = DictationSettings.default
        settings.hotkey = .fnGlobe
        settings.activationMode = .holdOrToggle
        settings.language = .turkish
        settings.modelVariant = .largeV3TurboQ8_0
        settings.customWords = ["  Plov  ", "", "Whisper"]
        settings.holdThresholdMs = 99_999 // should clamp to 2000

        let encoded = try settings.encodedJSONData()
        let decoded = try DictationSettings.decoded(from: encoded)
        #expect(decoded.hotkey == .fnGlobe)
        #expect(decoded.activationMode == .holdOrToggle)
        #expect(decoded.language == .turkish)
        #expect(decoded.modelVariant == .largeV3TurboQ8_0)
        #expect(decoded.customWords == ["Plov", "Whisper"])
        #expect(decoded.holdThresholdMs == 2_000)
    }

    @Test("DictationHistoryBuffer stores newest-first, enforces limit, and searches by text or app")
    func historyBufferManagement() {
        var buffer = DictationHistoryBuffer(maxEntries: 2)
        let first = DictationHistoryEntry(
            text: "First note in Apple Notes",
            language: "en",
            modelId: WhisperModelVariant.largeV3TurboQ5_0.id,
            audioDurationMs: 2_100,
            transcriptionMs: 310,
            endToEndMs: 340,
            targetAppName: "Notes"
        )
        let second = DictationHistoryEntry(
            text: "Guten Tag aus Berlin",
            language: "de",
            modelId: WhisperModelVariant.largeV3TurboQ5_0.id,
            audioDurationMs: 1_800,
            transcriptionMs: 280,
            endToEndMs: 305,
            targetAppName: "Mail"
        )
        let third = DictationHistoryEntry(
            text: "Merhaba dünya",
            language: "tr",
            modelId: WhisperModelVariant.largeV3TurboQ5_0.id,
            audioDurationMs: 1_500,
            transcriptionMs: 260,
            endToEndMs: 290,
            targetAppName: "Slack"
        )

        buffer.append(first)
        buffer.append(second)
        buffer.append(third)

        #expect(buffer.entries.count == 2)
        #expect(buffer.entries[0].id == third.id)
        #expect(buffer.entries[1].id == second.id)
        #expect(buffer.search(query: "berlin").map(\.id) == [second.id])
        #expect(buffer.search(query: "slack").map(\.id) == [third.id])

        buffer.delete(id: third.id)
        #expect(buffer.entries.count == 1)
        buffer.clear()
        #expect(buffer.entries.isEmpty)
    }
}
