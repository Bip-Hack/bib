import BipOverlayCore
import CoreGraphics
import Foundation
import XCTest

/// v1.0.4: a real guardrail block turns Bip red and stern for ~1.8 s (with a 0.3 s head shake unless
/// Reduce Motion is on); ordinary failures never do.
final class GuardrailMascotTests: XCTestCase {
    private let screen = ScreenGeometry(size: CGSize(width: 1440, height: 900))
    private let t0 = Date(timeIntervalSince1970: 1_764_350_000)

    private struct Rig {
        var engine: ChoreographyEngine
        var mascot: MascotStateMachine

        mutating func send(_ event: IPCEvent, at now: Date) {
            engine.apply(event, now: now)
            mascot.apply(event, engine: engine, now: now)
        }

        mutating func tick(at now: Date) {
            engine.tick(now: now)
            mascot.tick(engine: engine, now: now)
        }
    }

    private func makeRig() -> Rig {
        Rig(
            engine: ChoreographyEngine(screen: screen, connectionState: .connected, now: t0),
            mascot: MascotStateMachine(eyeOrigin: MascotDockLayout().mascotCenter(in: screen), now: t0)
        )
    }

    private func at(_ seconds: TimeInterval) -> Date { t0.addingTimeInterval(seconds) }

    private func status(_ state: AgentState, say: String? = nil, turnStatus: String? = nil) -> IPCEvent {
        .status(StatusEvent(state: state, say: say, turnStatus: turnStatus))
    }

    private func parse(_ line: String) -> IPCEvent? {
        try? NDJSONParser().parseLine(line).get()
    }

    // MARK: Wire format

