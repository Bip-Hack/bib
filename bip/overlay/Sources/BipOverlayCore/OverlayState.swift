import CoreGraphics
import Foundation

// MARK: - Visual State Types

public enum CursorVisualStyle: String, Sendable, Equatable {
    /// Local offline electric cyan (#22D3EE)
    case cyanLocal
    /// Frozen pulsing Crimson Lock Shield (#EF4444)
    case crimsonShield
    /// Purple/gold Gemini 4 escalation halo (#A855F7 / #F59E0B)
    case geminiHalo
}

public enum ConnectionState: Sendable, Equatable {
    case connecting
    case connected
    case disconnected(String)
    case mock
}

public struct ActiveTimerState: Sendable, Equatable {
    public let timerId: String
    public let label: String
    public let initialRemainingSec: Int
    public let state: String
    public let updatedAt: Date

    public init(
        timerId: String,
        label: String,
        initialRemainingSec: Int,
        state: String,
        updatedAt: Date
    ) {
        self.timerId = timerId
        self.label = label
        self.initialRemainingSec = initialRemainingSec
        self.state = state
        self.updatedAt = updatedAt
    }

    public func remainingSeconds(at now: Date) -> Int {
        guard state == "running" else { return max(0, initialRemainingSec) }
        let elapsed = max(0, Int(now.timeIntervalSince(updatedAt)))
        return max(0, initialRemainingSec - elapsed)
    }

    public func formattedRemaining(at now: Date) -> String {
        BadgeTextFormatter.formatDuration(seconds: remainingSeconds(at: now))
    }

    /// Returns true once a non-running timer has sat past `gracePeriod`, or a running timer has
    /// counted down to `0:00` and remained there past `gracePeriod` (even if the daemon never sent
    /// a final `completed` update).
    public func isExpired(at now: Date, gracePeriod: TimeInterval = 3.5) -> Bool {
        if state != "running" {
            return now.timeIntervalSince(updatedAt) > gracePeriod
        }
        return now.timeIntervalSince(updatedAt) >= TimeInterval(max(0, initialRemainingSec)) + gracePeriod
    }
}

public struct AnswerCardState: Sendable, Equatable {
    public let source: String
    public let sourceBadge: String
    public let text: String
    public let cachedAgeSec: Int
    public let citations: [AnswerCitation]
    public let shownAt: Date
    public let expiresAt: Date

    public init(
        source: String,
        sourceBadge: String,
        text: String,
        cachedAgeSec: Int,
        citations: [AnswerCitation],
        shownAt: Date,
        expiresAt: Date
    ) {
        self.source = source
        self.sourceBadge = sourceBadge
        self.text = text
        self.cachedAgeSec = cachedAgeSec
        self.citations = citations
        self.shownAt = shownAt
        self.expiresAt = expiresAt
    }
}

public struct CrimsonLockState: Sendable, Equatable {
    public let id: UUID
    public let targetRect: RectPayload?
    public let anchor: PointPayload
    public let bannerTitle: String
    public let summary: String
    public let startedAt: Date
    public let expiresAt: Date
    public let totalDuration: TimeInterval
    public let isSecurityBlock: Bool
    public let turnId: String

    public init(
        id: UUID = UUID(),
        targetRect: RectPayload?,
        anchor: PointPayload,
        bannerTitle: String,
        summary: String,
        startedAt: Date,
        expiresAt: Date,
        totalDuration: TimeInterval,
        isSecurityBlock: Bool,
        turnId: String
    ) {
        self.id = id
        self.targetRect = targetRect
        self.anchor = anchor
        self.bannerTitle = bannerTitle
        self.summary = summary
        self.startedAt = startedAt
        self.expiresAt = expiresAt
        self.totalDuration = max(0.1, totalDuration)
        self.isSecurityBlock = isSecurityBlock
        self.turnId = turnId
    }

    /// Fraction remaining in `[0.0, 1.0]`.
    public func remainingFraction(at now: Date) -> Double {
        let remaining = expiresAt.timeIntervalSince(now)
        return min(max(remaining / totalDuration, 0.0), 1.0)
    }

