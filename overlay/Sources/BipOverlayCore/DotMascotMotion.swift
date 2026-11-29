import CoreGraphics
import Foundation

// MARK: - Bip, the blue dot: motion model
//
// Everything that moves on the blue dot mascot is decided here, as a deterministic function of
// time and a small input. The painter in the app target only draws the resulting `DotPose`.
// The model integrates in fixed 1/120 s sub-steps, so springs behave the same at any frame rate.

/// What the dot is doing with its body when the app's behavior engine drives it.
public enum DotBehavior: String, Sendable, CaseIterable {
    case none, walking, lookingAround, celebrating, yawning, dozing, dragged, flung, dizzy, landing, spinning
}

/// One idle gag. They come out of a shuffled bag, never the same twice in a row.
public enum DotGag: String, Sendable, CaseIterable {
    case wink, crossEyed, jellySquish, hop, doubleHop, peek, roll, shakeOff, sneeze, lookAround
}

public struct DotMotionInput: Sendable, Equatable {
    public var mood: MascotMood
    /// Toward the cursor: `dx` right, `dy` down, length `<= 1`.
    public var look: CGVector
    /// Microphone level `0...1`.
    public var audioLevel: Double
    /// Set by the app's behavior engine. `listening`, `thinking`, `acting` and `blocked` win over it.
    public var behavior: DotBehavior
    /// `-1` left ... `+1` right.
    public var facing: Double
    /// Velocity of the mascot window, design units per second.
    public var velocity: CGVector
    /// Rapid drag-shake intensity `0...1`.
    public var shakeIntensity: Double
    /// Screen-edge bonk impact pulse `0...1`.
    public var bonkImpulse: Double
    /// Silent action-success micro-cue envelope `0...1` (G38, settles in `< 300 ms`).
    public var silentAckPulse: Double
    /// macOS Reduce Motion: no shake or shiver on a block (the red tint and the stern face stay).
    public var reduceMotion: Bool

    public init(
        mood: MascotMood,
        look: CGVector = .zero,
        audioLevel: Double = 0,
        behavior: DotBehavior = .none,
        facing: Double = 0,
        velocity: CGVector = .zero,
        shakeIntensity: Double = 0.0,
        bonkImpulse: Double = 0.0,
        silentAckPulse: Double = 0.0,
        reduceMotion: Bool = false
    ) {
        self.reduceMotion = reduceMotion
        self.mood = mood
        self.look = look
        self.audioLevel = audioLevel
        self.behavior = behavior
        self.facing = facing
        self.velocity = velocity
        self.shakeIntensity = shakeIntensity
        self.bonkImpulse = bonkImpulse
        self.silentAckPulse = silentAckPulse
    }
}

/// Everything the painter needs for one frame. Lengths are design units of a 100 x 100 square.
public struct DotPose: Sendable, Equatable {
    public struct Ripple: Sendable, Equatable {
        /// `0...1`; a guard hair's length is multiplied by `1 + 0.9 x amplitude x wave`.
        public var amplitude: Double
        /// Radians; the wave travels round the rim as it grows.
        public var phase: Double

        public init(amplitude: Double = 0, phase: Double = 0) {
            self.amplitude = amplitude
            self.phase = phase
        }
    }

    /// Units above the ground, never negative.
    public var hop = 0.0
    /// Squash and stretch; `scaleX == 1 + (1 - scaleY) * 0.75` keeps the volume.
    public var scaleY = 1.0
    public var scaleX = 1.0
    /// Radians about the ground contact point.
    public var lean = 0.0
    /// Radians about the centre of the ball (the face rides the surface).
    public var roll = 0.0
    public var shiftX = 0.0
    /// Uniform scale, `1.09` on guard.
    public var grow = 1.0
    /// `0` blue ... `1` crimson.
    public var red = 0.0
    /// `0` soft fur ... `1` spikes; overshoots to about `1.25`.
    public var bristle = 0.0
    /// Where the tips of the guard hairs are blown to (follow-through).
    public var furWind = CGVector.zero
    public var furRipple = Ripple()
    /// The face slides sideways on the ball for a 3/4 view.
    public var faceOffsetX = 0.0
    /// Where the eyes point, length `<= 1`.
    public var look = CGVector.zero
    /// `0...1`, eyes pulled toward the nose.
    public var cross = 0.0
    public var eyeScale = 1.0
    /// `0` closed ... `1` open.
    public var lidLeft = 1.0
    public var lidRight = 1.0
    public var squint = 0.0
    /// `0...1`, slanted lids and brows.
    public var angry = 0.0
    /// `0...1`, arc eyes above `0.5`.
    public var happy = 0.0
    /// `0` awake, about `0.5` drowsy (flat upper lids), `1` asleep (closed arcs).
    public var sleepy = 0.0
    /// `0...1`, animated spinning spiral eyes & wavy cartoon mouth above `0.35`.
    public var dizzy = 0.0
    public var mouthOpen = 0.0
    public var mouthWide = 0.5
    public var smile = 0.0
    public var frown = 0.0
    /// Scale of the eye further from the viewer while the face is turned.
    public var farEyeScale = 1.0

    public init() {}

    /// The neutral pose: blue, round, eyes open, no mouth.
    public static let rest = DotPose()

    /// True when every number is finite.
    public var isFinite: Bool {
        let values = [
            hop, scaleY, scaleX, lean, roll, shiftX, grow, red, bristle,
            Double(furWind.dx), Double(furWind.dy), furRipple.amplitude, furRipple.phase,
            faceOffsetX, Double(look.dx), Double(look.dy), cross, eyeScale, lidLeft, lidRight,
            squint, angry, happy, sleepy, dizzy, mouthOpen, mouthWide, smile, frown, farEyeScale,
        ]
        return values.allSatisfy(\.isFinite)
    }
}

// MARK: - Small numeric tools

private struct DotRandom: Sendable {
    private var state: UInt64

    init(seed: UInt64) { state = seed &+ 0x1234_5678_9ABC_DEF1 }

    /// SplitMix64, uniform in `0..<1`.
    mutating func next() -> Double {
        state &+= 0x9E37_79B9_7F4A_7C15
        var z = state
        z = (z ^ (z >> 30)) &* 0xBF58_476D_1CE4_E5B9
        z = (z ^ (z >> 27)) &* 0x94D0_49BB_1331_11EB
        z ^= z >> 31
        return Double(z >> 11) / 9_007_199_254_740_992.0
    }

    mutating func range(_ low: Double, _ high: Double) -> Double { low + (high - low) * next() }

    mutating func int(_ low: Int, _ high: Int) -> Int { low + min(high - low, Int(next() * Double(high - low + 1))) }
}

/// A damped spring integrated with semi-implicit Euler.
private struct DotSpring: Sendable {
    var x: Double
    var v = 0.0

