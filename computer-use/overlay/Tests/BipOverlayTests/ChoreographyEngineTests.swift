import BipOverlayCore
import CoreGraphics
import Foundation
import XCTest

final class ChoreographyEngineTests: XCTestCase {
    private let screen = ScreenGeometry(size: CGSize(width: 1440, height: 900))
    private let t0 = Date(timeIntervalSince1970: 1_764_350_000)

    func testClickTypeScrollSnapAndSemanticBadgeTransitions() {
        var engine = ChoreographyEngine(screen: screen, now: t0)

        // 1. Non-rect tool -> semantic badge at Control Center anchor
        engine.apply(.toolEvent(ToolEvent(
            tool: "system_toggle",
            args: ["target": .string("dark_mode"), "state": .string("on")]
        )), now: t0)
        XCTAssertTrue(engine.cursorVisible)
        XCTAssertEqual(engine.cursorStyle, .cyanLocal)
        if case let .semanticBadge(_, anchor, zone, label, _) = engine.activeEffect {
            XCTAssertEqual(zone, .controlCenter)
            XCTAssertEqual(label, "Dark Mode ON")
            XCTAssertEqual(engine.cursorPosition, anchor)
        } else {
            XCTFail("Expected semanticBadge, got \(engine.activeEffect)")
        }

        // 2. arrange_window -> snapZone
        engine.apply(.toolEvent(ToolEvent(
            tool: "arrange_window",
            args: ["layout": .string("left_half"), "app": .string("VS Code")]
        )), now: t0.addingTimeInterval(1))
        if case let .snapZone(_, rect, layout, label) = engine.activeEffect {
            XCTAssertEqual(layout, "left_half")
            XCTAssertEqual(label, "Snap Left Half · VS Code")
            XCTAssertEqual(engine.cursorPosition, rect.center)
        } else {
            XCTFail("Expected snapZone")
        }

        // 3. click(ref) -> clickRipple + laser rect
        let clickRect = RectPayload(x: 400, y: 200, w: 100, h: 40)
        engine.apply(.toolEvent(ToolEvent(
            tool: "click",
            args: ["ref": .string("e14")],
            targetRect: clickRect,
            detail: "Send"
        )), now: t0.addingTimeInterval(2))
        if case let .clickRipple(_, rect, center, label) = engine.activeEffect {
            XCTAssertEqual(rect, clickRect)
            XCTAssertEqual(center, clickRect.center)
            XCTAssertEqual(label, "Clicking Send")
        } else {
            XCTFail("Expected clickRipple")
        }

        // 4. type_text(ref) -> typingFocus
        let typeRect = RectPayload(x: 500, y: 600, w: 300, h: 44)
        engine.apply(.toolEvent(ToolEvent(
            tool: "type_text",
            args: ["ref": .string("e19"), "text": .string("hello")],
            targetRect: typeRect
        )), now: t0.addingTimeInterval(3))
        if case let .typingFocus(_, rect, _, label) = engine.activeEffect {
            XCTAssertEqual(rect, typeRect)
            XCTAssertEqual(label, "Typing...")
        } else {
            XCTFail("Expected typingFocus")
        }

        // 5. scroll(direction) -> scrollStream
        for dir in ScrollDirection.allCases {
            engine.apply(.toolEvent(ToolEvent(
                tool: "scroll",
                args: ["direction": .string(dir.rawValue)]
            )), now: t0.addingTimeInterval(4))
            if case let .scrollStream(_, parsedDir, _, label) = engine.activeEffect {
                XCTAssertEqual(parsedDir, dir)
                XCTAssertTrue(label.contains(dir.arrowGlyph))
            } else {
                XCTFail("Expected scrollStream for \(dir)")
            }
        }
    }

