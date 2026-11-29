import CoreGraphics
import Foundation
import PlovCore
import Testing

@Suite("CursorDrawLasso")
struct CursorDrawLassoTests {
    @Test("BezierFlightPath computes curved screen-safe swoop, retracting comet trail, and reduced-motion snap")
    func bezierFlightKinematicsAndTrail() {
        let safe = CGRect(x: 24, y: 50, width: 1392, height: 826)
        let origin = CGPoint(x: 720, y: 60)
        let destination = CGPoint(x: 320, y: 480)
        let flight = BezierFlightPath.make(
            from: origin,
            to: destination,
            safeBounds: safe,
            startedAt: 100.0
        )

        #expect(flight.duration >= 0.26 && flight.duration <= 0.44)
        #expect(safe.contains(flight.control))
        #expect(flight.point(at: 0) == origin)
        #expect(flight.point(at: 1) == destination)

        // Curve bows away from straight chord.
        let chordMid = CGPoint(x: (origin.x + destination.x) * 0.5, y: (origin.y + destination.y) * 0.5)
        let curveMid = flight.point(at: 0.5)
        #expect(hypot(curveMid.x - chordMid.x, curveMid.y - chordMid.y) > 10)

        // Mid-flight sample has active visible comet trail and non-zero bank tilt.
        let midSample = flight.sample(at: 100.0 + flight.duration * 0.45)
        #expect(midSample.progress > 0.45 && midSample.progress < 1.0)
        #expect(midSample.trailTrimEnd > midSample.trailTrimStart)
        #expect(midSample.trailOpacity > 0.4)
        #expect(!midSample.isSettled)

        // Post-landing sample settles cleanly at destination with trail dissolved.
        let settled = flight.sample(at: 100.0 + flight.duration + 0.30)
        #expect(settled.position == destination)
        #expect(settled.progress == 1.0)
        #expect(settled.trailOpacity == 0.0)
        #expect(settled.isSettled)

        // Reduced motion snaps immediately to destination with zero trail.
        let reduced = flight.sample(at: 100.05, reduceMotion: true)
        #expect(reduced.position == destination)
        #expect(reduced.trailOpacity == 0.0)
        #expect(reduced.isSettled)
    }

    @Test("FlyingBuddyLanding stays unobstructed near screen edges and aims straight at target")
    func flyingBuddyLandingEdgeSafety() {
        let screenSize = CGSize(width: 1440, height: 900)
        let safe = ScreenCoordinateMapper.safeOverlayBounds(
            screenSize: screenSize,
            topSafeInset: 38,
            edgeMargin: 28
        )

        // Center target prefers classic lower-right perch.
        let centerRect = CGRect(x: 500, y: 360, width: 160, height: 40)
        let centerLanding = FlyingBuddyLanding.compute(for: centerRect, screenSize: screenSize, topSafeInset: 38)
        #expect(centerLanding.anchor.x > centerRect.maxX)
        #expect(centerLanding.anchor.y > centerRect.maxY)
        #expect(safe.contains(centerLanding.anchor))

        // Target flush against bottom-right corner mirrors cleanly inside safe bounds.
        let cornerRect = CGRect(x: 1320, y: 840, width: 100, height: 42)
        let cornerLanding = FlyingBuddyLanding.compute(for: cornerRect, screenSize: screenSize, topSafeInset: 38)
        #expect(safe.contains(cornerLanding.anchor))
        #expect(cornerLanding.anchor.x < cornerRect.minX)
    }

