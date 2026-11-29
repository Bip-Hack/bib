import BipOverlayCore
import CoreGraphics
import Foundation
import XCTest

final class MascotBehaviorEngineTests: XCTestCase {
    private let visibleFrame = CGRect(x: 0, y: 40, width: 1440, height: 835)
    private let panelSize = CGSize(width: 340, height: 320)

    private var bottomRightOrigin: CGPoint {
        CGPoint(
            x: visibleFrame.maxX - panelSize.width - 12,
            y: visibleFrame.minY + 12
        )
    }

    // MARK: 1. All 11 MascotBehavior Cases

    func testAllElevenMascotBehaviorCasesMatchSharedInterface() {
        let expected: [MascotBehavior] = [
            .none,
            .walking,
            .lookingAround,
            .celebrating,
            .yawning,
            .dozing,
            .dragged,
            .flung,
            .dizzy,
            .landing,
            .spinning,
        ]
        XCTAssertEqual(MascotBehavior.allCases, expected)
        XCTAssertEqual(MascotBehavior.allCases.count, 11)
        XCTAssertEqual(Set(MascotBehavior.allCases).count, 11)
        XCTAssertEqual(
            MascotBehavior.allCases.map(\.rawValue),
            ["none", "walking", "lookingAround", "celebrating", "yawning", "dozing", "dragged", "flung", "dizzy", "landing", "spinning"]
        )
    }

    // MARK: 2. Full Idle Life Cycle: none -> walking -> lookingAround -> celebrating -> yawning -> dozing

    func testCalmIdleUnderElevenSecondsStaysNone() {
        var engine = MascotBehaviorEngine(initialOrigin: bottomRightOrigin)
        var t: TimeInterval = 0.0
        engine.tick(now: t, mood: .idle, panelSize: panelSize, visibleFrame: visibleFrame)

        for _ in 0..<105 {
            t += 0.1
            engine.tick(now: t, mood: .idle, panelSize: panelSize, visibleFrame: visibleFrame)
            XCTAssertEqual(engine.behavior, .none, "should stay .none before 11 s idle (t=\(t))")
            XCTAssertEqual(engine.velocity, .zero)
            XCTAssertEqual(engine.panelOrigin, bottomRightOrigin)
        }
    }

    func testIdleProgressionVisitsWalkingLookingAroundCelebratingYawningAndDozing() {
        var engine = MascotBehaviorEngine(initialOrigin: bottomRightOrigin)
        var t: TimeInterval = 0.0
        var seenBehaviors: Set<MascotBehavior> = []
        var sawNegativeFacing = false
        var sawPositiveFacing = false
        var sawNegativeVelocityX = false
        var sawPositiveVelocityX = false
        var minYawnAge: TimeInterval = .greatestFiniteMagnitude
        var maxYawnAge: TimeInterval = 0.0

        engine.tick(now: t, mood: .idle, panelSize: panelSize, visibleFrame: visibleFrame)

        // Simulate 42 seconds of uninterrupted idle at 20 Hz.
        for _ in 0..<840 {
            t += 0.05
            engine.tick(now: t, mood: .idle, panelSize: panelSize, visibleFrame: visibleFrame)
            seenBehaviors.insert(engine.behavior)

            // Guarantee panel origin never clips outside visibleFrame + safeInset.
            XCTAssertGreaterThanOrEqual(engine.panelOrigin.x, visibleFrame.minX + 12.0 - 0.01)
            XCTAssertLessThanOrEqual(engine.panelOrigin.x + panelSize.width, visibleFrame.maxX - 12.0 + 0.01)
            XCTAssertGreaterThanOrEqual(engine.panelOrigin.y, visibleFrame.minY + 12.0 - 0.01)
            XCTAssertLessThanOrEqual(engine.panelOrigin.y + panelSize.height, visibleFrame.maxY - 12.0 + 0.01)

            if engine.behavior == .walking {
                if engine.facing < -0.5 { sawNegativeFacing = true }
                if engine.facing > 0.5 { sawPositiveFacing = true }
                if engine.velocity.dx < -30.0 { sawNegativeVelocityX = true }
                if engine.velocity.dx > 30.0 { sawPositiveVelocityX = true }
            }
            if engine.behavior == .yawning {
                minYawnAge = min(minYawnAge, engine.behaviorAge)
                maxYawnAge = max(maxYawnAge, engine.behaviorAge)
            }
        }

        XCTAssertTrue(seenBehaviors.contains(.none))
        XCTAssertTrue(seenBehaviors.contains(.walking), "expected .walking after 11 s idle")
        XCTAssertTrue(seenBehaviors.contains(.lookingAround), "expected .lookingAround pause between walks")
        XCTAssertTrue(seenBehaviors.contains(.celebrating), "expected .celebrating playful beat")
        XCTAssertTrue(seenBehaviors.contains(.yawning), "expected .yawning transition at 35 s idle")
        XCTAssertTrue(seenBehaviors.contains(.dozing), "expected .dozing after yawn completes")

        XCTAssertTrue(sawNegativeFacing, "expected facing to flip left (-1) when walking left")
        XCTAssertTrue(sawPositiveFacing, "expected facing to flip right (+1) when walking right")
        XCTAssertTrue(sawNegativeVelocityX, "expected negative velocity.dx when walking left")
        XCTAssertTrue(sawPositiveVelocityX, "expected positive velocity.dx when walking right")
        XCTAssertGreaterThan(maxYawnAge, 1.5, "yawn should last ~2.0 s before entering .dozing")
        XCTAssertEqual(engine.behavior, .dozing, "should remain .dozing after 37+ s uninterrupted idle")
        XCTAssertEqual(engine.velocity, .zero)
    }