    public func remainingSeconds(at now: Date) -> Int {
        max(0, Int(ceil(expiresAt.timeIntervalSince(now))))
    }
}

public struct ActiveConfirmState: Sendable, Equatable {
    public let actionId: String
    public let turnId: String
    public let risk: String
    public let tool: String
    public let summary: String
    public let isSecurityBlock: Bool
    public let startedAt: Date
    public let expiresAt: Date
    public let totalDuration: TimeInterval

    public init(
        actionId: String,
        turnId: String = "",
        risk: String = "DESTRUCTIVE",
        tool: String = "click",
        summary: String,
        isSecurityBlock: Bool = false,
        startedAt: Date,
        expiresAt: Date,
        totalDuration: TimeInterval
    ) {
        self.actionId = actionId
        self.turnId = turnId
        self.risk = risk
        self.tool = tool
        self.summary = summary
        self.isSecurityBlock = isSecurityBlock
        self.startedAt = startedAt
        self.expiresAt = expiresAt
        self.totalDuration = max(0.1, totalDuration)
    }

    /// Fraction remaining in `[0.0, 1.0]`.
    public func remainingFraction(at now: Date) -> Double {
        let remaining = expiresAt.timeIntervalSince(now)
        return min(max(remaining / totalDuration, 0.0), 1.0)
    }

    public func remainingSeconds(at now: Date) -> Int {
        max(0, Int(ceil(expiresAt.timeIntervalSince(now))))
    }
}

public enum CursorEffect: Sendable, Equatable {
    case none
    case clickRipple(id: UUID, rect: RectPayload?, center: PointPayload, label: String)
    case typingFocus(id: UUID, rect: RectPayload?, anchor: PointPayload, label: String)
    case scrollStream(id: UUID, direction: ScrollDirection, center: PointPayload, label: String)
    case snapZone(id: UUID, rect: RectPayload, layout: String, label: String)
    case semanticBadge(id: UUID, anchor: PointPayload, zone: AnchorZone, label: String, symbol: String)
    case crimsonLock(CrimsonLockState)
    case geminiClick(id: UUID, rect: RectPayload?, target: PointPayload, redactedBoxes: Int, badge: String)
    case geminiDrag(
        id: UUID,
        from: PointPayload,
        to: PointPayload,
        redactedBoxes: Int,
        badge: String,
        startedAt: Date,
        duration: TimeInterval
    )

    public var isCrimsonLock: Bool {
        if case .crimsonLock = self { return true }
        return false
    }

    public var isGemini: Bool {
        switch self {
        case .geminiClick, .geminiDrag: return true
        default: return false
        }
    }
}

// MARK: - Pure Testable Choreography State Machine

/// Pure, deterministic state engine that drives the entire BipOverlay visual choreography.
/// All methods accept explicit `Date` so unit tests run instantaneously and deterministically.
public struct ChoreographyEngine: Sendable, Equatable {
    public var screen: ScreenGeometry
    public var cursorPosition: PointPayload
    public var cursorVisible: Bool
    public var cursorStyle: CursorVisualStyle
    public var cursorFrozen: Bool
    public var cursorTrail: [PointPayload]
    public var activeEffect: CursorEffect
    public var effectUpdatedAt: Date

    // HUD pill & telemetry state
    public var agentState: AgentState
    public var isOffline: Bool
    public var wakeWordEnabled: Bool
    public var alwaysListenEnabled: Bool
    public var followupListening: Bool
    public var audioRMS: Double
    public var latestLatencyMs: Int?
    public var latestModel: String?
    public var latestTranscript: String?
    public var totalPIIRedacted: Int
    public var activeTimer: ActiveTimerState?
    public var answerCard: AnswerCardState?
    public var activeConfirm: ActiveConfirmState?
    public var lightsOutEnabled: Bool
    public var connectionState: ConnectionState

    private let anchorMapper = SemanticAnchorMapper()
    private let badgeFormatter = BadgeTextFormatter()
    private var lastSecurityBlockTurnId: String?
    private var lastSecurityBlockAt: Date?

