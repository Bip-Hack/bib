import CoreGraphics
import Foundation

// MARK: - Mascot Vocabulary

/// The six live states every Bip mascot renderer must draw.
public enum MascotMood: String, Sendable, Equatable, CaseIterable {
    /// Cozy breathing presence in the corner.
    case idle
    /// Perked up on push-to-talk / "Hey Bip", reacting to the mic level.
    case listening
    /// Short micro-focus beat while the local model decides.
    case thinking
    /// Leaning toward the screen action, eyes locked on the glowing AI cursor.
    case acting
    /// Talking back in the Playful Best Friend voice.
    case speaking
    /// Crimson Lock Shield defense stance (prompt injection or confirmation gate).
    case blocked
}

/// Color family the mascot shares with the glowing cursor.
public enum MascotAccent: String, Sendable, Equatable, CaseIterable {
    /// Local offline cyan.
    case local
    /// Purple/gold cloud escalation halo.
    case cloud
    /// Crimson Lock Shield.
    case blocked
}

/// Normalized eye-tracking vector from the mascot toward a screen target.
/// `dx` grows to the right, `dy` grows downward (top-left overlay coordinates); magnitude is `0...1`.
public struct MascotLookVector: Sendable, Equatable {
    public let dx: Double
    public let dy: Double

    public static let neutral = MascotLookVector(dx: 0.0, dy: 0.0)

    public init(dx: Double, dy: Double) {
        guard dx.isFinite, dy.isFinite else {
            self.dx = 0.0
            self.dy = 0.0
            return
        }
        let length = (dx * dx + dy * dy).squareRoot()
        if length > 1.0 {
            self.dx = dx / length
            self.dy = dy / length
        } else {
            self.dx = dx
            self.dy = dy
        }
    }

    public var magnitude: Double {
        (dx * dx + dy * dy).squareRoot()
    }

    /// Direction from `origin` to `target`. Deflection grows linearly with distance and
    /// saturates at `fullDeflectionDistance` points, so far targets pin the eyes to the rim.
    public static func toward(
        _ target: PointPayload,
        from origin: PointPayload,
        fullDeflectionDistance: Double = 360.0
    ) -> MascotLookVector {
        guard target.isValid, origin.isValid else { return .neutral }
        let deltaX = target.x - origin.x
        let deltaY = target.y - origin.y
        let distance = (deltaX * deltaX + deltaY * deltaY).squareRoot()
        guard distance >= 1.0 else { return .neutral }
        let strength = min(1.0, distance / max(1.0, fullDeflectionDistance))
        return MascotLookVector(dx: deltaX / distance * strength, dy: deltaY / distance * strength)
    }

    public func scaled(by factor: Double) -> MascotLookVector {
        MascotLookVector(dx: dx * factor, dy: dy * factor)
    }
}

public enum MascotBubbleTone: String, Sendable, Equatable, CaseIterable {
    /// What Bip hears (live transcript).
    case hearing
    /// What Bip is doing right now (tool badge).
    case acting
    /// What Bip says back.
    case speaking
    /// Crimson defense line.
    case blocked
}

public struct MascotBubble: Sendable, Equatable {
    public let text: String
    public let tone: MascotBubbleTone
    /// Small proof line under the text: exact tool `ms` or the answer source (`Tavily Cache · 4 ms`).
    public let caption: String?
    public let shownAt: Date
    /// `nil` keeps the bubble up for as long as the mood that owns it lasts.
    public let expiresAt: Date?

    public init(text: String, tone: MascotBubbleTone, caption: String? = nil, shownAt: Date, expiresAt: Date?) {
        self.text = text
        self.tone = tone
        self.caption = caption
        self.shownAt = shownAt
        self.expiresAt = expiresAt
    }

    /// True only when `text` contains non-whitespace characters (guard against empty bubbles).
    public var hasVisibleText: Bool {
        !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }
}

// MARK: - Bottom-Right Dock Geometry

/// Space reserved by the menu bar and the Dock on the overlay screen.
public struct MascotSafeInsets: Sendable, Equatable {
    public let top: Double
    public let left: Double
    public let bottom: Double
    public let right: Double

    public static let zero = MascotSafeInsets(top: 0.0, left: 0.0, bottom: 0.0, right: 0.0)

    public init(top: Double, left: Double, bottom: Double, right: Double) {
        self.top = max(0.0, top)
        self.left = max(0.0, left)
        self.bottom = max(0.0, bottom)
        self.right = max(0.0, right)
    }