    func testWalkingFromHighDropSettlesDownwardWithPositiveCGVelocityY() {
        let highOrigin = CGPoint(x: visibleFrame.maxX - panelSize.width - 12, y: visibleFrame.maxY - panelSize.height - 20)
        var engine = MascotBehaviorEngine(initialOrigin: highOrigin)
        var t: TimeInterval = 0.0
        engine.tick(now: t, mood: .idle, panelSize: panelSize, visibleFrame: visibleFrame)

        // Advance past 11 s to start walking.
        for _ in 0..<115 {
            t += 0.1
            engine.tick(now: t, mood: .idle, panelSize: panelSize, visibleFrame: visibleFrame)
        }

        XCTAssertEqual(engine.behavior, .walking)
        XCTAssertLessThan(engine.panelOrigin.y, highOrigin.y, "should glide back toward bottom safe margin")
        XCTAssertGreaterThan(engine.velocity.dy, 0.0, "downward motion in AppKit must produce positive CG velocity.dy")
    }

    // MARK: 3. Safe Clamping

    func testClampOriginPreventsClippingOnAllEdgesAndHandlesInvalidInputs() {
        let inset: CGFloat = 12.0
        let minX = visibleFrame.minX + inset
        let maxX = visibleFrame.maxX - panelSize.width - inset
        let minY = visibleFrame.minY + inset
        let maxY = visibleFrame.maxY - panelSize.height - inset

        let leftClamped = MascotBehaviorEngine.clampOrigin(
            CGPoint(x: -500, y: 200),
            panelSize: panelSize,
            visibleFrame: visibleFrame,
            safeInset: inset
        )
        XCTAssertEqual(leftClamped.x, minX)

        let rightClamped = MascotBehaviorEngine.clampOrigin(
            CGPoint(x: 9999, y: 200),
            panelSize: panelSize,
            visibleFrame: visibleFrame,
            safeInset: inset
        )
        XCTAssertEqual(rightClamped.x, maxX)

        let bottomClamped = MascotBehaviorEngine.clampOrigin(
            CGPoint(x: 400, y: -200),
            panelSize: panelSize,
            visibleFrame: visibleFrame,
            safeInset: inset
        )
        XCTAssertEqual(bottomClamped.y, minY)

        let topClamped = MascotBehaviorEngine.clampOrigin(
            CGPoint(x: 400, y: 5000),
            panelSize: panelSize,
            visibleFrame: visibleFrame,
            safeInset: inset
        )
        XCTAssertEqual(topClamped.y, maxY)

        let nanClamped = MascotBehaviorEngine.clampOrigin(
            CGPoint(x: CGFloat.nan, y: CGFloat.infinity),
            panelSize: panelSize,
            visibleFrame: visibleFrame,
            safeInset: inset
        )
        XCTAssertTrue(nanClamped.x.isFinite && nanClamped.y.isFinite)
        XCTAssertGreaterThanOrEqual(nanClamped.x, minX)
        XCTAssertLessThanOrEqual(nanClamped.y, maxY)
    }

    // MARK: 4. Instant Snap to Attention on Active Agent Moods

    func testInstantSnapToAttentionCancelsWalkingAndDozingWithZeroLag() {
        let activeMoods: [MascotMood] = [.listening, .thinking, .acting, .speaking, .blocked]

        for activeMood in activeMoods {
            // Test snapping out of .walking (around 12 s idle)
            var walkingEngine = MascotBehaviorEngine(initialOrigin: bottomRightOrigin)
            var t: TimeInterval = 0.0
            walkingEngine.tick(now: t, mood: .idle, panelSize: panelSize, visibleFrame: visibleFrame)
            for _ in 0..<120 {
                t += 0.1
                walkingEngine.tick(now: t, mood: .idle, panelSize: panelSize, visibleFrame: visibleFrame)
            }
            XCTAssertEqual(walkingEngine.behavior, .walking)

            t += 0.016
            walkingEngine.tick(
                now: t,
                mood: activeMood,
                lookVector: MascotLookVector(dx: 0.8, dy: -0.2),
                panelSize: panelSize,
                visibleFrame: visibleFrame
            )
            XCTAssertEqual(walkingEngine.behavior, .none, "must snap out of .walking immediately for \(activeMood)")
            XCTAssertEqual(walkingEngine.velocity, .zero)
            XCTAssertNil(walkingEngine.dragCaption)
            XCTAssertEqual(walkingEngine.idleDuration, 0.0)

            // Test snapping out of .dozing (at 40 s idle)
            var dozingEngine = MascotBehaviorEngine(initialOrigin: bottomRightOrigin)
            var td: TimeInterval = 0.0
            dozingEngine.tick(now: td, mood: .idle, panelSize: panelSize, visibleFrame: visibleFrame)
            for _ in 0..<400 {
                td += 0.1
                dozingEngine.tick(now: td, mood: .idle, panelSize: panelSize, visibleFrame: visibleFrame)
            }
            XCTAssertEqual(dozingEngine.behavior, .dozing)

            td += 0.016
            dozingEngine.tick(
                now: td,
                mood: activeMood,
                lookVector: MascotLookVector(dx: -0.6, dy: 0.1),
                panelSize: panelSize,
                visibleFrame: visibleFrame
            )
            XCTAssertEqual(dozingEngine.behavior, .none, "must snap out of .dozing immediately for \(activeMood)")
            XCTAssertEqual(dozingEngine.velocity, .zero)
            XCTAssertNil(dozingEngine.dragCaption)
            XCTAssertEqual(dozingEngine.idleDuration, 0.0)
        }
    }

