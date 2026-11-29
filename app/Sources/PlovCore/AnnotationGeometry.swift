import CoreGraphics
import Foundation

/// Pure geometry for a curved quadratic Bezier arrow pointing cleanly to a target rect edge.
public struct CurvedArrowGeometry: Sendable, Equatable {
    public let start: CGPoint
    public let control: CGPoint
    public let end: CGPoint
    public let tipAngleRadians: CGFloat
    public let leftWing: CGPoint
    public let rightWing: CGPoint

    public init(
        start: CGPoint,
        control: CGPoint,
        end: CGPoint,
        tipAngleRadians: CGFloat,
        leftWing: CGPoint,
        rightWing: CGPoint
    ) {
        self.start = start
        self.control = control
        self.end = end
        self.tipAngleRadians = tipAngleRadians
        self.leftWing = leftWing
        self.rightWing = rightWing
    }

    /// Evaluates the quadratic Bezier curve at `t` in `[0, 1]`.
    public func samplePoint(at t: CGFloat) -> CGPoint {
        let clamped = min(max(0, t), 1)
        let oneMinus = 1 - clamped
        let x = oneMinus * oneMinus * start.x
            + 2 * oneMinus * clamped * control.x
            + clamped * clamped * end.x
        let y = oneMinus * oneMinus * start.y
            + 2 * oneMinus * clamped * control.y
            + clamped * clamped * end.y
        return CGPoint(x: x, y: y)
    }

    /// Control point of the sub-curve covering `[0, t]` (de Casteljau split). A partly drawn
    /// shaft through `start -> partialControlPoint(t) -> samplePoint(t)` keeps the exact
    /// shape of the full curve instead of straightening while it grows.
    public func partialControlPoint(upTo t: CGFloat) -> CGPoint {
        let clamped = min(max(0, t), 1)
        return CGPoint(
            x: start.x + (control.x - start.x) * clamped,
            y: start.y + (control.y - start.y) * clamped
        )
    }

    /// Direction of travel at `t`, in radians. Falls back to the tip angle on a degenerate curve.
    public func tangentAngle(at t: CGFloat) -> CGFloat {
        let clamped = min(max(0, t), 1)
        // B'(t) = 2(1 - t)(control - start) + 2t(end - control)
        let dx = (1 - clamped) * (control.x - start.x) + clamped * (end.x - control.x)
        let dy = (1 - clamped) * (control.y - start.y) + clamped * (end.y - control.y)
        guard hypot(dx, dy) > 0.0001 else { return tipAngleRadians }
        return atan2(dy, dx)
    }

    /// Arrowhead wings for a head riding the drawing tip at `t`: the final wings rotated to the
    /// tangent at `t` and scaled by `scale` (0 hides the head, 1 is full size).
    public func headWings(at t: CGFloat, scale: CGFloat = 1) -> (left: CGPoint, right: CGPoint) {
        let tip = samplePoint(at: t)
        let rotation = tangentAngle(at: t) - tipAngleRadians
        let cosR = cos(rotation)
        let sinR = sin(rotation)
        let clampedScale = min(max(0, scale), 1)

        func place(_ wing: CGPoint) -> CGPoint {
            let vx = wing.x - end.x
            let vy = wing.y - end.y
            return CGPoint(
                x: tip.x + (vx * cosR - vy * sinR) * clampedScale,
                y: tip.y + (vx * sinR + vy * cosR) * clampedScale
            )
        }
        return (place(leftWing), place(rightWing))
    }
}

/// Pure geometry for an organic, hand-drawn-feel luminous ring framing a target rect.
public struct OrganicRingGeometry: Sendable, Equatable {
    /// Ordered waypoints around the padded loop (includes a gentle overstroke past 360 degrees).
    public let points: [CGPoint]
    /// Outer padded rect around the target element.
    public let boundingRect: CGRect

    public init(points: [CGPoint], boundingRect: CGRect) {
        self.points = points
        self.boundingRect = boundingRect
    }
}

/// Placement side chosen for a numbered step pill relative to its target control.
public enum StepBadgeSide: String, Sendable, Equatable, CaseIterable {
    case above
    case right
    case below
    case left
}

/// Computed screen-safe frame for a numbered step badge pill.
public struct StepBadgePlacement: Sendable, Equatable {
    public let frame: CGRect
    public let side: StepBadgeSide

    public init(frame: CGRect, side: StepBadgeSide) {
        self.frame = frame
        self.side = side
    }
}

