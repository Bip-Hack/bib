import CoreGraphics
import Foundation

// MARK: - Shared Renderer-Agnostic Mascot Behavior Vocabulary

/// High-level desktop pet behavior driven by `MascotBehaviorEngine` and passed to every mascot renderer
/// through `MascotRenderContext`.
///
/// Renderers own their own body animations for every case (the host never draws extra glyphs, hats,
/// caps, or floating particles around the character).
public enum MascotBehavior: String, Sendable, Equatable, Hashable, CaseIterable {
    case none
    case walking
    case lookingAround
    case celebrating
    case yawning
    case dozing
    case dragged
    case landing
    case spinning
}

// MARK: - Pure Living Desktop Pet State Machine

/// Pure Swift 6 `Sendable` state machine driving Bip's autonomous idle life cycle (walking along the
/// bottom safe margin, looking around, celebrating, yawning, dozing), user mouse-drag physics,
/// landing bounce, double-click spin, and zero-lag snap-to-attention on any active agent mood.
public struct MascotBehaviorEngine: Sendable, Equatable {
    public struct Config: Sendable, Equatable {
        /// Seconds of uninterrupted idle before Bip starts wandering along the bottom edge.
        public var wanderStartIdleSec: TimeInterval = 11.0
        /// Seconds of uninterrupted idle before Bip yawns and dozes off.
        public var dozeStartIdleSec: TimeInterval = 35.0
        /// Horizontal strolling speed in points per second.
        public var wanderSpeedPtPerSec: Double = 75.0
        /// Vertical glide speed back toward the bottom safe margin when strolling after a high drop.
        public var verticalSettlePtPerSec: Double = 65.0
        /// Minimum clearance kept between the dock panel and all edges of `visibleFrame`.
        public var safeInset: CGFloat = 12.0
        /// Duration of a curious look-around pause between strolls.
        public var lookAroundDuration: TimeInterval = 2.5
        /// Duration of a playful celebratory beat between strolls.
        public var celebratingDuration: TimeInterval = 1.6
        /// Duration of the sleepy yawn transition before entering `.dozing`.
        public var yawnDuration: TimeInterval = 2.0
        /// Duration of the springy landing settle right after a drag drop.
        public var landingDuration: TimeInterval = 0.48
        /// Duration of the joyful double-click spin.
        public var spinDuration: TimeInterval = 0.60
        /// Maximum duration of a single walk leg before taking a look-around pause.
        public var maxWalkLegDuration: TimeInterval = 8.0
        /// Maximum `dt` integrated per `tick` call so wake-from-sleep never teleports the mascot.
        public var maxTickDelta: TimeInterval = 1.0
        /// Maximum velocity component magnitude reported in `velocity` (pt/s).
        public var maxVelocityPtPerSec: Double = 2400.0

        public init() {}
    }

    /// Playful drag captions shown via the existing `MascotBubbleView` while `.dragged`.
    public static let dragCaptions: [String] = [
        "Whoa, easy!",
        "Weee!",
        "Put me down, haha!",
    ]

    public var config: Config

    /// When false, autonomous idle wandering/yawning/dozing is disabled and any active autonomous
    /// idle behavior immediately returns to `.none`. Drag, landing, and double-click spin still work.
    public var wanderingEnabled: Bool {
        didSet {
            if !wanderingEnabled {
                cancelAutonomousIdleBehaviorIfNeeded()
            }
        }
    }

    /// Current high-level pet behavior (starts `.none`).
    public private(set) var behavior: MascotBehavior
    /// Seconds elapsed since the current `behavior` began.
    public private(set) var behaviorAge: TimeInterval
    /// Smoothed horizontal facing in `-1.0 ... +1.0` (`-1` left, `0` neutral, `+1` right).
    public private(set) var facing: Double
    /// Mascot window velocity in pt/s (`dx` right, `dy` down — matching SwiftUI/CoreGraphics coords).
    public private(set) var velocity: CGVector
    /// Dock panel origin in AppKit bottom-left screen coordinates, always clamped inside `visibleFrame`.
    public private(set) var panelOrigin: CGPoint
    /// Active drag caption while `.dragged`, `nil` otherwise.
    public private(set) var dragCaption: String?
    /// Continuous uninterrupted idle duration (resets immediately on active mood, drag, or spin).
    public private(set) var idleDuration: TimeInterval
    /// Current horizontal walk target in AppKit screen X coordinates while `.walking`.
    public private(set) var wanderTargetX: CGFloat?

