@preconcurrency import AVFoundation
import Foundation
import os
import PlovCore

/// Lock-backed 16 kHz mono Float32 sample accumulator for local Whisper dictation.
///
/// Uses linear interpolation resampling from the hardware input rate (typically 48 kHz)
/// to 16 kHz and builds standard PCM16 WAV payloads after optional Handy-style smoothed VAD.
final class DictationPCMBuffer: Sendable {
    /// 16 kHz * 300 s (5 minutes) cap keeps memory bounded (~19 MB max Float32).
    private static let maxSampleCount = 16_000 * 300
    private let storage = OSAllocatedUnfairLock(initialState: [Float]())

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

        var resampled = [Float]()
        resampled.reserveCapacity(outCount)
        for index in 0..<outCount {
            let exactPos = Double(index) * ratio
            let leftIdx = min(frameCount - 1, Int(exactPos))
            let rightIdx = min(frameCount - 1, leftIdx + 1)
            let frac = Float(exactPos - Double(leftIdx))
            let interpolated = samples[leftIdx] * (1.0 - frac) + samples[rightIdx] * frac
            resampled.append(max(-1.0, min(1.0, interpolated)))
        }

        let chunk = resampled
        storage.withLock { pcm in
            let remaining = Self.maxSampleCount - pcm.count
            guard remaining > 0 else { return }
            if chunk.count <= remaining {
                pcm.append(contentsOf: chunk)
            } else {
                pcm.append(contentsOf: chunk.prefix(remaining))
            }
        }
    }

    func takeSamples() -> [Float] {
        storage.withLock { pcm in
            let copy = pcm
            pcm.removeAll(keepingCapacity: false)
            return copy
        }
    }

    func reset() {
        storage.withLock { $0.removeAll(keepingCapacity: false) }
    }

    /// Encodes 16 kHz mono Float32 samples into a standard 16-bit PCM WAV byte buffer.
    static func encodeWAV(samples: [Float], sampleRate: UInt32 = 16_000) -> Data {
        guard !samples.isEmpty else { return Data() }

        var pcm16 = [Int16]()
        pcm16.reserveCapacity(samples.count)
        for sample in samples {
            let clamped = max(-1.0, min(1.0, sample))
            pcm16.append(Int16(clamped * 32767.0))
        }

        let numChannels: UInt16 = 1
        let bitsPerSample: UInt16 = 16
        let byteRate: UInt32 = sampleRate * UInt32(numChannels) * UInt32(bitsPerSample / 8)
        let blockAlign: UInt16 = numChannels * (bitsPerSample / 8)
        let dataByteCount = UInt32(pcm16.count * MemoryLayout<Int16>.size)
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
        pcm16.withUnsafeBytes { raw in
            data.append(raw.bindMemory(to: UInt8.self))
        }
        return data
    }
}

/// Captures microphone audio for local Whisper dictation using `AVAudioEngine`.
///
/// Concurrency safety (PR 1 fix): AVFoundation invokes the input tap on its private
/// realtime audio thread. The tap block is always built inside a `nonisolated static`
/// helper referencing only `Sendable` lock-backed objects (`DictationPCMBuffer`,
/// `VoiceInputLevel`), so Swift 6 never traps on `_dispatch_assert_queue_fail`.
@MainActor
final class DictationAudioCapture {
    private let logger = Logger(subsystem: "dev.plov.app", category: "DictationAudio")
    private let pcmBuffer = DictationPCMBuffer()
    private let level: VoiceInputLevel
    private var audioEngine: AVAudioEngine?

    var isCapturing: Bool {
        audioEngine != nil
    }

    init(level: VoiceInputLevel) {
        self.level = level
    }

    /// Reuses Bib's TCC microphone permission flow cleanly.
    func ensureMicrophonePermission(onPrompting: @MainActor () -> Void) async -> SpeechPermissionStatus {
        switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .authorized:
            return .authorized
        case .denied:
            return .denied
        case .restricted:
            return .restricted
        case .notDetermined:
            onPrompting()
            let granted = await AVCaptureDevice.requestAccess(for: .audio)
            return granted ? .authorized : .denied
        @unknown default:
            return .notDetermined
        }
    }

    func start() throws {
        stopAndDiscard()
        pcmBuffer.reset()

        let engine = AVAudioEngine()
        let inputNode = engine.inputNode
        let format = inputNode.outputFormat(forBus: 0)
        guard format.sampleRate > 0, format.channelCount > 0 else {
            throw NSError(
                domain: "dev.plov.dictation.audio",
                code: 1,
                userInfo: [NSLocalizedDescriptionKey: "No audio input device available."]
            )
        }

        inputNode.installTap(
            onBus: 0,
            bufferSize: 1024,
            format: format,
            block: Self.makeTapBlock(pcmBuffer: pcmBuffer, level: level)
        )

        engine.prepare()
        do {
            try engine.start()
            audioEngine = engine
            logger.info("Started dictation AVAudioEngine capture (rate=\(format.sampleRate, privacy: .public) Hz)")
        } catch {
            inputNode.removeTap(onBus: 0)
            engine.stop()
            level.reset()
            throw error
        }
    }

    /// Stops capture and returns the accumulated 16 kHz mono Float32 samples.
    func stopAndTakeSamples() -> [Float] {
        if let engine = audioEngine {
            engine.inputNode.removeTap(onBus: 0)
            engine.stop()
        }
        audioEngine = nil
        level.reset()
        return pcmBuffer.takeSamples()
    }

    func stopAndDiscard() {
        if let engine = audioEngine {
            engine.inputNode.removeTap(onBus: 0)
            engine.stop()
        }
        audioEngine = nil
        level.reset()
        pcmBuffer.reset()
    }

    // MARK: - Realtime-Safe Tap Builder

    private nonisolated static func makeTapBlock(
        pcmBuffer: DictationPCMBuffer,
        level: VoiceInputLevel
    ) -> AVAudioNodeTapBlock {
        { buffer, _ in
            pcmBuffer.append(buffer: buffer)
            let rms = computeRMS(buffer: buffer)
            level.update(rms: rms)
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
}