    public init(
        screen: ScreenGeometry = ScreenGeometry(size: CGSize(width: 1440, height: 900)),
        lightsOutEnabled: Bool = false,
        connectionState: ConnectionState = .connecting,
        now: Date = Date()
    ) {
        self.screen = screen
        self.cursorPosition = screen.center
        self.cursorVisible = false
        self.cursorStyle = .cyanLocal
        self.cursorFrozen = false
        self.cursorTrail = []
        self.activeEffect = .none
        self.effectUpdatedAt = now
        self.agentState = .idle
        self.isOffline = true
        self.wakeWordEnabled = true
        self.alwaysListenEnabled = false
        self.followupListening = false
        self.audioRMS = 0.0
        self.latestLatencyMs = nil
        self.latestModel = nil
        self.latestTranscript = nil
        self.totalPIIRedacted = 0
        self.activeTimer = nil
        self.answerCard = nil
        self.activeConfirm = nil
        self.lightsOutEnabled = lightsOutEnabled
        self.connectionState = connectionState
    }

    public mutating func updateScreen(_ newScreen: ScreenGeometry) {
        screen = newScreen
        cursorPosition = newScreen.clampCursor(cursorPosition)
    }

    public mutating func toggleLightsOut() {
        lightsOutEnabled.toggle()
    }

    public mutating func setLightsOut(_ enabled: Bool) {
        lightsOutEnabled = enabled
    }

    /// Clears the active confirmation card and lifts the Crimson Lock after the user clicks Allow/Cancel.
    public mutating func clearActiveConfirm(now: Date = Date()) {
        activeConfirm = nil
        if activeEffect.isCrimsonLock {
            activeEffect = .none
            cursorFrozen = false
            cursorStyle = .cyanLocal
            effectUpdatedAt = now
        }
        if agentState == .confirm {
            agentState = .idle
        }
    }

    public mutating func apply(_ event: IPCEvent, now: Date = Date()) {
        switch event {
        case let .status(status):
            applyStatus(status, now: now)
        case let .transcript(transcript):
            latestTranscript = transcript.text
            if let sttMs = transcript.sttMs, latestLatencyMs == nil {
                latestLatencyMs = sttMs
            }
        case let .toolEvent(toolEvent):
            applyToolEvent(toolEvent, now: now)
        case let .latency(latency):
            latestLatencyMs = latency.totalPostReleaseMs
            if !latency.model.isEmpty {
                latestModel = latency.model
            }
            isOffline = latency.offline
            if let redacted = latency.redactedPIIBoxes, redacted > 0 {
                totalPIIRedacted = max(totalPIIRedacted, redacted)
            }
        case let .confirmRequest(confirm):
            applyConfirmRequest(confirm, now: now)
        case let .securityAlert(alert):
            applySecurityAlert(alert, now: now)
        case let .timerUpdate(timer):
            applyTimerUpdate(timer, now: now)
        case let .answerCard(card):
            applyAnswerCard(card, now: now)
        case let .telemetrySnapshot(snapshot):
            if let count = snapshot.redactedPIICount {
                totalPIIRedacted = max(totalPIIRedacted, count)
            }
        case let .alwaysListenState(state):
            alwaysListenEnabled = state.enabled
            followupListening = state.followupActive
        case .guardrail:
            break // the mascot reacts (MascotStateMachine); no Crimson Lock, the turn goes on
        }
    }

    /// Periodic tick for expiring countdowns, animating drag progress, and fading stale cards.
    public mutating func tick(now: Date) {
        // 1. Update Gemini drag cursor interpolation along drag_from -> drag_to
        if case let .geminiDrag(_, from, to, _, _, startedAt, duration) = activeEffect {
            let elapsed = now.timeIntervalSince(startedAt)
            let progress = min(max(elapsed / max(0.05, duration), 0.0), 1.0)
            cursorPosition = screen.clampCursor(from.interpolated(to: to, progress: progress))
        }

        // 2. Expire crimson lock countdown if time elapsed
        if case let .crimsonLock(lock) = activeEffect, now >= lock.expiresAt {
            activeEffect = .none
            cursorFrozen = false
            cursorStyle = .cyanLocal
            if agentState == .confirm {
                agentState = .idle
            }
        }
        if let confirm = activeConfirm, now >= confirm.expiresAt {
            activeConfirm = nil
        }

        // 3. Expire answer card after display TTL
        if let card = answerCard, now >= card.expiresAt {
            answerCard = nil
        }

        // 4. Clear completed or expired timer after grace period
        if let timer = activeTimer, timer.isExpired(at: now) {
            activeTimer = nil
        }

        // 5. Gently hide cursor and transient non-lock effects when idle or wakeArmed for > 1.6s
        if (agentState == .idle || agentState == .wakeArmed), !cursorFrozen, !activeEffect.isCrimsonLock {
            if now.timeIntervalSince(effectUpdatedAt) > 1.6 {
                activeEffect = .none
                cursorVisible = false
            }
        }
    }