    public var isDragging: Bool {
        behavior == .dragged
    }

    /// True while motion or active transitions benefit from a 60 fps display tick.
    public var needsHighFrameRate: Bool {
        switch behavior {
        case .walking, .lookingAround, .celebrating, .yawning, .dragged, .landing, .spinning:
            return true
        case .none, .dozing:
            return abs(facing - targetFacing) > 0.01
                || abs(velocity.dx) > 0.5
                || abs(velocity.dy) > 0.5
        }
    }

    // Internal simulation state (value-type, deterministic, Equatable)
    private var lastTickTime: TimeInterval?
    private var targetFacing: Double
    private var dragAnchorScreenPoint: CGPoint
    private var dragAnchorPanelOrigin: CGPoint
    private var dragCaptionCursor: Int
    private var walkLegsCompleted: Int
    private var lastWalkDirection: Double
    private var rngState: UInt64

    public init(
        initialOrigin: CGPoint = .zero,
        wanderingEnabled: Bool = true,
        config: Config = Config(),
        seed: UInt64 = 0xB19_2026_1128
    ) {
        self.config = config
        self.wanderingEnabled = wanderingEnabled
        self.behavior = .none
        self.behaviorAge = 0.0
        self.facing = 0.0
        self.velocity = .zero
        self.panelOrigin = initialOrigin
        self.dragCaption = nil
        self.idleDuration = 0.0
        self.wanderTargetX = nil
        self.lastTickTime = nil
        self.targetFacing = 0.0
        self.dragAnchorScreenPoint = .zero
        self.dragAnchorPanelOrigin = initialOrigin
        self.dragCaptionCursor = 0
        self.walkLegsCompleted = 0
        self.lastWalkDirection = 1.0
        self.rngState = seed == 0 ? 1 : seed
    }

    // MARK: - Safe Clamping & Geometry Helpers

    /// Guarantees the dock panel and mascot NEVER clip off any edge of `visibleFrame`.
    public static func clampOrigin(
        _ origin: CGPoint,
        panelSize: CGSize,
        visibleFrame: CGRect,
        safeInset: CGFloat = 12
    ) -> CGPoint {
        guard visibleFrame.width > 0, visibleFrame.height > 0 else {
            let safeX = origin.x.isFinite ? origin.x : 0
            let safeY = origin.y.isFinite ? origin.y : 0
            return CGPoint(x: safeX, y: safeY)
        }

        let panelW = max(0, panelSize.width.isFinite ? panelSize.width : 0)
        let panelH = max(0, panelSize.height.isFinite ? panelSize.height : 0)
        let rawX = origin.x.isFinite ? origin.x : visibleFrame.minX
        let rawY = origin.y.isFinite ? origin.y : visibleFrame.minY

        let inset = max(0, safeInset.isFinite ? safeInset : 0)
        let effectiveInsetX = min(inset, max(0, (visibleFrame.width - panelW) / 2.0))
        let effectiveInsetY = min(inset, max(0, (visibleFrame.height - panelH) / 2.0))

        let minX = visibleFrame.minX + effectiveInsetX
        let maxX = max(minX, visibleFrame.maxX - panelW - effectiveInsetX)
        let minY = visibleFrame.minY + effectiveInsetY
        let maxY = max(minY, visibleFrame.maxY - panelH - effectiveInsetY)

        return CGPoint(
            x: min(max(rawX, minX), maxX),
            y: min(max(rawY, minY), maxY)
        )
    }

    /// Horizontal offset inside the dock panel between leading-aligned and trailing-aligned mascot positions.
    public static func alignmentShiftDelta(
        panelSize: CGSize,
        layout: MascotDockLayout = MascotDockLayout()
    ) -> CGFloat {
        let mascotSide = CGFloat(layout.mascotSize)
        let insetX = min(CGFloat(layout.contentInset), max(0, (panelSize.width - mascotSide) / 2.0))
        return max(0, panelSize.width - insetX * 2.0 - mascotSide)
    }

