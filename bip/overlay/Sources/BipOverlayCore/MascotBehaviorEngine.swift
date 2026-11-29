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
    case flung
    case dizzy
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
        /// Release speed (pt/s) above which Bip glides in `.flung` instead of dropping straight into `.landing`.
        public var flingSpeedThresholdPtPerSec: Double = 450.0
        /// Exponential velocity damping rate (1/s) while gliding in `.flung`.
        public var flingDampingRate: Double = 2.6
        /// Speed (pt/s) below which `.flung` settles into `.landing`.
        public var flingStopSpeedPtPerSec: Double = 65.0
        /// Restitution factor when Bip bonks off a screen edge while `.flung`.
        public var flingBounceRestitution: Double = 0.72
        /// Maximum time spent gliding in `.flung` before settling into `.landing`.
        public var maxFlingDuration: TimeInterval = 2.4
        /// Duration of the woozy spiral-eyed `.dizzy` recovery after vigorous shaking.
        public var dizzyDuration: TimeInterval = 2.2
        /// Shake intensity threshold (`0...1`) that triggers shake captions and `.dizzy` on release.
        public var dizzyTriggerThreshold: Double = 0.45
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
        "Hey, that tickles!",
        "Put me down, haha!",
        "Air Bip!",
        "I have no bones!",
    ]

    /// Escalated captions when the user shakes Bip rapidly during a drag (`shakeIntensity > 0.45`).
    public static let shakeCaptions: [String] = [
        "WHOA dizzy!!",
        "I'm gonna throw up pixels!",
        "Stop shaking the fluff!",
        "Okay okay truce!!",
    ]

    /// Captions when Bip is flung across the screen at high speed.
    public static let flingCaptions: [String] = [
        "WEEEEEEE!!",
        "I can see my house from here!",
    ]

    /// Captions when a flung Bip bonks off a screen edge.
    public static let bonkCaptions: [String] = [
        "Boing!",
        "Bonk! Soft landing!",
    ]

    /// Captions during the post-shake woozy `.dizzy` recovery.
    public static let dizzyCaptions: [String] = [
        "Spinning... why are there two cursors?",
        "Whoa, the Dock is sideways...",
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
    /// Active drag/fling/bonk/dizzy caption while interacting, `nil` otherwise.
    public private(set) var dragCaption: String?
    /// Rapid shake intensity in `0...1` accumulated from velocity reversals during drag (and decaying in `.dizzy`).
    public private(set) var shakeIntensity: Double
    /// Number of screen-edge bonks during the current or most recent `.flung` glide.
    public private(set) var edgeBonkCount: Int
    /// Side of the latest screen-edge bonk: `-1` left edge, `+1` right edge, `0` none / top-bottom only.
    public private(set) var bonkSide: Double
    /// Decaying `0...1` squash-and-stun pulse triggered on each screen-edge bonk.
    public private(set) var bonkImpulse: Double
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
        case .walking, .lookingAround, .celebrating, .yawning, .dragged, .flung, .dizzy, .landing, .spinning:
            return true
        case .none, .dozing:
            return abs(facing - targetFacing) > 0.01
                || abs(velocity.dx) > 0.5
                || abs(velocity.dy) > 0.5
                || shakeIntensity > 0.01
                || bonkImpulse > 0.01
        }
    }

    // Internal simulation state (value-type, deterministic, Equatable)
    private var lastTickTime: TimeInterval?
    private var targetFacing: Double
    private var dragAnchorScreenPoint: CGPoint
    private var dragAnchorPanelOrigin: CGPoint
    private var dragCaptionCursor: Int
    private var shakeCaptionCursor: Int
    private var flingCaptionCursor: Int
    private var bonkCaptionCursor: Int
    private var dizzyCaptionCursor: Int
    private var lastDragDirX: Double
    private var lastDragDirY: Double
    private var lastReversalTime: TimeInterval
    private var shakeCaptionShown: Bool
    private var lastShakeCaptionTime: TimeInterval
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
        self.shakeIntensity = 0.0
        self.edgeBonkCount = 0
        self.bonkSide = 0.0
        self.bonkImpulse = 0.0
        self.idleDuration = 0.0
        self.wanderTargetX = nil
        self.lastTickTime = nil
        self.targetFacing = 0.0
        self.dragAnchorScreenPoint = .zero
        self.dragAnchorPanelOrigin = initialOrigin
        self.dragCaptionCursor = 0
        self.shakeCaptionCursor = 0
        self.flingCaptionCursor = 0
        self.bonkCaptionCursor = 0
        self.dizzyCaptionCursor = 0
        self.lastDragDirX = 0.0
        self.lastDragDirY = 0.0
        self.lastReversalTime = -10.0
        self.shakeCaptionShown = false
        self.lastShakeCaptionTime = -10.0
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

    /// Resets `panelOrigin` to `origin` (clamped inside `visibleFrame`) and clears any active
    /// autonomous idle or drag/fling physics (used by "Reset Mascot Position").
    public mutating func resetToOrigin(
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
        behavior = .none
        behaviorAge = 0.0
        idleDuration = 0.0
        velocity = .zero
        facing = 0.0
        targetFacing = 0.0
        wanderTargetX = nil
        dragCaption = nil
        shakeIntensity = 0.0
        edgeBonkCount = 0
        bonkSide = 0.0
        bonkImpulse = 0.0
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
        shakeIntensity = 0.0
        edgeBonkCount = 0
        bonkSide = 0.0
        bonkImpulse = 0.0
        lastDragDirX = 0.0
        lastDragDirY = 0.0
        lastReversalTime = now
        shakeCaptionShown = false
        lastShakeCaptionTime = now
        dragCaption = Self.dragCaptions[dragCaptionCursor % Self.dragCaptions.count]
        dragCaptionCursor += 1
        lastTickTime = now
    }

    /// Updates Bip's clamped position, CG-coordinate velocity (`dx` right, `dy` down), smoothed facing,
    /// and rapid-shake detection (`shakeIntensity`).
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

        // Rapid directional reversals ramp `shakeIntensity` smoothly toward 1.0.
        shakeIntensity = max(0.0, shakeIntensity - min(safeDt, config.maxTickDelta) * 0.55)
        let reversalSpeedMin = 220.0
        if abs(instantVx) >= reversalSpeedMin {
            let dirX = instantVx > 0.0 ? 1.0 : -1.0
            if lastDragDirX != 0.0, dirX != lastDragDirX {
                let recency = (now - lastReversalTime) <= 0.45 ? 1.0 : 0.6
                let speedFactor = min(1.0, abs(instantVx) / 900.0)
                shakeIntensity = min(1.0, shakeIntensity + (0.24 + 0.14 * speedFactor) * recency)
                lastReversalTime = now
            }
            lastDragDirX = dirX
        }
        if abs(instantVy) >= reversalSpeedMin {
            let dirY = instantVy > 0.0 ? 1.0 : -1.0
            if lastDragDirY != 0.0, dirY != lastDragDirY {
                let recency = (now - lastReversalTime) <= 0.45 ? 1.0 : 0.6
                let speedFactor = min(1.0, abs(instantVy) / 900.0)
                shakeIntensity = min(1.0, shakeIntensity + (0.24 + 0.14 * speedFactor) * recency)
                lastReversalTime = now
            }
            lastDragDirY = dirY
        }

        if shakeIntensity > config.dizzyTriggerThreshold {
            if !shakeCaptionShown || (shakeIntensity > 0.72 && now - lastShakeCaptionTime >= 1.2) {
                dragCaption = Self.shakeCaptions[shakeCaptionCursor % Self.shakeCaptions.count]
                shakeCaptionCursor += 1
                shakeCaptionShown = true
                lastShakeCaptionTime = now
            }
        }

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

    /// Ends the drag and transitions to `.dizzy` (after rapid shaking), `.flung` (on high-speed release),
    /// or `.landing` (on a gentle drop).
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
        wanderTargetX = nil
        idleDuration = 0.0

        // If the user paused holding Bip before letting go, damp residual release velocity & shake.
        if let last = lastTickTime {
            let holdPause = max(0.0, now - last)
            if holdPause > 0.04 {
                decayVelocity(dt: min(holdPause, config.maxTickDelta), timeConstant: 0.06)
                shakeIntensity = max(0.0, shakeIntensity - min(holdPause, config.maxTickDelta) * 1.2)
            }
        }

        let releaseSpeed = hypot(velocity.dx, velocity.dy)
        if shakeIntensity >= config.dizzyTriggerThreshold {
            behavior = .dizzy
            behaviorAge = 0.0
            velocity = .zero
            shakeIntensity = max(shakeIntensity, 0.85)
            bonkImpulse = 0.0
            bonkSide = 0.0
            dragCaption = Self.dizzyCaptions[dizzyCaptionCursor % Self.dizzyCaptions.count]
            dizzyCaptionCursor += 1
        } else if releaseSpeed > config.flingSpeedThresholdPtPerSec {
            behavior = .flung
            behaviorAge = 0.0
            shakeIntensity = 0.0
            edgeBonkCount = 0
            bonkSide = 0.0
            bonkImpulse = 0.0
            dragCaption = Self.flingCaptions[flingCaptionCursor % Self.flingCaptions.count]
            flingCaptionCursor += 1
        } else {
            behavior = .landing
            behaviorAge = 0.0
            dragCaption = nil
            velocity = .zero
            shakeIntensity = 0.0
            bonkImpulse = 0.0
            bonkSide = 0.0
        }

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
        shakeIntensity = 0.0
        bonkImpulse = 0.0
        bonkSide = 0.0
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
            shakeIntensity = max(0.0, shakeIntensity - dt * 0.55)
            decayBonkImpulse(dt: dt)
            stepFacing(dt: dt, timeConstant: 0.12)

        case .flung:
            idleDuration = 0.0
            behaviorAge += dt
            stepFlung(dt: dt, panelSize: panelSize, visibleFrame: visibleFrame)

        case .dizzy:
            idleDuration = 0.0
            behaviorAge += dt
            velocity = .zero
            decayBonkImpulse(dt: dt)
            let remaining = max(0.0, 1.0 - behaviorAge / max(0.1, config.dizzyDuration))
            shakeIntensity = remaining
            targetFacing = 0.0
            if behaviorAge >= config.dizzyDuration {
                shakeIntensity = 0.0
                dragCaption = nil
                transition(to: .none)
            }
            stepFacing(dt: dt, timeConstant: 0.16)

        case .landing:
            idleDuration = 0.0
            behaviorAge += dt
            velocity = .zero
            dragCaption = nil
            shakeIntensity = 0.0
            decayBonkImpulse(dt: dt)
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
            shakeIntensity = 0.0
            decayBonkImpulse(dt: dt)
            targetFacing = 0.0
            if behaviorAge >= config.spinDuration {
                transition(to: .none)
            }
            stepFacing(dt: dt, timeConstant: 0.16)

        case .none, .walking, .lookingAround, .celebrating, .yawning, .dozing:
            idleDuration += dt
            behaviorAge += dt
            dragCaption = nil
            shakeIntensity = 0.0
            decayBonkImpulse(dt: dt)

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

    // MARK: - Fling Glide & Screen-Edge Bonk Physics

    private mutating func stepFlung(dt: TimeInterval, panelSize: CGSize, visibleFrame: CGRect) {
        let inset = max(0, config.safeInset)
        let effectiveInsetX = min(inset, max(0, (visibleFrame.width - panelSize.width) / 2.0))
        let effectiveInsetY = min(inset, max(0, (visibleFrame.height - panelSize.height) / 2.0))
        let minX = visibleFrame.minX + effectiveInsetX
        let maxX = max(minX, visibleFrame.maxX - panelSize.width - effectiveInsetX)
        let minY = visibleFrame.minY + effectiveInsetY
        let maxY = max(minY, visibleFrame.maxY - panelSize.height - effectiveInsetY)

        // AppKit Y grows upward; CG velocity `dy` grows downward.
        var nextX = panelOrigin.x + CGFloat(velocity.dx * dt)
        var nextY = panelOrigin.y - CGFloat(velocity.dy * dt)
        var bonked = false
        var hitHorizontalSide: Double = 0.0

        if nextX <= minX, velocity.dx < -10.0 {
            nextX = minX
            velocity.dx = abs(velocity.dx) * config.flingBounceRestitution
            hitHorizontalSide = -1.0
            bonked = true
        } else if nextX >= maxX, velocity.dx > 10.0 {
            nextX = maxX
            velocity.dx = -abs(velocity.dx) * config.flingBounceRestitution
            hitHorizontalSide = 1.0
            bonked = true
        }

        if nextY <= minY, velocity.dy > 10.0 {
            nextY = minY
            velocity.dy = -abs(velocity.dy) * config.flingBounceRestitution
            bonked = true
        } else if nextY >= maxY, velocity.dy < -10.0 {
            nextY = maxY
            velocity.dy = abs(velocity.dy) * config.flingBounceRestitution
            bonked = true
        }

        panelOrigin = Self.clampOrigin(
            CGPoint(x: nextX, y: nextY),
            panelSize: panelSize,
            visibleFrame: visibleFrame,
            safeInset: config.safeInset
        )

        decayBonkImpulse(dt: dt)
        if bonked {
            edgeBonkCount += 1
            bonkSide = hitHorizontalSide
            bonkImpulse = 1.0
            dragCaption = Self.bonkCaptions[bonkCaptionCursor % Self.bonkCaptions.count]
            bonkCaptionCursor += 1
        }

        let damp = exp(-config.flingDampingRate * dt)
        velocity.dx *= damp
        velocity.dy *= damp

        if abs(velocity.dx) > 25.0 {
            targetFacing = velocity.dx < 0.0 ? -1.0 : 1.0
        }
        stepFacing(dt: dt, timeConstant: 0.10)

        let speed = hypot(velocity.dx, velocity.dy)
        if speed <= config.flingStopSpeedPtPerSec || behaviorAge >= config.maxFlingDuration {
            velocity = .zero
            dragCaption = nil
            transition(to: .landing)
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

        case .yawning, .dozing, .dragged, .flung, .dizzy, .landing, .spinning:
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
        shakeIntensity = 0.0
        bonkImpulse = 0.0
        bonkSide = 0.0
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
        case .none, .dragged, .flung, .dizzy, .landing, .spinning:
            break
        }
    }

    private mutating func decayBonkImpulse(dt: TimeInterval) {
        guard dt > 0.0, bonkImpulse > 0.0 else { return }
        bonkImpulse *= exp(-dt / 0.16)
        if bonkImpulse < 0.01 {
            bonkImpulse = 0.0
            bonkSide = 0.0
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

// MARK: - Persistent Mascot Position Store

/// Persists and restores the floating mascot panel's AppKit origin across restarts via an injectable
/// `UserDefaults` store so unit tests never touch real user defaults.
public struct MascotPositionStore {
    public static let savedOriginXKey = "bip.mascot.savedOriginX"
    public static let savedOriginYKey = "bip.mascot.savedOriginY"
    public static let hasSavedOriginKey = "bip.mascot.hasSavedOrigin"

    public struct RestoredOrigin: Sendable, Equatable {
        public let origin: CGPoint
        public let screenIndex: Int
        public let visibleFrame: CGRect

        public init(origin: CGPoint, screenIndex: Int, visibleFrame: CGRect) {
            self.origin = origin
            self.screenIndex = screenIndex
            self.visibleFrame = visibleFrame
        }
    }

    private let defaults: UserDefaults

    public init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
    }

    public var hasSavedOrigin: Bool {
        defaults.bool(forKey: Self.hasSavedOriginKey)
    }

    /// Saves `origin` in AppKit bottom-left screen coordinates. Ignores non-finite coordinates.
    public func save(_ origin: CGPoint) {
        guard origin.x.isFinite, origin.y.isFinite else { return }
        defaults.set(Double(origin.x), forKey: Self.savedOriginXKey)
        defaults.set(Double(origin.y), forKey: Self.savedOriginYKey)
        defaults.set(true, forKey: Self.hasSavedOriginKey)
    }

    /// Loads the unclamped saved origin, or `nil` when no position has been saved.
    public func loadRawOrigin() -> CGPoint? {
        guard hasSavedOrigin else { return nil }
        let x = defaults.double(forKey: Self.savedOriginXKey)
        let y = defaults.double(forKey: Self.savedOriginYKey)
        guard x.isFinite, y.isFinite else { return nil }
        return CGPoint(x: x, y: y)
    }

    /// Clears the saved position so the next launch or reset returns to the default bottom-right corner.
    public func clear() {
        defaults.removeObject(forKey: Self.savedOriginXKey)
        defaults.removeObject(forKey: Self.savedOriginYKey)
        defaults.removeObject(forKey: Self.hasSavedOriginKey)
    }

    /// Restores the saved origin clamped cleanly inside `visibleFrame`, or `nil` when none is saved.
    public func restoreOrigin(
        panelSize: CGSize,
        visibleFrame: CGRect,
        safeInset: CGFloat = 12.0
    ) -> CGPoint? {
        guard let raw = loadRawOrigin() else { return nil }
        return MascotBehaviorEngine.clampOrigin(
            raw,
            panelSize: panelSize,
            visibleFrame: visibleFrame,
            safeInset: safeInset
        )
    }

    /// Restores the saved origin across a multi-display setup by matching the display whose
    /// `visibleFrame` contains the saved panel center (falling back to largest intersection, then
    /// nearest display if a monitor was disconnected) and clamping cleanly inside that display.
    public func restoreOrigin(
        panelSize: CGSize,
        visibleFrames: [CGRect],
        safeInset: CGFloat = 12.0
    ) -> RestoredOrigin? {
        guard let raw = loadRawOrigin() else { return nil }
        let validFrames = visibleFrames.enumerated().filter { !$0.element.isEmpty }
        guard !validFrames.isEmpty else { return nil }

        let savedRect = CGRect(origin: raw, size: panelSize)
        let savedCenter = CGPoint(x: savedRect.midX, y: savedRect.midY)

        let matched: (offset: Int, element: CGRect)
        if let containing = validFrames.first(where: { $0.element.contains(savedCenter) }) {
            matched = containing
        } else if let overlapping = validFrames
            .map({ entry -> (entry: (offset: Int, element: CGRect), area: CGFloat) in
                let intersection = entry.element.intersection(savedRect)
                let area: CGFloat = intersection.isNull ? 0 : intersection.width * intersection.height
                return (entry, area)
            })
            .filter({ $0.area > 0 })
            .max(by: { $0.area < $1.area })?.entry
        {
            matched = overlapping
        } else {
            matched = validFrames.min(by: { lhs, rhs in
                Self.squaredDistance(from: savedCenter, to: lhs.element)
                    < Self.squaredDistance(from: savedCenter, to: rhs.element)
            }) ?? validFrames[0]
        }

        let clamped = MascotBehaviorEngine.clampOrigin(
            raw,
            panelSize: panelSize,
            visibleFrame: matched.element,
            safeInset: safeInset
        )
        return RestoredOrigin(
            origin: clamped,
            screenIndex: matched.offset,
            visibleFrame: matched.element
        )
    }

    private static func squaredDistance(from point: CGPoint, to rect: CGRect) -> CGFloat {
        let clampedX = min(max(point.x, rect.minX), rect.maxX)
        let clampedY = min(max(point.y, rect.minY), rect.maxY)
        let dx = point.x - clampedX
        let dy = point.y - clampedY
        return dx * dx + dy * dy
    }
}