    /// Derives the insets from AppKit `NSScreen.frame` and `NSScreen.visibleFrame` (bottom-left origin).
    public static func fromAppKit(screenFrame: CGRect, visibleFrame: CGRect) -> MascotSafeInsets {
        MascotSafeInsets(
            top: Double(screenFrame.maxY - visibleFrame.maxY),
            left: Double(visibleFrame.minX - screenFrame.minX),
            bottom: Double(visibleFrame.minY - screenFrame.minY),
            right: Double(screenFrame.maxX - visibleFrame.maxX)
        )
    }
}

/// Pure layout of the floating corner panel: the mascot sits bottom-trailing, the bubble above it.
public struct MascotDockLayout: Sendable, Equatable {
    public let panelSize: CGSize
    public let mascotSize: Double
    public let margin: Double
    /// Inner padding around the mascot and speech bubble inside the panel so shadows and rings never clip.
    public let contentInset: Double
    /// Maximum width of the speech bubble inside the panel.
    public let bubbleMaxWidth: Double

    public init(
        panelSize: CGSize = CGSize(width: 340.0, height: 320.0),
        mascotSize: Double = 136.0,
        margin: Double = 16.0,
        contentInset: Double = 12.0,
        bubbleMaxWidth: Double = 264.0
    ) {
        self.panelSize = panelSize
        self.mascotSize = mascotSize
        self.margin = max(0.0, margin)
        self.contentInset = max(0.0, contentInset)
        self.bubbleMaxWidth = max(120.0, bubbleMaxWidth)
    }

    /// Bubble width capped to both `bubbleMaxWidth` and the panel's inner content width.
    public var effectiveBubbleMaxWidth: Double {
        let innerWidth = max(120.0, Double(panelSize.width) - contentInset * 2.0)
        return min(bubbleMaxWidth, innerWidth)
    }

    /// Panel rectangle in overlay-local top-left coordinates, pinned bottom-right inside the safe area.
    /// Guaranteed to stay strictly inside `[safeInsets.left, screen.width - safeInsets.right]` horizontally
    /// and `[safeInsets.top, screen.height - safeInsets.bottom]` vertically, never overflowing right or bottom.
    public func panelRect(in screen: ScreenGeometry, safeInsets: MascotSafeInsets = .zero) -> RectPayload {
        let screenW = max(0.0, screen.width)
        let screenH = max(0.0, screen.height)
        let visibleLeft = min(safeInsets.left, screenW)
        let visibleTop = min(safeInsets.top, screenH)
        let visibleRight = max(visibleLeft, screenW - safeInsets.right)
        let visibleBottom = max(visibleTop, screenH - safeInsets.bottom)
        let visibleWidth = visibleRight - visibleLeft
        let visibleHeight = visibleBottom - visibleTop

        let panelW = min(max(0.0, Double(panelSize.width)), visibleWidth)
        let panelH = min(max(0.0, Double(panelSize.height)), visibleHeight)
        let marginX = min(margin, max(0.0, visibleWidth - panelW))
        let marginY = min(margin, max(0.0, visibleHeight - panelH))

        let pinnedX = visibleRight - marginX - panelW
        let pinnedY = visibleBottom - marginY - panelH
        return RectPayload(
            x: min(max(visibleLeft, pinnedX), visibleRight - panelW),
            y: min(max(visibleTop, pinnedY), visibleBottom - panelH),
            w: panelW,
            h: panelH
        )
    }

    /// Center of the mascot's face in overlay-local top-left coordinates (origin of the eye-tracking vector).
    public func mascotCenter(in screen: ScreenGeometry, safeInsets: MascotSafeInsets = .zero) -> PointPayload {
        let rect = panelRect(in: screen, safeInsets: safeInsets)
        let insetX = min(contentInset, max(0.0, (rect.w - mascotSize) / 2.0))
        let insetY = min(contentInset, max(0.0, (rect.h - mascotSize) / 2.0))
        return PointPayload(
            x: rect.x + rect.w - insetX - mascotSize / 2.0,
            y: rect.y + rect.h - insetY - mascotSize / 2.0
        )
    }

    /// Converts an overlay-local top-left rectangle into an AppKit window frame (bottom-left origin).
    public static func appKitFrame(forLocal rect: RectPayload, screenFrame: CGRect) -> CGRect {
        CGRect(
            x: Double(screenFrame.minX) + rect.x,
            y: Double(screenFrame.maxY) - rect.y - rect.h,
            width: rect.w,
            height: rect.h
        )
    }

    /// Computes the AppKit window frame directly from `screenFrame` and `visibleFrame`, clamped strictly
    /// inside `visibleFrame` so neither the bubble nor the mascot can ever overflow `maxX` or `minY`.
    public func appKitFrame(screenFrame: CGRect, visibleFrame: CGRect) -> CGRect {
        let intersected = visibleFrame.intersection(screenFrame)
        let effectiveVisible = (intersected.isNull || intersected.isEmpty) ? screenFrame : intersected
        let screen = ScreenGeometry(size: screenFrame.size)
        let insets = MascotSafeInsets.fromAppKit(screenFrame: screenFrame, visibleFrame: effectiveVisible)
        let local = panelRect(in: screen, safeInsets: insets)
        return Self.appKitFrame(forLocal: local, screenFrame: screenFrame)
    }
}