    /// Center of Bip's interactive mascot circle in panel-local bottom-left AppKit coordinates.
    public static func mascotHitboxCenter(
        panelSize: CGSize,
        layout: MascotDockLayout = MascotDockLayout(),
        isLeadingAligned: Bool = false
    ) -> CGPoint {
        let mascotSide = CGFloat(layout.mascotSize)
        let insetX = min(CGFloat(layout.contentInset), max(0, (panelSize.width - mascotSide) / 2.0))
        let insetY = min(CGFloat(layout.contentInset), max(0, (panelSize.height - mascotSide) / 2.0))
        let centerX = isLeadingAligned
            ? (insetX + mascotSide / 2.0)
            : (panelSize.width - insetX - mascotSide / 2.0)
        let centerY = insetY + mascotSide / 2.0
        return CGPoint(x: centerX, y: centerY)
    }

    /// Returns true ONLY when `bottomLeftLocalPoint` lies inside Bip's circular ~88×88 pt body hitbox.
    public static func isPointInMascotHitbox(
        _ bottomLeftLocalPoint: CGPoint,
        panelSize: CGSize,
        layout: MascotDockLayout = MascotDockLayout(),
        isLeadingAligned: Bool = false,
        hitboxRadius: CGFloat = 44.0
    ) -> Bool {
        guard bottomLeftLocalPoint.x.isFinite, bottomLeftLocalPoint.y.isFinite else { return false }
        let center = mascotHitboxCenter(
            panelSize: panelSize,
            layout: layout,
            isLeadingAligned: isLeadingAligned
        )
        let dx = bottomLeftLocalPoint.x - center.x
        let dy = bottomLeftLocalPoint.y - center.y
        return (dx * dx + dy * dy) <= (hitboxRadius * hitboxRadius)
    }

    /// Converts the mascot's current AppKit panel origin into overlay-local top-left eye coordinates.
    public static func mascotEyeOrigin(
        panelOrigin: CGPoint,
        panelSize: CGSize,
        screenFrame: CGRect,
        layout: MascotDockLayout = MascotDockLayout(),
        isLeadingAligned: Bool = false
    ) -> PointPayload {
        let localCenter = mascotHitboxCenter(
            panelSize: panelSize,
            layout: layout,
            isLeadingAligned: isLeadingAligned
        )
        let screenCenterX = panelOrigin.x + localCenter.x
        let screenCenterY = panelOrigin.y + localCenter.y
        return PointPayload(
            x: Double(screenCenterX - screenFrame.minX),
            y: Double(screenFrame.maxY - screenCenterY)
        )
    }

    /// Syncs `panelOrigin` (e.g. on launch or screen parameter change), clamped inside `visibleFrame`.
    public mutating func syncPanelOrigin(
        _ origin: CGPoint,
        panelSize: CGSize,
        visibleFrame: CGRect
    ) {
        panelOrigin = Self.clampOrigin(
            origin,
            panelSize: panelSize,
            visibleFrame: visibleFrame,
            safeInset: config.safeInset
        )
    }

    /// Shifts `panelOrigin` (and any active drag anchor / walk target) when flipping bubble alignment
    /// near the left screen edge so the mascot remains on the exact same screen pixel with zero jump.
    public mutating func applyAlignmentFlipShift(
        deltaX: CGFloat,
        panelSize: CGSize,
        visibleFrame: CGRect
    ) {
        let shifted = CGPoint(x: panelOrigin.x + deltaX, y: panelOrigin.y)
        panelOrigin = Self.clampOrigin(
            shifted,
            panelSize: panelSize,
            visibleFrame: visibleFrame,
            safeInset: config.safeInset
        )
        dragAnchorPanelOrigin.x += deltaX
        if let targetX = wanderTargetX {
            let clampedTarget = Self.clampOrigin(
                CGPoint(x: targetX + deltaX, y: panelOrigin.y),
                panelSize: panelSize,
                visibleFrame: visibleFrame,
                safeInset: config.safeInset
            )
            wanderTargetX = clampedTarget.x
        }
    }

    // MARK: - Drag & Double-Click API

