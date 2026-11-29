import BipOverlayCore
import CoreGraphics
import XCTest

final class DotMascotMotionTests: XCTestCase {
    private static let frame = 1.0 / 60.0

    /// Steps `model` at 60 fps for `seconds`, calling `each` with the model time and the pose.
    @discardableResult
    private func run(
        _ model: inout DotMotionModel,
        from start: Double,
        seconds: Double,
        input: DotMotionInput,
        each: (Double, DotPose) -> Void = { _, _ in }
    ) -> (time: Double, pose: DotPose) {
        var time = start
        var pose = model.advance(to: time, input: input)
        let frames = Int((seconds / Self.frame).rounded())
        for _ in 0..<frames {
            time += Self.frame
            pose = model.advance(to: time, input: input)
            each(time, pose)
        }
        return (time, pose)
    }

    private func assertInBounds(_ pose: DotPose, file: StaticString = #filePath, line: UInt = #line) {
        XCTAssertTrue(pose.isFinite, "non-finite pose \(pose)", file: file, line: line)
        XCTAssertGreaterThanOrEqual(pose.hop, 0.0, file: file, line: line)
        XCTAssertLessThanOrEqual(pose.hop, 14.0, file: file, line: line)
        XCTAssertTrue((0.7...1.2).contains(pose.scaleY), "scaleY \(pose.scaleY)", file: file, line: line)
        XCTAssertEqual(pose.scaleX, 1.0 + (1.0 - pose.scaleY) * 0.75, accuracy: 1e-12, file: file, line: line)
        XCTAssertTrue((-0.5...0.5).contains(pose.lean), "lean \(pose.lean)", file: file, line: line)
        XCTAssertTrue((-7.0...7.0).contains(pose.roll), "roll \(pose.roll)", file: file, line: line)
        XCTAssertTrue((-6.0...6.0).contains(pose.shiftX), "shiftX \(pose.shiftX)", file: file, line: line)
        XCTAssertTrue((1.0...1.12).contains(pose.grow), "grow \(pose.grow)", file: file, line: line)
        XCTAssertTrue((0.0...1.0).contains(pose.red), file: file, line: line)
        XCTAssertTrue((-0.1...1.3).contains(pose.bristle), "bristle \(pose.bristle)", file: file, line: line)
        XCTAssertLessThanOrEqual(abs(pose.furWind.dx), 5.0, file: file, line: line)
        XCTAssertLessThanOrEqual(abs(pose.furWind.dy), 5.0, file: file, line: line)
        XCTAssertTrue((0.0...1.0).contains(pose.furRipple.amplitude), file: file, line: line)
        XCTAssertLessThanOrEqual(hypot(pose.look.dx, pose.look.dy), 1.0 + 1e-9, file: file, line: line)
        XCTAssertTrue((0.7...1.45).contains(pose.eyeScale), file: file, line: line)
        for value in [pose.cross, pose.lidLeft, pose.lidRight, pose.squint, pose.angry, pose.happy, pose.sleepy, pose.dizzy, pose.smile, pose.frown, pose.mouthWide] {
            XCTAssertTrue((0.0...1.0).contains(value), "\(value)", file: file, line: line)
        }
        XCTAssertTrue((0.0...1.35).contains(pose.mouthOpen), file: file, line: line)
        XCTAssertTrue((0.88...1.0).contains(pose.farEyeScale), file: file, line: line)
        // He stays inside the 100 x 100 square: the top of the fur and both sides.
        let radius = 30.0 * pose.grow
        let hair = DotMotionModel.furReach(bristle: pose.bristle)
        let top = 91.0 - pose.hop - 2.0 * radius * pose.scaleY - hair
        XCTAssertGreaterThanOrEqual(top, 0.0, "top edge \(top) in \(pose)", file: file, line: line)
        let side = abs(pose.shiftX) + abs(sin(pose.lean)) * radius * pose.scaleY + radius * pose.scaleX + hair
        XCTAssertLessThanOrEqual(side, 50.0, "side \(side) in \(pose)", file: file, line: line)
    }

    func testFirstCallSettlesEveryMoodWithoutAnEntranceBeat() {
        for mood in MascotMood.allCases {
            var model = DotMotionModel()
            let pose = model.advance(to: 1000.0, input: DotMotionInput(mood: mood, look: CGVector(dx: 0.4, dy: -0.2)))
            assertInBounds(pose)
            XCTAssertNil(model.currentGag)
            XCTAssertEqual(pose.red, mood == .blocked ? 1.0 : 0.0, accuracy: 1e-9, "\(mood)")
            XCTAssertEqual(pose.bristle, mood == .blocked ? 1.0 : 0.0, accuracy: 0.06, "\(mood)")
            XCTAssertEqual(pose.angry, mood == .blocked ? 1.0 : 0.0, accuracy: 1e-9, "\(mood)")
            XCTAssertEqual(pose.furWind, .zero, "\(mood)")
            if mood != .acting { XCTAssertEqual(pose.hop, 0.0, accuracy: 1e-9, "\(mood)") }
            if mood == .listening { XCTAssertEqual(pose.eyeScale, 1.22, accuracy: 1e-6) }
            if mood == .acting { XCTAssertEqual(pose.look.dx, 0.4, accuracy: 1e-6) }
            if mood == .speaking { XCTAssertGreaterThan(pose.mouthOpen, 0.3) }
            if mood != .speaking { XCTAssertEqual(pose.mouthOpen, 0.0, accuracy: 1e-9, "\(mood)") }
        }
        var model = DotMotionModel()
        let idle = model.advance(to: 5.0, input: DotMotionInput(mood: .idle))
        XCTAssertEqual(idle.scaleY, 1.0, accuracy: 0.021)
        XCTAssertEqual(idle.lidLeft, 1.0)
        XCTAssertEqual(idle.lidRight, 1.0)
        XCTAssertTrue(model.isAtRest)
    }

