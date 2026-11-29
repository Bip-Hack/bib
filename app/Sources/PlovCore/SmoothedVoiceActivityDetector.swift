import Foundation

/// Frame classification returned by `SmoothedVoiceActivityDetector`
/// (ported from Handy's `audio_toolkit/vad/smoothed.rs`, MIT License, Copyright (c) 2025 CJ Pais).
public enum VadFrameResult: Sendable, Equatable {
    case speech([Float])
    case noise

    public var isSpeech: Bool {
        if case .speech = self { return true }
        return false
    }
}

/// End-of-recording diagnostic describing trailing withheld frames.
public struct VadTailReport: Sendable, Equatable {
    public var withheldFrames: Int
    public var withheldVoicedFrames: Int
    public var inSpeech: Bool
    public var onsetCounter: Int
    public var hangoverCounter: Int
}

/// Pluggable frame-level voice activity classifier.
public protocol FrameVoiceActivityDetector: Sendable {
    var frameSamples: Int { get }
    mutating func isVoice(_ frame: [Float]) -> Bool
    mutating func reset()
}

/// Zero-dependency 16 kHz energy + zero-crossing-rate voice activity detector with
/// adaptive noise-floor tracking. Runs in microseconds on Apple Silicon without needing
/// an ONNX runtime or extra downloaded model weights.
public struct EnergyZeroCrossingVAD: FrameVoiceActivityDetector, Sendable, Equatable {
    public let frameSamples: Int
    public let minRMSThreshold: Float
    public let noiseFloorMultiplier: Float
    public let minZeroCrossingRate: Float
    public let maxZeroCrossingRate: Float

    private var adaptiveNoiseFloor: Float
    private var frameCount: Int = 0

    public init(
        frameSamples: Int = 480, // 30 ms at 16 kHz
        minRMSThreshold: Float = 0.011,
        noiseFloorMultiplier: Float = 2.6,
        minZeroCrossingRate: Float = 0.008,
        maxZeroCrossingRate: Float = 0.45
    ) {
        self.frameSamples = max(64, frameSamples)
        self.minRMSThreshold = minRMSThreshold
        self.noiseFloorMultiplier = noiseFloorMultiplier
        self.minZeroCrossingRate = minZeroCrossingRate
        self.maxZeroCrossingRate = maxZeroCrossingRate
        self.adaptiveNoiseFloor = minRMSThreshold * 0.5
    }

    public mutating func isVoice(_ frame: [Float]) -> Bool {
        guard !frame.isEmpty else { return false }

        var sumSquares: Float = 0
        var zeroCrossings = 0
        var previous = frame[0]
        for index in 0..<frame.count {
            let sample = frame[index]
            sumSquares += sample * sample
            if index > 0 && ((sample >= 0 && previous < 0) || (sample < 0 && previous >= 0)) {
                zeroCrossings += 1
            }
            previous = sample
        }

        let rms = sqrtf(sumSquares / Float(frame.count))
        let zcr = Float(zeroCrossings) / Float(max(1, frame.count - 1))
        frameCount += 1

        let dynamicThreshold = max(minRMSThreshold, adaptiveNoiseFloor * noiseFloorMultiplier)
        let inSpeechBand = zcr >= minZeroCrossingRate && zcr <= maxZeroCrossingRate
        let voiced = rms >= dynamicThreshold && (inSpeechBand || rms >= dynamicThreshold * 2.2)

        // Track background noise slowly during quiet frames so fan/room noise adapts.
        if !voiced {
            let alpha: Float = frameCount < 10 ? 0.20 : 0.04
            adaptiveNoiseFloor = (1 - alpha) * adaptiveNoiseFloor + alpha * min(rms, minRMSThreshold * 1.8)
        }

        return voiced
    }

    public mutating func reset() {
        adaptiveNoiseFloor = minRMSThreshold * 0.5
        frameCount = 0
    }
}

/// Pre-roll + onset + hangover smoothing wrapper around a frame-level VAD
/// (ported from Handy's `SmoothedVad`).
///
/// Prevents clipped first syllables via `prefillFrames`, suppresses transient clicks via
/// `onsetFrames`, and preserves soft trailing consonants via `hangoverFrames`.
public struct SmoothedVoiceActivityDetector<Inner: FrameVoiceActivityDetector>: Sendable {
    private struct BufferedFrame: Sendable {
        var samples: [Float]
        var emitted: Bool
        var voiced: Bool
    }

    private var inner: Inner
    public let prefillFrames: Int
    public var hangoverFrames: Int
    public let onsetFrames: Int

    private var frameBuffer: [BufferedFrame] = []
    private var hangoverCounter: Int = 0
    private var onsetCounter: Int = 0
    private var inSpeech: Bool = false

    public init(
        inner: Inner,
        prefillFrames: Int = 15,
        hangoverFrames: Int = 15,
        onsetFrames: Int = 2
    ) {
        self.inner = inner
        self.prefillFrames = max(0, prefillFrames)
        self.hangoverFrames = max(0, hangoverFrames)
        self.onsetFrames = max(1, onsetFrames)
    }

    public var frameSamples: Int {
        inner.frameSamples
    }

