import CoreGraphics
import Foundation

/// Pure value-type Bezier trajectory for Bib's flying cursor buddy.
/// Computes distance-scaled swoop arcs with smooth ease-out kinematics, tangent heading,
/// dynamic bank tilt, and a luminous comet glow tail that retracts cleanly on landing.
public struct BezierFlightPath: Sendable, Equatable {
    public let origin: CGPoint
    public let control: CGPoint
    public let destination: CGPoint
    public let duration: TimeInterval
    public let startedAt: TimeInterval

    public init(
        origin: CGPoint,
        control: CGPoint,
        destination: CGPoint,
        duration: TimeInterval,
        startedAt: TimeInterval
    ) {
        self.origin = origin
        self.control = control
        self.destination = destination
        self.duration = max(0.05, duration)
        self.startedAt = startedAt
    }

    /// Distance-scaled quadratic Bezier arc between `origin` and `destination` that bows
    /// organically inside `safeBounds` so Bib never clips into the MacBook notch or edges.
    public static func make(
        from origin: CGPoint,
        to destination: CGPoint,
        safeBounds: CGRect,
        startedAt: TimeInterval
    ) -> BezierFlightPath {
        let dx = destination.x - origin.x
        let dy = destination.y - origin.y
        let distance = hypot(dx, dy)

        // Scale duration by travel distance (choreograph §4): crisp ~260ms hops, silky ~420ms cross-screen swoops.
        let duration = min(0.44, max(0.26, 0.23 + Double(distance) / 2600.0))

        let mid = CGPoint(x: (origin.x + destination.x) * 0.5, y: (origin.y + destination.y) * 0.5)
        let control: CGPoint
        if distance < 8 {
            control = mid
        } else {
            // Perpendicular bow proportional to distance, preferring an upward-sweeping arc when safe.
            let perpX = -dy / distance
            let perpY = dx / distance
            let lift = min(max(distance * 0.28, 36), 135)

            let candidateA = CGPoint(x: mid.x + perpX * lift, y: mid.y + perpY * lift)
            let candidateB = CGPoint(x: mid.x - perpX * lift, y: mid.y - perpY * lift)

            let aInside = safeBounds.contains(candidateA)
            let bInside = safeBounds.contains(candidateB)
            if aInside && bInside {
                // Prefer the arc whose apex lifts gently higher on screen (smaller Y in top-left coords).
                control = candidateA.y <= candidateB.y ? candidateA : candidateB
            } else if aInside {
                control = candidateA
            } else if bInside {
                control = candidateB
            } else {
                control = clamp(candidateA.y <= candidateB.y ? candidateA : candidateB, to: safeBounds)
            }
        }

        return BezierFlightPath(
            origin: origin,
            control: control,
            destination: destination,
            duration: duration,
            startedAt: startedAt
        )
    }

    /// Evaluates the quadratic Bezier curve position at normalized parameter `t` in `[0, 1]`.
    public func point(at t: CGFloat) -> CGPoint {
        let u = min(max(0, t), 1)
        let inv = 1 - u
        let x = inv * inv * origin.x + 2 * inv * u * control.x + u * u * destination.x
        let y = inv * inv * origin.y + 2 * inv * u * control.y + u * u * destination.y
        return CGPoint(x: x, y: y)
    }

    /// Evaluates the derivative (tangent vector) of the quadratic Bezier curve at `t` in `[0, 1]`.
    public func tangent(at t: CGFloat) -> CGVector {
        let u = min(max(0, t), 1)
        let inv = 1 - u
        let dx = 2 * inv * (control.x - origin.x) + 2 * u * (destination.x - control.x)
        let dy = 2 * inv * (control.y - origin.y) + 2 * u * (destination.y - control.y)
        return CGVector(dx: dx, dy: dy)
    }

    /// Evaluates Bib's live position, tangent angle, comet tail trim, and landing settle at wall time `now`.
    public func sample(at now: TimeInterval, reduceMotion: Bool = false) -> FlightSample {
        if reduceMotion {
            return FlightSample(
                position: destination,
                tangentAngleRadians: Self.angle(from: origin, to: destination),
                progress: 1.0,
                trailTrimStart: 1.0,
                trailTrimEnd: 1.0,
                trailOpacity: 0.0,
                bankTiltDegrees: 0.0,
                speedFactor: 0.0,
                isSettled: true
            )
        }

        let elapsed = max(0, now - startedAt)
        let rawT = min(1.0, elapsed / duration)
        // Strong quintic/cubic ease-out arrival: immediate frame-0 impulse, silky critically-damped settle.
        let eased = CGFloat(1.0 - pow(1.0 - rawT, 3.4))
        let pos = point(at: eased)
        let tan = tangent(at: eased)
        let tangentAngle = hypot(tan.dx, tan.dy) > 0.001
            ? atan2(tan.dy, tan.dx)
            : Self.angle(from: origin, to: destination)

        // Speed bell peaks early-mid flight and smoothly reaches 0 on landing.
        let speedFactor = CGFloat(sin(rawT * .pi)) * CGFloat(1.0 - rawT * 0.35)

        // Luminous comet trail stretches behind Bib mid-flight and retracts cleanly into Bib upon arrival.
        let trailSpan = min(0.58, 0.48 * CGFloat(sin(rawT * .pi)) + 0.08 * (1.0 - CGFloat(rawT)))
        let trailEnd = eased
        let trailStart = max(0, trailEnd - trailSpan)

        // Trail stays brightly visible during flight, then dissolves smoothly over the final 220ms after arrival.
        let postLandingElapsed = max(0, elapsed - duration)
        let postFade = max(0.0, 1.0 - postLandingElapsed / 0.22)
        let trailOpacity = rawT < 1.0
            ? Double(min(1.0, 0.25 + 0.75 * sin(rawT * .pi) + 0.35 * (1.0 - rawT)))
            : postFade * 0.45

        // Gentle aerodynamic lean into horizontal flight direction (capped at +/- 16 degrees).
        let horizontalSign: CGFloat = tan.dx >= 0 ? 1.0 : -1.0
        let bankTilt = Double(horizontalSign * min(16.0, speedFactor * 18.0))

        return FlightSample(
            position: pos,
            tangentAngleRadians: tangentAngle,
            progress: eased,
            trailTrimStart: trailStart,
            trailTrimEnd: trailEnd,
            trailOpacity: trailOpacity,
            bankTiltDegrees: bankTilt,
            speedFactor: speedFactor,
            isSettled: elapsed >= duration + 0.22
        )
    }

