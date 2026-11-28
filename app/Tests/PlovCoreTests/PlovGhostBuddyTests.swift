import CoreGraphics
import Foundation
import PlovCore
import Testing

@Suite("PlovGhostBuddy")
struct PlovGhostBuddyTests {
    @Test("Clamps extreme eye offsets radially inside the Ghost face budget")
    func clampsEyeOffsetWithinUnitCircle() {
        let origin = CGPoint(x: 400, y: 300)
        let exactOrigin = GhostEyeOffset.clamped(from: origin, to: origin, trackingRadius: 240)
        #expect(exactOrigin == .zero)

        let extremeTarget = CGPoint(x: 12_000, y: -9_500)
        let clamped = GhostEyeOffset.clamped(
            from: origin,
            to: extremeTarget,
            trackingRadius: 240,
            maxMagnitude: 1.0
        )
        #expect(clamped.magnitude <= 1.00001)
        #expect(clamped.magnitude > 0.90)
        #expect(clamped.dx > 0)
        #expect(clamped.dy < 0)

        let nonFinite = GhostEyeOffset.clamped(
            from: CGPoint(x: CGFloat.nan, y: 0),
            to: extremeTarget,
            trackingRadius: 240
        )
        #expect(nonFinite == .zero)
    }

    @Test("Resolves expressive Ghost postures across safety, pointing, voice, and sleep")
    func resolvesExpressivePostures() {
        #expect(
            PlovGhostPosture.resolve(
                buddyState: .working,
                beamMode: .alert,
                isPaused: true
            ) == .sleeping
        )

        #expect(
            PlovGhostPosture.resolve(
                buddyState: .working,
                beamMode: .alert
            ) == .alert
        )

        #expect(
            PlovGhostPosture.resolve(
                buddyState: .default,
                beamMode: .done
            ) == .happy
        )

        #expect(
            PlovGhostPosture.resolve(
                buddyState: .working,
                beamMode: .active,
                action: "AXButton · Search",
                hasTarget: true
            ) == .point
        )

        #expect(
            PlovGhostPosture.resolve(
                buddyState: .default,
                beamMode: .idle,
                isVoiceListening: true
            ) == .listening
        )

        #expect(
            PlovGhostPosture.resolve(
                buddyState: .working,
                beamMode: .active,
                hasTarget: false
            ) == .thinking
        )

        #expect(
            PlovGhostPosture.resolve(
                buddyState: .default,
                beamMode: .idle
            ) == .idle
        )
    }

    @Test("Evaluates reduced motion, blink window, and alert wide-eyed state cleanly")
    func evaluatesAnimationSamples() {
        let reduced = GhostAnimationSample.evaluate(
            posture: .point,
            elapsed: 1.25,
            eyeOffset: GhostEyeOffset(dx: 0.8, dy: -0.4),
            reduceMotion: true
        )
        #expect(reduced.floatOffsetY == 0)
        #expect(reduced.tiltDegrees == 0)
        #expect(reduced.scaleX == 1.0)
        #expect(reduced.scaleY == 1.0)
        #expect(reduced.blinkOpen == 1.0)

        let alertSample = GhostAnimationSample.evaluate(
            posture: .alert,
            elapsed: 3.98,
            eyeOffset: .zero,
            reduceMotion: false,
            blinkSeed: 0.37
        )
        #expect(alertSample.blinkOpen == 1.0)
        #expect(alertSample.scaleY > 1.0)

        // Verify natural blink dips below 0.2 during its scheduled lid closure and stays open otherwise.
        var minBlink: CGFloat = 1.0
        var openCount = 0
        for step in 0..<450 {
            let t = Double(step) * 0.01
            let open = GhostAnimationSample.blinkOpenFraction(at: t, seed: 0.37)
            minBlink = min(minBlink, open)
            if open > 0.99 {
                openCount += 1
            }
        }
        #expect(minBlink < 0.15)
        #expect(openCount > 400)
    }
}
