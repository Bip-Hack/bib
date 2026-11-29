import CoreGraphics
import Foundation

/// Expressive posture states for Plovik's fluffy white Ghost companion.
public enum PlovGhostPosture: String, Sendable, Equatable, CaseIterable {
    case idle
    case listening
    case thinking
    /// Voice output playing: gentle syllable-rate bob.
    case speaking
    case point
    case happy
    case alert
    case sleeping

    public static func resolve(
        buddyState: BuddyActivityState,
        beamMode: BeamMode,
        isVoiceListening: Bool = false,
        isPaused: Bool = false,
        action: String? = nil,
        hasTarget: Bool = false,
        hasPendingApproval: Bool = false
    ) -> PlovGhostPosture {
        if isPaused || buddyState == .sleeping {
            return .sleeping
        }
        if beamMode == .alert {
            return .alert
        }
        if beamMode == .done {
            return .happy
        }

        let normalizedAction = (action ?? "").lowercased()
        let isPointingVerb = normalizedAction.contains("point")
            || normalizedAction.contains("highlight")
            || normalizedAction.contains("click")
            || normalizedAction.contains("press")
            || normalizedAction.contains("axbutton")

        if hasTarget && (isPointingVerb || hasPendingApproval || beamMode == .active || beamMode == .base) {
            return .point
        }
        if isVoiceListening {
            return .listening
        }
        if buddyState == .working || beamMode == .active || beamMode == .base {
            return .thinking
        }
        return .idle
    }
}

/// Normalized 2D eye / gaze offset bounded radially inside `[-1, 1]` so Plovik's two dark
/// oval eyes track the cursor or target `AXFrame` without ever clipping outside the face.
public struct GhostEyeOffset: Sendable, Equatable {
    public var dx: CGFloat
    public var dy: CGFloat

    public static let zero = GhostEyeOffset(dx: 0, dy: 0)

    public init(dx: CGFloat, dy: CGFloat) {
        self.dx = dx.isFinite ? dx : 0
        self.dy = dy.isFinite ? dy : 0
    }

    public var magnitude: CGFloat {
        hypot(dx, dy)
    }

    /// Computes a soft-saturated, radially bounded gaze offset from `origin` toward `target`
    /// (both in the same top-left screen or local coordinate space).
    public static func clamped(
        from origin: CGPoint,
        to target: CGPoint,
        trackingRadius: CGFloat,
        maxMagnitude: CGFloat = 1.0
    ) -> GhostEyeOffset {
        guard origin.x.isFinite,
              origin.y.isFinite,
              target.x.isFinite,
              target.y.isFinite,
              trackingRadius.isFinite,
              maxMagnitude.isFinite,
              maxMagnitude > 0
        else {
            return .zero
        }

        let safeRadius = max(1.0, trackingRadius)
        let rawX = (target.x - origin.x) / safeRadius
        let rawY = (target.y - origin.y) / safeRadius
        let rawMag = hypot(rawX, rawY)

        guard rawMag > 1e-6 else {
            return .zero
        }

        let saturated = (rawMag / (1.0 + 0.35 * rawMag)) * 1.15
        let clampedMag = min(maxMagnitude, saturated)
        let scale = clampedMag / rawMag

        return GhostEyeOffset(dx: rawX * scale, dy: rawY * scale)
    }

    /// Exponentially damps toward `target` by `factor` in `0...1`.
    public func interpolated(toward target: GhostEyeOffset, factor: CGFloat) -> GhostEyeOffset {
        let t = min(1.0, max(0.0, factor.isFinite ? factor : 1.0))
        return GhostEyeOffset(
            dx: dx + (target.dx - dx) * t,
            dy: dy + (target.dy - dy) * t
        )
    }
}

/// Sampled frame parameters driving `PlovGhostBuddyView` at 60fps (or static in reduced motion).
public struct GhostAnimationSample: Sendable, Equatable {
    public var floatOffsetY: CGFloat
    public var tiltDegrees: Double
    public var scaleX: CGFloat
    public var scaleY: CGFloat
    public var blinkOpen: CGFloat

    public init(
        floatOffsetY: CGFloat,
        tiltDegrees: Double,
        scaleX: CGFloat,
        scaleY: CGFloat,
        blinkOpen: CGFloat
    ) {
        self.floatOffsetY = floatOffsetY
        self.tiltDegrees = tiltDegrees
        self.scaleX = scaleX
        self.scaleY = scaleY
        self.blinkOpen = blinkOpen
    }

    /// Deterministic natural blink curve (`0.08...1.0`) firing roughly every ~3.9–4.4 seconds.
    public static func blinkOpenFraction(at elapsedSeconds: TimeInterval, seed: Double = 0.37) -> CGFloat {
        guard elapsedSeconds.isFinite else { return 1.0 }
        let clampedSeed = min(1.0, max(0.0, seed.isFinite ? seed : 0.37))
        let period = 3.85 + clampedSeed * 0.65
        let offsetTime = max(0.0, elapsedSeconds + clampedSeed * 2.3)
        let phase = offsetTime.truncatingRemainder(dividingBy: period)
        let blinkDuration = 0.16

        guard phase >= (period - blinkDuration) else {
            return 1.0
        }

        // Smooth cosine lid closure down to 0.08 and back up to 1.0.
        let local = (phase - (period - blinkDuration)) / blinkDuration
        let closure = 0.5 - 0.5 * cos(local * 2.0 * .pi)
        return CGFloat(1.0 - 0.92 * closure)
    }