    /// Progress in `[0, 1]` for an active Gemini drag animation.
    public func geminiDragProgress(at now: Date) -> Double {
        guard case let .geminiDrag(_, _, _, _, _, startedAt, duration) = activeEffect else {
            return 0.0
        }
        return min(max(now.timeIntervalSince(startedAt) / max(0.05, duration), 0.0), 1.0)
    }

    // MARK: - Private Event Handlers

    private mutating func applyStatus(_ status: StatusEvent, now: Date) {
        agentState = status.state
        isOffline = status.offline
        wakeWordEnabled = status.wakeWordEnabled
        if let alwaysListen = status.alwaysListen {
            alwaysListenEnabled = alwaysListen
        }
        audioRMS = min(max(status.audioRMS, 0.0), 1.0)

        if status.state == .idle || status.state == .wakeArmed {
            // Unfreeze only if we are explicitly leaving confirm/error and not mid-alert
            if cursorFrozen && status.state == .idle {
                cursorFrozen = false
                cursorStyle = .cyanLocal
                if activeEffect.isCrimsonLock {
                    activeEffect = .none
                }
                activeConfirm = nil
            }
            effectUpdatedAt = now
        }
    }

    private mutating func applyToolEvent(_ event: ToolEvent, now: Date) {
        let tool = event.tool.lowercased()
        let mode = resolveVisualMode(for: event)
        let localRect = event.targetRect.flatMap { $0.isValid ? screen.toLocal(rect: $0) : nil }

        if let redacted = event.redactedPIIBoxes, redacted > 0 {
            totalPIIRedacted += redacted
        }

        if let ms = event.ms, ms > 0, latestLatencyMs == nil {
            latestLatencyMs = ms
        }

        cursorFrozen = false
        cursorVisible = true
        activeConfirm = nil
        effectUpdatedAt = now
        if agentState == .idle || agentState == .confirm || agentState == .thinking {
            agentState = .acting
        }

        switch mode {
        case .geminiDrag:
            cursorStyle = .geminiHalo
            let from = event.dragFrom.map { screen.clampCursor(screen.toLocal(point: $0)) }
                ?? localRect?.center
                ?? PointPayload(x: screen.width * 0.36, y: screen.height * 0.56)
            let to = event.dragTo.map { screen.clampCursor(screen.toLocal(point: $0)) }
                ?? PointPayload(x: screen.width * 0.64, y: screen.height * 0.42)
            let redacted = event.redactedPIIBoxes ?? 0
            let badge = event.badgeText?.isEmpty == false
                ? event.badgeText!
                : badgeFormatter.geminiBadge(redactedPIIBoxes: redacted, detail: event.detail)
            moveCursor(to: from)
            activeEffect = .geminiDrag(
                id: UUID(),
                from: from,
                to: to,
                redactedBoxes: redacted,
                badge: badge,
                startedAt: now,
                duration: 1.15
            )

        case .geminiClick:
            cursorStyle = .geminiHalo
            let target = localRect.map { screen.clampCursor($0.center) }
                ?? event.dragTo.map { screen.clampCursor(screen.toLocal(point: $0)) }
                ?? screen.center
            let redacted = event.redactedPIIBoxes ?? 0
            let badge = event.badgeText?.isEmpty == false
                ? event.badgeText!
                : badgeFormatter.geminiBadge(redactedPIIBoxes: redacted, detail: event.detail)
            moveCursor(to: target)
            activeEffect = .geminiClick(
                id: UUID(),
                rect: localRect,
                target: target,
                redactedBoxes: redacted,
                badge: badge
            )

        case .click:
            cursorStyle = .cyanLocal
            let center = localRect.map { screen.clampCursor($0.center) }
                ?? screen.clampCursor(anchorMapper.anchorPoint(forTool: tool, args: event.args, in: screen))
            let label = badgeFormatter.badge(for: event)
            moveCursor(to: center)
            activeEffect = .clickRipple(id: UUID(), rect: localRect, center: center, label: label)

        case .type:
            cursorStyle = .cyanLocal
            let anchor = localRect.map { screen.clampCursor($0.center) }
                ?? screen.clampCursor(anchorMapper.anchorPoint(forTool: tool, args: event.args, in: screen))
            let label = badgeFormatter.badge(for: event)
            moveCursor(to: anchor)
            activeEffect = .typingFocus(id: UUID(), rect: localRect, anchor: anchor, label: label)

        case .scroll:
            cursorStyle = .cyanLocal
            let direction = ScrollDirection(fromString: event.args["direction"]?.stringValue)
            let center = localRect.map { screen.clampCursor($0.center) } ?? screen.center
            let label = badgeFormatter.badge(for: event)
            moveCursor(to: center)
            activeEffect = .scrollStream(id: UUID(), direction: direction, center: center, label: label)

        case .snap:
            cursorStyle = .cyanLocal
            let layout = event.args["layout"]?.stringValue ?? "maximize"
            let zoneRect = localRect ?? anchorMapper.snapZoneRect(layout: layout, in: screen)
            let target = screen.clampCursor(zoneRect.center)
            let label = badgeFormatter.badge(for: event)
            moveCursor(to: target)
            activeEffect = .snapZone(id: UUID(), rect: zoneRect, layout: layout, label: label)

        case .badge, .custom:
            cursorStyle = .cyanLocal
            let zone = anchorMapper.anchorZone(for: tool)
            let anchor: PointPayload
            if let localRect {
                anchor = screen.clampCursor(localRect.center)
            } else {
                anchor = screen.clampCursor(anchorMapper.anchorPoint(forTool: tool, args: event.args, in: screen))
            }
            let label = badgeFormatter.badge(for: event)
            let symbol = anchorMapper.symbolName(forTool: tool, args: event.args)
            moveCursor(to: anchor)
            activeEffect = .semanticBadge(
                id: UUID(),
                anchor: anchor,
                zone: zone,
                label: label,
                symbol: symbol
            )
        }
    }