    private static func angle(from a: CGPoint, to b: CGPoint) -> CGFloat {
        let dx = b.x - a.x
        let dy = b.y - a.y
        guard hypot(dx, dy) > 0.001 else { return 0 }
        return atan2(dy, dx)
    }

    private static func clamp(_ p: CGPoint, to rect: CGRect) -> CGPoint {
        guard rect.width > 0, rect.height > 0 else { return p }
        return CGPoint(
            x: min(max(p.x, rect.minX), rect.maxX),
            y: min(max(p.y, rect.minY), rect.maxY)
        )
    }
}

/// Instantaneous sampled kinematics of Bib's flying cursor buddy at a single 60fps frame.
public struct FlightSample: Sendable, Equatable {
    public let position: CGPoint
    public let tangentAngleRadians: CGFloat
    public let progress: CGFloat
    public let trailTrimStart: CGFloat
    public let trailTrimEnd: CGFloat
    public let trailOpacity: Double
    public let bankTiltDegrees: Double
    public let speedFactor: CGFloat
    public let isSettled: Bool

    public init(
        position: CGPoint,
        tangentAngleRadians: CGFloat,
        progress: CGFloat,
        trailTrimStart: CGFloat,
        trailTrimEnd: CGFloat,
        trailOpacity: Double,
        bankTiltDegrees: Double,
        speedFactor: CGFloat,
        isSettled: Bool
    ) {
        self.position = position
        self.tangentAngleRadians = tangentAngleRadians
        self.progress = progress
        self.trailTrimStart = trailTrimStart
        self.trailTrimEnd = trailTrimEnd
        self.trailOpacity = trailOpacity
        self.bankTiltDegrees = bankTiltDegrees
        self.speedFactor = speedFactor
        self.isSettled = isSettled
    }
}

/// Screen-safe anchor & pointer angle for Bib's flying ghost beside a target `AXFrame`.
public struct FlyingBuddyLanding: Sendable, Equatable {
    /// Center position for Bib's ghost + pointer cluster in overlay local coordinates.
    public let anchor: CGPoint
    /// Rotation angle (radians, where 0 points right) aiming the pointer tip straight at the target.
    public let pointerAngleRadians: CGFloat
    /// Point on the target rect that Bib's eyes and pointer tip aim toward.
    public let lookTarget: CGPoint

    public init(anchor: CGPoint, pointerAngleRadians: CGFloat, lookTarget: CGPoint) {
        self.anchor = anchor
        self.pointerAngleRadians = pointerAngleRadians
        self.lookTarget = lookTarget
    }

    /// Chooses an unobstructed landing perch right outside `targetRect` (preferring bottom-right,
    /// mirroring cleanly to bottom-left / top-right / top-left near screen edges).
    public static func compute(
        for targetRect: CGRect,
        screenSize: CGSize,
        topSafeInset: CGFloat = 0,
        clearance: CGFloat = 28
    ) -> FlyingBuddyLanding {
        let safe = ScreenCoordinateMapper.safeOverlayBounds(
            screenSize: screenSize,
            topSafeInset: topSafeInset,
            edgeMargin: 28
        )
        let expanded = targetRect.insetBy(dx: -5, dy: -5)
        let lookTarget = CGPoint(x: expanded.midX, y: expanded.midY)

        let candidates: [CGPoint] = [
            // 1. Classic HeyClicky lower-right perch
            CGPoint(x: expanded.maxX + clearance, y: expanded.maxY + 18),
            // 2. Lower-left mirror if near right edge
            CGPoint(x: expanded.minX - clearance, y: expanded.maxY + 18),
            // 3. Upper-right if near bottom edge
            CGPoint(x: expanded.maxX + clearance, y: expanded.minY - 18),
            // 4. Upper-left fallback
            CGPoint(x: expanded.minX - clearance, y: expanded.minY - 18),
        ]

        let chosen = candidates.first(where: { safe.contains($0) })
            ?? CGPoint(
                x: min(max(candidates[0].x, safe.minX), safe.maxX),
                y: min(max(candidates[0].y, safe.minY), safe.maxY)
            )

        let angle = atan2(lookTarget.y - chosen.y, lookTarget.x - chosen.x)
        return FlyingBuddyLanding(
            anchor: chosen,
            pointerAngleRadians: angle,
            lookTarget: lookTarget
        )
    }
}