/// Pure, unit-testable geometry helpers for Plov's on-screen drawing & teaching overlay.
public enum AnnotationGeometry {
    /// Computes a graceful curved Bezier arrow pointing to `targetRect`'s outer perimeter.
    ///
    /// - Parameters:
    ///   - fromRect: Previous step's local rect, or `nil` for step 1 (uses `defaultOrigin` or an ergonomic offset).
    ///   - targetRect: Target AX element rect in local overlay coordinates.
    ///   - defaultOrigin: Optional Plovik anchor (e.g., top-center notch) when `fromRect` is `nil`.
    ///   - screenSize: Size of the current screen overlay canvas.
    ///   - topSafeInset: Top clearance for MacBook notch / menu bar.
    ///   - targetPadding: Outward gap around `targetRect` so the arrowhead never covers button text.
    ///   - headLength: Length of arrowhead wings in points.
    ///   - headHalfAngleRadians: Half-spread angle of the arrowhead wings.
    public static func curvedArrow(
        fromRect: CGRect?,
        to targetRect: CGRect,
        defaultOrigin: CGPoint? = nil,
        screenSize: CGSize,
        topSafeInset: CGFloat = 0,
        targetPadding: CGFloat = 10,
        headLength: CGFloat = 12,
        headHalfAngleRadians: CGFloat = .pi / 6
    ) -> CurvedArrowGeometry {
        let safeBounds = ScreenCoordinateMapper.safeOverlayBounds(
            screenSize: screenSize,
            topSafeInset: topSafeInset,
            edgeMargin: 12
        )

        let rawStart: CGPoint
        if let fromRect {
            let fromCenter = CGPoint(x: fromRect.midX, y: fromRect.midY)
            let toCenter = CGPoint(x: targetRect.midX, y: targetRect.midY)
            if hypot(toCenter.x - fromCenter.x, toCenter.y - fromCenter.y) < 12 {
                // Guard against degenerate overlapping rects
                rawStart = fallbackEntryOrigin(for: targetRect, safeBounds: safeBounds)
            } else {
                rawStart = perimeterAnchor(
                    of: fromRect.insetBy(dx: -6, dy: -6),
                    toward: toCenter
                )
            }
        } else if let defaultOrigin {
            let targetCenter = CGPoint(x: targetRect.midX, y: targetRect.midY)
            let dist = hypot(targetCenter.x - defaultOrigin.x, targetCenter.y - defaultOrigin.y)
            if dist > 260 {
                // Keep step-1 arrows crisp and readable rather than spanning an entire 5K screen.
                let unitX = (defaultOrigin.x - targetCenter.x) / dist
                let unitY = (defaultOrigin.y - targetCenter.y) / dist
                rawStart = CGPoint(
                    x: targetCenter.x + unitX * 150,
                    y: targetCenter.y + unitY * 150
                )
            } else if dist < 44 {
                rawStart = fallbackEntryOrigin(for: targetRect, safeBounds: safeBounds)
            } else {
                rawStart = defaultOrigin
            }
        } else {
            rawStart = fallbackEntryOrigin(for: targetRect, safeBounds: safeBounds)
        }

        let start = clampPoint(rawStart, to: safeBounds)
        let paddedTarget = targetRect.insetBy(dx: -targetPadding, dy: -targetPadding)
        let end = clampPoint(
            perimeterAnchor(of: paddedTarget, toward: start),
            to: CGRect(origin: .zero, size: screenSize)
        )

        let dx = end.x - start.x
        let dy = end.y - start.y
        let distance = max(1, hypot(dx, dy))

        // Unit perpendicular normal to chord.
        let perpX = -dy / distance
        let perpY = dx / distance
        let arcLift = min(max(distance * 0.22, 18), 76)
        let mid = CGPoint(x: (start.x + end.x) * 0.5, y: (start.y + end.y) * 0.5)

        let candidateA = CGPoint(x: mid.x + perpX * arcLift, y: mid.y + perpY * arcLift)
        let candidateB = CGPoint(x: mid.x - perpX * arcLift, y: mid.y - perpY * arcLift)

        // Prefer the bow that stays comfortably inside safe screen bounds.
        let control: CGPoint
        if safeBounds.contains(candidateA) {
            control = candidateA
        } else if safeBounds.contains(candidateB) {
            control = candidateB
        } else {
            control = clampPoint(candidateA, to: safeBounds)
        }

        // Exact derivative of quadratic Bezier at t = 1 is 2 * (end - control).
        var tangentDX = end.x - control.x
        var tangentDY = end.y - control.y
        if hypot(tangentDX, tangentDY) < 0.001 {
            tangentDX = dx
            tangentDY = dy
        }
        let tipAngle = atan2(tangentDY, tangentDX)

        let leftWing = CGPoint(
            x: end.x - headLength * cos(tipAngle - headHalfAngleRadians),
            y: end.y - headLength * sin(tipAngle - headHalfAngleRadians)
        )
        let rightWing = CGPoint(
            x: end.x - headLength * cos(tipAngle + headHalfAngleRadians),
            y: end.y - headLength * sin(tipAngle + headHalfAngleRadians)
        )

        return CurvedArrowGeometry(
            start: start,
            control: control,
            end: end,
            tipAngleRadians: tipAngle,
            leftWing: leftWing,
            rightWing: rightWing
        )
    }