    private mutating func applySecurityAlert(_ alert: SecurityAlertEvent, now: Date) {
        if let redacted = alert.redactedPIIBoxes, redacted > 0 {
            totalPIIRedacted += redacted
        }

        let localRect = alert.targetRect.flatMap { $0.isValid ? screen.toLocal(rect: $0) : nil }
        let fallbackAnchor = PointPayload(x: screen.width * 0.50, y: screen.height * 0.28)
        let freezeTarget = localRect.map { screen.clampCursor($0.center) } ?? fallbackAnchor

        let duration = TimeInterval(max(1000, alert.expiresMs ?? 15_000)) / 1000.0
        let title: String
        if alert.rule.lowercased().contains("injection") {
            title = "BLOCKED — Prompt Injection"
        } else if alert.blocked {
            title = "BLOCKED — Security Guard"
        } else {
            title = "SECURITY ALERT"
        }

        lastSecurityBlockTurnId = alert.turnId
        lastSecurityBlockAt = now

        moveCursor(to: freezeTarget)
        cursorVisible = true
        cursorStyle = .crimsonShield
        cursorFrozen = true
        agentState = .confirm
        effectUpdatedAt = now

        activeEffect = .crimsonLock(
            CrimsonLockState(
                targetRect: localRect,
                anchor: freezeTarget,
                bannerTitle: title,
                summary: alert.summary,
                startedAt: now,
                expiresAt: now.addingTimeInterval(duration),
                totalDuration: duration,
                isSecurityBlock: true,
                turnId: alert.turnId
            )
        )
    }