    public mutating func pushFrame(_ frame: [Float]) -> VadFrameResult {
        frameBuffer.append(BufferedFrame(samples: frame, emitted: false, voiced: false))
        let maxBuffer = prefillFrames + 1
        if frameBuffer.count > maxBuffer {
            frameBuffer.removeFirst(frameBuffer.count - maxBuffer)
        }

        let isVoice = inner.isVoice(frame)
        if !frameBuffer.isEmpty {
            frameBuffer[frameBuffer.count - 1].voiced = isVoice
        }

        switch (inSpeech, isVoice) {
        case (false, true):
            onsetCounter += 1
            if onsetCounter >= onsetFrames {
                inSpeech = true
                hangoverCounter = hangoverFrames
                onsetCounter = 0

                var emittedSamples: [Float] = []
                for idx in frameBuffer.indices where !frameBuffer[idx].emitted {
                    emittedSamples.append(contentsOf: frameBuffer[idx].samples)
                    frameBuffer[idx].emitted = true
                }
                return .speech(emittedSamples)
            }
            return .noise

        case (true, true):
            hangoverCounter = hangoverFrames
            if !frameBuffer.isEmpty {
                frameBuffer[frameBuffer.count - 1].emitted = true
            }
            return .speech(frame)

        case (true, false):
            if hangoverCounter > 0 {
                hangoverCounter -= 1
                if !frameBuffer.isEmpty {
                    frameBuffer[frameBuffer.count - 1].emitted = true
                }
                return .speech(frame)
            }
            inSpeech = false
            return .noise

        case (false, false):
            onsetCounter = 0
            return .noise
        }
    }

    public func tailReport() -> VadTailReport {
        var withheldFrames = 0
        var withheldVoicedFrames = 0
        for frame in frameBuffer.reversed() {
            if frame.emitted { break }
            withheldFrames += 1
            if frame.voiced {
                withheldVoicedFrames += 1
            }
        }
        return VadTailReport(
            withheldFrames: withheldFrames,
            withheldVoicedFrames: withheldVoicedFrames,
            inSpeech: inSpeech,
            onsetCounter: onsetCounter,
            hangoverCounter: hangoverCounter
        )
    }

    public mutating func reset() {
        inner.reset()
        frameBuffer.removeAll(keepingCapacity: false)
        hangoverCounter = 0
        onsetCounter = 0
        inSpeech = false
    }
}

/// Summary of VAD-filtered dictation audio ready for `whisper.cpp`.
public struct VadFilteredAudio: Sendable, Equatable {
    public var samples: [Float]
    public var totalInputSamples: Int
    public var speechFrameCount: Int
    public var totalFrameCount: Int
    public var tailReport: VadTailReport

    public var containsSpeech: Bool {
        !samples.isEmpty && speechFrameCount > 0
    }

    public var speechRatio: Double {
        guard totalFrameCount > 0 else { return 0 }
        return Double(speechFrameCount) / Double(totalFrameCount)
    }
}

public enum DictationVADProcessor {
    /// Runs Handy's smoothed VAD over 16 kHz mono float samples, dropping pure silence
    /// while preserving pre-roll and trailing hangover around spoken segments.
    ///
    /// If the recording is very short (< 400 ms) or the VAD withheld voiced frames at the
    /// stop boundary without confirming onset, we preserve the trailing voiced burst rather
    /// than clipping a short one-word dictation like "Yes" or "Ja".
    public static func filterSpeech(
        samples: [Float],
        sampleRate: Int = 16_000,
        prefillFrames: Int = 15,
        hangoverFrames: Int = 15,
        onsetFrames: Int = 2
    ) -> VadFilteredAudio {
        let frameSize = max(160, (sampleRate * 30) / 1000) // 30 ms frames
        var vad = SmoothedVoiceActivityDetector(
            inner: EnergyZeroCrossingVAD(frameSamples: frameSize),
            prefillFrames: prefillFrames,
            hangoverFrames: hangoverFrames,
            onsetFrames: onsetFrames
        )

        var output: [Float] = []
        output.reserveCapacity(samples.count)
        var speechFrames = 0
        var totalFrames = 0

        var cursor = 0
        while cursor + frameSize <= samples.count {
            let slice = Array(samples[cursor..<(cursor + frameSize)])
            totalFrames += 1
            if case .speech(let chunk) = vad.pushFrame(slice) {
                speechFrames += 1
                output.append(contentsOf: chunk)
            }
            cursor += frameSize
        }

        // Preserve any trailing partial frame if we were actively in speech.
        let tail = vad.tailReport()
        if cursor < samples.count && tail.inSpeech {
            output.append(contentsOf: samples[cursor..<samples.count])
        }

        // If a brief single-word recording ended mid-onset (voiced frames withheld right at stop),
        // keep the original buffer so short utterances are never dropped.
        if output.isEmpty && tail.withheldVoicedFrames > 0 {
            return VadFilteredAudio(
                samples: samples,
                totalInputSamples: samples.count,
                speechFrameCount: tail.withheldVoicedFrames,
                totalFrameCount: max(totalFrames, 1),
                tailReport: tail
            )
        }

        return VadFilteredAudio(
            samples: output,
            totalInputSamples: samples.count,
            speechFrameCount: speechFrames,
            totalFrameCount: totalFrames,
            tailReport: tail
        )
    }
}