    // MARK: 5. Drag Physics, Velocity Inversion, Captions, and Landing Bounce

    func testDragCycleCaptionsVelocityInversionClampingAndLanding() {
        var engine = MascotBehaviorEngine(initialOrigin: bottomRightOrigin)
        var t: TimeInterval = 1.0

        // Begin drag #1
        engine.beginDrag(at: CGPoint(x: 1200, y: 120), panelOrigin: bottomRightOrigin, now: t)
        XCTAssertEqual(engine.behavior, .dragged)
        XCTAssertEqual(engine.behaviorAge, 0.0)
        XCTAssertEqual(engine.dragCaption, "Whoa, easy!")

        // Drag left (-200 pt) and UP in AppKit (+100 pt) -> dx < 0, CG dy < 0 (upward is negative in CG)
        t += 0.1
        let movedUpLeft = engine.updateDrag(
            to: CGPoint(x: 1000, y: 220),
            dt: 0.1,
            panelSize: panelSize,
            visibleFrame: visibleFrame,
            now: t
        )
        XCTAssertEqual(engine.behavior, .dragged)
        XCTAssertEqual(movedUpLeft.x, bottomRightOrigin.x - 200, accuracy: 0.01)
        XCTAssertEqual(movedUpLeft.y, bottomRightOrigin.y + 100, accuracy: 0.01)
        XCTAssertLessThan(engine.velocity.dx, -100.0, "dragging left gives negative dx")
        XCTAssertLessThan(engine.velocity.dy, -100.0, "dragging UP in AppKit gives negative CG dy")
        XCTAssertLessThan(engine.facing, 0.0, "dragging left faces left")

        // Drag right (+150 pt) and DOWN in AppKit (-80 pt) -> dx > 0, CG dy > 0 (downward is positive in CG)
        t += 0.1
        let movedDownRight = engine.updateDrag(
            to: CGPoint(x: 1150, y: 140),
            dt: 0.1,
            panelSize: panelSize,
            visibleFrame: visibleFrame,
            now: t
        )
        XCTAssertGreaterThan(engine.velocity.dx, 100.0, "dragging right gives positive dx")
        XCTAssertGreaterThan(engine.velocity.dy, 100.0, "dragging DOWN in AppKit gives positive CG dy")

        // Attempt to drag far past screen edge -> strictly clamped inside visibleFrame
        t += 0.1
        let clampedEdge = engine.updateDrag(
            to: CGPoint(x: -5000, y: 9000),
            dt: 0.1,
            panelSize: panelSize,
            visibleFrame: visibleFrame,
            now: t
        )
        XCTAssertEqual(clampedEdge.x, visibleFrame.minX + 12.0, accuracy: 0.01)
        XCTAssertEqual(clampedEdge.y, visibleFrame.maxY - panelSize.height - 12.0, accuracy: 0.01)

        // Drag back to drop point inside screen, pause gently, and release
        t += 0.1
        let dropPoint = engine.updateDrag(
            to: CGPoint(x: 900, y: 300),
            dt: 0.1,
            panelSize: panelSize,
            visibleFrame: visibleFrame,
            now: t
        )
        XCTAssertEqual(dropPoint.x, movedDownRight.x - 250, accuracy: 0.01)

        // Hold still briefly before releasing so Bip settles into a gentle .landing
        t += 0.65
        let settled = engine.endDrag(panelSize: panelSize, visibleFrame: visibleFrame, now: t)
        XCTAssertEqual(settled, dropPoint)
        XCTAssertEqual(engine.behavior, .landing)
        XCTAssertEqual(engine.behaviorAge, 0.0)
        XCTAssertNil(engine.dragCaption)
        XCTAssertEqual(engine.velocity, .zero)

        // Mid-landing (0.24 s): still .landing, stays where dropped
        t += 0.24
        engine.tick(now: t, mood: .idle, panelSize: panelSize, visibleFrame: visibleFrame)
        XCTAssertEqual(engine.behavior, .landing)
        XCTAssertEqual(engine.panelOrigin, dropPoint)

        // After ~0.48 s: returns to .none, staying where dropped
        t += 0.30
        engine.tick(now: t, mood: .idle, panelSize: panelSize, visibleFrame: visibleFrame)
        XCTAssertEqual(engine.behavior, .none)
        XCTAssertEqual(engine.panelOrigin, dropPoint)

        // Subsequent drags cycle through all 6 funny captions
        let expectedCaptions = [
            "Weee!",
            "Hey, that tickles!",
            "Put me down, haha!",
            "Air Bip!",
            "I have no bones!",
            "Whoa, easy!",
        ]
        for (index, caption) in expectedCaptions.enumerated() {
            engine.beginDrag(at: CGPoint(x: 500, y: 300), panelOrigin: dropPoint, now: t + Double(index + 1) * 0.1)
            XCTAssertEqual(engine.dragCaption, caption)
        }
    }