    /// Begins a mouse drag on Bip's body.
    public mutating func beginDrag(at screenPoint: CGPoint, panelOrigin: CGPoint, now: TimeInterval) {
        dragAnchorScreenPoint = screenPoint
        dragAnchorPanelOrigin = panelOrigin
        self.panelOrigin = panelOrigin
        behavior = .dragged
        behaviorAge = 0.0
        idleDuration = 0.0
        wanderTargetX = nil
        velocity = .zero
        dragCaption = Self.dragCaptions[dragCaptionCursor % Self.dragCaptions.count]
        dragCaptionCursor += 1
        lastTickTime = now
    }

    /// Updates Bip's clamped position, CG-coordinate velocity (`dx` right, `dy` down), and smoothed facing.
    @discardableResult
    public mutating func updateDrag(
        to screenPoint: CGPoint,
        dt: TimeInterval,
        panelSize: CGSize,
        visibleFrame: CGRect,
        now: TimeInterval
    ) -> CGPoint {
        if behavior != .dragged {
            beginDrag(at: screenPoint, panelOrigin: panelOrigin, now: now)
        }

        let previousOrigin = panelOrigin
        let dxFromAnchor = screenPoint.x - dragAnchorScreenPoint.x
        let dyFromAnchor = screenPoint.y - dragAnchorScreenPoint.y
        let rawOrigin = CGPoint(
            x: dragAnchorPanelOrigin.x + dxFromAnchor,
            y: dragAnchorPanelOrigin.y + dyFromAnchor
        )
        let clamped = Self.clampOrigin(
            rawOrigin,
            panelSize: panelSize,
            visibleFrame: visibleFrame,
            safeInset: config.safeInset
        )

        let inferredDt = lastTickTime.map { max(0.0, now - $0) } ?? 0.0
        let rawStepDt = dt > 0.0 ? dt : inferredDt
        let safeDt = max(rawStepDt, 1.0 / 240.0)

        let deltaX = Double(clamped.x - previousOrigin.x)
        let deltaAppKitY = Double(clamped.y - previousOrigin.y)
        // AppKit Y grows upward; SwiftUI / CoreGraphics Y grows downward, so invert dy.
        let instantVx = clampVelocity(deltaX / safeDt)
        let instantVy = clampVelocity(-deltaAppKitY / safeDt)

        let velocityAlpha = 1.0 - exp(-safeDt / 0.035)
        velocity = CGVector(
            dx: velocity.dx + (instantVx - velocity.dx) * velocityAlpha,
            dy: velocity.dy + (instantVy - velocity.dy) * velocityAlpha
        )

        if abs(instantVx) > 25.0 {
            targetFacing = instantVx < 0.0 ? -1.0 : 1.0
        }
        stepFacing(dt: min(safeDt, config.maxTickDelta), timeConstant: 0.10)

        panelOrigin = clamped
        idleDuration = 0.0
        behaviorAge += max(0.0, rawStepDt)
        lastTickTime = now
        return clamped
    }

    /// Ends the drag, clears `dragCaption`, and enters `.landing` (~0.48 s) where Bip was dropped.
    @discardableResult
    public mutating func endDrag(
        panelSize: CGSize,
        visibleFrame: CGRect,
        now: TimeInterval
    ) -> CGPoint {
        let clamped = Self.clampOrigin(
            panelOrigin,
            panelSize: panelSize,
            visibleFrame: visibleFrame,
            safeInset: config.safeInset
        )
        panelOrigin = clamped
        dragCaption = nil
        velocity = .zero
        wanderTargetX = nil
        idleDuration = 0.0
        behavior = .landing
        behaviorAge = 0.0
        lastTickTime = now
        return clamped
    }

    /// Triggers a joyful ~0.60 s celebratory spin (called on double-click).
    public mutating func triggerDoubleClickSpin(now: TimeInterval) {
        behavior = .spinning
        behaviorAge = 0.0
        idleDuration = 0.0
        wanderTargetX = nil
        dragCaption = nil
        velocity = .zero
        lastTickTime = now
    }

    // MARK: - Main Tick Loop