    func testBlockedStanceWithin120Milliseconds() {
        for from in [MascotMood.idle, .listening, .thinking, .acting, .speaking] {
            var model = DotMotionModel()
            let start = run(&model, from: 0.0, seconds: 1.0, input: DotMotionInput(mood: from)).time
            let pose = run(&model, from: start, seconds: 0.12, input: DotMotionInput(mood: .blocked)).pose
            XCTAssertGreaterThanOrEqual(pose.red, 0.9, "\(from)")
            XCTAssertGreaterThanOrEqual(pose.bristle, 0.9, "\(from)")
            XCTAssertGreaterThanOrEqual(pose.angry, 0.9, "\(from)")
            XCTAssertGreaterThan(pose.frown, 0.9, "\(from)")
            XCTAssertEqual(pose.hop, 0.0, accuracy: 0.01, "\(from)")
        }
    }

    func testBristleOvershootsThenSettlesAndNeverBlinksOnGuard() {
        var model = DotMotionModel()
        let start = run(&model, from: 0.0, seconds: 0.5, input: DotMotionInput(mood: .idle)).time
        var peak = 0.0
        var late: [Double] = []
        var lids: [Double] = []
        run(&model, from: start, seconds: 8.0, input: DotMotionInput(mood: .blocked)) { time, pose in
            peak = max(peak, pose.bristle)
            if time - start > 0.3 { late.append(pose.bristle) }
            lids.append(min(pose.lidLeft, pose.lidRight))
            self.assertInBounds(pose)
        }
        XCTAssertGreaterThanOrEqual(peak, 1.15)
        XCTAssertLessThanOrEqual(peak, 1.3)
        XCTAssertGreaterThan(late.min() ?? 0.0, 0.9)
        XCTAssertLessThan(late.max() ?? 2.0, 1.1)
        XCTAssertEqual(lids.min() ?? 0.0, 1.0, accuracy: 1e-9)
    }

    func testBackAtTheIdleRestPoseWithinOneAndAHalfSecondsAfterBlocked() {
        var model = DotMotionModel()
        var time = run(&model, from: 0.0, seconds: 2.0, input: DotMotionInput(mood: .blocked)).time
        var sawSlowBlink = false
        let result = run(&model, from: time, seconds: 1.5, input: DotMotionInput(mood: .idle)) { _, pose in
            if pose.lidLeft < 0.3 { sawSlowBlink = true }
            self.assertInBounds(pose)
        }
        time = result.time
        let pose = result.pose
        XCTAssertTrue(sawSlowBlink, "the phew blink")
        XCTAssertEqual(pose.red, 0.0, accuracy: 1e-6)
        XCTAssertEqual(pose.angry, 0.0, accuracy: 1e-6)
        XCTAssertEqual(pose.frown, 0.0, accuracy: 1e-6)
        XCTAssertEqual(pose.bristle, 0.0, accuracy: 0.02)
        XCTAssertEqual(pose.grow, 1.0, accuracy: 1e-6)
        XCTAssertEqual(pose.scaleY, 1.0, accuracy: 0.03)
        XCTAssertEqual(pose.hop, 0.0, accuracy: 1e-9)
        XCTAssertEqual(pose.lean, 0.0, accuracy: 0.02)
        XCTAssertEqual(pose.lidLeft, 1.0, accuracy: 0.02)
        XCTAssertEqual(pose.eyeScale, 1.0, accuracy: 0.02)
        XCTAssertNil(model.currentGag)
        XCTAssertTrue(model.isAtRest)
    }

    func testHopGagHasAnticipationStretchAndLandingSquash() {
        var model = DotMotionModel()
        let start = run(&model, from: 0.0, seconds: 0.5, input: DotMotionInput(mood: .idle)).time
        model.play(.hop)
        XCTAssertEqual(model.currentGag, .hop)
        XCTAssertFalse(model.isAtRest)
        var peak = 0.0
        var anticipation = 1.0
        var stretch = 0.0
        var squash = 1.0
        var landedAt: Double?
        run(&model, from: start, seconds: 1.6, input: DotMotionInput(mood: .idle)) { time, pose in
            XCTAssertGreaterThanOrEqual(pose.hop, 0.0)
            peak = max(peak, pose.hop)
            if pose.hop == 0.0, peak == 0.0 { anticipation = min(anticipation, pose.scaleY) }
            if pose.hop > 1.0 { stretch = max(stretch, pose.scaleY) }
            if peak > 5.0, pose.hop == 0.0 {
                if landedAt == nil { landedAt = time }
                squash = min(squash, pose.scaleY)
            }
            self.assertInBounds(pose)
        }
        XCTAssertEqual(peak, 11.0, accuracy: 0.3)
        XCTAssertLessThan(anticipation, 0.95)
        XCTAssertGreaterThan(anticipation, 0.88)
        XCTAssertGreaterThan(stretch, 1.035)
        XCTAssertLessThan(stretch, 1.09)
        XCTAssertLessThan(squash, 0.9)
        XCTAssertGreaterThan(squash, 0.8)
        XCTAssertNil(model.currentGag)
    }