    func testRapidDragShakingRampsShakeIntensityShowsShakeCaptionsAndEntersDizzyRecovery() {
        let startOrigin = CGPoint(x: 550, y: 260)
        var engine = MascotBehaviorEngine(initialOrigin: startOrigin)
        var t: TimeInterval = 2.0

        engine.beginDrag(at: CGPoint(x: 700, y: 300), panelOrigin: startOrigin, now: t)
        XCTAssertEqual(engine.shakeIntensity, 0.0, accuracy: 1e-9)

        // Rapidly shake Bip left and right across several reversals
        let offsets: [CGFloat] = [-110, 110, -110, 110, -90, 90]
        var peakShake = 0.0
        var sawShakeCaption = false
        for offset in offsets {
            t += 0.06
            _ = engine.updateDrag(
                to: CGPoint(x: 700 + offset, y: 300),
                dt: 0.06,
                panelSize: panelSize,
                visibleFrame: visibleFrame,
                now: t
            )
            peakShake = max(peakShake, engine.shakeIntensity)
            if let caption = engine.dragCaption, MascotBehaviorEngine.shakeCaptions.contains(caption) {
                sawShakeCaption = true
            }
        }

        XCTAssertGreaterThan(peakShake, 0.45, "rapid reversals must ramp shakeIntensity past 0.45")
        XCTAssertTrue(sawShakeCaption, "shaking must escalate to a funny shake caption")

        // Releasing right after shaking transitions into .dizzy recovery
        t += 0.01
        _ = engine.endDrag(panelSize: panelSize, visibleFrame: visibleFrame, now: t)
        XCTAssertEqual(engine.behavior, .dizzy)
        XCTAssertEqual(engine.velocity, .zero)
        XCTAssertEqual(engine.dragCaption, "Spinning... why are there two cursors?")
        XCTAssertGreaterThan(engine.shakeIntensity, 0.5)
        XCTAssertTrue(engine.needsHighFrameRate)

        // Mid-recovery (~1.0 s): still dizzy, shakeIntensity smoothly decaying
        for _ in 0..<10 {
            t += 0.1
            engine.tick(now: t, mood: .idle, panelSize: panelSize, visibleFrame: visibleFrame)
        }
        XCTAssertEqual(engine.behavior, .dizzy)
        XCTAssertGreaterThan(engine.shakeIntensity, 0.2)
        XCTAssertLessThan(engine.shakeIntensity, 0.7)

        // Past 2.2 s dizzy duration -> cleanly recovers to .none
        for _ in 0..<13 {
            t += 0.1
            engine.tick(now: t, mood: .idle, panelSize: panelSize, visibleFrame: visibleFrame)
        }
        XCTAssertEqual(engine.behavior, .none)
        XCTAssertEqual(engine.shakeIntensity, 0.0, accuracy: 1e-9)
        XCTAssertNil(engine.dragCaption)

        // Active agent mood snaps out of .dizzy immediately
        engine.beginDrag(at: CGPoint(x: 700, y: 300), panelOrigin: startOrigin, now: t + 0.1)
        t += 0.1
        for offset in offsets {
            t += 0.06
            _ = engine.updateDrag(
                to: CGPoint(x: 700 + offset, y: 300),
                dt: 0.06,
                panelSize: panelSize,
                visibleFrame: visibleFrame,
                now: t
            )
        }
        t += 0.01
        _ = engine.endDrag(panelSize: panelSize, visibleFrame: visibleFrame, now: t)
        XCTAssertEqual(engine.behavior, .dizzy)
        t += 0.05
        engine.tick(now: t, mood: .listening, panelSize: panelSize, visibleFrame: visibleFrame)
        XCTAssertEqual(engine.behavior, .none)
        XCTAssertEqual(engine.shakeIntensity, 0.0, accuracy: 1e-9)
        XCTAssertNil(engine.dragCaption)
    }

    func testHighVelocityFlingGlidesBonksOffScreenEdgesAndClampsStrictlyInsideVisibleFrame() {
        let startOrigin = CGPoint(x: 520, y: 240)
        var engine = MascotBehaviorEngine(initialOrigin: startOrigin)
        var t: TimeInterval = 5.0

        // Smooth single-direction fast throw to the left (no reversals -> shakeIntensity == 0)
        engine.beginDrag(at: CGPoint(x: 700, y: 300), panelOrigin: startOrigin, now: t)
        for step in 1...4 {
            t += 0.02
            _ = engine.updateDrag(
                to: CGPoint(x: 700 - CGFloat(step) * 45, y: 300 + CGFloat(step) * 10),
                dt: 0.02,
                panelSize: panelSize,
                visibleFrame: visibleFrame,
                now: t
            )
        }
        XCTAssertEqual(engine.shakeIntensity, 0.0, accuracy: 1e-9)
        XCTAssertLessThan(engine.velocity.dx, -450.0)

        // Release at high speed -> enters .flung with fling caption
        t += 0.01
        let releaseOrigin = engine.endDrag(panelSize: panelSize, visibleFrame: visibleFrame, now: t)
        XCTAssertEqual(engine.behavior, .flung)
        XCTAssertEqual(engine.dragCaption, "WEEEEEEE!!")
        XCTAssertTrue(engine.needsHighFrameRate)

        var sawPositiveVxAfterLeftBounce = false
        var sawBonkCaption = false
        var sawBonkImpulse = false
        var sawLandingAfterFling = false
        let minX = visibleFrame.minX + engine.config.safeInset
        let maxX = visibleFrame.maxX - panelSize.width - engine.config.safeInset
        let minY = visibleFrame.minY + engine.config.safeInset
        let maxY = visibleFrame.maxY - panelSize.height - engine.config.safeInset

        for _ in 0..<240 {
            t += 1.0 / 60.0
            engine.tick(now: t, mood: .idle, panelSize: panelSize, visibleFrame: visibleFrame)

            // Strictly clamped inside visibleFrame on every single frame
            XCTAssertGreaterThanOrEqual(engine.panelOrigin.x, minX - 0.01)
            XCTAssertLessThanOrEqual(engine.panelOrigin.x, maxX + 0.01)
            XCTAssertGreaterThanOrEqual(engine.panelOrigin.y, minY - 0.01)
            XCTAssertLessThanOrEqual(engine.panelOrigin.y, maxY + 0.01)

            if engine.edgeBonkCount > 0, engine.velocity.dx > 10.0 {
                sawPositiveVxAfterLeftBounce = true
            }
            if engine.bonkImpulse > 0.5 {
                sawBonkImpulse = true
            }
            if let caption = engine.dragCaption, MascotBehaviorEngine.bonkCaptions.contains(caption) {
                sawBonkCaption = true
            }
            if engine.behavior == .landing {
                sawLandingAfterFling = true
            }
        }

        XCTAssertNotEqual(engine.panelOrigin, releaseOrigin, "flung Bip must glide from release point")
        XCTAssertGreaterThanOrEqual(engine.edgeBonkCount, 1, "fast throw toward left edge must bonk")
        XCTAssertTrue(sawPositiveVxAfterLeftBounce, "left-edge bonk must reflect velocity rightward")
        XCTAssertTrue(sawBonkImpulse, "edge bonk must emit a squash bonkImpulse")
        XCTAssertTrue(sawBonkCaption, "edge bonk must show a bonk caption")
        XCTAssertTrue(sawLandingAfterFling, "flung glide must finish with a .landing bounce")
        XCTAssertEqual(engine.behavior, .none, "after fling + landing, Bip returns cleanly to .none")
    }