    @Test("SpatialLassoSession filters tiny jitters, computes CG bounding box, and fades out after release")
    func spatialLassoLifecycle() throws {
        var lasso = SpatialLassoSession(activationTravelThreshold: 24, minSampleSpacing: 3, fadeOutDuration: 0.6)
        #expect(!lasso.isVisible)

        // Tiny accidental tap (<24pt travel) should NOT commit a lasso rect.
        lasso.begin(at: CGPoint(x: 300, y: 200), timestamp: 10.0)
        lasso.append(cgPoint: CGPoint(x: 304, y: 202), timestamp: 10.05)
        #expect(!lasso.hasMeaningfulStroke)
        #expect(lasso.finish(at: 10.1) == nil)
        #expect(lasso.phase == .idle)

        // Intentional hand-drawn circle around (400, 300) commits a valid TargetRect.
        lasso.begin(at: CGPoint(x: 460, y: 300), timestamp: 20.0)
        for i in 1...16 {
            let theta = CGFloat(i) / 16.0 * .pi * 2.0
            let pt = CGPoint(x: 400 + cos(theta) * 60, y: 300 + sin(theta) * 40)
            lasso.append(cgPoint: pt, timestamp: 20.0 + Double(i) * 0.02)
        }
        #expect(lasso.hasMeaningfulStroke)
        #expect(lasso.isVisible)

        let finishedRect = lasso.finish(at: 20.5)
        let rect = try #require(finishedRect)
        #expect(rect.x <= 340 && rect.x + rect.width >= 460)
        #expect(rect.y <= 260 && rect.y + rect.height >= 340)

        // Fade opacity decays cleanly to 0 after fadeOutDuration.
        #expect(lasso.opacity(at: 20.5) == 1.0)
        #expect(lasso.opacity(at: 20.8) > 0.1 && lasso.opacity(at: 20.8) < 0.7)
        #expect(lasso.isFadeComplete(at: 21.15))
    }

    @Test("Progressive voice-synced Teach Mode reveals annotations beat-by-beat and decodes wire fields")
    func progressiveVoiceSyncedTeachRevealsBeatByBeat() throws {
        let json = """
        {
          "type": "result",
          "state": "default",
          "beam": "active",
          "action": "teach",
          "teach_session_id": "teach_prog_1",
          "teach_goal": "Export PDF",
          "teach_active_step": 0,
          "progressive_reveal": true,
          "narration_beat": 0,
          "revealed_beat_count": 1,
          "narration_sentence": "First, click File.",
          "lasso_rect": { "x": 100, "y": 120, "w": 90, "h": 40 },
          "lasso_matched_label": "File",
          "teach_steps": [
            { "step": 1, "title": "Click File", "rect": { "x": 60, "y": 20, "w": 50, "h": 24 }, "status": "active", "kind": "ring" },
            { "step": 2, "title": "Choose PDF", "rect": { "x": 80, "y": 140, "w": 140, "h": 28 }, "status": "upcoming", "kind": "spotlight" },
            { "step": 3, "title": "Click Save", "rect": { "x": 420, "y": 360, "w": 96, "h": 32 }, "status": "upcoming", "kind": "ring" }
          ]
        }
        """

        let event = try JSONDecoder().decode(PlovEvent.self, from: Data(json.utf8))
        #expect(event.progressiveReveal == true)
        #expect(event.narrationBeat == 0)
        #expect(event.revealedBeatCount == 1)
        #expect(event.narrationSentence == "First, click File.")
        #expect(event.lassoMatchedLabel == "File")
        #expect(event.lassoRect == TargetRect(x: 100, y: 120, width: 90, height: 40))

        var session = TeachSessionState(
            sessionId: event.teachSessionId ?? "t1",
            goal: event.teachGoal ?? "Export",
            steps: event.teachSteps,
            activeStepIndex: 0,
            revealedBeatCount: event.revealedBeatCount,
            currentNarrationBeat: event.narrationBeat,
            narrationSentence: event.narrationSentence,
            isProgressiveReveal: event.progressiveReveal
        )

        // Beat 0: only step 1's annotations are visible (arrows/rings/badges for steps 2 & 3 stay hidden).
        #expect(session.visibleAnnotations.allSatisfy { $0.resolvedBeatIndex == 0 })
        #expect(!session.visibleAnnotations.isEmpty)

        // Beat 1 spoken -> steps 1 & 2 are now visible; step 3 still hidden.
        #expect(session.revealBeat(1, sentence: "Next, choose PDF.") == true)
        #expect(session.revealedBeatCount == 2)
        #expect(session.currentNarrationBeat == 1)
        #expect(session.narrationSentence == "Next, choose PDF.")
        #expect(session.visibleAnnotations.contains { $0.resolvedBeatIndex == 1 })
        #expect(!session.visibleAnnotations.contains { $0.resolvedBeatIndex == 2 })

        // Beat 2 spoken -> all 3 steps visible.
        #expect(session.revealBeat(2, sentence: "Finally, click Save.") == true)
        #expect(session.visibleAnnotations.contains { $0.resolvedBeatIndex == 2 })
    }
}