    init(_ x: Double) { self.x = x }

    mutating func step(to target: Double, k: Double, d: Double, h: Double, snap: Bool) {
        if snap {
            x = target
            v = 0.0
            return
        }
        v += (-k * (x - target) - d * v) * h
        x += v * h
        if !x.isFinite || !v.isFinite {
            x = target
            v = 0.0
        }
    }

}

private func dotClamp(_ value: Double, _ low: Double, _ high: Double) -> Double {
    guard value.isFinite else { return min(max(0.0, low), high) }
    return min(max(value, low), high)
}

private func dotSmooth(_ value: Double) -> Double {
    let x = dotClamp(value, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)
}

/// `0 -> 1 -> 0` over `duration` with soft edges of `edge` seconds.
private func dotBump(_ u: Double, _ duration: Double, edge: Double = 0.15) -> Double {
    guard u >= 0.0, u < duration else { return 0.0 }
    return dotSmooth(u / edge) * dotSmooth((duration - u) / edge)
}

// MARK: - The model

public struct DotMotionModel: Sendable {
    /// Fixed integration step.
    public static let step = 1.0 / 120.0
    /// The head shake on entering `blocked` (skipped under Reduce Motion).
    public static let blockedShakeDuration = 0.3
    static let blockedShakeHz = 10.0
    static let blockedShakeAmplitude = 4.5

    private enum SleepStage: Sendable { case awake, yawning, drowsy, asleep }

    private struct HopArc: Sendable {
        var start: Double
        var anticipation: Double
        var duration: Double
        var height: Double
    }

    private struct Blink: Sendable {
        var start: Double
        var stretch: Double
        var rightDelay: Double
    }

    // Clocks
    private var lastTime: TimeInterval?
    private var accumulator = 0.0
    private var clock = 0.0
    private var rng: DotRandom

    // What he is doing
    private var mood = MascotMood.idle
    private var moodAt = 0.0
    private var behavior = DotBehavior.none
    private var behaviorAt = 0.0
    private var gag: DotGag?
    private var gagAt = 0.0
    private var gagStage = 0
    private var gagDirection = 1.0
    private var nextGagAt = 4.0
    private var gagBag: [DotGag] = []
    private var lastGag: DotGag?
    private var sleep = SleepStage.awake
    private var yawnAt = -10.0
    private var stillFor = 0.0
    private var stillAnchor = CGVector.zero
    private var happyUntil = -10.0
    private var startleUntil = -10.0
    private var exhaleAt = -10.0
    private var entranceAt = -10.0

    // Springs and followers
    private var sy = DotSpring(1.0)
    private var lean = DotSpring(0.0)
    private var tilt = DotSpring(0.0)
    private var bristle = DotSpring(0.0)
    private var eyeScale = DotSpring(1.0)
    private var lookX = DotSpring(0.0)
    private var lookY = DotSpring(0.0)
    private var mouth = DotSpring(0.0)
    private var windX = DotSpring(0.0)
    private var windY = DotSpring(0.0)
    private var face = DotSpring(0.0)
    private var shift = 0.0
    private var rollScript = 0.0
    private var slowLook = CGVector.zero
    private var cross = 0.0
    private var squint = 0.0
    private var red = 0.0
    private var angry = 0.0
    private var happy = 0.0
    private var sleepy = 0.0
    private var dizzy = 0.0
    private var lastBonkImpulse = 0.0
    private var silentAck = 0.0
    private var smile = 0.0
    private var frown = 0.0
    private var mouthWide = 0.5
    private var lidBase = 1.0
    private var lidRightBase = 1.0
    private var audio = 0.0
    private var flare = 0.0
    private var rippleAmplitude = 0.0
    private var ripplePhase = 0.0
    private var breathPhase = 0.0
    private var actingWeight = 0.0

    // Scripted motion
    private var hopArc: HopArc?
    private var queuedHop: (at: Double, height: Double)?
    private var hopNow = 0.0
    private var spinAt: Double?
    private var spinDuration = 0.5
    private var walkPhase = 0.0
    private var blinks: [Blink] = []
    private var nextBlinkAt = 2.0
    private var gazeAnchor = CGVector.zero
    private var previousLook = CGVector.zero
    private var lookSpeed = 0.0
    private var lookImpulseAt = -10.0
    private var bodyPoint = CGVector.zero
    private var bodyVelocity = CGVector.zero
    private var thinkingBeat = -1
    private var celebrateHopAt = 0.0

    // Speech
    private var syllableStart = 0.0
    private var syllableEnd = 0.0
    private var syllableOpen = 0.0
    private var syllableWide = 0.5
    private var speechNextAt = 0.0
    private var wordLeft = 0
    private var phraseLeft = 0
    private var phraseEndAt = -10.0
    private var nod = 1.0
    private var wordFresh = true

    private var pose = DotPose.rest

    /// The gag in flight, if any.
    public private(set) var currentGag: DotGag?
    /// How many gags have started since the model was created.
    public private(set) var gagsStarted = 0

    public init(seed: UInt64 = 7) {
        rng = DotRandom(seed: seed)
    }

    // MARK: Public API

    /// Moves the model to `time` and returns the pose there. The first call, a time that goes
    /// backwards or a gap above half a second settles: springs jump to their targets, no entrance
    /// beat is replayed and no gag is in flight.
    public mutating func advance(to time: TimeInterval, input: DotMotionInput) -> DotPose {
        let input = Self.sanitized(input)
        guard time.isFinite else { return pose }
        guard let last = lastTime, time >= last, time - last <= 0.5 else {
            lastTime = time
            settle(input)
            return pose
        }
        lastTime = time
        accumulator += time - last
        var guardCount = 0
        while accumulator >= Self.step, guardCount < 64 {
            accumulator -= Self.step
            guardCount += 1
            integrate(input, h: Self.step, snap: false)
        }
        if guardCount == 64 { accumulator = 0.0 }
        return pose
    }

    /// Forces a gag now (film tool and tests). It plays over whatever the dot is doing.
    public mutating func play(_ gag: DotGag) {
        begin(gag)
    }

    /// Idle, no gag in flight and every spring settled: the view may drop to a slow frame clock.
    public var isAtRest: Bool {
        guard mood == .idle, behavior == .none, gag == nil, hopArc == nil, queuedHop == nil else { return false }
        guard blinks.isEmpty, spinAt == nil, sleep != .yawning, walkPhase == 0.0 else { return false }
        guard clock >= happyUntil, clock >= startleUntil, clock - exhaleAt > 0.7 else { return false }
        guard red < 0.004, angry < 0.004, happy < 0.004, dizzy < 0.004, silentAck < 0.004, flare < 0.004, abs(rollScript) < 0.002 else { return false }
        guard abs(sy.v) < 0.05, abs(sy.x - 1.0) < 0.01, abs(lean.v) < 0.02, abs(lean.x) < 0.03 else { return false }
        guard abs(bristle.x) < 0.01, abs(bristle.v) < 0.1, abs(mouth.x) < 0.02, abs(tilt.x) < 0.01 else { return false }
        guard abs(windX.x) < 0.05, abs(windY.x) < 0.05, abs(windX.v) < 0.6, abs(windY.v) < 0.6 else { return false }
        guard abs(lookX.v) < 0.4, abs(lookY.v) < 0.4, abs(eyeScale.x - 1.0) < 0.01, abs(face.x) < 0.05 else { return false }
        return true
    }