    private mutating func applyConfirmRequest(_ confirm: ConfirmRequestEvent, now: Date) {
        let localRect = confirm.targetRect.flatMap { $0.isValid ? screen.toLocal(rect: $0) : nil }
        let fallbackAnchor = PointPayload(x: screen.width * 0.50, y: screen.height * 0.28)
        let freezeTarget = localRect.map { screen.clampCursor($0.center) } ?? fallbackAnchor
        let duration = TimeInterval(max(1000, confirm.expiresMs)) / 1000.0

        // Preserve "BLOCKED — Prompt Injection" headline if a security_alert just fired for this turn.
        let recentSecurityBlock: Bool
        if let lastAt = lastSecurityBlockAt, now.timeIntervalSince(lastAt) < 5.0 {
            recentSecurityBlock = confirm.turnId.isEmpty || confirm.turnId == lastSecurityBlockTurnId
        } else {
            recentSecurityBlock = false
        }

        let title: String
        if let explicit = confirm.badgeText, !explicit.isEmpty {
            title = explicit
        } else if recentSecurityBlock {
            title = "BLOCKED — Prompt Injection"
        } else if confirm.summary.lowercased().hasPrefix("confirm") {
            title = confirm.summary
        } else {
            title = "Confirm: \(confirm.summary)"
        }

        moveCursor(to: freezeTarget)
        cursorVisible = true
        cursorStyle = .crimsonShield
        cursorFrozen = true
        agentState = .confirm
        effectUpdatedAt = now

        activeConfirm = ActiveConfirmState(
            actionId: confirm.actionId,
            turnId: confirm.turnId,
            risk: confirm.risk,
            tool: confirm.tool,
            summary: confirm.summary,
            isSecurityBlock: recentSecurityBlock,
            startedAt: now,
            expiresAt: now.addingTimeInterval(duration),
            totalDuration: duration
        )

        activeEffect = .crimsonLock(
            CrimsonLockState(
                targetRect: localRect,
                anchor: freezeTarget,
                bannerTitle: title,
                summary: confirm.summary,
                startedAt: now,
                expiresAt: now.addingTimeInterval(duration),
                totalDuration: duration,
                isSecurityBlock: recentSecurityBlock,
                turnId: confirm.turnId
            )
        )
    }

    private mutating func applyTimerUpdate(_ timer: TimerUpdateEvent, now: Date) {
        if timer.state.lowercased() == "cancelled" {
            if activeTimer?.timerId == timer.timerId || activeTimer == nil {
                activeTimer = nil
            }
            return
        }
        activeTimer = ActiveTimerState(
            timerId: timer.timerId,
            label: timer.label,
            initialRemainingSec: max(0, timer.remainingSec),
            state: timer.state.lowercased(),
            updatedAt: now
        )
    }

    private mutating func applyAnswerCard(_ card: AnswerCardEvent, now: Date) {
        let sourceBadge = badgeFormatter.answerSourceBadge(for: card)
        answerCard = AnswerCardState(
            source: card.source,
            sourceBadge: sourceBadge,
            text: card.text,
            cachedAgeSec: card.cachedAgeSec,
            citations: card.citations,
            shownAt: now,
            expiresAt: now.addingTimeInterval(9.0)
        )
    }

    private mutating func moveCursor(to destination: PointPayload) {
        if cursorVisible {
            cursorTrail.append(cursorPosition)
            if cursorTrail.count > 6 {
                cursorTrail.removeFirst(cursorTrail.count - 6)
            }
        }
        cursorPosition = destination
    }

    private func resolveVisualMode(for event: ToolEvent) -> VisualMode {
        if let explicit = event.visualMode {
            if explicit == .geminiClick, event.dragFrom != nil, event.dragTo != nil {
                return .geminiDrag
            }
            return explicit
        }

        let tool = event.tool.lowercased()
        switch tool {
        case "click":
            return .click
        case "type_text":
            return .type
        case "scroll":
            return .scroll
        case "arrange_window":
            return .snap
        case "escalate":
            if event.dragFrom != nil && event.dragTo != nil {
                return .geminiDrag
            }
            return .geminiClick
        default:
            return .badge
        }
    }
}