    /// Generates an organic, hand-drawn-feel elliptical ring around `targetRect` with a subtle
    /// deterministic wobble seeded by `seed` and a gentle overstroke past full closure.
    public static func organicRing(
        around targetRect: CGRect,
        seed: Int = 1,
        paddingX: CGFloat = 11,
        paddingY: CGFloat = 9,
        sampleCount: Int = 36
    ) -> OrganicRingGeometry {
        let samples = max(12, sampleCount)
        let expanded = targetRect.insetBy(dx: -paddingX, dy: -paddingY)
        let rx = max(14, expanded.width * 0.5)
        let ry = max(12, expanded.height * 0.5)
        let center = CGPoint(x: expanded.midX, y: expanded.midY)

        // Subtle deterministic phase so each step ring feels freshly drawn without jittering per frame.
        let phase = Double(seed) * 1.17
        let startAngle = -Double.pi * 0.72 + Double(seed % 3) * 0.14
        let totalSweep = Double.pi * 2.08 // gentle 4% hand-drawn closure overlap

        var pts: [CGPoint] = []
        pts.reserveCapacity(samples + 1)

        for i in 0...samples {
            let progress = Double(i) / Double(samples)
            let theta = startAngle + totalSweep * progress
            // Use a superellipse (exponent ~2.5) blended with gentle harmonic hand-drawn wobble
            // so wide rectangular buttons get a natural hugging loop rather than a bloated oval.
            let cosT = cos(theta)
            let sinT = sin(theta)
            let superCos = (cosT >= 0 ? 1.0 : -1.0) * pow(abs(cosT), 0.78)
            let superSin = (sinT >= 0 ? 1.0 : -1.0) * pow(abs(sinT), 0.78)
            let wobble = 1.0 + 0.028 * sin(theta * 2.0 + phase) + 0.016 * cos(theta * 3.0 - phase * 0.6)
            let x = center.x + CGFloat(superCos * wobble) * rx
            let y = center.y + CGFloat(superSin * wobble) * ry
            pts.append(CGPoint(x: x, y: y))
        }

        return OrganicRingGeometry(points: pts, boundingRect: expanded)
    }

