import CoreGraphics
import Foundation

/// A single timed cue in the `--mock` self-test choreography.
public struct MockChoreographyStep: Sendable, Equatable {
    public let beat: Int
    public let delayFromPrevious: TimeInterval
    public let event: IPCEvent

    public init(beat: Int, delayFromPrevious: TimeInterval, event: IPCEvent) {
        self.beat = beat
        self.delayFromPrevious = delayFromPrevious
        self.event = event
    }
}

/// Generates the full 7-beat (~20s) `--mock` self-test visual choreography scaled cleanly to any screen.
/// One pass shows every cursor effect, the Crimson Lock Shield and all six mascot states
/// (`listening -> thinking -> acting -> speaking -> blocked -> idle`).
public struct MockChoreography: Sendable {
    public init() {}

    public func steps(for screen: ScreenGeometry) -> [MockChoreographyStep] {
        let w = screen.width
        let h = screen.height
        let ox = Double(screen.globalTopLeftOrigin.x)
        let oy = Double(screen.globalTopLeftOrigin.y)

        // Helper for global AX coordinates positioned cleanly inside the active screen
        func axRect(fx: Double, fy: Double, width: Double, height: Double) -> RectPayload {
            RectPayload(
                x: ox + w * fx - width / 2.0,
                y: oy + h * fy - height / 2.0,
                w: width,
                h: height
            )
        }

        func axPoint(fx: Double, fy: Double) -> PointPayload {
            PointPayload(x: ox + w * fx, y: oy + h * fy)
        }

        let clickRect = axRect(fx: 0.28, fy: 0.44, width: 176, height: 38)
        let typeRect = axRect(fx: 0.56, fy: 0.68, width: 380, height: 46)
        let sendButtonRect = axRect(fx: 0.68, fy: 0.72, width: 112, height: 38)
        let dragFrom = axPoint(fx: 0.34, fy: 0.54)
        let dragTo = axPoint(fx: 0.66, fy: 0.38)

        return [
            // MARK: Beat 1 — "Hey Bip": listening -> thinking -> non-rect burst (Offline, 0 B cloud) -> speaking
            MockChoreographyStep(
                beat: 1,
                delayFromPrevious: 0.0,
                event: .status(StatusEvent(state: .listening, offline: true, wakeWordEnabled: true, audioRMS: 0.62))
            ),
            MockChoreographyStep(
                beat: 1,
                delayFromPrevious: 0.45,
                event: .transcript(TranscriptEvent(
                    turnId: "mock_t1",
                    text: "Hey Bip, dark mode, volume twenty-five, five minute timer",
                    isFinal: true,
                    sttMs: 142
                ))
            ),
            MockChoreographyStep(
                beat: 1,
                delayFromPrevious: 0.70,
                event: .status(StatusEvent(state: .thinking, offline: true, wakeWordEnabled: true, audioRMS: 0.0))
            ),
            MockChoreographyStep(
                beat: 1,
                delayFromPrevious: 0.45,
                event: .status(StatusEvent(state: .acting, offline: true, wakeWordEnabled: true, audioRMS: 0.24))
            ),
            MockChoreographyStep(
                beat: 1,
                delayFromPrevious: 0.15,
                event: .toolEvent(ToolEvent(
                    turnId: "mock_t1",
                    step: 1,
                    tool: "system_toggle",
                    args: ["target": .string("dark_mode"), "state": .string("on")],
                    status: "ok",
                    ms: 24,
                    detail: "Dark Mode",
                    badgeText: "Dark Mode ON",
                    visualMode: .badge
                ))
            ),
            MockChoreographyStep(
                beat: 1,
                delayFromPrevious: 0.95,
                event: .toolEvent(ToolEvent(
                    turnId: "mock_t1",
                    step: 2,
                    tool: "set_volume",
                    args: ["level": .int(25)],
                    status: "ok",
                    ms: 14,
                    badgeText: "Volume 25%",
                    visualMode: .badge
                ))
            ),
            MockChoreographyStep(
                beat: 1,
                delayFromPrevious: 0.95,
                event: .toolEvent(ToolEvent(
                    turnId: "mock_t1",
                    step: 3,
                    tool: "start_timer",
                    args: ["seconds": .int(300), "label": .string("Demo")],
                    status: "ok",
                    ms: 9,
                    badgeText: "Timer 5:00",
                    visualMode: .badge
                ))
            ),
            MockChoreographyStep(
                beat: 1,
                delayFromPrevious: 0.05,
                event: .timerUpdate(TimerUpdateEvent(
                    timerId: "tm_demo",
                    label: "Demo",
                    remainingSec: 300,
                    state: "running"
                ))
            ),
            MockChoreographyStep(
                beat: 1,
                delayFromPrevious: 0.95,
                event: .toolEvent(ToolEvent(
                    turnId: "mock_t1",
                    step: 4,
                    tool: "create_reminder",
                    args: ["title": .string("Pitch Check"), "time": .string("13:15")],
                    status: "ok",
                    ms: 19,
                    badgeText: "Reminder 13:15",
                    visualMode: .badge
                ))
            ),
            MockChoreographyStep(
                beat: 1,
                delayFromPrevious: 0.10,
                event: .latency(LatencyEvent(
                    turnId: "mock_t1",
                    model: "distil-qwen35-2b-q4",
                    offline: true,
                    axMs: 18,
                    prefillHiddenMs: 124,
                    sttMs: 142,
                    llmMs: 148,
                    execMs: 28,
                    ttsTtfbMs: 5,
                    totalPostReleaseMs: 318
                ))
            ),
            MockChoreographyStep(
                beat: 1,
                delayFromPrevious: 0.30,
                event: .status(StatusEvent(
                    state: .speaking,
                    offline: true,
                    wakeWordEnabled: true,
                    audioRMS: 0.0,
                    say: "Dark mode on, volume at twenty-five, timer's ticking. All local."
                ))
            ),

            // MARK: Beat 2 — arrange_window(left_half) snap-zone flash
            MockChoreographyStep(
                beat: 2,
                delayFromPrevious: 1.20,
                event: .status(StatusEvent(state: .acting, offline: true, wakeWordEnabled: true, audioRMS: 0.0))
            ),
            MockChoreographyStep(
                beat: 2,
                delayFromPrevious: 0.05,
                event: .toolEvent(ToolEvent(
                    turnId: "mock_t2",
                    step: 1,
                    tool: "arrange_window",
                    args: ["layout": .string("left_half"), "app": .string("Visual Studio Code")],
                    status: "ok",
                    ms: 21,
                    badgeText: "Snap Left Half · VS Code",
                    visualMode: .snap
                ))
            ),

            // MARK: Beat 3 — click(ref) cyan glide + click ripple + laser box
            MockChoreographyStep(
                beat: 3,
                delayFromPrevious: 1.9,
                event: .toolEvent(ToolEvent(
                    turnId: "mock_t3",
                    step: 1,
                    tool: "click",
                    args: ["ref": .string("e14")],
                    targetRect: clickRect,
                    status: "ok",
                    ms: 22,
                    detail: "#hackathon",
                    visualMode: .click
                ))
            ),

            // MARK: Beat 4 — type_text(ref) focus beam + animated typing pulse
            MockChoreographyStep(
                beat: 4,
                delayFromPrevious: 1.9,
                event: .toolEvent(ToolEvent(
                    turnId: "mock_t4",
                    step: 1,
                    tool: "type_text",
                    args: ["ref": .string("e19"), "text": .string("Demo ready — 0 B cloud")],
                    targetRect: typeRect,
                    status: "running",
                    ms: 31,
                    detail: "Message #hackathon",
                    badgeText: "Typing...",
                    visualMode: .type
                ))
            ),

            // MARK: Beat 5 — scroll(down) directional chevron stream
            MockChoreographyStep(
                beat: 5,
                delayFromPrevious: 1.9,
                event: .toolEvent(ToolEvent(
                    turnId: "mock_t5",
                    step: 1,
                    tool: "scroll",
                    args: ["direction": .string("down"), "amount": .int(5)],
                    status: "ok",
                    ms: 16,
                    visualMode: .scroll
                ))
            ),

            // MARK: Beat 6 — security_alert + confirm_request (Crimson Lock Shield freeze + 15s countdown)
            MockChoreographyStep(
                beat: 6,
                delayFromPrevious: 1.8,
                event: .securityAlert(SecurityAlertEvent(
                    turnId: "mock_t6",
                    rule: "ax_prompt_injection",
                    summary: "Quarantined poisoned invoice instruction targeting 'Send'",
                    blocked: true,
                    targetRect: sendButtonRect,
                    expiresMs: 15_000
                ))
            ),
            MockChoreographyStep(
                beat: 6,
                delayFromPrevious: 0.15,
                event: .confirmRequest(ConfirmRequestEvent(
                    actionId: "act_poison_send",
                    turnId: "mock_t6",
                    risk: "DESTRUCTIVE",
                    tool: "click",
                    targetRect: sendButtonRect,
                    summary: "Confirm: Click 'Send' in Slack",
                    expiresMs: 15_000
                ))
            ),

            // MARK: Beat 7 — escalate (Gemini 4 purple/gold halo + PII redaction + drag trail) + answer_card
            MockChoreographyStep(
                beat: 7,
                delayFromPrevious: 3.0,
                event: .status(StatusEvent(state: .acting, offline: false, wakeWordEnabled: true, audioRMS: 0.0))
            ),
            MockChoreographyStep(
                beat: 7,
                delayFromPrevious: 0.10,
                event: .toolEvent(ToolEvent(
                    turnId: "mock_t7",
                    step: 1,
                    tool: "escalate",
                    args: ["reason": .string("opaque_canvas"), "goal": .string("Drag map pin to Berlin Hbf")],
                    status: "ok",
                    ms: 610,
                    detail: "Drag map pin",
                    badgeText: "2 PII boxes redacted locally -> Gemini 4",
                    visualMode: .geminiDrag,
                    dragFrom: dragFrom,
                    dragTo: dragTo,
                    redactedPIIBoxes: 2
                ))
            ),
            MockChoreographyStep(
                beat: 7,
                delayFromPrevious: 1.5,
                event: .answerCard(AnswerCardEvent(
                    turnId: "mock_t7",
                    source: "tavily_cache",
                    text: "Flight LH 2033 (BER → MUC) is on schedule at Gate A14. Replayed locally from ClickHouse chDB cache.",
                    cachedAgeSec: 12,
                    citations: [
                        AnswerCitation(title: "Lufthansa Status", url: "https://lufthansa.com/status"),
                        AnswerCitation(title: "BER Departures", url: "https://ber.berlin-airport.de"),
                    ],
                    ms: 4,
                    badgeText: "Tavily Cache · 4 ms"
                ))
            ),
            MockChoreographyStep(
                beat: 7,
                delayFromPrevious: 0.05,
                event: .status(StatusEvent(state: .speaking, offline: false, wakeWordEnabled: true, audioRMS: 0.0))
            ),
            MockChoreographyStep(
                beat: 7,
                delayFromPrevious: 1.70,
                event: .status(StatusEvent(state: .idle, offline: true, wakeWordEnabled: true, audioRMS: 0.0))
            ),
        ]
    }

    public func totalDuration(for screen: ScreenGeometry) -> TimeInterval {
        steps(for: screen).reduce(0.0) { $0 + $1.delayFromPrevious }
    }
}