    /// Advances the living desktop pet state machine to `now`.
    /// Any active agent mood (`mood != .idle`) immediately cancels idle wandering/yawning/dozing
    /// with zero lag.
    public mutating func tick(
        now: TimeInterval,
        mood: MascotMood,
        lookVector: MascotLookVector = .neutral,
        panelSize: CGSize,
        visibleFrame: CGRect
    ) {
        let rawDt = lastTickTime.map { now - $0 } ?? 0.0
        let dt = min(max(rawDt, 0.0), config.maxTickDelta)
        lastTickTime = now

        // Always keep `panelOrigin` safely clamped inside `visibleFrame`.
        panelOrigin = Self.clampOrigin(
            panelOrigin,
            panelSize: panelSize,
            visibleFrame: visibleFrame,
            safeInset: config.safeInset
        )

        // 1. INSTANT SNAP TO ATTENTION whenever an active agent mood arrives.
        if mood != .idle {
            idleDuration = 0.0
            switch behavior {
            case .dragged:
                // User is physically holding Bip with the mouse; advance drag age smoothly.
                behaviorAge += dt
                decayVelocity(dt: dt, timeConstant: 0.08)
                stepFacing(dt: dt, timeConstant: 0.12)
            case .spinning where mood == .listening:
                // Double-click triggers both celebratory spin and Listen Now; let the 0.60 s spin finish cleanly.
                behaviorAge += dt
                velocity = .zero
                dragCaption = nil
                if behaviorAge >= config.spinDuration {
                    snapToAttention(lookVector: lookVector)
                }
                stepFacing(dt: dt, timeConstant: 0.12)
            default:
                snapToAttention(lookVector: lookVector)
                stepFacing(dt: dt, timeConstant: 0.12)
            }
            return
        }

        // 2. Idle mood: drive one-shot interactions or autonomous idle life cycle.
        switch behavior {
        case .dragged:
            idleDuration = 0.0
            behaviorAge += dt
            decayVelocity(dt: dt, timeConstant: 0.08)
            stepFacing(dt: dt, timeConstant: 0.12)

        case .landing:
            idleDuration = 0.0
            behaviorAge += dt
            velocity = .zero
            dragCaption = nil
            targetFacing = 0.0
            if behaviorAge >= config.landingDuration {
                transition(to: .none)
            }
            stepFacing(dt: dt, timeConstant: 0.16)

        case .spinning:
            idleDuration = 0.0
            behaviorAge += dt
            velocity = .zero
            dragCaption = nil
            targetFacing = 0.0
            if behaviorAge >= config.spinDuration {
                transition(to: .none)
            }
            stepFacing(dt: dt, timeConstant: 0.16)

        case .none, .walking, .lookingAround, .celebrating, .yawning, .dozing:
            idleDuration += dt
            behaviorAge += dt
            dragCaption = nil

            if !wanderingEnabled {
                cancelAutonomousIdleBehaviorIfNeeded()
                targetFacing = 0.0
                decayVelocity(dt: dt, timeConstant: 0.08)
                stepFacing(dt: dt, timeConstant: 0.16)
                return
            }

            stepAutonomousIdle(dt: dt, panelSize: panelSize, visibleFrame: visibleFrame)
        }
    }

    // MARK: - Autonomous Idle Life Cycle

