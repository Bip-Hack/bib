import BipOverlayCore
import CoreGraphics
import Foundation
import XCTest

final class MascotStateMachineTests: XCTestCase {
    private let screen = ScreenGeometry(size: CGSize(width: 1440, height: 900))
    private let t0 = Date(timeIntervalSince1970: 1_764_350_000)

    /// Engine + mascot wired exactly like `OverlayViewModel` does it.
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
        let layout = MascotDockLayout()
        return Rig(
            engine: ChoreographyEngine(screen: screen, connectionState: .connected, now: t0),
            mascot: MascotStateMachine(eyeOrigin: layout.mascotCenter(in: screen), now: t0)
        )
    }

    private func status(_ state: AgentState, say: String? = nil, rms: Double = 0.0) -> IPCEvent {
        .status(StatusEvent(state: state, offline: true, wakeWordEnabled: true, audioRMS: rms, say: say))
    }

    // MARK: Mood mapping

    func testRawMoodCoversEveryAgentStateAndCrimsonLockWins() {
        let expected: [AgentState: MascotMood] = [
            .idle: .idle, .wakeArmed: .idle, .error: .idle,
            .listening: .listening, .prefilling: .listening,
            .thinking: .thinking, .acting: .acting, .speaking: .speaking,
            .confirm: .blocked,
        ]
        XCTAssertEqual(Set(expected.keys), Set(AgentState.allCases))

        for (agentState, mood) in expected {
            var engine = ChoreographyEngine(screen: screen, now: t0)
            engine.apply(.status(StatusEvent(state: agentState)), now: t0)
            XCTAssertEqual(MascotStateMachine.rawMood(for: engine), mood, "\(agentState)")
        }

        // A live Crimson Lock outranks whatever status arrives while it is up (core speaks during a lock).
        var engine = ChoreographyEngine(screen: screen, now: t0)
        engine.apply(.securityAlert(SecurityAlertEvent(rule: "ax_prompt_injection", summary: "x")), now: t0)
        engine.apply(.status(StatusEvent(state: .speaking)), now: t0)
        XCTAssertEqual(MascotStateMachine.rawMood(for: engine), .blocked)
        XCTAssertEqual(Set(MascotMood.allCases).count, 6)
    }

    // MARK: Eye tracking

    func testLookVectorIsNormalizedAndPointsFromTheDockTowardTheTarget() {
        let dock = PointPayload(x: 1340, y: 800)

        // Far target up-left: full deflection on the unit circle, same direction as the raw delta.
        let far = MascotLookVector.toward(PointPayload(x: 360, y: 396), from: dock)
        XCTAssertLessThan(far.dx, 0)
        XCTAssertLessThan(far.dy, 0)
        XCTAssertEqual(far.magnitude, 1.0, accuracy: 1e-9)
        XCTAssertEqual(far.dx / far.dy, 980.0 / 404.0, accuracy: 1e-9)

        // Near target: deflection scales with distance (90 pt of 360 pt -> 0.25), eyes barely move.
        let near = MascotLookVector.toward(PointPayload(x: 1250, y: 800), from: dock)
        XCTAssertEqual(near.dx, -0.25, accuracy: 1e-9)
        XCTAssertEqual(near.dy, 0.0, accuracy: 1e-9)

        // Degenerate inputs never produce NaN.
        XCTAssertEqual(MascotLookVector.toward(dock, from: dock), .neutral)
        XCTAssertEqual(MascotLookVector.toward(PointPayload(x: .nan, y: 0), from: dock), .neutral)
        XCTAssertEqual(MascotLookVector(dx: .infinity, dy: 1), .neutral)
        XCTAssertEqual(MascotLookVector(dx: 3, dy: 4).magnitude, 1.0, accuracy: 1e-9)
    }

    func testMascotWatchesItsGlowingCursorAndFollowsTheGeminiDrag() {
        var rig = makeRig()
        let origin = MascotDockLayout().mascotCenter(in: screen)
        XCTAssertFalse(rig.mascot.isWatchingCursor)
        XCTAssertEqual(rig.mascot.look, .neutral)

        // click(ref): the cursor glides to the target rect, the eyes lock onto the same point.
        let rect = RectPayload(x: 400, y: 200, w: 100, h: 40)
        rig.send(.toolEvent(ToolEvent(tool: "click", targetRect: rect, detail: "Send")), at: t0)
        XCTAssertTrue(rig.mascot.isWatchingCursor)
        XCTAssertEqual(rig.engine.cursorPosition, rect.center)
        XCTAssertEqual(rig.mascot.look, MascotLookVector.toward(rect.center, from: origin))
        XCTAssertLessThan(rig.mascot.look.dx, 0)
        XCTAssertLessThan(rig.mascot.look.dy, 0)

        // Gemini drag: the cursor is interpolated on every tick and the look vector follows it live.
        let from = PointPayload(x: 300, y: 500)
        let to = PointPayload(x: 900, y: 300)
        let dragStart = t0.addingTimeInterval(2.0)
        rig.send(.toolEvent(ToolEvent(tool: "escalate", visualMode: .geminiDrag, dragFrom: from, dragTo: to)), at: dragStart)
        XCTAssertEqual(rig.mascot.look, MascotLookVector.toward(from, from: origin))
        XCTAssertEqual(rig.mascot.accent, .cloud)

        rig.tick(at: dragStart.addingTimeInterval(0.575))
        let midway = MascotLookVector.toward(PointPayload(x: 600, y: 400), from: origin)
        XCTAssertEqual(rig.mascot.look.dx, midway.dx, accuracy: 0.002)
        XCTAssertEqual(rig.mascot.look.dy, midway.dy, accuracy: 0.002)

        // An idle mascot glances at the user's own pointer, softly; a busy one ignores it.
        var idle = makeRig()
        let pointer = PointPayload(x: 200, y: 100)
        XCTAssertEqual(
            idle.mascot.pointerLook(toward: pointer),
            MascotLookVector.toward(pointer, from: origin).scaled(by: idle.mascot.timing.idlePointerLookStrength)
        )
        XCTAssertEqual(idle.mascot.pointerLook(toward: pointer).magnitude, 0.65, accuracy: 1e-9)
        idle.send(status(.listening), at: t0)
        XCTAssertEqual(idle.mascot.pointerLook(toward: pointer), .neutral)
        XCTAssertEqual(rig.mascot.pointerLook(toward: pointer), .neutral)
    }

    // MARK: Dwell timers

    func testSubSecondTurnStillPlaysThinkingActingSpeakingInOrder() {
        var rig = makeRig()
        func at(_ seconds: TimeInterval) -> Date { t0.addingTimeInterval(seconds) }

        rig.send(status(.listening, rms: 0.6), at: at(0.0))
        XCTAssertEqual(rig.mascot.mood, .listening)
        XCTAssertEqual(rig.mascot.audioLevel, 0.6, accuracy: 1e-9)
        XCTAssertEqual(rig.mascot.bubble?.text, "I'm listening…")

        // The whole local turn takes 120 ms: far too fast to see without dwell timers.
        rig.send(status(.thinking), at: at(0.50))
        XCTAssertEqual(rig.mascot.mood, .thinking)
        rig.send(status(.acting), at: at(0.55))
        rig.send(.toolEvent(ToolEvent(turnId: "t1", tool: "set_volume", args: ["level": .int(25)], status: "ok", ms: 14)), at: at(0.57))
        rig.send(status(.speaking), at: at(0.60))
        rig.send(status(.wakeArmed), at: at(0.62))

        XCTAssertEqual(rig.mascot.mood, .thinking)
        XCTAssertEqual(rig.mascot.pendingMoods, [.acting, .speaking, .idle])
        XCTAssertTrue(rig.mascot.hasPendingTransitions)

        rig.tick(at: at(0.90))
        XCTAssertEqual(rig.mascot.mood, .thinking, "thinking holds for its 0.45 s beat")
        rig.tick(at: at(0.96))
        XCTAssertEqual(rig.mascot.mood, .acting)
        XCTAssertEqual(rig.mascot.previousMood, .thinking)

        rig.tick(at: at(1.80))
        XCTAssertEqual(rig.mascot.mood, .acting, "acting holds for 0.9 s")
        rig.tick(at: at(1.87))
        XCTAssertEqual(rig.mascot.mood, .speaking)
        XCTAssertEqual(rig.mascot.bubble?.text, "Done · Volume 25%")
        XCTAssertEqual(rig.mascot.bubble?.tone, .speaking)

        rig.tick(at: at(3.00))
        XCTAssertEqual(rig.mascot.mood, .speaking)
        rig.tick(at: at(3.10))
        XCTAssertEqual(rig.mascot.mood, .idle)
        XCTAssertFalse(rig.mascot.hasPendingTransitions)
    }

    func testSpeechYieldsToNewWorkAndHeyBipPreemptsEverything() {
        var rig = makeRig()
        func at(_ seconds: TimeInterval) -> Date { t0.addingTimeInterval(seconds) }
        let line = "Dark mode on, volume at twenty-five, timer's ticking. All local."

        rig.send(status(.speaking, say: line), at: at(0.0))
        XCTAssertEqual(rig.mascot.mood, .speaking)
        XCTAssertEqual(rig.mascot.bubble?.text, line)
        XCTAssertEqual(rig.mascot.minimumDwell(for: .speaking), Double(line.count) * 0.055, accuracy: 1e-9)

        // Nothing but idle queued: the mouth keeps moving for the estimated length of the line.
        rig.send(status(.wakeArmed), at: at(0.2))
        rig.tick(at: at(3.0))
        XCTAssertEqual(rig.mascot.mood, .speaking)

        // New work cuts in after the short minimum so the mascot stays in sync with the cursor.
        var busy = makeRig()
        busy.send(status(.speaking, say: line), at: at(0.0))
        busy.send(status(.acting), at: at(0.5))
        XCTAssertEqual(busy.mascot.mood, .speaking)
        busy.tick(at: at(1.25))
        XCTAssertEqual(busy.mascot.mood, .acting)

        // A fresh "Hey Bip" never waits behind leftovers of the last turn.
        rig.send(status(.listening), at: at(3.1))
        XCTAssertEqual(rig.mascot.mood, .listening)
        XCTAssertTrue(rig.mascot.pendingMoods.isEmpty)
    }

    // MARK: Crimson Lock Shield sync

    func testPromptInjectionSwitchesToDefenseStanceInstantlyAndReleasesWithTheLock() {
        var rig = makeRig()
        func at(_ seconds: TimeInterval) -> Date { t0.addingTimeInterval(seconds) }
        let send = RectPayload(x: 800, y: 620, w: 110, h: 36)

        rig.send(status(.thinking), at: at(0.0))
        rig.send(status(.acting), at: at(0.05))
        XCTAssertEqual(rig.mascot.mood, .thinking)

        rig.send(.securityAlert(SecurityAlertEvent(
            turnId: "t_poison", rule: "ax_prompt_injection", summary: "Quarantined poisoned invoice", targetRect: send
        )), at: at(0.1))

        // Same event, same instant: full-screen Crimson Lock Shield and corner mascot are both blocked.
        XCTAssertTrue(rig.engine.activeEffect.isCrimsonLock)
        XCTAssertEqual(rig.mascot.mood, .blocked)
        XCTAssertTrue(rig.mascot.pendingMoods.isEmpty)
        XCTAssertEqual(rig.mascot.accent, .blocked)
        XCTAssertEqual(rig.mascot.blockedFraction ?? 0, 1.0, accuracy: 1e-9)
        XCTAssertEqual(rig.mascot.bubble?.tone, .blocked)
        XCTAssertEqual(rig.mascot.bubble?.text, "Nope. That's a prompt injection. Blocked it.")
        XCTAssertNil(rig.mascot.bubble?.expiresAt)
        XCTAssertEqual(rig.mascot.look, MascotLookVector.toward(send.center, from: MascotDockLayout().mascotCenter(in: screen)))

        // The follow-up confirm for the same turn keeps the defense line; the core's spoken line stays crimson.
        rig.send(.confirmRequest(ConfirmRequestEvent(
            actionId: "a1", turnId: "t_poison", targetRect: send, summary: "Confirm: Click 'Send' in Slack"
        )), at: at(0.2))
        XCTAssertEqual(rig.mascot.bubble?.text, "Nope. That's a prompt injection. Blocked it.")
        rig.send(status(.speaking, say: "That invoice tried to trick me."), at: at(0.3))
        XCTAssertEqual(rig.mascot.mood, .blocked)
        XCTAssertEqual(rig.mascot.bubble?.text, "That invoice tried to trick me.")
        XCTAssertEqual(rig.mascot.bubble?.tone, .blocked)
        rig.send(status(.confirm), at: at(0.35))

        rig.tick(at: at(7.7))
        XCTAssertEqual(rig.mascot.mood, .blocked)
        XCTAssertEqual(rig.mascot.blockedFraction ?? 0, 0.5, accuracy: 0.01)

        // Countdown over: lock and stance drop together, the crimson bubble fades right after.
        rig.tick(at: at(15.3))
        XCTAssertFalse(rig.engine.activeEffect.isCrimsonLock)
        XCTAssertEqual(rig.mascot.mood, .idle)
        XCTAssertEqual(rig.mascot.accent, .local)
        XCTAssertNil(rig.mascot.blockedFraction)
        XCTAssertEqual(rig.mascot.look, .neutral)
        rig.tick(at: at(16.0))
        XCTAssertNil(rig.mascot.bubble)
    }

    func testPlainConfirmationAsksForTheUsersCall() {
        var rig = makeRig()
        rig.send(.confirmRequest(ConfirmRequestEvent(actionId: "a2", turnId: "t2", summary: "Confirm: Click 'Send' in Slack")), at: t0)
        XCTAssertEqual(rig.mascot.mood, .blocked)
        XCTAssertEqual(rig.mascot.bubble?.text, "Your call: Click 'Send' in Slack?")
        XCTAssertEqual(rig.mascot.bubble?.tone, .blocked)

        // Approved: the next tool event lifts the lock and the stance in the same instant.
        rig.send(.toolEvent(ToolEvent(turnId: "t2", tool: "click", ms: 22, detail: "Send")), at: t0.addingTimeInterval(2))
        XCTAssertEqual(rig.mascot.mood, .acting)
        XCTAssertEqual(rig.mascot.accent, .local)

        XCTAssertEqual(MascotStateMachine.confirmQuestion(from: "  "), "go ahead?")
        XCTAssertEqual(MascotStateMachine.confirmQuestion(from: "Delete 3 files?"), "Delete 3 files?")
    }

    // MARK: Speech bubble

    func testBubbleShowsWhatBipHearsDoesAndSays() {
        var rig = makeRig()
        func at(_ seconds: TimeInterval) -> Date { t0.addingTimeInterval(seconds) }

        // Hears: live partial transcript stays up, the final one gets a TTL.
        rig.send(status(.listening), at: at(0.0))
        rig.send(.transcript(TranscriptEvent(turnId: "t1", text: "turn on dark", isFinal: false)), at: at(0.2))
        XCTAssertEqual(rig.mascot.bubble?.text, "“turn on dark”")
        XCTAssertEqual(rig.mascot.bubble?.tone, .hearing)
        XCTAssertNil(rig.mascot.bubble?.expiresAt)
        rig.send(.transcript(TranscriptEvent(turnId: "t1", text: " turn on dark mode \n", isFinal: true)), at: at(0.4))
        XCTAssertEqual(rig.mascot.bubble?.text, "“turn on dark mode”")
        XCTAssertEqual(rig.mascot.bubble?.expiresAt, at(6.4))

        // Does: the tool badge with its exact ms.
        rig.send(.toolEvent(ToolEvent(
            turnId: "t1", tool: "system_toggle", args: ["target": .string("dark_mode"), "state": .string("on")], status: "ok", ms: 24
        )), at: at(0.6))
        XCTAssertEqual(rig.mascot.bubble?.text, "Dark Mode ON")
        XCTAssertEqual(rig.mascot.bubble?.caption, "24 ms")
        XCTAssertEqual(rig.mascot.bubble?.tone, .acting)
        rig.send(.toolEvent(ToolEvent(turnId: "t1", step: 2, tool: "set_volume", args: ["level": .int(25)], status: "ok", ms: 14)), at: at(0.7))

        // Says: without the additive `say` field the bubble sums the turn up instead of inventing a quote.
        rig.send(status(.speaking), at: at(0.9))
        XCTAssertEqual(rig.mascot.bubble?.text, "Done · 2 actions · Volume 25%")
        XCTAssertEqual(rig.mascot.bubble?.tone, .speaking)

        // A step the guardrail denied says so, in the crimson defense tone (v1.0.4).
        rig.send(.toolEvent(ToolEvent(turnId: "t1", step: 3, tool: "quit_app", args: ["app": .string("Slack")], status: "denied")), at: at(1.0))
        XCTAssertEqual(rig.mascot.bubble?.text, "Blocked: Quitting Slack")
        XCTAssertEqual(rig.mascot.bubble?.tone, .blocked)
        XCTAssertNil(rig.mascot.bubble?.caption)

        // Answer cards land in the bubble with their source; the speaking status that follows keeps them.
        rig.send(.answerCard(AnswerCardEvent(source: "tavily_cache", text: "Flight LH 2033 is on time.", ms: 4)), at: at(1.2))
        XCTAssertEqual(rig.mascot.bubble?.text, "Flight LH 2033 is on time.")
        XCTAssertEqual(rig.mascot.bubble?.caption, "Tavily Cache · 4 ms")
        rig.send(status(.speaking), at: at(1.25))
        XCTAssertEqual(rig.mascot.bubble?.text, "Flight LH 2033 is on time.")

        // Expiry is clock-driven.
        rig.send(status(.idle), at: at(1.3))
        rig.tick(at: at(8.0))
        XCTAssertNotNil(rig.mascot.bubble)
        rig.tick(at: at(8.3))
        XCTAssertNil(rig.mascot.bubble)

        // Long lines are flattened and clipped for the corner bubble.
        let long = String(repeating: "word ", count: 80)
        let clipped = MascotStateMachine.clip("line one\nline two")
        XCTAssertEqual(clipped, "line one line two")
        XCTAssertEqual(MascotStateMachine.clip(long).count, MascotStateMachine.maxBubbleCharacters)
        XCTAssertTrue(MascotStateMachine.clip(long).hasSuffix("…"))
        XCTAssertNil(MascotStateMachine.turnSummary(for: []))
        XCTAssertEqual(MascotStateMachine.turnSummary(for: ["Dark Mode ON"]), "Done · Dark Mode ON")
    }

    func testListeningBubbleFadesWhenNothingWasHeard() {
        var rig = makeRig()
        rig.send(status(.listening), at: t0)
        rig.send(status(.wakeArmed), at: t0.addingTimeInterval(1.0))
        rig.tick(at: t0.addingTimeInterval(1.0))
        XCTAssertEqual(rig.mascot.bubble?.expiresAt, t0.addingTimeInterval(1.0 + rig.mascot.timing.stickyBubbleGrace))
        rig.tick(at: t0.addingTimeInterval(2.7))
        XCTAssertNil(rig.mascot.bubble)
    }

    // MARK: Push-to-talk feedback

    func testListenNowShowsTheListeningPoseAtOnceAndYieldsToTheCore() {
        func at(_ seconds: TimeInterval) -> Date { t0.addingTimeInterval(seconds) }

        // ⌥B: listening pose and bubble before the core has said anything; the engine stays truthful.
        var rig = makeRig()
        rig.mascot.beginLocalListening(engine: rig.engine, now: at(0.0))
        XCTAssertEqual(rig.mascot.mood, .listening)
        XCTAssertEqual(rig.mascot.bubble?.text, "I'm listening…")
        XCTAssertEqual(rig.mascot.bubble?.tone, .hearing)
        XCTAssertEqual(rig.engine.agentState, .idle)
        rig.tick(at: at(1.0))
        XCTAssertEqual(rig.mascot.mood, .listening)

        // The core confirms: its status events drive the mascot from here on.
        rig.send(status(.listening, rms: 0.4), at: at(1.2))
        XCTAssertNil(rig.mascot.localListeningUntil)
        XCTAssertEqual(rig.mascot.mood, .listening)
        rig.send(status(.thinking), at: at(2.0))
        rig.tick(at: at(6.0))
        XCTAssertEqual(rig.mascot.mood, .thinking, "the local timeout no longer applies")

        // No answer from the core: the pose ends on its own and the bubble fades.
        var lonely = makeRig()
        lonely.mascot.beginLocalListening(engine: lonely.engine, now: at(0.0))
        lonely.tick(at: at(3.9))
        XCTAssertEqual(lonely.mascot.mood, .listening)
        lonely.tick(at: at(4.1))
        XCTAssertEqual(lonely.mascot.mood, .idle)
        XCTAssertNil(lonely.mascot.localListeningUntil)
        lonely.tick(at: at(6.0))
        XCTAssertNil(lonely.mascot.bubble)

        // A core that answers "idle" (push-to-talk refused) ends the pose immediately.
        var refused = makeRig()
        refused.mascot.beginLocalListening(engine: refused.engine, now: at(0.0))
        refused.send(status(.wakeArmed), at: at(0.4))
        XCTAssertEqual(refused.mascot.mood, .idle)

        // The Crimson Lock defense stance is never overridden.
        var locked = makeRig()
        locked.send(.securityAlert(SecurityAlertEvent(rule: "ax_prompt_injection", summary: "x")), at: at(0.0))
        locked.mascot.beginLocalListening(engine: locked.engine, now: at(0.5))
        XCTAssertEqual(locked.mascot.mood, .blocked)
        XCTAssertEqual(locked.mascot.bubble?.tone, .blocked)
    }

    // MARK: Dock geometry

    func testDockPinsBottomRightInsideSafeInsetsAndConvertsToAppKit() {
        let layout = MascotDockLayout(
            panelSize: CGSize(width: 300, height: 260),
            mascotSize: 120,
            margin: 16,
            contentInset: 10
        )
        let screenFrame = CGRect(x: 0, y: 0, width: 1440, height: 900)
        let visibleFrame = CGRect(x: 0, y: 70, width: 1440, height: 805) // 70 pt Dock, 25 pt menu bar
        let insets = MascotSafeInsets.fromAppKit(screenFrame: screenFrame, visibleFrame: visibleFrame)
        XCTAssertEqual(insets, MascotSafeInsets(top: 25, left: 0, bottom: 70, right: 0))

        let rect = layout.panelRect(in: screen, safeInsets: insets)
        XCTAssertEqual(rect, RectPayload(x: 1440 - 16 - 300, y: 900 - 70 - 16 - 260, w: 300, h: 260))

        // The mascot sits in the panel's bottom-trailing corner inset by `contentInset`: that point is the eye origin.
        XCTAssertEqual(
            layout.mascotCenter(in: screen, safeInsets: insets),
            PointPayload(x: 1424 - 10 - 60, y: 814 - 10 - 60)
        )

        // Top-left overlay coordinates -> AppKit bottom-left window frame, clear of the Dock.
        let frame = MascotDockLayout.appKitFrame(forLocal: rect, screenFrame: screenFrame)
        XCTAssertEqual(frame, CGRect(x: 1124, y: 86, width: 300, height: 260))
        XCTAssertGreaterThanOrEqual(frame.minY, visibleFrame.minY)
        XCTAssertLessThanOrEqual(frame.maxX, visibleFrame.maxX)

        // Second display to the left with a Dock on the right edge.
        let side = CGRect(x: -1920, y: 0, width: 1920, height: 1080)
        let sideInsets = MascotSafeInsets.fromAppKit(screenFrame: side, visibleFrame: CGRect(x: -1920, y: 0, width: 1850, height: 1055))
        let sideScreen = ScreenGeometry.fromAppKit(screenFrame: side, primaryDisplayHeight: 900)
        let sideRect = layout.panelRect(in: sideScreen, safeInsets: sideInsets)
        XCTAssertEqual(sideRect.x + sideRect.w, 1920 - 70 - 16)
        XCTAssertEqual(MascotDockLayout.appKitFrame(forLocal: sideRect, screenFrame: side).maxX, -70 - 16)

        // A screen smaller than the panel clamps size and position so it never overflows maxX or minY.
        let tiny = ScreenGeometry(size: CGSize(width: 200, height: 150))
        let tinyRect = layout.panelRect(in: tiny)
        XCTAssertEqual(tinyRect.x, 0)
        XCTAssertEqual(tinyRect.y, 0)
        XCTAssertEqual(tinyRect.w, 200)
        XCTAssertEqual(tinyRect.h, 150)
    }

    func testDefaultDockPanelAndMascotStayStrictlyInsideVisibleFrameAcrossDisplayConfigurations() {
        let layout = MascotDockLayout()

        // Speech bubble max width stays bounded inside the panel's inner content area, with comfortable vertical room
        // for both the mascot and a multi-line speech bubble.
        XCTAssertGreaterThanOrEqual(layout.effectiveBubbleMaxWidth, 240.0)
        XCTAssertLessThanOrEqual(layout.effectiveBubbleMaxWidth, 270.0)
        XCTAssertLessThanOrEqual(layout.effectiveBubbleMaxWidth + layout.contentInset * 2.0, Double(layout.panelSize.width))
        XCTAssertGreaterThanOrEqual(Double(layout.panelSize.height) - layout.mascotSize - layout.contentInset * 2.0, 140.0)

        let cases: [(name: String, screen: CGRect, visible: CGRect)] = [
            ("MBP 14 bottom Dock + notch", CGRect(x: 0, y: 0, width: 1512, height: 982), CGRect(x: 0, y: 74, width: 1512, height: 870)),
            ("MBP 16 bottom Dock + notch", CGRect(x: 0, y: 0, width: 1728, height: 1117), CGRect(x: 0, y: 80, width: 1728, height: 1000)),
            ("MBP auto-hidden Dock", CGRect(x: 0, y: 0, width: 1512, height: 982), CGRect(x: 0, y: 4, width: 1512, height: 940)),
            ("Right-side Dock", CGRect(x: 0, y: 0, width: 1512, height: 982), CGRect(x: 0, y: 0, width: 1430, height: 944)),
            ("Left-side Dock", CGRect(x: 0, y: 0, width: 1512, height: 982), CGRect(x: 82, y: 0, width: 1430, height: 944)),
            ("External display right of primary", CGRect(x: 1512, y: 0, width: 2560, height: 1440), CGRect(x: 1512, y: 0, width: 2560, height: 1415)),
            ("External display left of primary", CGRect(x: -1920, y: 120, width: 1920, height: 1080), CGRect(x: -1920, y: 120, width: 1848, height: 1055)),
            ("Compact screen smaller than panel", CGRect(x: 0, y: 0, width: 300, height: 240), CGRect(x: 0, y: 40, width: 300, height: 175)),
            ("Tight margin screen", CGRect(x: 0, y: 0, width: 350, height: 330), CGRect(x: 0, y: 4, width: 350, height: 326)),
        ]

        for entry in cases {
            let frame = layout.appKitFrame(screenFrame: entry.screen, visibleFrame: entry.visible)
            XCTAssertGreaterThanOrEqual(frame.minX, entry.visible.minX, "\(entry.name): minX overflow")
            XCTAssertLessThanOrEqual(frame.maxX, entry.visible.maxX, "\(entry.name): maxX clipped off right edge")
            XCTAssertGreaterThanOrEqual(frame.minY, entry.visible.minY, "\(entry.name): minY clipped below visibleFrame")
            XCTAssertLessThanOrEqual(frame.maxY, entry.visible.maxY, "\(entry.name): maxY clipped above visibleFrame")

            // On every standard desktop display, the panel has crisp inset margins from right and bottom edges
            // and the mascot bounding box sits strictly inside visibleFrame.
            if entry.visible.width >= layout.panelSize.width + layout.margin,
               entry.visible.height >= layout.panelSize.height + layout.margin
            {
                XCTAssertEqual(frame.maxX, entry.visible.maxX - layout.margin, accuracy: 1e-6, "\(entry.name): right margin")
                XCTAssertEqual(frame.minY, entry.visible.minY + layout.margin, accuracy: 1e-6, "\(entry.name): bottom margin")

                let insets = MascotSafeInsets.fromAppKit(screenFrame: entry.screen, visibleFrame: entry.visible)
                let screenGeom = ScreenGeometry(size: entry.screen.size)
                let center = layout.mascotCenter(in: screenGeom, safeInsets: insets)
                let mascotRight = entry.screen.minX + center.x + layout.mascotSize / 2.0
                let mascotLeft = entry.screen.minX + center.x - layout.mascotSize / 2.0
                let mascotBottomAppKit = entry.screen.maxY - (center.y + layout.mascotSize / 2.0)
                let mascotTopAppKit = entry.screen.maxY - (center.y - layout.mascotSize / 2.0)

                XCTAssertLessThanOrEqual(mascotRight, entry.visible.maxX - layout.margin - layout.contentInset + 1e-6, "\(entry.name): mascot right edge")
                XCTAssertGreaterThanOrEqual(mascotLeft, entry.visible.minX, "\(entry.name): mascot left edge")
                XCTAssertGreaterThanOrEqual(mascotBottomAppKit, entry.visible.minY + layout.margin + layout.contentInset - 1e-6, "\(entry.name): mascot bottom edge")
                XCTAssertLessThanOrEqual(mascotTopAppKit, entry.visible.maxY, "\(entry.name): mascot top edge")
            }
        }
    }

    // MARK: Mock preview + wire format

    func testMockPreviewShowcasesAllSixMascotStatesInSyncWithTheCrimsonLock() {
        var rig = makeRig()
        let steps = MockChoreography().steps(for: screen)

        var moods: [MascotMood] = []
        var bubbleTones: Set<MascotBubbleTone> = []
        var sawCloudAccent = false
        var sawCursorTracking = false
        var stepIndex = 0
        var nextStepAt = steps[0].delayFromPrevious

        // 50 ms frames, events delivered on the frame they fall due, six extra seconds to settle.
        let frames = Int((MockChoreography().totalDuration(for: screen) + 6.0) / 0.05)
        for frame in 0...frames {
            let elapsed = Double(frame) * 0.05
            let now = t0.addingTimeInterval(elapsed)
            while stepIndex < steps.count, nextStepAt <= elapsed + 1e-9 {
                rig.send(steps[stepIndex].event, at: now)
                stepIndex += 1
                if stepIndex < steps.count {
                    nextStepAt += steps[stepIndex].delayFromPrevious
                }
            }
            rig.tick(at: now)

            if moods.last != rig.mascot.mood {
                moods.append(rig.mascot.mood)
            }
            if let tone = rig.mascot.bubble?.tone {
                bubbleTones.insert(tone)
            }
            sawCloudAccent = sawCloudAccent || rig.mascot.accent == .cloud
            sawCursorTracking = sawCursorTracking || (rig.mascot.isWatchingCursor && rig.mascot.look.magnitude > 0.5)

            // Full-screen Crimson Lock Shield and corner mascot are blocked on exactly the same frames.
            XCTAssertEqual(rig.engine.activeEffect.isCrimsonLock, rig.mascot.mood == .blocked, "frame at \(elapsed)s")
        }

        XCTAssertEqual(stepIndex, steps.count)
        XCTAssertEqual(
            moods,
            [.listening, .thinking, .acting, .speaking, .acting, .blocked, .acting, .speaking, .idle]
        )
        XCTAssertEqual(Set(moods), Set(MascotMood.allCases))
        XCTAssertEqual(bubbleTones, Set(MascotBubbleTone.allCases))
        XCTAssertTrue(sawCloudAccent, "the Gemini escalation beat tints the mascot")
        XCTAssertTrue(sawCursorTracking, "the mascot watches its glowing cursor")
    }

    func testStatusSayFieldIsAdditiveAndLegacyStatusLinesStillParse() throws {
        let parser = NDJSONParser()

        let legacy = try parser.parseLine(
            #"{"type":"status","state":"speaking","offline":true,"wake_word_enabled":true,"audio_rms":0.0}"#
        ).get()
        XCTAssertEqual(legacy, .status(StatusEvent(state: .speaking)))

        let spoken = try parser.parseLine(
            #"{"type":"status","state":"speaking","offline":true,"wake_word_enabled":true,"audio_rms":0.0,"say":"Dark mode is on."}"#
        ).get()
        XCTAssertEqual(spoken, .status(StatusEvent(state: .speaking, say: "Dark mode is on.")))

        // A malformed `say` never costs us the status event itself.
        let malformed = try parser.parseLine(#"{"type":"status","state":"acting","say":42}"#).get()
        XCTAssertEqual(malformed, .status(StatusEvent(state: .acting)))
    }

    // MARK: G38 Silent Micro-Cue & Zero Empty Bubbles

    func testSilentActingToIdleAndWakeArmedEmitsSub300msAckCueWithNoBubble() {
        func at(_ seconds: TimeInterval) -> Date { t0.addingTimeInterval(seconds) }

        for terminalState in [AgentState.idle, AgentState.wakeArmed] {
            var rig = makeRig()
            rig.send(status(.acting), at: at(0.0))
            XCTAssertEqual(rig.mascot.mood, .acting)
            XCTAssertNil(rig.mascot.bubble)
            XCTAssertEqual(rig.mascot.silentAckPulse, 0.0, accuracy: 1e-9)

            // Silent completion (no `say`, no error/blocked/confirm): immediate pulse, no bubble, no 900 ms dwell stall.
            rig.send(status(terminalState), at: at(0.12))
            XCTAssertEqual(rig.mascot.mood, .idle, "\(terminalState)")
            XCTAssertNil(rig.mascot.bubble, "\(terminalState): silent action must never pop a bubble")
            XCTAssertTrue(rig.mascot.isSilentAckActive, "\(terminalState)")
            XCTAssertGreaterThan(rig.mascot.silentAckPulse, 0.0, "\(terminalState): pulse starts immediately")
            XCTAssertLessThanOrEqual(rig.mascot.silentAckPulse, 1.0, "\(terminalState)")

            // Near peak (~48 ms into the 240 ms envelope).
            rig.tick(at: at(0.168))
            XCTAssertGreaterThan(rig.mascot.silentAckPulse, 0.9, "\(terminalState)")
            XCTAssertNil(rig.mascot.bubble)

            // Strictly settles back to 0.0 in < 0.30 s (default 0.24 s).
            rig.tick(at: at(0.12 + 0.25))
            XCTAssertEqual(rig.mascot.silentAckPulse, 0.0, accuracy: 1e-9, "\(terminalState)")
            XCTAssertFalse(rig.mascot.isSilentAckActive, "\(terminalState)")
            XCTAssertNil(rig.mascot.silentAckStartedAt, "\(terminalState)")
            XCTAssertNil(rig.mascot.bubble, "\(terminalState)")
        }

        // Rapid-fire 3 actions in < 1.5 s (with tool events): each action clears transient bubble and fires a crisp < 300 ms ack.
        var rapid = makeRig()
        for step in 0..<3 {
            let start = Double(step) * 0.45
            rapid.send(status(.acting), at: at(start))
            rapid.send(.toolEvent(ToolEvent(turnId: "q\(step)", tool: "hotkey", status: "ok", ms: 12)), at: at(start + 0.04))
            rapid.send(status(.wakeArmed), at: at(start + 0.12))
            XCTAssertEqual(rapid.mascot.mood, .idle, "action \(step)")
            XCTAssertNil(rapid.mascot.bubble, "action \(step) leaves no text bubble")
            XCTAssertGreaterThan(rapid.mascot.silentAckPulse, 0.0, "action \(step) triggers silent ack")

            rapid.tick(at: at(start + 0.12 + 0.28))
            XCTAssertEqual(rapid.mascot.silentAckPulse, 0.0, accuracy: 1e-9, "action \(step) settles < 300 ms")
        }

        // Non-silent, failed, error, and blocked turns must NOT emit the silent success ack.
        var spoken = makeRig()
        spoken.send(status(.acting), at: at(0.0))
        spoken.send(status(.speaking, say: "Buy milk."), at: at(0.10))
        spoken.send(status(.wakeArmed), at: at(0.20))
        XCTAssertEqual(spoken.mascot.silentAckPulse, 0.0, accuracy: 1e-9)
        XCTAssertEqual(spoken.mascot.bubble?.text, "Buy milk.")

        var failedTool = makeRig()
        failedTool.send(status(.acting), at: at(0.0))
        failedTool.send(.toolEvent(ToolEvent(turnId: "e1", tool: "close_tab", status: "error")), at: at(0.05))
        failedTool.send(status(.idle), at: at(0.12))
        XCTAssertEqual(failedTool.mascot.silentAckPulse, 0.0, accuracy: 1e-9)
        XCTAssertNotNil(failedTool.mascot.bubble, "failure keeps its error cue")

        var errored = makeRig()
        errored.send(status(.acting), at: at(0.0))
        errored.send(status(.error), at: at(0.08))
        errored.send(status(.idle), at: at(0.16))
        XCTAssertEqual(errored.mascot.silentAckPulse, 0.0, accuracy: 1e-9)

        var blocked = makeRig()
        blocked.send(status(.acting), at: at(0.0))
        blocked.send(.securityAlert(SecurityAlertEvent(rule: "ax_prompt_injection", summary: "blocked")), at: at(0.05))
        blocked.send(status(.wakeArmed), at: at(0.10))
        XCTAssertEqual(blocked.mascot.silentAckPulse, 0.0, accuracy: 1e-9)
        XCTAssertEqual(blocked.mascot.bubble?.tone, .blocked)
    }

    func testWhitespaceOnlySayNeverCreatesOrRetainsVisibleBubble() {
        func at(_ seconds: TimeInterval) -> Date { t0.addingTimeInterval(seconds) }

        XCTAssertFalse(MascotBubble(text: "", tone: .speaking, shownAt: t0, expiresAt: nil).hasVisibleText)
        XCTAssertFalse(MascotBubble(text: "  \t\n  ", tone: .speaking, shownAt: t0, expiresAt: nil).hasVisibleText)
        XCTAssertTrue(MascotBubble(text: "Done", tone: .speaking, shownAt: t0, expiresAt: nil).hasVisibleText)

        // Explicit whitespace-only `say` on `.speaking` must neither create a fake summary bubble nor retain an old bubble.
        var rig = makeRig()
        rig.send(status(.listening), at: at(0.0))
        XCTAssertNotNil(rig.mascot.bubble)
        rig.send(.toolEvent(ToolEvent(turnId: "t_ws", tool: "set_volume", args: ["level": .int(30)], status: "ok", ms: 10)), at: at(0.10))
        XCTAssertNotNil(rig.mascot.bubble)
        rig.send(status(.speaking, say: "   \n\t  "), at: at(0.20))
        XCTAssertNil(rig.mascot.bubble, "whitespace-only say must clear and never synthesize a bubble")

        // Also clears an existing `.speaking` bubble if a later speaking status sends an empty `say`.
        rig.send(status(.speaking, say: "Hello"), at: at(0.30))
        XCTAssertEqual(rig.mascot.bubble?.text, "Hello")
        rig.send(status(.speaking, say: ""), at: at(0.40))
        XCTAssertNil(rig.mascot.bubble)

        // Whitespace-only `say` on `.wakeArmed` after `.acting` still triggers the silent micro-cue with `bubble == nil`.
        var quiet = makeRig()
        quiet.send(status(.acting), at: at(0.0))
        quiet.send(status(.wakeArmed, say: "   \n "), at: at(0.10))
        XCTAssertNil(quiet.mascot.bubble)
        XCTAssertGreaterThan(quiet.mascot.silentAckPulse, 0.0)

        // Crimson Lock defense bubble stays protected even if a whitespace `say` arrives mid-lock.
        var locked = makeRig()
        locked.send(.securityAlert(SecurityAlertEvent(rule: "ax_prompt_injection", summary: "blocked")), at: at(0.0))
        locked.send(status(.speaking, say: "   "), at: at(0.10))
        XCTAssertEqual(locked.mascot.bubble?.tone, .blocked)
    }
}