    // MARK: 6. Double-Click Spin

    func testDoubleClickSpinLastsSixtyHundredthsAndReturnsToNone() {
        var engine = MascotBehaviorEngine(initialOrigin: bottomRightOrigin)
        engine.triggerDoubleClickSpin(now: 5.0)
        XCTAssertEqual(engine.behavior, .spinning)
        XCTAssertEqual(engine.behaviorAge, 0.0)
        XCTAssertNil(engine.dragCaption)

        // Still spinning at 0.30 s (even if double-click also kicked off .listening!)
        engine.tick(now: 5.30, mood: .listening, panelSize: panelSize, visibleFrame: visibleFrame)
        XCTAssertEqual(engine.behavior, .spinning)
        XCTAssertEqual(engine.behaviorAge, 0.30, accuracy: 0.001)

        // Finishes at 0.60 s -> .none
        engine.tick(now: 5.65, mood: .idle, panelSize: panelSize, visibleFrame: visibleFrame)
        XCTAssertEqual(engine.behavior, .none)

        // Crimson lock (.blocked) cancels spinning immediately
        engine.triggerDoubleClickSpin(now: 6.0)
        XCTAssertEqual(engine.behavior, .spinning)
        engine.tick(now: 6.05, mood: .blocked, panelSize: panelSize, visibleFrame: visibleFrame)
        XCTAssertEqual(engine.behavior, .none)
    }

    // MARK: 7. Wandering Toggle Disables Autonomous Idle Without Breaking Drag/Spin

    func testWanderingDisabledCancelsWalkingAndPreventsIdleRoam() {
        var engine = MascotBehaviorEngine(initialOrigin: bottomRightOrigin, wanderingEnabled: true)
        var t: TimeInterval = 0.0
        engine.tick(now: t, mood: .idle, panelSize: panelSize, visibleFrame: visibleFrame)
        for _ in 0..<120 {
            t += 0.1
            engine.tick(now: t, mood: .idle, panelSize: panelSize, visibleFrame: visibleFrame)
        }
        XCTAssertEqual(engine.behavior, .walking)

        // Turning wandering OFF immediately cancels walking back to .none
        engine.wanderingEnabled = false
        XCTAssertEqual(engine.behavior, .none)
        XCTAssertEqual(engine.velocity, .zero)

        let pinnedOrigin = engine.panelOrigin
        for _ in 0..<400 {
            t += 0.1
            engine.tick(now: t, mood: .idle, panelSize: panelSize, visibleFrame: visibleFrame)
            XCTAssertEqual(engine.behavior, .none)
            XCTAssertEqual(engine.panelOrigin, pinnedOrigin)
        }

        // Manual double-click spin still works when wandering is disabled
        engine.triggerDoubleClickSpin(now: t + 0.1)
        XCTAssertEqual(engine.behavior, .spinning)
    }

    // MARK: 8. Hitbox Click-Through Geometry