    func testDaemonLinesDecodeIntoGuardrailSignals() throws {
        let guardrail = try XCTUnwrap(parse(#"{"type":"guardrail","turn_id":"t9","rule":"system_app","tool":"quit_app","reason":"Finder stays open"}"#))
        XCTAssertEqual(guardrail, .guardrail(GuardrailEvent(turnId: "t9", rule: "system_app", tool: "quit_app", summary: "Finder stays open")))
        XCTAssertTrue(MascotStateMachine.isGuardrailStep(guardrail))
        XCTAssertTrue(MascotStateMachine.isGuardrailStep(try XCTUnwrap(parse(#"{"type":"guardrail"}"#))))
        XCTAssertFalse(MascotStateMachine.isGuardrailStep(try XCTUnwrap(parse(#"{"type":"guardrail","blocked":false}"#))))

        let denied = try XCTUnwrap(parse(#"{"type":"tool_event","turn_id":"t9","step":1,"tool":"quit_app","args":{},"status":"denied","ms":0,"detail":"blocked"}"#))
        XCTAssertTrue(MascotStateMachine.isGuardrailStep(denied))

        let statusDenied = try XCTUnwrap(parse(#"{"type":"status","state":"idle","offline":true,"wake_word_enabled":true,"audio_rms":0,"status":"denied"}"#))
        XCTAssertTrue(MascotStateMachine.isGuardrailTurnOutcome(statusDenied))
        let latencyDenied = try XCTUnwrap(parse(#"{"type":"latency","turn_id":"t9","model":"m","offline":true,"total_post_release_ms":812.4,"status":"denied"}"#))
        XCTAssertTrue(MascotStateMachine.isGuardrailTurnOutcome(latencyDenied))

        // Today's lines without a turn status stay neutral.
        let plainLatency = try XCTUnwrap(parse(#"{"type":"latency","turn_id":"t9","model":"m","offline":true,"total_post_release_ms":812.4}"#))
        XCTAssertFalse(MascotStateMachine.isGuardrailTurnOutcome(plainLatency))
        for failure in ["error", "unsupported", "ok", "incomplete", "confirm_required"] {
            let line = #"{"type":"tool_event","tool":"click","status":"\#(failure)"}"#
            XCTAssertFalse(MascotStateMachine.isGuardrailStep(try XCTUnwrap(parse(line))), failure)
            XCTAssertFalse(MascotStateMachine.isGuardrailTurnOutcome(status(.idle, turnStatus: failure)), failure)
        }
    }

    // MARK: Triggers

    func testGuardrailEventTurnsBipRedAndSternThenEasesBackAfterTheHold() {
        var rig = makeRig()
        rig.send(status(.listening), at: t0)
        rig.send(status(.thinking), at: at(0.4))
        rig.send(.guardrail(GuardrailEvent(turnId: "t1", rule: "system_app", tool: "quit_app")), at: at(1.0))

        XCTAssertEqual(rig.mascot.mood, .blocked)
        XCTAssertEqual(rig.mascot.accent, .blocked)
        XCTAssertTrue(rig.mascot.isGuardrailActive(at: at(1.0)))
        XCTAssertNil(rig.engine.activeConfirm, "a guardrail block is not a confirm: no card, the turn goes on")
        XCTAssertFalse(rig.engine.activeEffect.isCrimsonLock)

        rig.tick(at: at(2.6))
        XCTAssertEqual(rig.mascot.mood, .blocked, "holds about 1.8 s")
        rig.tick(at: at(2.85))
        XCTAssertEqual(rig.mascot.mood, .thinking, "then back to whatever the core is doing")
        XCTAssertNil(rig.mascot.guardrailUntil)
        XCTAssertEqual(rig.mascot.accent, .local)

        rig.send(status(.idle), at: at(3.2))
        rig.tick(at: at(4.0))
        XCTAssertEqual(rig.mascot.mood, .idle)
    }

    func testDeniedToolEventIsTheBlockTheDaemonSendsTodayAndTheShieldLineStaysRed() {
        var rig = makeRig()
        rig.send(status(.listening), at: t0)
        rig.send(status(.acting), at: at(0.3))
        rig.send(.toolEvent(ToolEvent(turnId: "t2", tool: "quit_app", args: ["app": .string("Finder")], status: "denied", ms: 0, detail: "blocked")), at: at(0.5))

        XCTAssertEqual(rig.mascot.mood, .blocked)
        XCTAssertEqual(rig.mascot.bubble?.tone, .blocked)
        XCTAssertFalse(rig.mascot.bubble?.text.hasPrefix("Couldn't finish") ?? true)

        // The model takes another 3 s, then the core speaks the shield line: the red face comes back with it.
        rig.send(status(.thinking), at: at(1.0))
        rig.tick(at: at(2.5))
        XCTAssertEqual(rig.mascot.mood, .thinking)
        let line = "Wait wait wait... my safety shield just lit up! Blocked that one to keep your Mac safe."
        rig.send(status(.speaking, say: line), at: at(3.5))
        XCTAssertEqual(rig.mascot.mood, .blocked)
        XCTAssertEqual(rig.mascot.bubble?.text, line)
        XCTAssertEqual(rig.mascot.bubble?.tone, .blocked)

        // Turn ends; the hold runs out on its own and Bip is himself again.
        rig.send(status(.idle), at: at(4.0))
        XCTAssertEqual(rig.mascot.mood, .blocked)
        rig.tick(at: at(5.4))
        XCTAssertEqual(rig.mascot.mood, .idle)
        XCTAssertFalse(rig.mascot.isSilentAckActive, "a blocked turn never plays the success nod")
    }

    func testTurnStatusDeniedTriggersOnceWhenNoStepSignalCame() {
        var rig = makeRig()
        rig.send(status(.listening), at: t0)
        rig.send(status(.speaking, say: "Nope, not doing that."), at: at(0.5))
        XCTAssertEqual(rig.mascot.mood, .speaking)
        rig.send(.latency(LatencyEvent(turnId: "t3", totalPostReleaseMs: 700, status: "denied")), at: at(1.0))
        XCTAssertEqual(rig.mascot.mood, .blocked)
        rig.send(status(.idle, turnStatus: "denied"), at: at(2.0))
        XCTAssertEqual(rig.mascot.guardrailUntil, at(3.8), "a repeat while the hold is up only extends it")
        rig.tick(at: at(3.9))
        XCTAssertEqual(rig.mascot.mood, .idle)

        // A turn that already went red does not flash again on its end-of-turn denied summary.
        var late = makeRig()
        late.send(status(.listening), at: t0)
        late.send(.toolEvent(ToolEvent(tool: "quit_app", status: "denied")), at: at(0.2))
        late.send(status(.thinking), at: at(0.4))
        late.tick(at: at(2.5))
        XCTAssertEqual(late.mascot.mood, .thinking)
        late.send(.latency(LatencyEvent(totalPostReleaseMs: 900, status: "denied")), at: at(2.6))
        XCTAssertEqual(late.mascot.mood, .thinking)
    }

    func testOrdinaryFailuresAndUnsupportedNeverTurnBipRed() {
        var rig = makeRig()
        rig.send(status(.listening), at: t0)
        rig.send(status(.acting), at: at(0.3))
        rig.send(.toolEvent(ToolEvent(tool: "click", status: "error", detail: "couldn't find Send")), at: at(1.4))
        XCTAssertNotEqual(rig.mascot.mood, .blocked)
        XCTAssertEqual(rig.mascot.bubble?.tone, .acting)
        XCTAssertEqual(rig.mascot.bubble?.text.hasPrefix("Couldn't finish"), true)
        rig.send(.toolEvent(ToolEvent(tool: "open_app", status: "unsupported")), at: at(1.6))
        rig.send(status(.speaking, say: "Hmm, I couldn't find that one."), at: at(1.8))
        XCTAssertNotEqual(rig.mascot.mood, .blocked)
        XCTAssertEqual(rig.mascot.bubble?.tone, .speaking)
        rig.tick(at: at(2.4))
        XCTAssertEqual(rig.mascot.mood, .speaking)
        rig.send(.latency(LatencyEvent(totalPostReleaseMs: 1500, status: "incomplete")), at: at(2.5))
        rig.send(status(.idle, turnStatus: "unsupported"), at: at(5.0))
        rig.tick(at: at(5.1))
        XCTAssertEqual(rig.mascot.mood, .idle)
        XCTAssertNil(rig.mascot.guardrailUntil)
        XCTAssertFalse(rig.mascot.turnHadGuardrail)
    }

    func testNextTurnStartsCleanAfterABlock() {
        var rig = makeRig()
        rig.send(.guardrail(GuardrailEvent()), at: t0)
        XCTAssertEqual(rig.mascot.mood, .blocked)
        rig.send(status(.listening), at: at(0.6))
        XCTAssertEqual(rig.mascot.mood, .listening, "\"Hey Bip\" cuts the hold short")
        XCTAssertFalse(rig.mascot.turnHadGuardrail)
        rig.send(status(.speaking, say: "Sure, opening Notes."), at: at(1.5))
        rig.tick(at: at(1.9))
        XCTAssertEqual(rig.mascot.mood, .speaking, "a later spoken line does not re-arm a finished block")
    }

    // MARK: Look and Reduce Motion

    private func blockedRun(reduceMotion: Bool) -> (maxShift: Double, maxLean: Double, red: Double, angry: Double, frown: Double) {
        var model = DotMotionModel(seed: 7)
        var time = 0.0
        _ = model.advance(to: time, input: DotMotionInput(mood: .idle, reduceMotion: reduceMotion))
        for _ in 0..<60 { // settle into idle for 1 s
            time += 1.0 / 60.0
            _ = model.advance(to: time, input: DotMotionInput(mood: .idle, reduceMotion: reduceMotion))
        }
        let idleLean = model.advance(to: time, input: DotMotionInput(mood: .idle, reduceMotion: reduceMotion)).lean
        var maxShift = 0.0
        var maxLean = 0.0
        var pose = model.advance(to: time, input: DotMotionInput(mood: .blocked, reduceMotion: reduceMotion))
        for _ in 0..<Int(1.8 * 60) {
            time += 1.0 / 60.0
            pose = model.advance(to: time, input: DotMotionInput(mood: .blocked, reduceMotion: reduceMotion))
            if time < 1.0 + DotMotionModel.blockedShakeDuration + 0.05 {
                maxShift = max(maxShift, abs(pose.shiftX))
                maxLean = max(maxLean, abs(pose.lean - idleLean))
            }
        }
        return (maxShift, maxLean, pose.red, pose.angry, pose.frown)
    }

    func testBlockedShakesOnceAndReduceMotionKeepsOnlyTheRedSternFace() {
        let full = blockedRun(reduceMotion: false)
        XCTAssertGreaterThan(full.maxShift, 1.5, "a visible head shake on entry")
        XCTAssertGreaterThan(full.red, 0.99)
        XCTAssertGreaterThan(full.angry, 0.99)
        XCTAssertGreaterThan(full.frown, 0.95)

        let calm = blockedRun(reduceMotion: true)
        XCTAssertLessThan(calm.maxShift, 0.05, "Reduce Motion: no shake")
        XCTAssertLessThan(calm.maxShift, full.maxShift * 0.05)
        XCTAssertGreaterThan(calm.red, 0.99, "Reduce Motion keeps the red tint")
        XCTAssertGreaterThan(calm.angry, 0.99)
        XCTAssertGreaterThan(calm.frown, 0.95)
    }
}