    /// Evaluates Plovik's body float, swoop tilt, squash-stretch, and eye blink at `elapsed`.
    public static func evaluate(
        posture: PlovGhostPosture,
        elapsed: TimeInterval,
        eyeOffset: GhostEyeOffset = .zero,
        reduceMotion: Bool = false,
        blinkSeed: Double = 0.37
    ) -> GhostAnimationSample {
        if reduceMotion {
            return GhostAnimationSample(
                floatOffsetY: 0,
                tiltDegrees: 0,
                scaleX: 1.0,
                scaleY: 1.0,
                blinkOpen: posture == .sleeping ? 0.10 : 1.0
            )
        }

        let t = elapsed.isFinite ? elapsed : 0
        let blink = blinkOpenFraction(at: t, seed: blinkSeed)

        switch posture {
        case .sleeping:
            return GhostAnimationSample(
                floatOffsetY: 1.5,
                tiltDegrees: -2.0,
                scaleX: 1.02,
                scaleY: 0.98,
                blinkOpen: 0.08
            )

        case .idle:
            let floatY = CGFloat(sin(t * 1.55)) * 2.6
            let sway = sin(t * 1.15) * 2.1 + Double(eyeOffset.dx) * 4.5
            let breath = CGFloat(sin(t * 1.55)) * 0.014
            return GhostAnimationSample(
                floatOffsetY: floatY,
                tiltDegrees: max(-10.0, min(10.0, sway)),
                scaleX: 1.0 - breath,
                scaleY: 1.0 + breath,
                blinkOpen: blink
            )

        case .listening:
            // Leans in attentively: slower, shallower bob with a slight forward stretch.
            let bobY = CGFloat(sin(t * 2.6)) * 1.8 - 1.0
            let pulse = CGFloat(sin(t * 2.6)) * 0.016
            let tilt = sin(t * 1.7) * 2.0 + Double(eyeOffset.dx) * 5.0
            return GhostAnimationSample(
                floatOffsetY: bobY,
                tiltDegrees: max(-12.0, min(12.0, tilt)),
                scaleX: 0.99 - pulse,
                scaleY: 1.03 + pulse,
                blinkOpen: blink
            )

        case .thinking:
            // Ponders: slow side-to-side rock with a lazier float.
            let bobY = CGFloat(sin(t * 1.9)) * 2.4
            let pulse = CGFloat(sin(t * 3.8)) * 0.012
            let tilt = sin(t * 1.3) * 7.0 + Double(eyeOffset.dx) * 3.0
            return GhostAnimationSample(
                floatOffsetY: bobY,
                tiltDegrees: max(-12.0, min(12.0, tilt)),
                scaleX: 1.0 - pulse,
                scaleY: 1.0 + pulse,
                blinkOpen: blink
            )

        case .speaking:
            // Syllable-rate squash and stretch, like a soft voice pulse through the body.
            let syllable = abs(sin(t * 2 * .pi * 2.15))
            let bobY = -CGFloat(syllable) * 2.2
            let stretch = CGFloat(syllable) * 0.035
            return GhostAnimationSample(
                floatOffsetY: bobY,
                tiltDegrees: sin(t * 1.8) * 2.5 + Double(eyeOffset.dx) * 4.0,
                scaleX: 1.0 + stretch * 0.6,
                scaleY: 1.0 - stretch * 0.4 + 0.01,
                blinkOpen: blink
            )

        case .point:
            let hoverY = CGFloat(sin(t * 2.6)) * 1.8 - 1.5
            let swoopTilt = max(
                -14.0,
                min(14.0, Double(eyeOffset.dx) * 12.5 - Double(eyeOffset.dy) * 2.5)
            )
            return GhostAnimationSample(
                floatOffsetY: hoverY,
                tiltDegrees: swoopTilt,
                scaleX: 0.99,
                scaleY: 1.02,
                blinkOpen: blink
            )

        case .happy:
            let bounceWave = sin(t * 5.2)
            let hopY = -abs(CGFloat(bounceWave)) * 4.2
            let stretch = CGFloat(bounceWave) * 0.045
            return GhostAnimationSample(
                floatOffsetY: hopY,
                tiltDegrees: sin(t * 2.6) * 3.5,
                scaleX: 1.0 - stretch,
                scaleY: 1.0 + stretch,
                blinkOpen: blink
            )

        case .alert:
            let tremor = sin(t * 9.0) * 1.4
            let alertPulse = CGFloat(0.5 + 0.5 * sin(t * 4.5)) * 0.025
            return GhostAnimationSample(
                floatOffsetY: -1.5,
                tiltDegrees: tremor,
                scaleX: 1.02 + alertPulse,
                scaleY: 1.04 + alertPulse,
                blinkOpen: 1.0
            )
        }
    }
}

extension GhostEyeOffset {
    /// Slow upward wander used while Bib is thinking (eyes drift up-left and up-right).
    public static func thinkingWander(at elapsed: TimeInterval) -> GhostEyeOffset {
        let t = elapsed.isFinite ? elapsed : 0
        let dx = CGFloat(sin(t * 0.9)) * 0.75
        let dy = -0.55 + CGFloat(sin(t * 1.7)) * 0.12
        return GhostEyeOffset(dx: dx, dy: dy)
    }
}