    func testSecurityAlertAndConfirmRequestFreezeIntoCrimsonLockShieldWith15sCountdown() {
        var engine = ChoreographyEngine(screen: screen, now: t0)
        let target = RectPayload(x: 800, y: 620, w: 110, h: 36)

        engine.apply(.securityAlert(SecurityAlertEvent(
            turnId: "t_poison",
            rule: "ax_prompt_injection",
            summary: "Quarantined poisoned invoice instruction",
            blocked: true,
            targetRect: target,
            expiresMs: 15_000
        )), now: t0)

        XCTAssertTrue(engine.cursorFrozen)
        XCTAssertEqual(engine.cursorStyle, .crimsonShield)
        XCTAssertEqual(engine.agentState, .confirm)

        // Follow-up confirm_request for same turn keeps the Prompt Injection headline + target rect
        engine.apply(.confirmRequest(ConfirmRequestEvent(
            actionId: "act_1",
            turnId: "t_poison",
            risk: "DESTRUCTIVE",
            tool: "click",
            targetRect: target,
            summary: "Confirm: Click 'Send' in Slack",
            expiresMs: 15_000
        )), now: t0.addingTimeInterval(0.2))

        guard case let .crimsonLock(lock) = engine.activeEffect else {
            return XCTFail("Expected crimsonLock")
        }
        XCTAssertEqual(lock.bannerTitle, "BLOCKED — Prompt Injection")
        XCTAssertEqual(lock.summary, "Confirm: Click 'Send' in Slack")
        XCTAssertEqual(lock.targetRect, target)
        XCTAssertEqual(lock.remainingSeconds(at: t0.addingTimeInterval(5.2)), 10)
        XCTAssertEqual(lock.remainingFraction(at: t0.addingTimeInterval(7.7)), 0.5, accuracy: 0.02)

        // After 15s countdown expires, lock clears cleanly
        engine.tick(now: t0.addingTimeInterval(15.5))
        XCTAssertFalse(engine.cursorFrozen)
        XCTAssertEqual(engine.cursorStyle, .cyanLocal)
        XCTAssertEqual(engine.activeEffect, .none)
    }

    func testGeminiEscalationHaloClickAndDragInterpolationAndPIICounter() {
        var engine = ChoreographyEngine(screen: screen, now: t0)

        // Gemini click
        let rect = RectPayload(x: 600, y: 400, w: 80, h: 40)
        engine.apply(.toolEvent(ToolEvent(
            tool: "escalate",
            targetRect: rect,
            visualMode: .geminiClick,
            redactedPIIBoxes: 1
        )), now: t0)

        XCTAssertEqual(engine.cursorStyle, .geminiHalo)
        XCTAssertEqual(engine.totalPIIRedacted, 1)
        if case let .geminiClick(_, targetRect, _, boxes, badge) = engine.activeEffect {
            XCTAssertEqual(targetRect, rect)
            XCTAssertEqual(boxes, 1)
            XCTAssertEqual(badge, "1 PII box redacted locally -> Gemini 4")
        } else {
            XCTFail("Expected geminiClick")
        }

        // Gemini drag trail interpolation
        let from = PointPayload(x: 300, y: 500)
        let to = PointPayload(x: 900, y: 300)
        let tDrag = t0.addingTimeInterval(2.0)
        engine.apply(.toolEvent(ToolEvent(
            tool: "escalate",
            visualMode: .geminiDrag,
            dragFrom: from,
            dragTo: to,
            redactedPIIBoxes: 2
        )), now: tDrag)

        XCTAssertEqual(engine.cursorStyle, .geminiHalo)
        XCTAssertEqual(engine.totalPIIRedacted, 3)
        XCTAssertEqual(engine.cursorPosition, from)

        // Halfway through 1.15s drag duration
        engine.tick(now: tDrag.addingTimeInterval(0.575))
        XCTAssertEqual(engine.cursorPosition.x, 600.0, accuracy: 1.0)
        XCTAssertEqual(engine.cursorPosition.y, 400.0, accuracy: 1.0)

        // End of drag duration
        engine.tick(now: tDrag.addingTimeInterval(1.2))
        XCTAssertEqual(engine.cursorPosition.x, 900.0, accuracy: 0.5)
        XCTAssertEqual(engine.cursorPosition.y, 300.0, accuracy: 0.5)
    }

    func testLightsOutCurtainTimerCountdownOfflinePillAndAnswerCard() {
        var engine = ChoreographyEngine(screen: screen, now: t0)

        // Lights Out toggle
        XCTAssertFalse(engine.lightsOutEnabled)
        engine.toggleLightsOut()
        XCTAssertTrue(engine.lightsOutEnabled)
        engine.toggleLightsOut()
        XCTAssertFalse(engine.lightsOutEnabled)

        // Offline 0 B cloud pill state + latency
        engine.apply(.status(StatusEvent(state: .acting, offline: true, wakeWordEnabled: true, audioRMS: 0.4)), now: t0)
        engine.apply(.latency(LatencyEvent(model: "distil-qwen35-2b-q4", offline: true, totalPostReleaseMs: 318)), now: t0)
        XCTAssertTrue(engine.isOffline)
        XCTAssertEqual(engine.latestLatencyMs, 318)

        // Timer countdown
        engine.apply(.timerUpdate(TimerUpdateEvent(timerId: "tm_1", label: "Demo", remainingSec: 300, state: "running")), now: t0)
        XCTAssertEqual(engine.activeTimer?.formattedRemaining(at: t0), "5:00")
        XCTAssertEqual(engine.activeTimer?.formattedRemaining(at: t0.addingTimeInterval(65)), "3:55")

        engine.apply(.timerUpdate(TimerUpdateEvent(timerId: "tm_1", label: "Demo", remainingSec: 0, state: "cancelled")), now: t0.addingTimeInterval(70))
        XCTAssertNil(engine.activeTimer)

        // Answer card toast + TTL expiry
        engine.apply(.answerCard(AnswerCardEvent(
            source: "tavily_cache",
            text: "Flight LH 2033 on time.",
            cachedAgeSec: 8,
            citations: [AnswerCitation(title: "BER", url: "https://ber.de")],
            ms: 4
        )), now: t0)
        XCTAssertEqual(engine.answerCard?.sourceBadge, "Tavily Cache · 4 ms")

        engine.tick(now: t0.addingTimeInterval(10.0))
        XCTAssertNil(engine.answerCard)
    }