    func testFiveMinuteFuzzStaysFiniteAndInBounds() {
        var seed: UInt64 = 0xB1B0_0B1B
        func random() -> Double {
            seed = seed &* 6_364_136_223_846_793_005 &+ 1_442_695_040_888_963_407
            return Double(seed >> 11) / 9_007_199_254_740_992.0
        }
        var model = DotMotionModel(seed: 3)
        var time = 0.0
        for index in 0..<(5 * 60 * 60) {
            let mood = MascotMood.allCases[Int(random() * Double(MascotMood.allCases.count))]
            let behavior = DotBehavior.allCases[Int(random() * Double(DotBehavior.allCases.count))]
            let input = DotMotionInput(
                mood: mood,
                look: CGVector(dx: random() * 6.0 - 3.0, dy: random() * 6.0 - 3.0),
                audioLevel: random() * 3.0 - 1.0,
                behavior: behavior,
                facing: random() * 4.0 - 2.0,
                velocity: CGVector(dx: random() * 4000.0 - 2000.0, dy: random() * 4000.0 - 2000.0)
            )
            if index % 997 == 0 { model.play(DotGag.allCases[Int(random() * Double(DotGag.allCases.count))]) }
            time += Self.frame
            assertInBounds(model.advance(to: time, input: input))
        }
        // Hostile numbers are swallowed too.
        let hostile = DotMotionInput(
            mood: .acting,
            look: CGVector(dx: Double.nan, dy: Double.infinity),
            audioLevel: .nan,
            behavior: .dragged,
            facing: .infinity,
            velocity: CGVector(dx: -Double.infinity, dy: Double.nan)
        )
        assertInBounds(model.advance(to: time + Self.frame, input: hostile))
        assertInBounds(model.advance(to: .nan, input: hostile))
    }

    func testEveryMoodBehaviorAndGagStaysInBoundsWhenHeld() {
        for mood in MascotMood.allCases {
            for behavior in DotBehavior.allCases {
                var model = DotMotionModel(seed: 5)
                var input = DotMotionInput(mood: .idle)
                let start = run(&model, from: 0.0, seconds: 0.3, input: input).time
                input = DotMotionInput(mood: mood, look: CGVector(dx: 1.0, dy: -1.0), audioLevel: 1.0, behavior: behavior, facing: 1.0, velocity: CGVector(dx: 900.0, dy: -300.0))
                run(&model, from: start, seconds: 4.0, input: input) { _, pose in self.assertInBounds(pose) }
            }
        }
        for gag in DotGag.allCases {
            var model = DotMotionModel(seed: 9)
            let start = run(&model, from: 0.0, seconds: 0.3, input: DotMotionInput(mood: .idle)).time
            model.play(gag)
            run(&model, from: start, seconds: 2.5, input: DotMotionInput(mood: .idle)) { _, pose in self.assertInBounds(pose) }
            XCTAssertNil(model.currentGag, "\(gag) ended")
        }
    }

    func testSameSeedAndInputsGiveIdenticalPoses() {
        func film(seed: UInt64) -> [DotPose] {
            var model = DotMotionModel(seed: seed)
            var poses: [DotPose] = []
            var time = 100.0
            let moods: [MascotMood] = [.idle, .listening, .thinking, .acting, .speaking, .idle, .blocked, .idle]
            for index in 0..<(60 * 40) {
                let mood = moods[(index / 300) % moods.count]
                let look = CGVector(dx: sin(Double(index) * 0.01), dy: cos(Double(index) * 0.013) * 0.5)
                time += Self.frame
                poses.append(model.advance(to: time, input: DotMotionInput(mood: mood, look: look, audioLevel: 0.5)))
            }
            return poses
        }
        XCTAssertEqual(film(seed: 7), film(seed: 7))
        XCTAssertNotEqual(film(seed: 7), film(seed: 8))
    }

    func testNoGagRepeatsImmediatelyOverTwoHundredGags() {
        var model = DotMotionModel(seed: 21)
        var time = 0.0
        var sequence: [DotGag] = []
        var seen = 0
        var gaps: [Double] = []
        var endedAt: Double?
        var index = 0
        while sequence.count < 200, time < 3000.0 {
            index += 1
            time += Self.frame
            // The pointer keeps moving a little, so he never dozes off.
            let look = CGVector(dx: 0.3 * sin(time * 0.7), dy: 0.2 * cos(time * 0.5))
            let before = model.currentGag
            _ = model.advance(to: time, input: DotMotionInput(mood: .idle, look: look))
            if model.gagsStarted != seen, let gag = model.currentGag {
                seen = model.gagsStarted
                sequence.append(gag)
                if let ended = endedAt { gaps.append(time - ended) }
            }
            if before != nil, model.currentGag == nil { endedAt = time }
        }
        XCTAssertEqual(sequence.count, 200)
        for pair in zip(sequence, sequence.dropFirst()) {
            XCTAssertNotEqual(pair.0, pair.1)
        }
        XCTAssertEqual(Set(sequence).count, DotGag.allCases.count, "every gag shows up")
        XCTAssertGreaterThanOrEqual(gaps.min() ?? 0.0, 3.45)
        XCTAssertLessThanOrEqual(gaps.max() ?? 99.0, 7.1)
    }

