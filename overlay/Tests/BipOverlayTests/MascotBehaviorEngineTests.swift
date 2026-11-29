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

    // MARK: 1. All 9 MascotBehavior Cases

    func testAllNineMascotBehaviorCasesMatchSharedInterface() {
        let expected: [MascotBehavior] = [
            .none,
            .walking,
            .lookingAround,
            .celebrating,
            .yawning,
            .dozing,
            .dragged,
            .landing,
            .spinning,
        ]
        XCTAssertEqual(MascotBehavior.allCases, expected)
        XCTAssertEqual(MascotBehavior.allCases.count, 9)
        XCTAssertEqual(Set(MascotBehavior.allCases).count, 9)
        XCTAssertEqual(
            MascotBehavior.allCases.map(\.rawValue),
            ["none", "walking", "lookingAround", "celebrating", "yawning", "dozing", "dragged", "landing", "spinning"]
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

        // Drag back to drop point inside screen and release
        t += 0.1
        let dropPoint = engine.updateDrag(
            to: CGPoint(x: 900, y: 300),
            dt: 0.1,
            panelSize: panelSize,
            visibleFrame: visibleFrame,
            now: t
        )
        XCTAssertEqual(dropPoint.x, movedDownRight.x - 250, accuracy: 0.01)

        t += 0.02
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

        // Subsequent drags cycle through all 3 funny captions
        engine.beginDrag(at: CGPoint(x: 500, y: 300), panelOrigin: dropPoint, now: t + 0.1)
        XCTAssertEqual(engine.dragCaption, "Weee!")
        engine.beginDrag(at: CGPoint(x: 500, y: 300), panelOrigin: dropPoint, now: t + 0.2)
        XCTAssertEqual(engine.dragCaption, "Put me down, haha!")
        engine.beginDrag(at: CGPoint(x: 500, y: 300), panelOrigin: dropPoint, now: t + 0.3)
        XCTAssertEqual(engine.dragCaption, "Whoa, easy!")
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
}