/// Pure layout for the non-activating one-click Confirmation Card panel anchored cleanly right above
/// the bottom-right `MascotDockPanel`, strictly clamped inside `visibleFrame`.
public struct ConfirmActionLayout: Sendable, Equatable {
    public let panelSize: CGSize
    /// Vertical gap in points between the top of `MascotDockPanel` and the bottom of the confirmation card.
    public let spacingAboveDock: Double
    /// Trailing inset margin when clamping to `visibleFrame`.
    public let margin: Double

    public init(
        panelSize: CGSize = CGSize(width: 336.0, height: 172.0),
        spacingAboveDock: Double = 10.0,
        margin: Double = 16.0
    ) {
        self.panelSize = panelSize
        self.spacingAboveDock = max(0.0, spacingAboveDock)
        self.margin = max(0.0, margin)
    }

    /// Computes the AppKit window frame anchored cleanly right above `dockLayout` on the right edge,
    /// strictly clamped inside `visibleFrame` across all display sizes and Dock placements.
    public func appKitFrame(
        screenFrame: CGRect,
        visibleFrame: CGRect,
        dockLayout: MascotDockLayout = MascotDockLayout()
    ) -> CGRect {
        let intersected = visibleFrame.intersection(screenFrame)
        let effectiveVisible = (intersected.isNull || intersected.isEmpty) ? screenFrame : intersected
        let dockFrame = dockLayout.appKitFrame(screenFrame: screenFrame, visibleFrame: effectiveVisible)

        let width = min(max(0.0, Double(panelSize.width)), Double(effectiveVisible.width))
        let height = min(max(0.0, Double(panelSize.height)), Double(effectiveVisible.height))

        let preferredX = Double(dockFrame.maxX) - width
        let preferredY = Double(dockFrame.maxY) + spacingAboveDock

        let minX = Double(effectiveVisible.minX)
        let maxX = max(minX, Double(effectiveVisible.maxX) - width)
        let minY = Double(effectiveVisible.minY)
        let maxY = max(minY, Double(effectiveVisible.maxY) - height)

        let clampedX = min(max(preferredX, minX), maxX)
        let clampedY = min(max(preferredY, minY), maxY)
        return CGRect(x: clampedX, y: clampedY, width: width, height: height)
    }
}

/// Pure layout for the floating Spotlight/Raycast-style Command Bar panel centered near the upper third
/// of the active screen, strictly clamped inside `visibleFrame`.
public struct CommandBarLayout: Sendable, Equatable {
    public let panelSize: CGSize
    /// Fraction down from the top of `visibleFrame` where the bar's center sits (upper third ~0.28).
    public let topOffsetFraction: Double

    public init(
        panelSize: CGSize = CGSize(width: 560.0, height: 132.0),
        topOffsetFraction: Double = 0.27
    ) {
        self.panelSize = panelSize
        self.topOffsetFraction = min(max(topOffsetFraction, 0.05), 0.75)
    }

    public func appKitFrame(screenFrame: CGRect, visibleFrame: CGRect) -> CGRect {
        let intersected = visibleFrame.intersection(screenFrame)
        let effectiveVisible = (intersected.isNull || intersected.isEmpty) ? screenFrame : intersected

        let width = min(max(0.0, Double(panelSize.width)), Double(effectiveVisible.width))
        let height = min(max(0.0, Double(panelSize.height)), Double(effectiveVisible.height))

        let preferredX = Double(effectiveVisible.midX) - width / 2.0
        let preferredCenterY = Double(effectiveVisible.maxY) - Double(effectiveVisible.height) * topOffsetFraction
        let preferredY = preferredCenterY - height / 2.0

        let minX = Double(effectiveVisible.minX)
        let maxX = max(minX, Double(effectiveVisible.maxX) - width)
        let minY = Double(effectiveVisible.minY)
        let maxY = max(minY, Double(effectiveVisible.maxY) - height)

        return CGRect(
            x: min(max(preferredX, minX), maxX),
            y: min(max(preferredY, minY), maxY),
            width: width,
            height: height
        )
    }
}

// MARK: - Pure Deterministic Mascot Reducer