    func testMascotHitboxOnlyCapturesBodyCircleAndLeavesBubbleClickThrough() {
        let layout = MascotDockLayout()
        let trailingCenter = MascotBehaviorEngine.mascotHitboxCenter(
            panelSize: layout.panelSize,
            layout: layout,
            isLeadingAligned: false
        )
        let leadingCenter = MascotBehaviorEngine.mascotHitboxCenter(
            panelSize: layout.panelSize,
            layout: layout,
            isLeadingAligned: true
        )

        // Center of mascot body is interactive
        XCTAssertTrue(MascotBehaviorEngine.isPointInMascotHitbox(
            trailingCenter,
            panelSize: layout.panelSize,
            layout: layout,
            isLeadingAligned: false
        ))
        // 40 pt inside 44 pt radius -> interactive
        XCTAssertTrue(MascotBehaviorEngine.isPointInMascotHitbox(
            CGPoint(x: trailingCenter.x + 40, y: trailingCenter.y),
            panelSize: layout.panelSize,
            layout: layout,
            isLeadingAligned: false
        ))
        // 50 pt outside 44 pt radius -> click-through
        XCTAssertFalse(MascotBehaviorEngine.isPointInMascotHitbox(
            CGPoint(x: trailingCenter.x + 50, y: trailingCenter.y),
            panelSize: layout.panelSize,
            layout: layout,
            isLeadingAligned: false
        ))
        // Speech bubble region (upper half of panel) -> 100% click-through
        XCTAssertFalse(MascotBehaviorEngine.isPointInMascotHitbox(
            CGPoint(x: layout.panelSize.width * 0.5, y: layout.panelSize.height - 60),
            panelSize: layout.panelSize,
            layout: layout,
            isLeadingAligned: false
        ))
        // Transparent bottom-left corner when trailing-aligned -> 100% click-through
        XCTAssertFalse(MascotBehaviorEngine.isPointInMascotHitbox(
            leadingCenter,
            panelSize: layout.panelSize,
            layout: layout,
            isLeadingAligned: false
        ))
        // Same point becomes interactive when leading-aligned near left screen edge
        XCTAssertTrue(MascotBehaviorEngine.isPointInMascotHitbox(
            leadingCenter,
            panelSize: layout.panelSize,
            layout: layout,
            isLeadingAligned: true
        ))
        // Alignment shift delta matches exact distance between trailing and leading centers
        let shiftDelta = MascotBehaviorEngine.alignmentShiftDelta(panelSize: layout.panelSize, layout: layout)
        XCTAssertEqual(trailingCenter.x - leadingCenter.x, shiftDelta, accuracy: 0.001)

        // Expanded 52 pt live hitbox captures the fluffy rim (48 pt) while staying click-through outside (56 pt)
        XCTAssertTrue(MascotBehaviorEngine.isPointInMascotHitbox(
            CGPoint(x: trailingCenter.x + 48, y: trailingCenter.y),
            panelSize: layout.panelSize,
            layout: layout,
            isLeadingAligned: false,
            hitboxRadius: 52.0
        ))
        XCTAssertFalse(MascotBehaviorEngine.isPointInMascotHitbox(
            CGPoint(x: trailingCenter.x + 56, y: trailingCenter.y),
            panelSize: layout.panelSize,
            layout: layout,
            isLeadingAligned: false,
            hitboxRadius: 52.0
        ))
    }

    // MARK: 9. MenuBarViewModel Wandering Pet Persistence & Presentation

    func testMenuBarViewModelWanderingPetDefaultOnAndPersistsInUserDefaults() throws {
        let suite = "bip.wandering.pet.test.\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }

        XCTAssertEqual(MenuBarViewModel.wanderingPetDefaultsKey, "BipWanderingPetEnabled")
        // Unset key defaults to ON (true)
        XCTAssertTrue(MenuBarViewModel.loadWanderingPetEnabled(defaults: defaults))

        let screen = ScreenGeometry(size: CGSize(width: 1440, height: 900))
        let engine = ChoreographyEngine(screen: screen, connectionState: .connected, now: Date())
        var menu = MenuBarViewModel(wanderingPetEnabled: MenuBarViewModel.loadWanderingPetEnabled(defaults: defaults))

        var presentation = menu.presentation(engine: engine, mood: .idle)
        XCTAssertTrue(presentation.wanderingPetEnabled)
        XCTAssertEqual(presentation.wanderingPetSubtitle, "Walks & naps when idle")

        // Toggle OFF -> persists false & updates subtitle
        XCTAssertFalse(menu.toggleWanderingPet(defaults: defaults))
        XCTAssertFalse(MenuBarViewModel.loadWanderingPetEnabled(defaults: defaults))
        presentation = menu.presentation(engine: engine, mood: .idle)
        XCTAssertFalse(presentation.wanderingPetEnabled)
        XCTAssertEqual(presentation.wanderingPetSubtitle, "Pinned to corner")

        // Explicit set ON -> persists true & restores subtitle
        menu.setWanderingPet(true, defaults: defaults)
        XCTAssertTrue(MenuBarViewModel.loadWanderingPetEnabled(defaults: defaults))
        presentation = menu.presentation(engine: engine, mood: .idle)
        XCTAssertTrue(presentation.wanderingPetEnabled)
        XCTAssertEqual(presentation.wanderingPetSubtitle, "Walks & naps when idle")
    }

    // MARK: 10. MascotPositionStore Persistence, Multi-Display Restore & Reset