    // MARK: Input

    private static func sanitized(_ input: DotMotionInput) -> DotMotionInput {
        var out = input
        var dx = Double(input.look.dx)
        var dy = Double(input.look.dy)
        if !dx.isFinite || !dy.isFinite {
            dx = 0.0
            dy = 0.0
        }
        let length = hypot(dx, dy)
        if !length.isFinite {
            dx = 0.0
            dy = 0.0
        } else if length > 1.0 {
            dx /= length
            dy /= length
        }
        out.look = CGVector(dx: dx, dy: dy)
        out.audioLevel = dotClamp(input.audioLevel, 0.0, 1.0)
        out.facing = dotClamp(input.facing, -1.0, 1.0)
        out.velocity = CGVector(
            dx: dotClamp(Double(input.velocity.dx), -4000.0, 4000.0),
            dy: dotClamp(Double(input.velocity.dy), -4000.0, 4000.0)
        )
        out.shakeIntensity = dotClamp(input.shakeIntensity, 0.0, 1.0)
        out.bonkImpulse = dotClamp(input.bonkImpulse, 0.0, 1.0)
        out.silentAckPulse = dotClamp(input.silentAckPulse, 0.0, 1.0)
        return out
    }

    // MARK: Settling

    private mutating func settle(_ input: DotMotionInput) {
        accumulator = 0.0
        mood = input.mood
        moodAt = clock - 10.0
        behavior = Self.effective(input.behavior, for: input.mood)
        behaviorAt = clock - 10.0
        gag = nil
        currentGag = nil
        hopArc = nil
        queuedHop = nil
        hopNow = 0.0
        spinAt = nil
        walkPhase = 0.0
        blinks = []
        nextBlinkAt = clock + rng.range(3.0, 6.0)
        nextGagAt = clock + rng.range(3.5, 7.0)
        sleep = behavior == .dozing ? .asleep : (behavior == .yawning ? .drowsy : .awake)
        yawnAt = clock - 10.0
        stillFor = 0.0
        stillAnchor = input.look
        happyUntil = clock - 10.0
        startleUntil = clock - 10.0
        exhaleAt = clock - 10.0
        entranceAt = clock - 10.0
        flare = 0.0
        lastBonkImpulse = input.bonkImpulse
        silentAck = input.mood == .blocked ? 0.0 : input.silentAckPulse
        thinkingBeat = -1
        previousLook = input.look
        gazeAnchor = input.look
        lookSpeed = 0.0
        celebrateHopAt = clock + 1.2
        // A settled talker is caught mid-syllable, so a single frame still reads as speech.
        syllableStart = clock
        syllableEnd = clock + 0.3
        syllableOpen = 0.6
        syllableWide = 0.7
        speechNextAt = clock + 0.3
        wordLeft = 2
        phraseLeft = 6
        phraseEndAt = clock - 10.0
        integrate(input, h: 0.0, snap: true)
    }

    private static func effective(_ behavior: DotBehavior, for mood: MascotMood) -> DotBehavior {
        mood == .idle || mood == .speaking ? behavior : .none
    }

    // MARK: Events

    private mutating func startHop(height: Double, anticipation: Double) {
        guard hopArc == nil else { return }
        let duration = 0.44 * (max(height, 1.0) / 11.0).squareRoot()
        hopArc = HopArc(start: clock, anticipation: anticipation, duration: duration, height: height)
        if anticipation > 0.0 { sy.v -= 1.3 }
    }

    private mutating func blink(at start: Double, stretch: Double = 1.0) {
        guard blinks.count < 4 else { return }
        blinks.append(Blink(start: start, stretch: stretch, rightDelay: rng.next() < 0.2 ? 0.03 : 0.0))
    }

    private mutating func wake(startle: Bool, look: CGVector) {
        let wasSleepy = sleep != .awake
        sleep = .awake
        stillFor = 0.0
        stillAnchor = look
        guard wasSleepy else { return }
        nextGagAt = clock + rng.range(3.5, 7.0)
        guard startle else { return }
        sleepy = 0.0
        startleUntil = clock + 0.3
        if mood != .blocked, mood != .listening { startHop(height: 5.0, anticipation: 0.0) }
    }

    private mutating func enter(_ next: MascotMood, look: CGVector, silentAckPulse: Double) {
        let previous = mood
        mood = next
        moodAt = clock
        gag = nil
        currentGag = nil
        thinkingBeat = -1
        if next != .idle { wake(startle: true, look: look) }
        switch next {
        case .idle:
            stillFor = 0.0
            stillAnchor = look
            nextGagAt = clock + rng.range(3.5, 7.0)
            nextBlinkAt = clock + rng.range(1.2, 3.0)
            if previous == .acting, silentAckPulse > 0.0 {
                // G38: quiet action completion plays the crisp < 300 ms micro-nod instead of the 900 ms celebration hop.
                break
            } else if previous == .acting || previous == .speaking {
                happyUntil = clock + 0.9
                startHop(height: 6.0, anticipation: 0.0)
                flare = max(flare, 0.12)
            } else if previous == .blocked {
                exhaleAt = clock
                blink(at: clock + 0.3, stretch: 2.6)
            }
        case .listening:
            entranceAt = clock
            startHop(height: 9.0, anticipation: 0.07)
        case .thinking:
            sy.v -= 1.2
        case .acting:
            sy.v += 0.9
        case .speaking:
            sy.v += 1.2
            speechNextAt = clock + 0.06
            syllableEnd = clock
            wordLeft = 0
            phraseLeft = 0
            phraseEndAt = clock - 10.0
        case .blocked:
            blinks = []
            hopArc = nil
            queuedHop = nil
            spinAt = nil
            happyUntil = clock - 10.0
            sy.v = 0.0
        }
    }