/// Maps the overlay's `ChoreographyEngine` state and the `ui.sock` event stream onto the corner mascot:
/// its mood, the speech bubble, the eye-tracking vector toward the glowing cursor and the timers that
/// keep sub-second states (a 150 ms local inference, a 20 ms tool call) on screen long enough to read.
///
/// Every method takes an explicit `Date`, so unit tests replay a whole turn instantly.
public struct MascotStateMachine: Sendable, Equatable {
    public struct Timing: Sendable, Equatable {
        public var listeningMinDwell: TimeInterval = 0.30
        public var thinkingMinDwell: TimeInterval = 0.45
        public var actingMinDwell: TimeInterval = 0.90
        public var speakingMinDwell: TimeInterval = 1.20
        public var speakingMaxDwell: TimeInterval = 4.50
        public var speakingSecondsPerCharacter: TimeInterval = 0.055
        public var hearingBubbleTTL: TimeInterval = 6.0
        public var actingBubbleTTL: TimeInterval = 3.5
        public var speakingBubbleTTL: TimeInterval = 7.0
        public var stickyBubbleGrace: TimeInterval = 1.6
        public var idlePointerLookStrength: Double = 0.65
        /// How long the pose started by `beginLocalListening` lasts when the core never answers.
        public var localListeningTimeout: TimeInterval = 4.0
        /// Duration of the G38 silent action-success micro-cue (strictly under 300 ms).
        public var silentAckDuration: TimeInterval = 0.24
        /// How long a guardrail block holds the red, stern `blocked` face before easing back.
        public var guardrailHold: TimeInterval = 1.8

        public init() {}
    }

    public static let maxBubbleCharacters = 160
    public static let maxPendingMoods = 3

    public var timing: Timing
    /// Center of the mascot in overlay-local coordinates. `nil` falls back to the default bottom-right dock.
    public var eyeOrigin: PointPayload?

    public private(set) var mood: MascotMood
    public private(set) var previousMood: MascotMood
    public private(set) var moodChangedAt: Date
    public private(set) var pendingMoods: [MascotMood]
    /// Eye-tracking vector toward the glowing AI cursor; `.neutral` while the cursor is off screen.
    public private(set) var look: MascotLookVector
    /// True while the glowing AI cursor (or the frozen Crimson Lock Shield) is on screen and being watched.
    public private(set) var isWatchingCursor: Bool
    public private(set) var bubble: MascotBubble?
    public private(set) var audioLevel: Double
    public private(set) var accent: MascotAccent
    /// Remaining share of the Crimson Lock countdown (`1 -> 0`), `nil` outside a lock.
    public private(set) var blockedFraction: Double?
    /// Deadline of the optimistic listening pose shown on `⌥B` before the core confirms it.
    public private(set) var localListeningUntil: Date?
    /// Start timestamp of an active G38 silent action-success micro-cue (`nil` when settled).
    public private(set) var silentAckStartedAt: Date?
    /// Instantaneous `0...1` envelope of the G38 silent micro-cue, settling to `0.0` in `< 0.30 s`.
    public private(set) var silentAckPulse: Double
    /// End of the red `blocked` hold started by a real guardrail block (`nil` when none is up).
    public private(set) var guardrailUntil: Date?
    /// True once this turn hit a guardrail; the shield line spoken later re-arms the red face.
    public private(set) var turnHadGuardrail: Bool

    private var speakingDwell: TimeInterval
    private var turnActionLabels: [String]
    private var lastAgentState: AgentState
    private var actingHadFailure: Bool
    private let badgeFormatter = BadgeTextFormatter()

    public init(eyeOrigin: PointPayload? = nil, timing: Timing = Timing(), now: Date = Date()) {
        self.timing = timing
        self.eyeOrigin = eyeOrigin
        self.mood = .idle
        self.previousMood = .idle
        self.moodChangedAt = now
        self.pendingMoods = []
        self.look = .neutral
        self.isWatchingCursor = false
        self.bubble = nil
        self.audioLevel = 0.0
        self.accent = .local
        self.blockedFraction = nil
        self.localListeningUntil = nil
        self.silentAckStartedAt = nil
        self.silentAckPulse = 0.0
        self.speakingDwell = timing.speakingMinDwell
        self.turnActionLabels = []
        self.lastAgentState = .idle
        self.actingHadFailure = false
        self.guardrailUntil = nil
        self.turnHadGuardrail = false
    }

    /// True while the guardrail hold keeps the mascot red and stern.
    public func isGuardrailActive(at now: Date) -> Bool {
        guardrailUntil.map { now < $0 } ?? false
    }

    /// The step-level signal of a real guardrail block: the `guardrail` event, or a `tool_event` the
    /// safety policy refused (`status: "denied"`). Ordinary failures (`error`, `unsupported`, "couldn't
    /// find") never count.
    public static func isGuardrailStep(_ event: IPCEvent) -> Bool {
        switch event {
        case let .guardrail(guardrail):
            return guardrail.blocked
        case let .toolEvent(toolEvent):
            return isDenied(toolEvent.status)
        default:
            return false
        }
    }