    func testMascotPositionStoreRoundTripClampingMultiDisplayAndReset() throws {
        let suite = "bip.mascot.position.test.\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }

        XCTAssertEqual(MascotPositionStore.savedOriginXKey, "bip.mascot.savedOriginX")
        XCTAssertEqual(MascotPositionStore.savedOriginYKey, "bip.mascot.savedOriginY")
        XCTAssertEqual(MascotPositionStore.hasSavedOriginKey, "bip.mascot.hasSavedOrigin")

        let store = MascotPositionStore(defaults: defaults)
        XCTAssertFalse(store.hasSavedOrigin)
        XCTAssertNil(store.loadRawOrigin())
        XCTAssertNil(store.restoreOrigin(panelSize: panelSize, visibleFrame: visibleFrame))
        XCTAssertNil(store.restoreOrigin(panelSize: panelSize, visibleFrames: [visibleFrame]))

        // Non-finite origins are safely ignored
        store.save(CGPoint(x: CGFloat.nan, y: 200))
        XCTAssertFalse(store.hasSavedOrigin)
        store.save(CGPoint(x: 400, y: CGFloat.infinity))
        XCTAssertFalse(store.hasSavedOrigin)

        // Exact round-trip within single visibleFrame
        let savedPoint = CGPoint(x: 520, y: 310)
        store.save(savedPoint)
        XCTAssertTrue(store.hasSavedOrigin)
        XCTAssertTrue(defaults.bool(forKey: "bip.mascot.hasSavedOrigin"))
        XCTAssertEqual(defaults.double(forKey: "bip.mascot.savedOriginX"), 520.0, accuracy: 0.001)
        XCTAssertEqual(defaults.double(forKey: "bip.mascot.savedOriginY"), 310.0, accuracy: 0.001)
        XCTAssertEqual(store.loadRawOrigin(), savedPoint)
        XCTAssertEqual(store.restoreOrigin(panelSize: panelSize, visibleFrame: visibleFrame), savedPoint)

        // Clamped restore when saved origin falls outside a smaller visibleFrame
        store.save(CGPoint(x: -300, y: 2200))
        let clamped = try XCTUnwrap(store.restoreOrigin(panelSize: panelSize, visibleFrame: visibleFrame))
        XCTAssertEqual(clamped.x, visibleFrame.minX + 12.0, accuracy: 0.01)
        XCTAssertEqual(clamped.y, visibleFrame.maxY - panelSize.height - 12.0, accuracy: 0.01)

        // Multi-display restore: saved on right secondary display restores cleanly onto display 1
        let primaryVisible = visibleFrame
        let rightDisplayVisible = CGRect(x: 1440, y: 0, width: 1920, height: 1055)
        let leftDisplayVisible = CGRect(x: -1920, y: 0, width: 1920, height: 1055)
        let secondaryOrigin = CGPoint(x: 1820, y: 420)
        store.save(secondaryOrigin)

        let restoredSecondary = try XCTUnwrap(
            store.restoreOrigin(panelSize: panelSize, visibleFrames: [primaryVisible, rightDisplayVisible])
        )
        XCTAssertEqual(restoredSecondary.screenIndex, 1)
        XCTAssertEqual(restoredSecondary.visibleFrame, rightDisplayVisible)
        XCTAssertEqual(restoredSecondary.origin.x, secondaryOrigin.x, accuracy: 0.01)
        XCTAssertEqual(restoredSecondary.origin.y, secondaryOrigin.y, accuracy: 0.01)

        // Disconnecting secondary display falls back to primary and clamps cleanly inside primaryVisible
        let restoredFallback = try XCTUnwrap(
            store.restoreOrigin(panelSize: panelSize, visibleFrames: [primaryVisible])
        )
        XCTAssertEqual(restoredFallback.screenIndex, 0)
        XCTAssertEqual(restoredFallback.origin.x, primaryVisible.maxX - panelSize.width - 12.0, accuracy: 0.01)
        XCTAssertEqual(restoredFallback.origin.y, secondaryOrigin.y, accuracy: 0.01)

        // Negative-coordinate left display restores cleanly to that display
        let leftOrigin = CGPoint(x: -900, y: 350)
        store.save(leftOrigin)
        let restoredLeft = try XCTUnwrap(
            store.restoreOrigin(panelSize: panelSize, visibleFrames: [primaryVisible, leftDisplayVisible])
        )
        XCTAssertEqual(restoredLeft.screenIndex, 1)
        XCTAssertEqual(restoredLeft.origin.x, leftOrigin.x, accuracy: 0.01)
        XCTAssertEqual(restoredLeft.origin.y, leftOrigin.y, accuracy: 0.01)

        // Clear / reset removes all persisted keys
        store.clear()
        XCTAssertFalse(store.hasSavedOrigin)
        XCTAssertNil(defaults.object(forKey: "bip.mascot.hasSavedOrigin"))
        XCTAssertNil(defaults.object(forKey: "bip.mascot.savedOriginX"))
        XCTAssertNil(defaults.object(forKey: "bip.mascot.savedOriginY"))
        XCTAssertNil(store.loadRawOrigin())
        XCTAssertNil(store.restoreOrigin(panelSize: panelSize, visibleFrames: [primaryVisible, rightDisplayVisible]))
    }

    // MARK: 11. First-Click Body Hitbox, Multi-Display Drag & Exact Drop Persistence