    private mutating func enter(_ next: DotBehavior, look: CGVector) {
        let previous = behavior
        behavior = next
        behaviorAt = clock
        if next != .none {
            gag = nil
            currentGag = nil
        }
        // The host engine plays its own yawns and naps: any behavior restarts his own doze timers.
        stillFor = 0.0
        stillAnchor = look
        if sleep != .awake, next != .dozing, next != .yawning {
            let wasHosted = previous == .dozing || previous == .yawning
            sleep = .awake
            if wasHosted { blink(at: clock + 0.05) } else { startleUntil = clock + 0.3 }
        }
        switch next {
        case .none:
            nextGagAt = clock + rng.range(3.5, 7.0)
            stillFor = 0.0
            stillAnchor = look
        case .walking, .lookingAround:
            break
        case .dragged:
            sy.v += 1.4
        case .flung:
            sy.v += 1.8
            flare = max(flare, 0.25)
        case .dizzy:
            flare = max(flare, 0.22)
        case .celebrating:
            startHop(height: 8.0, anticipation: 0.08)
            spinAt = clock + 0.08
            spinDuration = 0.6
            celebrateHopAt = clock + 1.5
        case .yawning:
            sleep = .yawning
            yawnAt = clock
        case .dozing:
            sleep = .asleep
        case .landing:
            sy.v = -5.3
            flare = max(flare, 0.34)
            blink(at: clock + 0.02)
        case .spinning:
            startHop(height: 6.0, anticipation: 0.0)
            spinAt = clock
            spinDuration = 0.5
        }
    }

    private mutating func begin(_ next: DotGag) {
        gag = next
        currentGag = next
        lastGag = next
        gagAt = clock
        gagStage = 0
        gagDirection = rng.next() < 0.5 ? -1.0 : 1.0
        gagsStarted += 1
        switch next {
        case .jellySquish:
            sy.v = -2.8
        case .hop:
            startHop(height: 11.0, anticipation: 0.09)
        case .doubleHop:
            startHop(height: 7.0, anticipation: 0.09)
        default:
            break
        }
    }

    private static func duration(of gag: DotGag) -> Double {
        switch gag {
        case .wink: 0.4
        case .crossEyed: 1.2
        case .jellySquish: 1.0
        case .hop: 1.25
        case .doubleHop: 1.7
        case .peek: 1.3
        case .roll: 1.6
        case .shakeOff: 0.5
        case .sneeze: 1.5
        case .lookAround: 1.55
        }
    }

    private mutating func drawGag() -> DotGag {
        if gagBag.isEmpty {
            var bag = DotGag.allCases
            var index = bag.count - 1
            while index > 0 {
                let other = rng.int(0, index)
                bag.swapAt(index, other)
                index -= 1
            }
            // `popLast` takes from the end: keep the previous gag away from it.
            if bag.count > 1, bag[bag.count - 1] == lastGag { bag.swapAt(0, bag.count - 1) }
            gagBag = bag
        }
        if gagBag.count > 1, gagBag[gagBag.count - 1] == lastGag { gagBag.swapAt(0, gagBag.count - 1) }
        return gagBag.popLast() ?? .wink
    }

    // MARK: One step