    func testDrowsyThenAsleepAndListeningWakesHimWithAStartle() {
        var model = DotMotionModel()
        let idle = DotMotionInput(mood: .idle, look: CGVector(dx: 0.2, dy: 0.1))
        var time = 0.0
        var yawned = false
        var gagsAfterYawn = 0
        time = run(&model, from: time, seconds: 24.0, input: idle).time
        XCTAssertGreaterThan(model.gagsStarted, 1, "gags while awake")
        let pose24 = model.advance(to: time, input: idle)
        XCTAssertEqual(pose24.sleepy, 0.0, accuracy: 1e-6)
        let gagsBefore = model.gagsStarted
        time = run(&model, from: time, seconds: 8.0, input: idle) { _, pose in
            if pose.mouthOpen > 0.9, pose.lidLeft < 0.1 { yawned = true }
        }.time
        XCTAssertTrue(yawned, "a yawn before dozing")
        let drowsy = model.advance(to: time, input: idle)
        XCTAssertEqual(drowsy.lidLeft, 0.55, accuracy: 0.05)
        XCTAssertEqual(drowsy.sleepy, 0.5, accuracy: 0.05)
        XCTAssertEqual(drowsy.mouthOpen, 0.0, accuracy: 0.02)
        time = run(&model, from: time, seconds: 13.0, input: idle).time
        gagsAfterYawn = model.gagsStarted - gagsBefore
        XCTAssertLessThanOrEqual(gagsAfterYawn, 1)
        let asleep = model.advance(to: time, input: idle)
        XCTAssertLessThan(asleep.lidLeft, 0.05)
        XCTAssertGreaterThan(asleep.sleepy, 0.95)
        XCTAssertTrue(model.isAtRest)

        var popped = 0.0
        time = run(&model, from: time, seconds: 0.3, input: DotMotionInput(mood: .listening)) { _, pose in
            popped = max(popped, pose.eyeScale)
        }.time
        let awake = model.advance(to: time, input: DotMotionInput(mood: .listening))
        XCTAssertGreaterThan(awake.lidLeft, 0.9)
        XCTAssertLessThan(awake.sleepy, 0.5)
        XCTAssertGreaterThan(popped, 1.25)
    }

    func testAJumpOfTheLookWakesHimWithAHop() {
        var model = DotMotionModel()
        var time = run(&model, from: 0.0, seconds: 45.0, input: DotMotionInput(mood: .idle)).time
        XCTAssertGreaterThan(model.advance(to: time, input: DotMotionInput(mood: .idle)).sleepy, 0.9)
        // A small move does not wake him.
        time = run(&model, from: time, seconds: 1.0, input: DotMotionInput(mood: .idle, look: CGVector(dx: 0.2, dy: 0.0))).time
        XCTAssertLessThan(model.advance(to: time, input: DotMotionInput(mood: .idle, look: CGVector(dx: 0.2, dy: 0.0))).lidLeft, 0.05)
        var hop = 0.0
        var eyes = 0.0
        let moved = DotMotionInput(mood: .idle, look: CGVector(dx: 0.6, dy: 0.0))
        time = run(&model, from: time, seconds: 0.5, input: moved) { _, pose in
            hop = max(hop, pose.hop)
            eyes = max(eyes, pose.eyeScale)
        }.time
        XCTAssertEqual(hop, 5.0, accuracy: 0.3)
        XCTAssertGreaterThan(eyes, 1.25)
        XCTAssertGreaterThan(model.advance(to: time, input: moved).lidLeft, 0.9)
    }

    func testSpeakingOpensTheMouthInSyllablesAndClosesItInPhrasePauses() {
        var model = DotMotionModel()
        var time = run(&model, from: 0.0, seconds: 0.5, input: DotMotionInput(mood: .idle)).time
        let seconds = 30.0
        var openings = 0
        var wasOpen = false
        var closedRun = 0.0
        var longestClosed = 0.0
        var pauses = 0
        var widths = Set<Int>()
        time = run(&model, from: time, seconds: seconds, input: DotMotionInput(mood: .speaking)) { _, pose in
            let open = wasOpen ? pose.mouthOpen > 0.14 : pose.mouthOpen > 0.24
            if open, !wasOpen { openings += 1 }
            wasOpen = open
            if pose.mouthOpen < 0.03 {
                closedRun += Self.frame
            } else {
                if closedRun > 0.2 { pauses += 1 }
                longestClosed = max(longestClosed, closedRun)
                closedRun = 0.0
            }
            if pose.mouthOpen > 0.3 { widths.insert(Int((pose.mouthWide * 10.0).rounded())) }
            self.assertInBounds(pose)
        }.time
        XCTAssertGreaterThanOrEqual(Double(openings) / seconds, 3.0, "\(openings) openings in \(seconds) s")
        XCTAssertLessThanOrEqual(Double(openings) / seconds, 9.0)
        XCTAssertGreaterThanOrEqual(pauses, 8, "phrase pauses with the mouth shut")
        XCTAssertLessThan(longestClosed, 0.6)
        XCTAssertGreaterThanOrEqual(widths.count, 3, "several visemes")
        // The mouth exists only while he speaks.
        let after = run(&model, from: time, seconds: 0.4, input: DotMotionInput(mood: .thinking)).pose
        XCTAssertEqual(after.mouthOpen, 0.0, accuracy: 0.02)
    }