    private mutating func stepAutonomousIdle(
        dt: TimeInterval,
        panelSize: CGSize,
        visibleFrame: CGRect
    ) {
        // After `dozeStartIdleSec` (35 s) uninterrupted idle: transition through `.yawning` -> `.dozing`.
        if idleDuration >= config.dozeStartIdleSec {
            switch behavior {
            case .dozing:
                velocity = .zero
                targetFacing = 0.0
                stepFacing(dt: dt, timeConstant: 0.20)
                return
            case .yawning:
                velocity = .zero
                targetFacing = 0.0
                if behaviorAge >= config.yawnDuration {
                    transition(to: .dozing)
                }
                stepFacing(dt: dt, timeConstant: 0.20)
                return
            default:
                wanderTargetX = nil
                velocity = .zero
                targetFacing = 0.0
                transition(to: .yawning)
                stepFacing(dt: dt, timeConstant: 0.20)
                return
            }
        }

        // Under `wanderStartIdleSec` (11 s): stay calm in `.none` so renderers play idle micro-gags.
        if idleDuration < config.wanderStartIdleSec {
            if behavior != .none {
                transition(to: .none)
            }
            wanderTargetX = nil
            velocity = .zero
            targetFacing = 0.0
            stepFacing(dt: dt, timeConstant: 0.18)
            return
        }

        // Between 11 s and 35 s idle: cycle playfully between `.walking`, `.lookingAround`, `.celebrating`.
        switch behavior {
        case .none:
            beginWalkLeg(panelSize: panelSize, visibleFrame: visibleFrame)
            stepWalking(dt: dt, panelSize: panelSize, visibleFrame: visibleFrame)

        case .walking:
            stepWalking(dt: dt, panelSize: panelSize, visibleFrame: visibleFrame)

        case .lookingAround:
            velocity = .zero
            // Gently peek one way then the other during the pause.
            let lookDir = (walkLegsCompleted % 2 == 0) ? 1.0 : -1.0
            targetFacing = behaviorAge < config.lookAroundDuration * 0.5 ? lookDir : -lookDir
            stepFacing(dt: dt, timeConstant: 0.16)

            if behaviorAge >= config.lookAroundDuration {
                if walkLegsCompleted % 2 == 1 {
                    targetFacing = 0.0
                    transition(to: .celebrating)
                } else {
                    beginWalkLeg(panelSize: panelSize, visibleFrame: visibleFrame)
                }
            }

        case .celebrating:
            velocity = .zero
            targetFacing = 0.0
            stepFacing(dt: dt, timeConstant: 0.16)
            if behaviorAge >= config.celebratingDuration {
                beginWalkLeg(panelSize: panelSize, visibleFrame: visibleFrame)
            }

        case .yawning, .dozing, .dragged, .landing, .spinning:
            break
        }
    }

    private mutating func beginWalkLeg(panelSize: CGSize, visibleFrame: CGRect) {
        let bounds = horizontalWalkBounds(panelSize: panelSize, visibleFrame: visibleFrame)
        let span = bounds.maxX - bounds.minX

        guard span >= 40.0 else {
            wanderTargetX = nil
            velocity = .zero
            transition(to: .lookingAround)
            return
        }

        // Prefer moving in the opposite direction of the previous leg when there is room.
        let roomLeft = panelOrigin.x - bounds.minX
        let roomRight = bounds.maxX - panelOrigin.x
        let desiredDir: Double
        if lastWalkDirection > 0 {
            desiredDir = roomLeft >= min(140.0, span * 0.35) ? -1.0 : 1.0
        } else {
            desiredDir = roomRight >= min(140.0, span * 0.35) ? 1.0 : -1.0
        }

        let availableRoom = desiredDir < 0 ? roomLeft : roomRight
        let minStep = min(availableRoom, max(120.0, span * 0.24))
        let maxStep = min(availableRoom, max(minStep, min(420.0, span * 0.55)))
        let distance = minStep + CGFloat(nextUnitRandom()) * max(0.0, maxStep - minStep)
        let candidateX = panelOrigin.x + CGFloat(desiredDir) * distance
        let clampedX = min(max(candidateX, bounds.minX), bounds.maxX)

        wanderTargetX = clampedX
        lastWalkDirection = desiredDir
        targetFacing = desiredDir
        transition(to: .walking)
    }