    /// The turn-level signal: a `status` or `latency` event whose turn outcome is `denied`.
    public static func isGuardrailTurnOutcome(_ event: IPCEvent) -> Bool {
        switch event {
        case let .status(status):
            return isDenied(status.turnStatus)
        case let .latency(latency):
            return isDenied(latency.status)
        default:
            return false
        }
    }

    private static func isDenied(_ status: String?) -> Bool {
        status?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() == "denied"
    }

    /// True while a queued mood is waiting out a dwell timer (callers may tick faster to stay crisp).
    public var hasPendingTransitions: Bool {
        !pendingMoods.isEmpty
    }

    /// True while the G38 silent action-success micro-cue (`< 300 ms`) is actively playing.
    public var isSilentAckActive: Bool {
        silentAckStartedAt != nil && silentAckPulse > 0.0
    }

    /// Evaluates the G38 silent micro-cue envelope (`0...1`) at `now`.
    /// Immediately `> 0` on the transition frame (`elapsed == 0`), peaks near 20% (~48 ms),
    /// and settles cleanly back to `0.0` strictly before `0.30 s` (default `0.24 s`).
    public func silentAckPulse(at now: Date) -> Double {
        guard let startedAt = silentAckStartedAt else { return 0.0 }
        let duration = min(max(timing.silentAckDuration, 0.05), 0.29)
        let elapsed = now.timeIntervalSince(startedAt)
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

    /// Where an idle mascot glances when the user moves their own mouse pointer (overlay-local coordinates).
    /// Returns `.neutral` whenever Bip is busy or already watching its glowing cursor.
    public func pointerLook(toward userPointer: PointPayload) -> MascotLookVector {
        guard mood == .idle, !isWatchingCursor, let origin = eyeOrigin else { return .neutral }
        return MascotLookVector.toward(userPointer, from: origin).scaled(by: timing.idlePointerLookStrength)
    }

    // MARK: Inputs

    /// Folds one `ui.sock` event in. Call right after `ChoreographyEngine.apply(_:now:)` with the updated engine.
    public mutating func apply(_ event: IPCEvent, engine: ChoreographyEngine, now: Date) {
        if case .status = event {
            localListeningUntil = nil // the core has spoken: its state is the truth from here on
        }
        if case let .status(status) = event, [.listening, .prefilling].contains(status.state) {
            turnHadGuardrail = false // a fresh turn
            guardrailUntil = nil
        }
        applyGuardrail(event, now: now)

        let completedSilently: Bool
        if case let .status(status) = event {
            let trimmedSay = status.say?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            completedSilently = (status.state == .idle || status.state == .wakeArmed)
                && lastAgentState == .acting
                && trimmedSay.isEmpty
                && !actingHadFailure
                && !engine.activeEffect.isCrimsonLock
                && engine.activeConfirm == nil
        } else {
            completedSilently = false
        }

        updateBubble(for: event, engine: engine, now: now)

        if completedSilently {
            // G38: silent action success -> zero text bubble and a snappy < 300 ms nod/blink micro-cue.
            turnActionLabels.removeAll()
            bubble = nil
            pendingMoods.removeAll()
            if mood != .idle {
                transition(to: .idle, now: now)
            }
            triggerSilentAck(now: now)
        } else {
            switch event {
            case let .status(status):
                switch status.state {
                case .listening, .prefilling, .thinking, .acting, .speaking, .confirm, .error:
                    clearSilentAck()
                case .idle, .wakeArmed:
                    break
                }
                if status.state == .acting || status.state == .listening || status.state == .prefilling || status.state == .thinking {
                    actingHadFailure = false
                }
            case .securityAlert, .confirmRequest, .toolEvent, .guardrail:
                clearSilentAck()
            case .transcript, .answerCard, .latency, .timerUpdate, .telemetrySnapshot, .alwaysListenState:
                break
            }
        }

        if case let .status(status) = event, (status.state == .idle || status.state == .wakeArmed) {
            actingHadFailure = false
            turnHadGuardrail = false // the hold itself still runs out on its own timer
        }

        reconcile(engine: engine, now: now)
        refreshSilentAck(now: now)
        lastAgentState = engine.agentState
    }

    /// `⌥B` / "Listen Now": shows the listening pose at once, before the core confirms it on `ui.sock`.
    /// The core's next `status` event takes over; without one the pose ends after `timing.localListeningTimeout`.
    /// Never overrides a busy or blocked mascot.
    public mutating func beginLocalListening(engine: ChoreographyEngine, now: Date) {
        localListeningUntil = now.addingTimeInterval(timing.localListeningTimeout)
        if effectiveRawMood(for: engine, now: now) == .listening {
            clearSilentAck()
            turnActionLabels.removeAll()
            showBubble("I'm listening…", tone: .hearing, ttl: nil, now: now)
        }
        reconcile(engine: engine, now: now)
    }

    /// Advances dwell timers, bubble expiry and the look vector. Call right after `ChoreographyEngine.tick(now:)`.
    public mutating func tick(engine: ChoreographyEngine, now: Date) {
        reconcile(engine: engine, now: now)
        expireBubble(engine: engine, now: now)
        refreshSilentAck(now: now)
        lastAgentState = engine.agentState
    }

    /// Starts or extends the guardrail hold. A repeat signal while the hold is up only extends it (the shake
    /// plays once); the turn-level `denied` starts one only when no step signal came first; the shield line
    /// spoken after a block re-arms it so the red face matches the words.
    private mutating func applyGuardrail(_ event: IPCEvent, now: Date) {
        let arm: Bool
        if Self.isGuardrailStep(event) {
            arm = true
        } else if Self.isGuardrailTurnOutcome(event) {
            arm = !turnHadGuardrail || isGuardrailActive(at: now)
        } else if case let .status(status) = event, status.state == .speaking, turnHadGuardrail,
                  !(status.say?.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ?? true) {
            arm = true
        } else {
            arm = false
        }
        guard arm else { return }
        turnHadGuardrail = true
        guardrailUntil = now.addingTimeInterval(timing.guardrailHold)
        clearSilentAck()
    }

    private mutating func triggerSilentAck(now: Date) {
        silentAckStartedAt = now
        silentAckPulse = silentAckPulse(at: now)
    }

    private mutating func clearSilentAck() {
        silentAckStartedAt = nil
        silentAckPulse = 0.0
    }

    private mutating func refreshSilentAck(now: Date) {
        guard let startedAt = silentAckStartedAt else {
            silentAckPulse = 0.0
            return
        }
        let duration = min(max(timing.silentAckDuration, 0.05), 0.29)
        if now.timeIntervalSince(startedAt) >= duration {
            clearSilentAck()
        } else {
            silentAckPulse = silentAckPulse(at: now)
        }
    }

    // MARK: Mood Mapping

    /// The mood the engine asks for right now, before dwell timers smooth it.
    public static func rawMood(for engine: ChoreographyEngine) -> MascotMood {
        if engine.activeEffect.isCrimsonLock {
            return .blocked
        }
        switch engine.agentState {
        case .idle, .wakeArmed, .error:
            return .idle
        case .listening, .prefilling:
            return .listening
        case .thinking:
            return .thinking
        case .acting:
            return .acting
        case .speaking:
            return .speaking
        case .confirm:
            return .blocked
        }
    }

    public func minimumDwell(for mood: MascotMood) -> TimeInterval {
        switch mood {
        case .idle, .blocked: return 0.0
        case .listening: return timing.listeningMinDwell
        case .thinking: return timing.thinkingMinDwell
        case .acting: return timing.actingMinDwell
        case .speaking: return speakingDwell
        }
    }

    /// How long the current mood must stay up before `next` may replace it. Speech holds for its
    /// estimated length only when nothing but idle follows; fresh work cuts in after the short minimum,
    /// so the mascot stays in sync with the glowing cursor.
    private func requiredDwell(before next: MascotMood) -> TimeInterval {
        if mood == .speaking, next != .idle {
            return min(speakingDwell, timing.speakingMinDwell)
        }
        return minimumDwell(for: mood)
    }

    /// The engine's mood, with the optimistic `⌥B` listening pose filling in while the engine is idle.
    private func effectiveRawMood(for engine: ChoreographyEngine, now: Date? = nil) -> MascotMood {
        if let until = guardrailUntil, now.map({ $0 < until }) ?? true {
            return .blocked
        }
        let raw = Self.rawMood(for: engine)
        return raw == .idle && localListeningUntil != nil ? .listening : raw
    }

    private mutating func reconcile(engine: ChoreographyEngine, now: Date) {
        if let deadline = localListeningUntil, now >= deadline {
            localListeningUntil = nil
        }
        if let until = guardrailUntil, now >= until {
            guardrailUntil = nil
        }
        let raw = effectiveRawMood(for: engine, now: now)

        if raw == .blocked || raw == .listening {
            // The defense stance and a fresh "Hey Bip" are never queued behind leftovers of the last turn.
            pendingMoods.removeAll()
            if mood != raw {
                transition(to: raw, now: now)
            }
        } else if mood == .blocked {
            // Leaving the defense stance is just as immediate as entering it.
            pendingMoods.removeAll()
            transition(to: raw, now: now)
        } else {
            if raw != (pendingMoods.last ?? mood) {
                if pendingMoods.last == .idle {
                    pendingMoods.removeLast() // a pass-through idle is not worth a beat
                }
                if raw != (pendingMoods.last ?? mood) {
                    pendingMoods.append(raw)
                }
                if pendingMoods.count > Self.maxPendingMoods {
                    pendingMoods.removeFirst(pendingMoods.count - Self.maxPendingMoods)
                }
            }
            while let next = pendingMoods.first,
                  now.timeIntervalSince(moodChangedAt) >= requiredDwell(before: next)
            {
                pendingMoods.removeFirst()
                transition(to: next, now: now)
            }
        }

        audioLevel = min(max(engine.audioRMS, 0.0), 1.0)

        if case let .crimsonLock(lock) = engine.activeEffect {
            blockedFraction = lock.remainingFraction(at: now)
        } else {
            blockedFraction = nil
        }

        if mood == .blocked {
            accent = .blocked
        } else if engine.cursorVisible, engine.cursorStyle == .geminiHalo {
            accent = .cloud
        } else {
            accent = .local
        }

        // The mascot literally watches its own glowing cursor (and the frozen Crimson Lock Shield).
        isWatchingCursor = engine.cursorVisible
        if engine.cursorVisible {
            let origin = eyeOrigin ?? MascotDockLayout().mascotCenter(in: engine.screen)
            look = MascotLookVector.toward(engine.cursorPosition, from: origin)
        } else {
            look = .neutral
        }
    }

    private mutating func transition(to next: MascotMood, now: Date) {
        guard next != mood else { return }
        previousMood = mood
        mood = next
        moodChangedAt = now
    }

    // MARK: Speech Bubble

    private mutating func updateBubble(for event: IPCEvent, engine: ChoreographyEngine, now: Date) {
        switch event {
        case let .status(status):
            applyStatusBubble(status, engine: engine, now: now)

        case let .transcript(transcript):
            let heard = transcript.text.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !heard.isEmpty else { return }
            showBubble(
                "“\(heard)”",
                tone: .hearing,
                ttl: transcript.isFinal ? timing.hearingBubbleTTL : nil,
                now: now
            )

        case let .toolEvent(toolEvent):
            let label = badgeFormatter.badge(for: toolEvent)
            let denied = Self.isDenied(toolEvent.status)
            let failed = denied || toolEvent.status.lowercased() == "error"
            if failed {
                actingHadFailure = true
            } else if turnActionLabels.last != label {
                turnActionLabels.append(label)
            }
            showBubble(
                denied ? "Blocked: \(label)" : (failed ? "Couldn't finish: \(label)" : label),
                tone: denied ? .blocked : .acting,
                caption: toolEvent.ms.flatMap { $0 > 0 ? "\($0) ms" : nil },
                ttl: timing.actingBubbleTTL,
                now: now
            )

        case let .securityAlert(alert):
            let line: String
            if alert.rule.lowercased().contains("injection") {
                line = "Nope. That's a prompt injection. Blocked it."
            } else if alert.blocked {
                line = "Blocked: \(alert.summary)"
            } else {
                line = "Heads up: \(alert.summary)"
            }
            showBubble(line, tone: .blocked, ttl: nil, now: now)

        case let .confirmRequest(confirm):
            // A confirm that follows a security block for the same turn keeps the defense line.
            if case let .crimsonLock(lock) = engine.activeEffect, lock.isSecurityBlock, bubble?.tone == .blocked {
                return
            }
            showBubble("Your call: \(Self.confirmQuestion(from: confirm.summary))", tone: .blocked, ttl: nil, now: now)

        case let .answerCard(card):
            let answer = card.text.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !answer.isEmpty else { return }
            showSpeech(answer, caption: badgeFormatter.answerSourceBadge(for: card), engine: engine, now: now)

        case .latency, .timerUpdate, .telemetrySnapshot, .alwaysListenState, .guardrail:
            break
        }
    }

    private mutating func applyStatusBubble(_ status: StatusEvent, engine: ChoreographyEngine, now: Date) {
        switch status.state {
        case .listening, .prefilling:
            turnActionLabels.removeAll()
            if bubble?.tone != .hearing {
                showBubble("I'm listening…", tone: .hearing, ttl: nil, now: now)
            }

        case .speaking:
            if let rawSay = status.say {
                let spoken = rawSay.trimmingCharacters(in: .whitespacesAndNewlines)
                if !spoken.isEmpty {
                    // Verbatim line from the core (additive `say` field).
                    showSpeech(spoken, engine: engine, now: now)
                } else {
                    // Explicit empty/whitespace `say`: never create or retain a non-blocked bubble.
                    if bubble?.tone != .blocked {
                        bubble = nil
                    }
                    speakingDwell = timing.speakingMinDwell
                }
            } else if bubble?.tone == .speaking {
                break // an answer card is already on screen; keep it and its dwell
            } else if bubble?.tone != .blocked, let summary = Self.turnSummary(for: turnActionLabels) {
                showSpeech(summary, engine: engine, now: now)
            } else {
                speakingDwell = timing.speakingMinDwell
            }

        case .idle, .wakeArmed, .thinking, .acting, .confirm, .error:
            if let rawSay = status.say, rawSay.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                if bubble?.tone != .blocked {
                    bubble = nil
                }
            }
        }
    }