    private mutating func integrate(_ input: DotMotionInput, h: Double, snap: Bool) {
        clock += h
        let t = clock
        let look = input.look

        func gain(_ timeConstant: Double) -> Double { snap ? 1.0 : 1.0 - exp(-h / timeConstant) }
        func ramp(_ value: Double, to target: Double, up: Double, down: Double) -> Double {
            if snap { return target }
            return value < target ? min(target, value + h / up) : max(target, value - h / down)
        }

        if !snap {
            if input.mood != mood { enter(input.mood, look: look, silentAckPulse: input.silentAckPulse) }
            let wanted = Self.effective(input.behavior, for: mood)
            if wanted != behavior { enter(wanted, look: look) }
        }
        let ts = t - moodAt
        let tb = t - behaviorAt

        audio += (input.audioLevel - audio) * gain(0.08)
        let lookStep = hypot(Double(look.dx - previousLook.dx), Double(look.dy - previousLook.dy))
        if h > 0.0 { lookSpeed += (lookStep / h - lookSpeed) * gain(0.05) }
        let lookDelta = CGVector(dx: look.dx - previousLook.dx, dy: look.dy - previousLook.dy)
        previousLook = look

        // Targets
        var tSy = 1.0
        var tLean = 0.0
        var tEye = 1.0
        var tSquint = 0.0
        var tCross = 0.0
        var tShift = 0.0
        var gazeX = 0.0
        var gazeY = 0.0
        var lookK = 1190.0
        var lookD = 46.0
        var tLid = 1.0
        var tLidRight = 1.0
        var lidTime = 0.035
        var tMouth = 0.0
        var tWide = 0.5
        var tSmile = 0.0
        var tFrown = 0.0
        var tHappy = 0.0
        var tSleepy = 0.0
        var tDizzy = 0.0
        var tBristle = 0.0
        var tFace = 0.0
        var tTilt = 0.0
        var tRed = 0.0
        var tAngry = 0.0
        var tGrow = 0.0
        var tRipple = 0.0
        var rippleRate = 1.5
        var addLean = 0.0
        var addShift = 0.0
        var addSy = 0.0
        var addHop = 0.0
        var addBristle = 0.0
        var tRoll = 0.0
        var windBiasX = 0.0
        var windBiasY = 0.0
        var breathPeriod = 4.0
        var breathAmount = 0.02
        var blinkEvery = 1.0
        var blinking = true

        // 1. Mood
        switch mood {
        case .idle:
            tRipple = 0.07
            gazeX = Double(look.dx) * 0.85 + sin(t * 0.5) * 0.2
            gazeY = Double(look.dy) * 0.85 + sin(t * 0.37) * 0.12
            if behavior == .none {
                let moved = hypot(Double(look.dx - stillAnchor.dx), Double(look.dy - stillAnchor.dy))
                if moved > (sleep == .awake ? 0.05 : 0.35) {
                    wake(startle: true, look: look)
                } else {
                    stillFor += h
                }
                if sleep == .awake, stillFor >= 25.0, gag == nil, hopArc == nil, t >= happyUntil, input.silentAckPulse <= 0.0 {
                    sleep = .yawning
                    yawnAt = t
                } else if sleep == .drowsy, stillFor >= 40.0 {
                    sleep = .asleep
                }
                if sleep == .awake, gag == nil, hopArc == nil, t >= nextGagAt, t >= happyUntil, t - exhaleAt > 1.6, input.silentAckPulse <= 0.0, !snap {
                    begin(drawGag())
                }
            }
            if t < happyUntil {
                tHappy = 1.0
                tSmile = 1.0
                tRipple = 0.5
                rippleRate = 22.0
            }
            if t - exhaleAt < 0.6 {
                let u = t - exhaleAt
                addSy -= 0.06 * dotSmooth(u / 0.1) * (1.0 - dotSmooth((u - 0.1) / 0.5))
            }
        case .listening:
            let u = t - entranceAt
            tSy = 1.0 + 0.06 * audio
            tEye = u < 0.3 ? 1.3 : 1.22
            tLean = 0.06 + 0.03 * sin(t * 1.1)
            gazeX = 0.08 + Double(look.dx) * 0.25
            gazeY = -0.3 + Double(look.dy) * 0.15
            tRipple = 0.1 + 0.9 * audio
            rippleRate = 9.0
            blinkEvery = 2.2
        case .thinking:
            let beat = Int(ts / 0.15)
            let side = beat % 2 == 0 ? -1.0 : 1.0
            if beat != thinkingBeat {
                thinkingBeat = beat
                if !snap { flare = max(flare, 0.09) }
            }
            tSy = 0.95 + 0.018 * side
            tSquint = 0.5
            gazeX = side * 0.85
            gazeY = -0.55
            lookK = 3200.0
            lookD = 84.0
            tLean = 0.02 * side
            breathAmount = 0.006
            blinkEvery = 1.6
        case .acting:
            gazeX = Double(look.dx)
            gazeY = Double(look.dy)
            tLean = Double(slowLook.dx) * 0.17
            tShift = Double(slowLook.dx) * 2.0
            tSy = 1.0 + max(0.0, -Double(look.dy)) * 0.05
            tEye = 1.08
            if lookSpeed > 2.5, t - lookImpulseAt > 0.4, !snap {
                lookImpulseAt = t
                sy.v -= 0.9
            }
            if lookSpeed > 2.5, h > 0.0 {
                windBiasX -= dotClamp(Double(lookDelta.dx) / h * 0.7, -3.0, 3.0)
                windBiasY -= dotClamp(Double(lookDelta.dy) / h * 0.7, -3.0, 3.0)
            }
        case .speaking:
            gazeX = Double(look.dx) * 0.7 + sin(t * 0.8) * 0.15
            gazeY = Double(look.dy) * 0.7
            if !snap, t >= speechNextAt {
                if phraseLeft <= 0 {
                    phraseLeft = rng.int(5, 9)
                    wordLeft = min(rng.int(2, 4), phraseLeft)
                }
                let stressed = wordFresh
                wordFresh = false
                syllableStart = t
                syllableEnd = t + rng.range(0.09, 0.2)
                syllableOpen = [0.35, 0.6, 1.0][rng.int(0, 2)]
                syllableWide = [0.3, 0.7, 1.0][rng.int(0, 2)]
                if stressed {
                    syllableOpen = max(syllableOpen, 0.6)
                    sy.v += 0.55
                    nod = -nod
                }
                wordLeft -= 1
                phraseLeft -= 1
                if phraseLeft <= 0 {
                    speechNextAt = syllableEnd + rng.range(0.28, 0.45)
                    phraseEndAt = syllableEnd
                    wordFresh = true
                } else if wordLeft <= 0 {
                    speechNextAt = syllableEnd + rng.range(0.06, 0.12)
                    wordLeft = min(rng.int(2, 4), phraseLeft)
                    wordFresh = true
                } else {
                    speechNextAt = syllableEnd
                }
            }
            if t < syllableEnd {
                let f = (t - syllableStart) / max(0.01, syllableEnd - syllableStart)
                tMouth = f < 0.66 ? syllableOpen : syllableOpen * 0.1
                tWide = syllableWide
            }
            tLean = 0.03 * nod
            if t >= phraseEndAt + 0.03, t < phraseEndAt + 0.27 {
                tSquint = 0.45
                tSmile = 0.75
            }
        case .blocked:
            tRed = 1.0
            tAngry = 1.0
            tGrow = 1.0
            tFrown = 1.0
            tEye = 0.95
            blinking = false
            breathPeriod = 5.0
            breathAmount = 0.012
            tBristle = 1.0
            addBristle = 0.04 * sin(t * 2.0 * .pi * 1.4) * dotSmooth((ts - 0.3) / 0.3)
            if hypot(Double(look.dx), Double(look.dy)) < 0.15 {
                gazeX = -0.7
                gazeY = -0.3
            } else {
                gazeX = Double(look.dx)
                gazeY = Double(look.dy)
            }
            lookK = 2400.0
            lookD = 70.0
            if !input.reduceMotion {
                // The startled "no!" head shake on a block: ~3 swings, fading out by 0.3 s.
                if ts < Self.blockedShakeDuration {
                    let fade = 1.0 - ts / Self.blockedShakeDuration
                    let wave = sin(ts * 2.0 * .pi * Self.blockedShakeHz)
                    addShift += Self.blockedShakeAmplitude * wave * fade
                    addLean += 0.06 * wave * fade
                }
                let swell = 0.6 + 0.4 * sin(t * 1.9)
                addShift += 0.25 * swell * sin(t * 2.0 * .pi * 28.0) * dotSmooth((ts - 0.25) / 0.2)
            }
        }

        // 2. Sleepiness (idle timeline or the behavior engine)
        if mood == .idle || mood == .speaking {
            switch sleep {
            case .awake:
                break
            case .yawning:
                let u = t - yawnAt
                if u >= 1.4 {
                    sleep = .drowsy
                } else {
                    let open = dotSmooth(u / 0.45) * (1.0 - dotSmooth((u - 1.0) / 0.35))
                    tMouth = 1.25 * open
                    tWide = 0.4
                    tLid = 1.0 - dotSmooth(u / 0.3) * (1.0 - dotSmooth((u - 1.15) / 0.25))
                    lidTime = 0.05
                    tSy = 1.0 + 0.06 * open - 0.05 * dotBump(u - 1.0, 0.4, edge: 0.18)
                    tLean = -0.04 * open
                    gazeY -= 0.2 * open
                    blinking = false
                }
            case .drowsy:
                tLid = 0.55
                tSleepy = 0.5
                lidTime = 0.25
                breathPeriod = 5.5
                breathAmount = 0.024
                blinkEvery = 1.6
                gazeX *= 0.4
                gazeY = gazeY * 0.4 + 0.15
            case .asleep:
                tLid = 0.0
                tSleepy = 1.0
                lidTime = 0.3
                breathPeriod = 6.0
                breathAmount = 0.035
                blinking = false
                gazeX = 0.0
                gazeY = 0.2
                tRipple = 0.05
            }
        }

        // 3. Behavior hints
        switch behavior {
        case .none, .yawning, .dozing:
            break
        case .walking:
            let facing = input.facing
            tFace = facing * 6.0
            tLean += 0.08 * facing
            gazeX += facing * 0.35
            windBiasX -= facing * 2.0
            walkPhase += h * 2.4
            if walkPhase >= 1.0 {
                walkPhase -= 1.0
                sy.v -= 1.3
            }
            addHop += 4.0 * 4.0 * walkPhase * (1.0 - walkPhase)
        case .lookingAround:
            let u = tb.truncatingRemainder(dividingBy: 1.9)
            lookAround(u, &gazeX, &gazeY, &tLean, &tFace)
        case .celebrating:
            tHappy = 1.0
            tSmile = 1.0
            tRipple = 0.45
            rippleRate = 20.0
            if !snap, t >= celebrateHopAt, hopArc == nil {
                celebrateHopAt = t + 1.1
                startHop(height: 5.0, anticipation: 0.07)
            }
        case .dragged:
            let shake = input.shakeIntensity
            let speed = hypot(Double(input.velocity.dx), Double(input.velocity.dy))
            tEye = 1.28
            tMouth = 0.55
            tWide = 0.14
            tSy = 1.115 + dotClamp((speed - 160.0) / 4000.0, 0.0, 0.045)
            breathAmount = 0.008
            // Full tilt at about 400 pt/s of a 136 pt mascot window (294 design units per second).
            tTilt = dotClamp(-Double(input.velocity.dx) * 0.0017, -0.5, 0.5)
            // Springy pendulum lean opposite horizontal drag velocity.
            tLean += dotClamp(-Double(input.velocity.dx) * 0.00055, -0.22, 0.22)
            windBiasX -= dotClamp(Double(input.velocity.dx) * 0.015, -4.5, 4.5)
            windBiasY -= dotClamp(Double(input.velocity.dy) * 0.015, -4.5, 4.5)
            if shake > 0.15 {
                tDizzy = max(tDizzy, dotClamp((shake - 0.15) / 0.65, 0.0, 1.0))
                addLean += 0.18 * shake * sin(t * 2.0 * .pi * 8.5)
                tRoll += 0.32 * shake * sin(t * 2.0 * .pi * 9.0)
                addSy += 0.05 * shake * sin(t * 2.0 * .pi * 11.0)
                tCross = max(tCross, shake * 0.85)
                tRipple = max(tRipple, 0.25 + 0.75 * shake)
                rippleRate = max(rippleRate, 26.0)
                tBristle = max(tBristle, 0.28 * shake)
                tMouth = max(tMouth, 0.55 + 0.25 * shake)
            }
            blinking = false
        case .flung:
            let vx = Double(input.velocity.dx)
            let vy = Double(input.velocity.dy)
            let speed = hypot(vx, vy)
            tEye = 1.32
            tMouth = 0.72
            tWide = 0.22
            tSy = 1.08 + min(0.10, speed / 1200.0)
            tTilt = dotClamp(-vx * 0.0022, -0.65, 0.65)
            tLean += dotClamp(vx * 0.0006, -0.26, 0.26)
            tRoll += sin(tb * 14.0) * 0.22 * min(1.0, speed / 350.0)
            windBiasX -= dotClamp(vx * 0.018, -4.8, 4.8)
            windBiasY -= dotClamp(vy * 0.018, -4.8, 4.8)
            tRipple = max(tRipple, 0.55)
            rippleRate = max(rippleRate, 24.0)
            blinking = false
        case .dizzy:
            let strength = max(input.shakeIntensity, dotClamp(1.0 - tb / 2.2, 0.0, 1.0))
            tDizzy = max(tDizzy, dotClamp(0.45 + 0.55 * strength, 0.0, 1.0))
            tLean += 0.16 * strength * sin(tb * 5.2)
            tRoll += 0.22 * strength * cos(tb * 4.8)
            tShift += 2.6 * strength * sin(tb * 4.5)
            tSy = 1.0 + 0.04 * strength * sin(tb * 9.0)
            gazeX = 0.65 * cos(tb * 7.5)
            gazeY = 0.55 * sin(tb * 7.5)
            tCross = 0.45 * strength
            tRipple = max(tRipple, 0.45 * strength)
            rippleRate = max(rippleRate, 18.0)
            tMouth = 0.25 * strength
            tWide = 0.35
            blinking = false
        case .landing:
            break
        case .spinning:
            if tb < 0.9 {
                tHappy = 1.0
                tSmile = 1.0
            }
        }
        // Screen-edge bonk jelly squash + stunned blink
        if !snap, input.bonkImpulse > 0.45, lastBonkImpulse <= 0.45 {
            sy.v = -6.2
            flare = max(flare, 0.55)
            blink(at: t, stretch: 1.5)
        }
        lastBonkImpulse = input.bonkImpulse
        if input.bonkImpulse > 0.05 {
            addSy -= 0.16 * input.bonkImpulse
            tSquint = max(tSquint, 0.55 * input.bonkImpulse)
            tRipple = max(tRipple, 0.85 * input.bonkImpulse)
            rippleRate = max(rippleRate, 28.0)
            tMouth = max(tMouth, 0.60 * input.bonkImpulse)
            tWide = 0.25
        }
        if behavior != .walking, walkPhase > 0.0 {
            // Finish the hop he is in, then stand.
            walkPhase += h * 2.4
            if walkPhase >= 1.0 {
                walkPhase = 0.0
                sy.v -= 1.3
            } else {
                addHop += 4.0 * 4.0 * walkPhase * (1.0 - walkPhase)
            }
        }
        if let start = spinAt {
            let u = (t - start) / spinDuration
            if u >= 1.0 {
                spinAt = nil
            } else if u > 0.0 {
                tRoll += 2.0 * .pi * dotSmooth(u)
            }
        }

        // 4. The gag in flight
        if let playing = gag {
            let u = t - gagAt
            if u >= Self.duration(of: playing) {
                gag = nil
                currentGag = nil
                nextGagAt = t + rng.range(3.5, 7.0)
            } else {
                switch playing {
                case .wink:
                    tLidRight = u < 0.26 ? 0.0 : 1.0
                    tSmile = dotBump(u, 0.4, edge: 0.1)
                    tLean += 0.04 * dotBump(u, 0.4, edge: 0.12)
                case .crossEyed:
                    tCross = dotBump(u, 1.2, edge: 0.18) > 0.3 ? 1.0 : 0.0
                    gazeX = 0.0
                    gazeY = -0.2
                case .jellySquish, .hop:
                    break
                case .doubleHop:
                    if gagStage == 0, hopArc == nil {
                        gagStage = 1
                        queuedHop = (t + 0.1, 10.0)
                    }
                case .peek:
                    let amount = dotBump(u, 1.3, edge: 0.2)
                    gazeX = gagDirection * 0.95 * (amount > 0.2 ? 1.0 : 0.0)
                    gazeY = -0.1
                    tLean += gagDirection * 0.14 * amount
                    tFace += gagDirection * 4.0 * (amount > 0.2 ? 1.0 : 0.0)
                case .roll:
                    let rock = sin(2.0 * .pi * u / 1.6) * dotBump(u, 1.6, edge: 0.25) * gagDirection
                    tRoll += 0.384 * rock
                    addShift += 4.0 * rock
                    gazeX += 0.3 * rock
                case .shakeOff:
                    let envelope = dotBump(u, 0.5, edge: 0.1)
                    addLean += 0.07 * envelope * sin(2.0 * .pi * 14.0 * u)
                    tBristle = max(tBristle, 0.35 * (u < 0.38 ? 1.0 : 0.0))
                    tLid = u < 0.42 ? 0.0 : 1.0
                    tRipple = 0.4
                    rippleRate = 30.0
                case .sneeze:
                    if u < 0.45 {
                        let inhale = dotSmooth(u / 0.45)
                        tSy = 1.0 + 0.05 * inhale
                        tSquint = 0.65 * inhale
                        tLean -= 0.06 * inhale
                        gazeY -= 0.35 * inhale
                        gazeX *= 1.0 - inhale
                    } else {
                        if gagStage == 0 {
                            gagStage = 1
                            sy.v = -4.3
                            flare = max(flare, 0.62)
                            startHop(height: 3.0, anticipation: 0.0)
                        }
                        if u < 0.75 {
                            tLid = 0.0
                            tLean += 0.09 * (1.0 - dotSmooth((u - 0.45) / 0.3))
                        } else if gagStage == 1 {
                            gagStage = 2
                            blink(at: t + 0.14)
                            blink(at: t + 0.42)
                        }
                    }
                case .lookAround:
                    lookAround(u, &gazeX, &gazeY, &tLean, &tFace)
                }
            }
        }

        // 5. A startle opens the eyes wide whatever else is going on
        if t < startleUntil {
            tEye = max(tEye, 1.3)
            tLid = 1.0
            lidTime = 0.03
            tSleepy = 0.0
        }

        // 5b. G38 silent action-success micro-nod + happy blink (< 300 ms, settles right back to calm rest)
        let ackTarget = mood == .blocked ? 0.0 : input.silentAckPulse
        if ackTarget > 0.01, sleep != .awake {
            wake(startle: false, look: look)
        }
        silentAck += (ackTarget - silentAck) * gain(0.010)
        if ackTarget == 0.0, silentAck < 0.005 {
            silentAck = 0.0
        }
        let ack = dotClamp(silentAck, 0.0, 1.0)
        if ack > 0.0 {
            addHop += 2.5 * ack
            addSy += 0.045 * ack
            addLean += 0.03 * ack
            gazeY += 0.14 * ack
            tRipple = max(tRipple, 0.22 * ack)
            rippleRate = max(rippleRate, 14.0)
        }

        // 6. Scripted hops
        var airStretch = 0.0
        hopNow = 0.0
        if let queued = queuedHop, hopArc == nil, t >= queued.at {
            queuedHop = nil
            startHop(height: queued.height, anticipation: 0.08)
        }
        if let arc = hopArc {
            let u = t - arc.start
            if u < arc.anticipation {
                tSy = min(tSy, 0.9)
            } else {
                let f = (u - arc.anticipation) / arc.duration
                if f >= 1.0 {
                    hopArc = nil
                    sy.v = -4.3 * dotClamp(arc.height / 11.0, 0.35, 1.1)
                    flare = max(flare, 0.1 * arc.height / 11.0)
                } else {
                    hopNow = arc.height * 4.0 * f * (1.0 - f)
                    airStretch = 0.025 * min(1.0, arc.height / 9.0)
                }
            }
        }
        tSy += airStretch
        if mood == .acting || actingWeight > 0.01 {
            actingWeight += ((mood == .acting ? 1.0 : 0.0) - actingWeight) * gain(mood == .blocked ? 0.02 : 0.15)
            addHop += actingWeight * 0.6 * (1.0 - cos(2.0 * .pi * 2.2 * t))
        }

        // 7. Blinks
        if !blinking {
            nextBlinkAt = max(nextBlinkAt, t + 1.5)
        } else if t >= nextBlinkAt, !snap {
            blink(at: t)
            if rng.next() < 0.22 { blink(at: t + 0.27) }
            nextBlinkAt = t + rng.range(3.0, 6.0) * blinkEvery
        }
        gazeAnchor.dx += (gazeX - gazeAnchor.dx) * gain(0.6)
        gazeAnchor.dy += (gazeY - gazeAnchor.dy) * gain(0.6)
        if blinking, mood != .thinking, hypot(gazeX - gazeAnchor.dx, gazeY - gazeAnchor.dy) > 0.55 {
            gazeAnchor = CGVector(dx: gazeX, dy: gazeY)
            if blinks.isEmpty, !snap { blink(at: t) }
        }
        var blinkLeft = 1.0
        var blinkRight = 1.0
        blinks.removeAll { t > $0.start + $0.rightDelay + 0.16 * $0.stretch }
        for item in blinks {
            blinkLeft = min(blinkLeft, Self.lid((t - item.start) / item.stretch))
            blinkRight = min(blinkRight, Self.lid((t - item.start - item.rightDelay) / item.stretch))
        }

        // 8. Integrate
        breathPhase += h * 2.0 * .pi / breathPeriod
        if breathPhase > 2.0 * .pi { breathPhase -= 2.0 * .pi }
        let breath = sin(breathPhase)
        sy.step(to: tSy, k: 230.0, d: 11.0, h: h, snap: snap)
        lean.step(to: tLean, k: 130.0, d: 10.0, h: h, snap: snap)
        tilt.step(to: tTilt, k: 70.0, d: 5.5, h: h, snap: snap)
        eyeScale.step(to: tEye, k: 420.0, d: 22.0, h: h, snap: snap)
        lookX.step(to: gazeX, k: lookK, d: lookD, h: h, snap: snap)
        lookY.step(to: gazeY, k: lookK, d: lookD, h: h, snap: snap)
        mouth.step(to: tMouth, k: 2600.0, d: 72.0, h: h, snap: snap)
        face.step(to: tFace, k: 200.0, d: 26.0, h: h, snap: snap)
        slowLook.dx += (lookX.x - slowLook.dx) * gain(0.15)
        slowLook.dy += (lookY.x - slowLook.dy) * gain(0.15)
        shift += (tShift - shift) * gain(0.12)
        rollScript += (tRoll - rollScript) * gain(0.03)
        cross += (tCross - cross) * gain(0.07)
        squint += (tSquint - squint) * gain(0.07)
        sleepy += (tSleepy - sleepy) * gain(0.3)
        dizzy += (tDizzy - dizzy) * gain(0.08)
        smile += (tSmile - smile) * gain(0.06)
        frown = ramp(frown, to: tFrown, up: 0.08, down: 0.2)
        mouthWide += (tWide - mouthWide) * gain(0.03)
        lidBase += (tLid - lidBase) * gain(lidTime)
        lidRightBase += (tLidRight - lidRightBase) * gain(0.03)
        red = ramp(red, to: tRed, up: 0.08, down: 0.16)
        angry = ramp(angry, to: tAngry, up: 0.055, down: 0.22)
        happy = ramp(happy, to: tHappy, up: 0.07, down: 0.12)
        rippleAmplitude += (tRipple - rippleAmplitude) * gain(0.12)
        ripplePhase += h * rippleRate
        if ripplePhase > 2.0 * .pi * 64.0 { ripplePhase -= 2.0 * .pi * 64.0 }
        flare = snap ? 0.0 : flare * exp(-h / 0.11)
        bristle.step(to: max(tBristle, tGrow, flare * 1.6), k: 784.0, d: 24.3, h: h, snap: snap)

        // Follow-through: the guard hairs lag the body and settle in about 0.4 s.
        let hopOut = dotClamp(hopNow + addHop, 0.0, 14.0)
        let leanOut = dotClamp(lean.x + addLean, -0.5, 0.5)
        let shiftOut = dotClamp(shift + addShift, -6.0, 6.0)
        let point = CGVector(dx: shiftOut + sin(leanOut) * 30.0, dy: -hopOut)
        if snap || h <= 0.0 {
            bodyVelocity = .zero
        } else {
            let k = gain(0.03)
            bodyVelocity.dx += ((point.dx - bodyPoint.dx) / h - bodyVelocity.dx) * k
            bodyVelocity.dy += ((point.dy - bodyPoint.dy) / h - bodyVelocity.dy) * k
        }
        bodyPoint = point
        let windTargetX = dotClamp(-Double(bodyVelocity.dx) * 0.035 + windBiasX, -4.0, 4.0)
        let windTargetY = dotClamp(-Double(bodyVelocity.dy) * 0.035 + windBiasY, -4.0, 4.0)
        windX.step(to: windTargetX, k: 250.0, d: 14.0, h: h, snap: snap)
        windY.step(to: windTargetY, k: 250.0, d: 14.0, h: h, snap: snap)

        // 9. The pose
        var out = DotPose()
        out.hop = hopOut
        let breathing = breathAmount * breath
        out.scaleY = dotClamp(sy.x + addSy + breathing, 0.7, 1.2)
        out.scaleX = 1.0 + (1.0 - out.scaleY) * 0.75
        out.lean = leanOut
        out.roll = dotClamp(rollScript + tilt.x, -7.0, 7.0)
        out.shiftX = shiftOut
        let puff = dotClamp(bristle.x, -0.1, 1.3)
        out.grow = 1.0 + 0.09 * dotClamp(puff, 0.0, 1.3) * (tGrow > 0.0 ? 1.0 : red)
        out.red = dotSmooth(red)
        out.bristle = dotClamp(puff * (1.0 + addBristle), -0.1, 1.3)
        out.furWind = CGVector(dx: dotClamp(windX.x, -5.0, 5.0), dy: dotClamp(windY.x, -5.0, 5.0))
        out.furRipple = DotPose.Ripple(amplitude: dotClamp(rippleAmplitude, 0.0, 1.0), phase: ripplePhase)
        out.faceOffsetX = dotClamp(face.x, -7.0, 7.0)
        var lx = lookX.x
        var ly = lookY.x
        if !lx.isFinite || !ly.isFinite {
            lx = 0.0
            ly = 0.0
        }
        let length = hypot(lx, ly)
        if length > 1.0 {
            lx /= length
            ly /= length
        }
        out.look = CGVector(dx: lx, dy: ly)
        out.cross = dotClamp(cross, 0.0, 1.0)
        out.eyeScale = dotClamp(eyeScale.x, 0.7, 1.45)
        let ackLidLeft = 1.0 - 0.88 * ack
        let ackLidRight = 1.0 - 0.96 * ack
        out.lidLeft = dotClamp(min(lidBase, blinkLeft, ackLidLeft), 0.0, 1.0)
        out.lidRight = dotClamp(min(lidBase, lidRightBase, blinkRight, ackLidRight), 0.0, 1.0)
        out.squint = dotClamp(squint, 0.0, 1.0)
        out.angry = dotClamp(angry, 0.0, 1.0)
        out.happy = dotClamp(happy, 0.0, 1.0)
        out.sleepy = dotClamp(sleepy, 0.0, 1.0)
        out.dizzy = dotClamp(dizzy, 0.0, 1.0)
        out.mouthOpen = dotClamp(mouth.x, 0.0, 1.35)
        out.mouthWide = dotClamp(mouthWide, 0.0, 1.0)
        out.smile = dotClamp(max(smile, 0.92 * ack), 0.0, 1.0)
        out.frown = dotClamp(frown, 0.0, 1.0)
        out.farEyeScale = 1.0 - 0.12 * dotClamp(abs(face.x) / 6.0, 0.0, 1.0)
        Self.fit(&out)
        pose = out.isFinite ? out : .rest
    }