    private mutating func stepWalking(dt: TimeInterval, panelSize: CGSize, visibleFrame: CGRect) {
        if wanderTargetX == nil {
            beginWalkLeg(panelSize: panelSize, visibleFrame: visibleFrame)
        }
        guard let targetX = wanderTargetX else {
            velocity = .zero
            return
        }

        let effectiveInsetY = min(max(0, config.safeInset), max(0, (visibleFrame.height - panelSize.height) / 2.0))
        let targetY = visibleFrame.minY + effectiveInsetY

        let previousOrigin = panelOrigin
        let dx = targetX - panelOrigin.x
        let dy = targetY - panelOrigin.y

        let maxStepX = CGFloat(config.wanderSpeedPtPerSec * dt)
        let maxStepY = CGFloat(config.verticalSettlePtPerSec * dt)

        let stepX: CGFloat = abs(dx) <= maxStepX ? dx : (dx < 0 ? -maxStepX : maxStepX)
        let stepY: CGFloat = abs(dy) <= maxStepY ? dy : (dy < 0 ? -maxStepY : maxStepY)

        let nextOrigin = Self.clampOrigin(
            CGPoint(x: panelOrigin.x + stepX, y: panelOrigin.y + stepY),
            panelSize: panelSize,
            visibleFrame: visibleFrame,
            safeInset: config.safeInset
        )
        panelOrigin = nextOrigin

        let actualDx = Double(nextOrigin.x - previousOrigin.x)
        let actualAppKitDy = Double(nextOrigin.y - previousOrigin.y)

        if dt > 1e-6 {
            // AppKit Y grows up; CG/SwiftUI velocity Y grows down.
            velocity = CGVector(
                dx: clampVelocity(actualDx / dt),
                dy: clampVelocity(-actualAppKitDy / dt)
            )
        } else if abs(dx) > 1.0 {
            let dir = dx < 0 ? -1.0 : 1.0
            velocity = CGVector(dx: dir * config.wanderSpeedPtPerSec, dy: 0.0)
        }

        if abs(dx) > 1.0 {
            targetFacing = dx < 0 ? -1.0 : 1.0
        }
        stepFacing(dt: dt, timeConstant: 0.14)

        let arrivedX = abs(panelOrigin.x - targetX) <= 1.5
        let timedOut = behaviorAge >= config.maxWalkLegDuration
        if arrivedX || timedOut {
            wanderTargetX = nil
            velocity = .zero
            walkLegsCompleted += 1
            transition(to: .lookingAround)
        }
    }

    // MARK: - Helpers

    private mutating func snapToAttention(lookVector: MascotLookVector) {
        if behavior != .none {
            behavior = .none
            behaviorAge = 0.0
        }
        velocity = .zero
        dragCaption = nil
        wanderTargetX = nil
        targetFacing = min(max(lookVector.dx, -1.0), 1.0)
    }

    private mutating func cancelAutonomousIdleBehaviorIfNeeded() {
        switch behavior {
        case .walking, .lookingAround, .celebrating, .yawning, .dozing:
            behavior = .none
            behaviorAge = 0.0
            velocity = .zero
            wanderTargetX = nil
            targetFacing = 0.0
        case .none, .dragged, .landing, .spinning:
            break
        }
    }

    private mutating func transition(to next: MascotBehavior) {
        behavior = next
        behaviorAge = 0.0
    }

    private mutating func stepFacing(dt: TimeInterval, timeConstant: TimeInterval) {
        guard dt > 0.0 else { return }
        let gain = 1.0 - exp(-dt / max(0.001, timeConstant))
        facing += (targetFacing - facing) * gain
        if abs(facing - targetFacing) < 0.001 {
            facing = targetFacing
        }
        facing = min(max(facing, -1.0), 1.0)
    }

    private mutating func decayVelocity(dt: TimeInterval, timeConstant: TimeInterval) {
        guard dt > 0.0 else { return }
        let factor = exp(-dt / max(0.001, timeConstant))
        velocity.dx *= factor
        velocity.dy *= factor
        if abs(velocity.dx) < 0.25 { velocity.dx = 0.0 }
        if abs(velocity.dy) < 0.25 { velocity.dy = 0.0 }
    }

    private func clampVelocity(_ value: Double) -> Double {
        guard value.isFinite else { return 0.0 }
        return min(max(value, -config.maxVelocityPtPerSec), config.maxVelocityPtPerSec)
    }

    private func horizontalWalkBounds(panelSize: CGSize, visibleFrame: CGRect) -> (minX: CGFloat, maxX: CGFloat) {
        let inset = max(0, config.safeInset)
        let effectiveInsetX = min(inset, max(0, (visibleFrame.width - panelSize.width) / 2.0))
        let minX = visibleFrame.minX + effectiveInsetX
        let maxX = max(minX, visibleFrame.maxX - panelSize.width - effectiveInsetX)
        return (minX, maxX)
    }

    private mutating func nextUnitRandom() -> Double {
        rngState &+= 0x9E37_79B9_7F4A_7C15
        var z = rngState
        z = (z ^ (z >> 30)) &* 0xBF58_476D_1CE4_E5B9
        z = (z ^ (z >> 27)) &* 0x94D0_49BB_1331_11EB
        z ^= z >> 31
        return Double(z >> 11) / 9_007_199_254_740_992.0
    }
}