    func testCursorActionBadgeAutoDismissesInWakeArmedStateAfterShortTTL() {
        var engine = ChoreographyEngine(screen: screen, now: t0)
        engine.apply(.toolEvent(ToolEvent(
            tool: "open_app",
            args: ["app": .string("Photo Booth")],
            status: "ok",
            ms: 14
        )), now: t0)
        XCTAssertTrue(engine.cursorVisible)
        XCTAssertNotEqual(engine.activeEffect, .none)

        // Daemon transitions back to wake_armed (default production state)
        engine.apply(.status(StatusEvent(state: .wakeArmed, offline: false, wakeWordEnabled: true)), now: t0.addingTimeInterval(0.2))
        engine.tick(now: t0.addingTimeInterval(1.0))
        XCTAssertTrue(engine.cursorVisible)

        // After > 1.6s in wake_armed, stale badge and cursor disappear cleanly
        engine.tick(now: t0.addingTimeInterval(2.0))
        XCTAssertFalse(engine.cursorVisible)
        XCTAssertEqual(engine.activeEffect, .none)
    }

    func testActiveTimerIsExpiredAndChoreographyEngineAutoClearsStuckZeroTimer() {
        let running = ActiveTimerState(
            timerId: "tm_stuck",
            label: "Timer",
            initialRemainingSec: 5,
            state: "running",
            updatedAt: t0
        )
        XCTAssertFalse(running.isExpired(at: t0))
        XCTAssertFalse(running.isExpired(at: t0.addingTimeInterval(4.0)))
        XCTAssertEqual(running.remainingSeconds(at: t0.addingTimeInterval(5.0)), 0)
        XCTAssertEqual(running.formattedRemaining(at: t0.addingTimeInterval(5.0)), "0:00")
        // Still within the default 3.5 s grace period after hitting 0:00
        XCTAssertFalse(running.isExpired(at: t0.addingTimeInterval(5.0)))
        XCTAssertFalse(running.isExpired(at: t0.addingTimeInterval(8.4)))
        // Past 5.0 + 3.5 = 8.5 s -> expired even if daemon never sent completed
        XCTAssertTrue(running.isExpired(at: t0.addingTimeInterval(8.5)))
        XCTAssertTrue(running.isExpired(at: t0.addingTimeInterval(12.0)))
        // Custom grace period
        XCTAssertTrue(running.isExpired(at: t0.addingTimeInterval(6.0), gracePeriod: 1.0))

        let completed = ActiveTimerState(
            timerId: "tm_done",
            label: "Timer",
            initialRemainingSec: 0,
            state: "completed",
            updatedAt: t0
        )
        XCTAssertFalse(completed.isExpired(at: t0.addingTimeInterval(3.4)))
        XCTAssertTrue(completed.isExpired(at: t0.addingTimeInterval(3.6)))

        // ChoreographyEngine.tick(now:) automatically clears a stuck running Timer 0:00
        var engine = ChoreographyEngine(screen: screen, now: t0)
        engine.apply(.timerUpdate(TimerUpdateEvent(
            timerId: "tm_stuck",
            label: "Timer",
            remainingSec: 5,
            state: "running"
        )), now: t0)
        XCTAssertNotNil(engine.activeTimer)

        engine.tick(now: t0.addingTimeInterval(5.0))
        XCTAssertNotNil(engine.activeTimer)
        XCTAssertEqual(engine.activeTimer?.formattedRemaining(at: t0.addingTimeInterval(5.0)), "0:00")

        engine.tick(now: t0.addingTimeInterval(8.0))
        XCTAssertNotNil(engine.activeTimer)

        engine.tick(now: t0.addingTimeInterval(8.6))
        XCTAssertNil(engine.activeTimer, "stuck running Timer 0:00 must auto-clear after grace period")
    }
}