    /// Reach of the longest guard hair beyond the ball, wind included.
    public static func furReach(bristle: Double) -> Double {
        3.3 + 5.2 * max(0.0, bristle) + 2.5
    }

    /// The last line of defence: whatever the springs do, he stays inside the 100 x 100 square.
    private static func fit(_ pose: inout DotPose) {
        let radius = 30.0 * pose.grow
        let reach = furReach(bristle: pose.bristle) + 0.5
        let headroom = 91.0 - 2.0 * radius * pose.scaleY - reach
        if headroom < 0.0 {
            pose.scaleY = max(0.7, (91.0 - reach) / (2.0 * radius))
            pose.scaleX = 1.0 + (1.0 - pose.scaleY) * 0.75
            pose.hop = 0.0
        } else if pose.hop > headroom {
            pose.hop = headroom
        }
        let free = max(0.0, 50.0 - radius * pose.scaleX - reach)
        let swing = abs(sin(pose.lean)) * radius * pose.scaleY
        if swing > free {
            let limit = asin(min(1.0, free / (radius * pose.scaleY)))
            pose.lean = pose.lean < 0.0 ? -limit : limit
            pose.shiftX = 0.0
        } else if abs(pose.shiftX) > free - swing {
            pose.shiftX = pose.shiftX < 0.0 ? -(free - swing) : free - swing
        }
    }

    /// Left 0.5 s, right 0.5 s, up 0.4 s; the eyes snap and the body follows.
    private func lookAround(_ u: Double, _ gazeX: inout Double, _ gazeY: inout Double, _ tLean: inout Double, _ tFace: inout Double) {
        if u < 0.5 {
            gazeX = -0.9
            gazeY = -0.05
            tLean -= 0.07
            tFace -= 4.5
        } else if u < 1.0 {
            gazeX = 0.9
            gazeY = -0.05
            tLean += 0.07
            tFace += 4.5
        } else if u < 1.4 {
            gazeX = 0.0
            gazeY = -0.8
        }
    }

    /// Closes in 60 ms, opens in 100 ms.
    private static func lid(_ u: Double) -> Double {
        if u < 0.0 || u >= 0.16 { return 1.0 }
        if u < 0.06 { return 1.0 - dotSmooth(u / 0.06) }
        return dotSmooth((u - 0.06) / 0.1)
    }
}