    private mutating func showSpeech(
        _ text: String,
        caption: String? = nil,
        engine: ChoreographyEngine,
        now: Date
    ) {
        let clipped = Self.clip(text)
        guard !clipped.isEmpty else {
            if bubble?.tone != .blocked {
                bubble = nil
            }
            speakingDwell = timing.speakingMinDwell
            return
        }
        speakingDwell = min(
            timing.speakingMaxDwell,
            max(timing.speakingMinDwell, Double(clipped.count) * timing.speakingSecondsPerCharacter)
        )
        // Whatever Bip says during a lock or a guardrail hold is part of the defense stance: crimson border.
        if engine.activeEffect.isCrimsonLock {
            showBubble(clipped, tone: .blocked, caption: caption, ttl: nil, now: now)
        } else {
            showBubble(
                clipped,
                tone: .speaking,
                caption: caption,
                ttl: max(timing.speakingBubbleTTL, speakingDwell + 1.0),
                now: now
            )
            if isGuardrailActive(at: now), let shown = bubble {
                bubble = MascotBubble(
                    text: shown.text, tone: .blocked, caption: shown.caption,
                    shownAt: shown.shownAt, expiresAt: shown.expiresAt
                )
            }
        }
    }

    private mutating func showBubble(
        _ text: String,
        tone: MascotBubbleTone,
        caption: String? = nil,
        ttl: TimeInterval?,
        now: Date
    ) {
        let clipped = Self.clip(text)
        guard !clipped.isEmpty else {
            if bubble?.tone != .blocked {
                bubble = nil
            }
            return
        }
        bubble = MascotBubble(
            text: clipped,
            tone: tone,
            caption: caption,
            shownAt: now,
            expiresAt: ttl.map { now.addingTimeInterval($0) }
        )
    }