    func testLookIsClampedAndTheEyesLeadTheBody() {
        var model = DotMotionModel()
        let far = DotMotionInput(mood: .acting, look: CGVector(dx: 30.0, dy: -40.0))
        let settled = model.advance(to: 0.0, input: far)
        XCTAssertEqual(hypot(settled.look.dx, settled.look.dy), 1.0, accuracy: 1e-9)
        XCTAssertEqual(settled.look.dx, 0.6, accuracy: 1e-9)
        XCTAssertEqual(settled.look.dy, -0.8, accuracy: 1e-9)

        // A gaze change: the eyes arrive within 90 ms, the lean follows later.
        var time = run(&model, from: 0.0, seconds: 1.0, input: DotMotionInput(mood: .acting, look: CGVector(dx: -0.8, dy: 0.0))).time
        let target = DotMotionInput(mood: .acting, look: CGVector(dx: 0.8, dy: 0.0))
        let early = run(&model, from: time, seconds: 0.09, input: target)
        time = early.time
        XCTAssertGreaterThan(early.pose.look.dx, 0.72)
        XCTAssertLessThan(early.pose.lean, 0.0, "the body has not followed yet")
        var maxLook = 0.0
        let late = run(&model, from: time, seconds: 0.9, input: target) { _, pose in maxLook = max(maxLook, pose.look.dx) }
        XCTAssertGreaterThan(maxLook, 0.81, "a slight overshoot")
        XCTAssertLessThan(maxLook, 0.95)
        XCTAssertEqual(late.pose.lean, 0.8 * 0.17, accuracy: 0.02)
        XCTAssertEqual(late.pose.shiftX, 1.6, accuracy: 0.2)
    }

    func testDraggedTiltsAgainstTheVelocityAndWalkingTurnsTheFace() {
        var model = DotMotionModel()
        var time = run(&model, from: 0.0, seconds: 0.2, input: DotMotionInput(mood: .idle)).time
        let right = DotMotionInput(mood: .idle, behavior: .dragged, velocity: CGVector(dx: 150.0, dy: 0.0))
        var result = run(&model, from: time, seconds: 2.0, input: right)
        // Full tilt comes at about 400 pt/s of a 136 pt mascot window (294 design units per second).
        XCTAssertEqual(result.pose.roll, -0.255, accuracy: 0.04)
        XCTAssertLessThan(result.pose.furWind.dx, -0.5)
        XCTAssertGreaterThan(result.pose.eyeScale, 1.25)
        XCTAssertGreaterThan(result.pose.mouthOpen, 0.3)
        XCTAssertEqual(result.pose.scaleY, 1.10, accuracy: 0.04)
        let left = DotMotionInput(mood: .idle, behavior: .dragged, velocity: CGVector(dx: -5000.0, dy: 0.0))
        result = run(&model, from: result.time, seconds: 2.0, input: left)
        XCTAssertEqual(result.pose.roll, 0.5, accuracy: 0.05)
        XCTAssertGreaterThan(result.pose.furWind.dx, 0.5)

        // Walking right: the face slides right, the far (right) eye shrinks, he leans into it.
        time = result.time
        var hop = 0.0
        result = run(&model, from: time, seconds: 2.0, input: DotMotionInput(mood: .idle, behavior: .walking, facing: 1.0)) { _, pose in
            hop = max(hop, pose.hop)
        }
        XCTAssertEqual(result.pose.faceOffsetX, 6.0, accuracy: 0.1)
        XCTAssertEqual(result.pose.farEyeScale, 0.88, accuracy: 0.01)
        XCTAssertGreaterThan(result.pose.lean, 0.04)
        XCTAssertEqual(hop, 4.0, accuracy: 0.2)
        // Turning round takes about a third of a second.
        result = run(&model, from: result.time, seconds: 0.35, input: DotMotionInput(mood: .idle, behavior: .walking, facing: -1.0))
        XCTAssertLessThan(result.pose.faceOffsetX, -4.5)
        // A behavior from the host engine keeps his own doze timers at zero.
        result = run(&model, from: result.time, seconds: 50.0, input: DotMotionInput(mood: .idle, behavior: .walking, facing: -1.0))
        XCTAssertEqual(result.pose.sleepy, 0.0, accuracy: 1e-6)
        result = run(&model, from: result.time, seconds: 20.0, input: DotMotionInput(mood: .idle))
        XCTAssertEqual(result.pose.sleepy, 0.0, accuracy: 1e-6, "the 25 s count starts when the engine lets go")
        result = run(&model, from: result.time, seconds: 1.0, input: DotMotionInput(mood: .idle, behavior: .walking, facing: -1.0))
        // A mood that wins over the behavior drops the hint.
        result = run(&model, from: result.time, seconds: 1.0, input: DotMotionInput(mood: .thinking, behavior: .walking, facing: -1.0))
        XCTAssertEqual(result.pose.faceOffsetX, 0.0, accuracy: 0.2)
    }