    func testFirstClickBodyHitboxAndDragLandsAtExactDropOriginWithoutSnappingBack() throws {
        let suite = "bip.mascot.drag.test.\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }

        let layout = MascotDockLayout()
        let store = MascotPositionStore(defaults: defaults)
        let bodyCenter = MascotBehaviorEngine.mascotHitboxCenter(
            panelSize: layout.panelSize,
            layout: layout,
            isLeadingAligned: false
        )

        // First click inside the 52 pt circular body hitbox is captured; outside passes through
        XCTAssertTrue(MascotBehaviorEngine.isPointInMascotHitbox(
            bodyCenter,
            panelSize: layout.panelSize,
            layout: layout,
            isLeadingAligned: false,
            hitboxRadius: 52.0
        ))
        XCTAssertFalse(MascotBehaviorEngine.isPointInMascotHitbox(
            CGPoint(x: bodyCenter.x, y: bodyCenter.y + 80),
            panelSize: layout.panelSize,
            layout: layout,
            isLeadingAligned: false,
            hitboxRadius: 52.0
        ))

        // Simulate 30-step drag from body center to a new position on screen
        var engine = MascotBehaviorEngine(initialOrigin: bottomRightOrigin)
        let startCursor = CGPoint(x: bottomRightOrigin.x + bodyCenter.x, y: bottomRightOrigin.y + bodyCenter.y)
        let targetCursor = CGPoint(x: 700, y: 420)
        var t: TimeInterval = 1.0
        engine.beginDrag(at: startCursor, panelOrigin: bottomRightOrigin, now: t)
        XCTAssertEqual(engine.behavior, .dragged)

        let steps = 30
        var lastOrigin = bottomRightOrigin
        for step in 1...steps {
            t += 0.03
            let progress = CGFloat(step) / CGFloat(steps)
            let cursor = CGPoint(
                x: startCursor.x + (targetCursor.x - startCursor.x) * progress,
                y: startCursor.y + (targetCursor.y - startCursor.y) * progress
            )
            lastOrigin = engine.updateDrag(
                to: cursor,
                dt: 0.03,
                panelSize: layout.panelSize,
                visibleFrame: visibleFrame,
                now: t
            )
        }

        // Gentle settle before release -> lands at exact drop origin without snapping back
        t += 0.25
        let droppedOrigin = engine.endDrag(panelSize: layout.panelSize, visibleFrame: visibleFrame, now: t)
        XCTAssertEqual(engine.behavior, .landing)
        XCTAssertEqual(droppedOrigin.x, lastOrigin.x, accuracy: 0.01)
        XCTAssertEqual(droppedOrigin.y, lastOrigin.y, accuracy: 0.01)
        XCTAssertNotEqual(droppedOrigin, bottomRightOrigin)

        // Tick past landing bounce -> stays at exact drop origin
        for _ in 0..<20 {
            t += 0.04
            engine.tick(now: t, mood: .idle, panelSize: layout.panelSize, visibleFrame: visibleFrame)
        }
        XCTAssertEqual(engine.behavior, .none)
        XCTAssertEqual(engine.panelOrigin.x, droppedOrigin.x, accuracy: 0.01)
        XCTAssertEqual(engine.panelOrigin.y, droppedOrigin.y, accuracy: 0.01)

        // Persist and simulate relaunch -> restores exact drop origin instead of bottom-right
        store.save(droppedOrigin)
        let restored = try XCTUnwrap(store.restoreOrigin(panelSize: layout.panelSize, visibleFrame: visibleFrame))
        var relaunchedEngine = MascotBehaviorEngine(initialOrigin: restored)
        relaunchedEngine.syncPanelOrigin(restored, panelSize: layout.panelSize, visibleFrame: visibleFrame)
        XCTAssertEqual(relaunchedEngine.panelOrigin.x, droppedOrigin.x, accuracy: 0.01)
        XCTAssertEqual(relaunchedEngine.panelOrigin.y, droppedOrigin.y, accuracy: 0.01)

        // Dragging smoothly onto a second display's visibleFrame works 1:1 without snapping back
        let secondDisplayVisible = CGRect(x: 1440, y: 0, width: 1920, height: 1055)
        let drag2Start = CGPoint(x: restored.x + bodyCenter.x, y: restored.y + bodyCenter.y)
        let drag2Target = CGPoint(x: 2100, y: 500)
        t += 0.2
        relaunchedEngine.beginDrag(at: drag2Start, panelOrigin: restored, now: t)
        t += 0.05
        let movedToSecondDisplay = relaunchedEngine.updateDrag(
            to: drag2Target,
            dt: 0.05,
            panelSize: layout.panelSize,
            visibleFrame: secondDisplayVisible,
            now: t
        )
        XCTAssertGreaterThanOrEqual(movedToSecondDisplay.x, secondDisplayVisible.minX + 12.0)
        XCTAssertEqual(movedToSecondDisplay.x, restored.x + (drag2Target.x - drag2Start.x), accuracy: 0.01)

        // Reset Mascot Position clears saved origin and stops active motion cleanly
        store.clear()
        relaunchedEngine.resetToOrigin(bottomRightOrigin, panelSize: layout.panelSize, visibleFrame: visibleFrame)
        XCTAssertFalse(store.hasSavedOrigin)
        XCTAssertEqual(relaunchedEngine.behavior, .none)
        XCTAssertEqual(relaunchedEngine.velocity, .zero)
        XCTAssertEqual(relaunchedEngine.panelOrigin, bottomRightOrigin)
    }

    func testFlingSettlePersistsFinalRestOriginAcrossRestart() throws {
        let suite = "bip.mascot.fling.test.\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }

        let store = MascotPositionStore(defaults: defaults)
        let startOrigin = CGPoint(x: 600, y: 260)
        var engine = MascotBehaviorEngine(initialOrigin: startOrigin)
        var t: TimeInterval = 3.0

        engine.beginDrag(at: CGPoint(x: 750, y: 320), panelOrigin: startOrigin, now: t)
        for step in 1...4 {
            t += 0.02
            _ = engine.updateDrag(
                to: CGPoint(x: 750 - CGFloat(step) * 45, y: 320 + CGFloat(step) * 12),
                dt: 0.02,
                panelSize: panelSize,
                visibleFrame: visibleFrame,
                now: t
            )
        }
        t += 0.01
        let releaseOrigin = engine.endDrag(panelSize: panelSize, visibleFrame: visibleFrame, now: t)
        XCTAssertEqual(engine.behavior, .flung)
        XCTAssertFalse(store.hasSavedOrigin, "position should persist once fling settles to rest")

        var savedOnSettle = false
        for _ in 0..<240 {
            let previousBehavior = engine.behavior
            t += 1.0 / 60.0
            engine.tick(now: t, mood: .idle, panelSize: panelSize, visibleFrame: visibleFrame)
            if previousBehavior == .flung, engine.behavior != .flung {
                store.save(engine.panelOrigin)
                savedOnSettle = true
            }
        }

        XCTAssertTrue(savedOnSettle, "fling must transition to rest and trigger persistence")
        XCTAssertNotEqual(engine.panelOrigin, releaseOrigin)
        let restored = try XCTUnwrap(store.restoreOrigin(panelSize: panelSize, visibleFrame: visibleFrame))
        XCTAssertEqual(restored.x, engine.panelOrigin.x, accuracy: 0.01)
        XCTAssertEqual(restored.y, engine.panelOrigin.y, accuracy: 0.01)
    }
}