    private mutating func expireBubble(engine: ChoreographyEngine, now: Date) {
        guard let current = bubble else { return }
        if let expiresAt = current.expiresAt {
            if now >= expiresAt {
                bubble = nil
            }
            return
        }
        // A sticky bubble lives as long as the mood that owns it, then fades after a short grace.
        let raw = effectiveRawMood(for: engine, now: now)
        let ownerActive: Bool
        switch current.tone {
        case .blocked: ownerActive = raw == .blocked
        case .hearing: ownerActive = raw == .listening || raw == .thinking
        case .acting, .speaking: ownerActive = false
        }
        if !ownerActive {
            bubble = MascotBubble(
                text: current.text,
                tone: current.tone,
                caption: current.caption,
                shownAt: current.shownAt,
                expiresAt: now.addingTimeInterval(current.tone == .blocked ? 0.6 : timing.stickyBubbleGrace)
            )
        }
    }

    // MARK: Text Helpers

    /// One-line result summary used when the core does not send the spoken line itself.
    public static func turnSummary(for labels: [String]) -> String? {
        guard let last = labels.last else { return nil }
        if labels.count == 1 {
            return "Done · \(last)"
        }
        return "Done · \(labels.count) actions · \(last)"
    }

    public static func confirmQuestion(from summary: String) -> String {
        var text = summary.trimmingCharacters(in: .whitespacesAndNewlines)
        if text.lowercased().hasPrefix("confirm:") {
            text = String(text.dropFirst("confirm:".count)).trimmingCharacters(in: .whitespaces)
        }
        if text.isEmpty {
            return "go ahead?"
        }
        return text.hasSuffix("?") ? text : "\(text)?"
    }

    public static func clip(_ text: String, limit: Int = MascotStateMachine.maxBubbleCharacters) -> String {
        let flattened = text
            .split(whereSeparator: \.isNewline)
            .joined(separator: " ")
            .trimmingCharacters(in: .whitespaces)
        guard flattened.count > limit else { return flattened }
        let cut = flattened.index(flattened.startIndex, offsetBy: max(1, limit - 1))
        return flattened[..<cut].trimmingCharacters(in: .whitespaces) + "…"
    }
}