    func testLandingSquashesAndSpinningTurnsOnce() {
        var model = DotMotionModel()
        var time = run(&model, from: 0.0, seconds: 0.2, input: DotMotionInput(mood: .idle)).time
        var squash = 1.0
        var flare = 0.0
        var blinked = false
        time = run(&model, from: time, seconds: 1.5, input: DotMotionInput(mood: .idle, behavior: .landing)) { _, pose in
            squash = min(squash, pose.scaleY)
            flare = max(flare, pose.bristle)
            if pose.lidLeft < 0.2 { blinked = true }
        }.time
        XCTAssertEqual(squash, 0.78, accuracy: 0.03)
        XCTAssertEqual(flare, 0.4, accuracy: 0.1)
        XCTAssertTrue(blinked)

        var turned = 0.0
        var hop = 0.0
        var happy = 0.0
        let end = run(&model, from: time, seconds: 1.2, input: DotMotionInput(mood: .idle, behavior: .spinning)) { _, pose in
            turned = max(turned, pose.roll)
            hop = max(hop, pose.hop)
            happy = max(happy, pose.happy)
        }
        XCTAssertGreaterThan(turned, 5.5)
        XCTAssertLessThanOrEqual(turned, 2.0 * Double.pi + 0.01)
        XCTAssertEqual(end.pose.roll, 0.0, accuracy: 0.02)
        XCTAssertEqual(hop, 6.0, accuracy: 0.3)
        XCTAssertEqual(happy, 1.0, accuracy: 1e-9)
    }

    func testListeningPerksUpAndTheFurFollowsTheMicrophone() {
        var model = DotMotionModel()
        var time = run(&model, from: 0.0, seconds: 0.5, input: DotMotionInput(mood: .idle)).time
        var hop = 0.0
        var eyes = 0.0
        time = run(&model, from: time, seconds: 0.6, input: DotMotionInput(mood: .listening)) { _, pose in
            hop = max(hop, pose.hop)
            eyes = max(eyes, pose.eyeScale)
            XCTAssertEqual(pose.mouthOpen, 0.0, accuracy: 1e-9)
        }.time
        XCTAssertEqual(hop, 9.0, accuracy: 0.3)
        XCTAssertGreaterThan(eyes, 1.27)
        let quiet = run(&model, from: time, seconds: 1.5, input: DotMotionInput(mood: .listening, audioLevel: 0.0))
        let loud = run(&model, from: quiet.time, seconds: 1.5, input: DotMotionInput(mood: .listening, audioLevel: 1.0))
        XCTAssertEqual(quiet.pose.eyeScale, 1.22, accuracy: 0.01)
        XCTAssertLessThan(quiet.pose.furRipple.amplitude, 0.15)
        XCTAssertGreaterThan(loud.pose.furRipple.amplitude, 0.9)
        XCTAssertEqual(loud.pose.scaleY - quiet.pose.scaleY, 0.06, accuracy: 0.03)
        XCTAssertLessThan(loud.pose.look.dy, -0.2)
    }

    func testGapsBackwardsTimeAndZeroStepsAreSafe() {
        var model = DotMotionModel()
        var time = run(&model, from: 10.0, seconds: 0.5, input: DotMotionInput(mood: .idle)).time
        model.play(.hop)
        time = run(&model, from: time, seconds: 0.3, input: DotMotionInput(mood: .idle)).time
        XCTAssertNotNil(model.currentGag)

        // A zero step returns the same pose.
        let before = model.advance(to: time, input: DotMotionInput(mood: .idle))
        XCTAssertEqual(model.advance(to: time, input: DotMotionInput(mood: .idle)), before)
        XCTAssertGreaterThan(before.hop, 1.0)

        // A gap above half a second settles: no gag in flight, back on the ground.
        let afterGap = model.advance(to: time + 0.6, input: DotMotionInput(mood: .idle))
        XCTAssertNil(model.currentGag)
        XCTAssertEqual(afterGap.hop, 0.0, accuracy: 1e-9)
        XCTAssertTrue(model.isAtRest)

        // Time going backwards settles too, in the new mood and without its entrance beat.
        model.play(.sneeze)
        let back = model.advance(to: time - 5.0, input: DotMotionInput(mood: .listening))
        XCTAssertNil(model.currentGag)
        XCTAssertEqual(back.hop, 0.0, accuracy: 1e-9)
        XCTAssertEqual(back.eyeScale, 1.22, accuracy: 1e-6)
        assertInBounds(back)

        // A gap of exactly half a second still integrates.
        var steady = DotMotionModel()
        _ = steady.advance(to: 0.0, input: DotMotionInput(mood: .idle))
        _ = steady.advance(to: 0.5, input: DotMotionInput(mood: .blocked))
        XCTAssertGreaterThan(steady.advance(to: 0.5, input: DotMotionInput(mood: .blocked)).red, 0.99)
    }