    /// Computes a crisp, non-clipping, non-occluding frame for a numbered step badge pill.
    ///
    /// Evaluates candidate sides around `targetRect` (above, right, below, left), never clips
    /// off-screen or under the MacBook notch / menu bar, avoids covering `targetRect`, and
    /// avoids colliding with previously placed sibling step badges.
    public static func placeStepBadge(
        for targetRect: CGRect,
        badgeSize: CGSize,
        screenSize: CGSize,
        topSafeInset: CGFloat = 0,
        avoiding existingBadgeRects: [CGRect] = [],
        gap: CGFloat = 10,
        edgeMargin: CGFloat = 12
    ) -> StepBadgePlacement {
        let safe = ScreenCoordinateMapper.safeOverlayBounds(
            screenSize: screenSize,
            topSafeInset: topSafeInset,
            edgeMargin: edgeMargin
        )

        let clampedWidth = min(badgeSize.width, max(40, safe.width))
        let clampedHeight = min(badgeSize.height, max(20, safe.height))
        let size = CGSize(width: clampedWidth, height: clampedHeight)

        let paddedTarget = targetRect.insetBy(dx: -4, dy: -4)

        func clampX(_ rawX: CGFloat) -> CGFloat {
            min(max(rawX, safe.minX), max(safe.minX, safe.maxX - size.width))
        }

        func clampY(_ rawY: CGFloat) -> CGFloat {
            min(max(rawY, safe.minY), max(safe.minY, safe.maxY - size.height))
        }

        let candidates: [(StepBadgeSide, CGRect)] = [
            // 1. Above, aligned with target leading edge
            (.above, CGRect(
                x: clampX(targetRect.minX),
                y: targetRect.minY - gap - size.height,
                width: size.width,
                height: size.height
            )),
            // 2. Above, centered over target
            (.above, CGRect(
                x: clampX(targetRect.midX - size.width * 0.5),
                y: targetRect.minY - gap - size.height,
                width: size.width,
                height: size.height
            )),
            // 3. To the right of target
            (.right, CGRect(
                x: targetRect.maxX + gap,
                y: clampY(targetRect.midY - size.height * 0.5),
                width: size.width,
                height: size.height
            )),
            // 4. Below, aligned with target leading edge
            (.below, CGRect(
                x: clampX(targetRect.minX),
                y: targetRect.maxY + gap,
                width: size.width,
                height: size.height
            )),
            // 5. Below, centered under target
            (.below, CGRect(
                x: clampX(targetRect.midX - size.width * 0.5),
                y: targetRect.maxY + gap,
                width: size.width,
                height: size.height
            )),
            // 6. To the left of target
            (.left, CGRect(
                x: targetRect.minX - gap - size.width,
                y: clampY(targetRect.midY - size.height * 0.5),
                width: size.width,
                height: size.height
            ))
        ]

        // Pick the first candidate strictly inside safe bounds that avoids both the target and sibling badges.
        for (side, rect) in candidates {
            let fitsInsideSafe = safe.contains(rect)
            let coversTarget = rect.intersects(paddedTarget)
            let hitsSibling = existingBadgeRects.contains { $0.insetBy(dx: -4, dy: -4).intersects(rect) }
            if fitsInsideSafe && !coversTarget && !hitsSibling {
                return StepBadgePlacement(frame: rect, side: side)
            }
        }

        // Second pass: allow sibling nudge if no zero-overlap spot existed, still strictly avoiding target & edges.
        for (side, rect) in candidates {
            if safe.contains(rect) && !rect.intersects(paddedTarget) {
                return StepBadgePlacement(frame: rect, side: side)
            }
        }

        // Fallback: clamp best candidate inside safe bounds with minimum overlap area against target + siblings.
        var bestPlacement = StepBadgePlacement(
            frame: CGRect(x: clampX(targetRect.minX), y: clampY(targetRect.maxY + gap), width: size.width, height: size.height),
            side: .below
        )
        var bestPenalty = CGFloat.greatestFiniteMagnitude

        for (side, rawRect) in candidates {
            let clamped = CGRect(
                x: clampX(rawRect.minX),
                y: clampY(rawRect.minY),
                width: size.width,
                height: size.height
            )
            let targetOverlap = intersectionArea(clamped, paddedTarget) * 10.0
            let siblingOverlap = existingBadgeRects.reduce(CGFloat(0)) { partial, sibling in
                partial + intersectionArea(clamped, sibling)
            }
            let penalty = targetOverlap + siblingOverlap
            if penalty < bestPenalty {
                bestPenalty = penalty
                bestPlacement = StepBadgePlacement(frame: clamped, side: side)
            }
        }

        return bestPlacement
    }

    /// Computes where the ray from `rect`'s center toward `externalPoint` exits `rect`'s boundary.
    public static func perimeterAnchor(of rect: CGRect, toward externalPoint: CGPoint) -> CGPoint {
        let cx = rect.midX
        let cy = rect.midY
        let dx = externalPoint.x - cx
        let dy = externalPoint.y - cy
        let halfW = max(1, rect.width * 0.5)
        let halfH = max(1, rect.height * 0.5)

        if abs(dx) < 0.001 && abs(dy) < 0.001 {
            return CGPoint(x: rect.minX, y: cy)
        }

        let scaleX = abs(dx) > 0.001 ? halfW / abs(dx) : .greatestFiniteMagnitude
        let scaleY = abs(dy) > 0.001 ? halfH / abs(dy) : .greatestFiniteMagnitude
        let t = min(scaleX, scaleY)

        return CGPoint(x: cx + dx * t, y: cy + dy * t)
    }

    private static func fallbackEntryOrigin(for targetRect: CGRect, safeBounds: CGRect) -> CGPoint {
        // Approach from upper-left unless too close to left/top edge, then mirror gracefully.
        let preferLeft = targetRect.minX - safeBounds.minX > 120
        let preferAbove = targetRect.minY - safeBounds.minY > 96
        let offsetX: CGFloat = preferLeft ? -105 : 105
        let offsetY: CGFloat = preferAbove ? -72 : 72
        return CGPoint(
            x: targetRect.midX + offsetX,
            y: targetRect.midY + offsetY
        )
    }

    private static func clampPoint(_ point: CGPoint, to rect: CGRect) -> CGPoint {
        guard rect.width > 0, rect.height > 0 else { return point }
        return CGPoint(
            x: min(max(point.x, rect.minX), rect.maxX),
            y: min(max(point.y, rect.minY), rect.maxY)
        )
    }

    private static func intersectionArea(_ lhs: CGRect, _ rhs: CGRect) -> CGFloat {
        let overlap = lhs.intersection(rhs)
        guard !overlap.isNull, !overlap.isEmpty else { return 0 }
        return overlap.width * overlap.height
    }
}