    func testHappyBeatAfterActingOrSpeaking() {
        for from in [MascotMood.acting, .speaking] {
            var model = DotMotionModel()
            let start = run(&model, from: 0.0, seconds: 1.0, input: DotMotionInput(mood: from)).time
            var hop = 0.0
            var happyFor = 0.0
            let end = run(&model, from: start, seconds: 1.6, input: DotMotionInput(mood: .idle)) { _, pose in
                hop = max(hop, pose.hop)
                if pose.happy > 0.5 {
                    happyFor += Self.frame
                    XCTAssertGreaterThan(pose.smile, 0.2)
                }
            }
            // Coming out of acting, the last of the bob rides on top of the hop.
            XCTAssertEqual(hop, 6.0, accuracy: from == .acting ? 0.8 : 0.3, "\(from)")
            XCTAssertEqual(happyFor, 0.9, accuracy: 0.12, "\(from)")
            XCTAssertEqual(end.pose.happy, 0.0, accuracy: 1e-6)
            XCTAssertEqual(end.pose.smile, 0.0, accuracy: 0.02)
        }
        // No happy beat after thinking.
        var model = DotMotionModel()
        let start = run(&model, from: 0.0, seconds: 1.0, input: DotMotionInput(mood: .thinking)).time
        run(&model, from: start, seconds: 1.0, input: DotMotionInput(mood: .idle)) { _, pose in
            XCTAssertEqual(pose.happy, 0.0, accuracy: 1e-9)
        }
    }

    func testDragShakeFlungBonkDizzyAndLandingProduceFiniteExpressivePoses() {
        var model = DotMotionModel(seed: 42)
        var time = run(&model, from: 0.0, seconds: 0.3, input: DotMotionInput(mood: .idle)).time

        // 1. Shaken drag -> velocity tilt + pendulum lean + high dizzy (> 0.35 triggers spiral eyes!)
        var peakShakeDizzy = 0.0
        var peakShakeRipple = 0.0
        var sawVelocityTilt = false
        let shakenDrag = DotMotionInput(
            mood: .idle,
            behavior: .dragged,
            velocity: CGVector(dx: 240.0, dy: -80.0),
            shakeIntensity: 0.85
        )
        time = run(&model, from: time, seconds: 0.6, input: shakenDrag) { _, pose in
            self.assertInBounds(pose)
            peakShakeDizzy = max(peakShakeDizzy, pose.dizzy)
            peakShakeRipple = max(peakShakeRipple, pose.furRipple.amplitude)
            if pose.roll < -0.15 { sawVelocityTilt = true }
        }.time
        XCTAssertGreaterThan(peakShakeDizzy, 0.5, "intense drag shaking must drive dizzy > 0.35 for spiral eyes")
        XCTAssertGreaterThan(peakShakeRipple, 0.5)
        XCTAssertTrue(sawVelocityTilt)

        // 2. Flung glide + screen-edge bonk -> velocity stretch + jelly squash + stunned blink
        let flungFast = DotMotionInput(
            mood: .idle,
            behavior: .flung,
            velocity: CGVector(dx: -500.0, dy: 120.0)
        )
        let preBonk = run(&model, from: time, seconds: 0.25, input: flungFast) { _, pose in
            self.assertInBounds(pose)
        }
        time = preBonk.time
        XCTAssertGreaterThan(preBonk.pose.roll, 0.2, "flung leftward must tilt opposite velocity")
        XCTAssertGreaterThan(preBonk.pose.furWind.dx, 0.5, "fur must stream behind flung direction")

        var bonkMinScaleY = 1.0
        var bonkBlinked = false
        let flungBonk = DotMotionInput(
            mood: .idle,
            behavior: .flung,
            velocity: CGVector(dx: 360.0, dy: 90.0),
            bonkImpulse: 1.0
        )
        time = run(&model, from: time, seconds: 0.25, input: flungBonk) { _, pose in
            self.assertInBounds(pose)
            bonkMinScaleY = min(bonkMinScaleY, pose.scaleY)
            if pose.lidLeft < 0.2 { bonkBlinked = true }
        }.time
        XCTAssertLessThan(bonkMinScaleY, 0.86, "bonkImpulse must trigger dramatic jelly impact squash")
        XCTAssertTrue(bonkBlinked, "bonkImpulse must trigger a stunned blink")

        // 3. Dizzy recovery -> non-zero dizzy (> 0.35), finite sway, not at rest
        var peakDizzyPose = 0.0
        let dizzyInput = DotMotionInput(mood: .idle, behavior: .dizzy, shakeIntensity: 0.8)
        time = run(&model, from: time, seconds: 0.8, input: dizzyInput) { _, pose in
            self.assertInBounds(pose)
            peakDizzyPose = max(peakDizzyPose, pose.dizzy)
        }.time
        XCTAssertGreaterThan(peakDizzyPose, 0.65)
        XCTAssertFalse(model.isAtRest)

        // 4. Landing bounce -> jelly settle & dizzy clears cleanly
        var landingSquash = 1.0
        let settled = run(&model, from: time, seconds: 0.6, input: DotMotionInput(mood: .idle, behavior: .landing)) { _, pose in
            self.assertInBounds(pose)
            landingSquash = min(landingSquash, pose.scaleY)
        }
        XCTAssertLessThan(landingSquash, 0.88)
        XCTAssertLessThan(settled.pose.dizzy, 0.1)
    }

    func testSilentAckPulsePerformsSub300msMicroNodAndBlinkAndSettlesCleanly() {
        /// Matches `MascotStateMachine.silentAckPulse(at:)` 240 ms envelope.
        func ackEnvelope(elapsed: Double, duration: Double = 0.24) -> Double {
            guard elapsed >= 0.0, elapsed < duration else { return 0.0 }
            let u = elapsed / duration
            if u < 0.20 {
                let t = u / 0.20
                let smooth = t * t * (3.0 - 2.0 * t)
                return 0.55 + 0.45 * smooth
            }
            let t = (u - 0.20) / 0.80
            return max(0.0, min(1.0, 0.5 * (1.0 + cos(.pi * t))))
        }

        // 1. From calm idle: crisp ~2.5 u nod + squash-stretch + smile glint + cheerful blink, all settled < 300 ms.
        var model = DotMotionModel(seed: 11)
        let start = run(&model, from: 0.0, seconds: 0.5, input: DotMotionInput(mood: .idle)).time
        XCTAssertTrue(model.isAtRest)

        var time = start
        var peakHop = 0.0
        var peakScaleY = 1.0
        var peakSmile = 0.0
        var minLidLeft = 1.0
        var minLidRight = 1.0
        let totalWindow = 0.29 // strictly < 300 ms
        let frames = Int((totalWindow / Self.frame).rounded())
        var finalPose = DotPose.rest
        for _ in 0..<frames {
            time += Self.frame
            let elapsed = time - start
            let pulse = ackEnvelope(elapsed: elapsed)
            finalPose = model.advance(to: time, input: DotMotionInput(mood: .idle, silentAckPulse: pulse))
            assertInBounds(finalPose)
            peakHop = max(peakHop, finalPose.hop)
            peakScaleY = max(peakScaleY, finalPose.scaleY)
            peakSmile = max(peakSmile, finalPose.smile)
            minLidLeft = min(minLidLeft, finalPose.lidLeft)
            minLidRight = min(minLidRight, finalPose.lidRight)
        }

        XCTAssertGreaterThan(peakHop, 1.8)
        XCTAssertLessThanOrEqual(peakHop, 3.0)
        XCTAssertGreaterThan(peakScaleY, 1.02)
        XCTAssertGreaterThan(peakSmile, 0.7)
        XCTAssertLessThan(minLidLeft, 0.30)
        XCTAssertLessThan(minLidRight, 0.20)

        // Settled back to calm rest before 300 ms.
        XCTAssertEqual(finalPose.hop, 0.0, accuracy: 0.05)
        XCTAssertEqual(finalPose.smile, 0.0, accuracy: 0.02)
        XCTAssertGreaterThan(finalPose.lidLeft, 0.97)
        XCTAssertGreaterThan(finalPose.lidRight, 0.97)
        XCTAssertEqual(finalPose.scaleY, 1.0, accuracy: 0.03)

        // 2. Quiet acting -> idle with silentAckPulse skips the 900 ms 6 u celebration hop and completes < 300 ms.
        var quietModel = DotMotionModel(seed: 12)
        let actEnd = run(&quietModel, from: 0.0, seconds: 0.4, input: DotMotionInput(mood: .acting)).time
        var qTime = actEnd
        var quietPeakHop = 0.0
        var quietEndPose = DotPose.rest
        for _ in 0..<frames {
            qTime += Self.frame
            let pulse = ackEnvelope(elapsed: qTime - actEnd)
            quietEndPose = quietModel.advance(to: qTime, input: DotMotionInput(mood: .idle, silentAckPulse: pulse))
            assertInBounds(quietEndPose)
            quietPeakHop = max(quietPeakHop, quietEndPose.hop)
        }
        XCTAssertGreaterThan(quietPeakHop, 1.8)
        XCTAssertLessThan(quietPeakHop, 4.2, "quiet ack must NOT launch the 6 u 900 ms celebration hop")
        XCTAssertEqual(quietEndPose.happy, 0.0, accuracy: 1e-9)
        XCTAssertEqual(quietEndPose.smile, 0.0, accuracy: 0.02)

        // 3. Blocked stance suppresses silentAckPulse and hostile inputs stay finite/in-bounds.
        var blockedModel = DotMotionModel(seed: 13)
        let bStart = run(&blockedModel, from: 0.0, seconds: 0.3, input: DotMotionInput(mood: .blocked)).time
        let bPose = run(&blockedModel, from: bStart, seconds: 0.1, input: DotMotionInput(mood: .blocked, silentAckPulse: 1.0)).pose
        assertInBounds(bPose)
        XCTAssertEqual(bPose.smile, 0.0, accuracy: 1e-9)
        XCTAssertEqual(bPose.lidLeft, 1.0, accuracy: 1e-9)
        XCTAssertEqual(bPose.hop, 0.0, accuracy: 1e-9)

        assertInBounds(model.advance(to: time + Self.frame, input: DotMotionInput(mood: .idle, silentAckPulse: .nan)))
        assertInBounds(model.advance(to: time + 2.0 * Self.frame, input: DotMotionInput(mood: .idle, silentAckPulse: 99.0)))
        assertInBounds(model.advance(to: time + 3.0 * Self.frame, input: DotMotionInput(mood: .idle, silentAckPulse: -5.0)))
    }
}
