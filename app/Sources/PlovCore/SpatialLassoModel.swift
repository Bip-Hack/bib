import CoreGraphics
import Foundation

/// A single timestamped cursor point recorded during a User-to-AI Spatial Lasso gesture.
public struct LassoStrokePoint: Sendable, Equatable {
    /// Global CoreGraphics top-left display point (matches `AXUIElement` coordinate space).
    public let cgPoint: CGPoint
    /// System uptime in seconds when this point was sampled.
    public let timestamp: TimeInterval

    public init(cgPoint: CGPoint, timestamp: TimeInterval) {
        self.cgPoint = cgPoint
        self.timestamp = timestamp
    }
}

/// Lifecycle phase of Bib's User-to-AI Spatial Lasso ink gesture.
public enum SpatialLassoPhase: Sendable, Equatable {
    case idle
    /// Hotkey is held (`⌃⌥` or `⌥Space`) and cursor movement paints luminous ink.
    case drawing
    /// Hotkey released with a valid lasso stroke; ink gently fades out while engine resolves target.
    case resolving(releasedAt: TimeInterval)
}

/// Pure value-type state machine & geometry helper for HeyClicky-style User-to-AI Spatial Lasso.
///
/// While the user holds the hotkey (`⌃⌥` or `⌥Space`) and glides the cursor around an on-screen
/// element, this model filters high-frequency mouse samples into a smooth stroke, computes the
/// exact CG global bounding box for AX element intersection, and manages graceful fade-out.
public struct SpatialLassoSession: Sendable, Equatable {
    public private(set) var phase: SpatialLassoPhase = .idle
    public private(set) var points: [LassoStrokePoint] = []
    public private(set) var totalPathLength: CGFloat = 0
    public private(set) var resolvedRect: TargetRect?
    public private(set) var matchedLabel: String?

    /// Minimum cursor travel (points) before a hold gesture counts as an intentional spatial lasso.
    public let activationTravelThreshold: CGFloat
    /// Minimum spacing between consecutive recorded samples to keep quadratic splines smooth.
    public let minSampleSpacing: CGFloat
    /// Maximum stored points to bound memory and 60fps Canvas stroke cost.
    public let maxPoints: Int
    /// Fade-out duration in seconds after releasing the lasso hotkey.
    public let fadeOutDuration: TimeInterval

    public init(
        activationTravelThreshold: CGFloat = 24,
        minSampleSpacing: CGFloat = 3.0,
        maxPoints: Int = 240,
        fadeOutDuration: TimeInterval = 0.72
    ) {
        self.activationTravelThreshold = max(8, activationTravelThreshold)
        self.minSampleSpacing = max(1, minSampleSpacing)
        self.maxPoints = max(32, maxPoints)
        self.fadeOutDuration = max(0.15, fadeOutDuration)
    }

    /// True once the user has glided far enough to commit a visible lasso stroke.
    public var hasMeaningfulStroke: Bool {
        guard points.count >= 3 else { return false }
        if totalPathLength >= activationTravelThreshold {
            return true
        }
        guard let box = boundingCGRect else { return false }
        return max(box.width, box.height) >= 18
    }

    public var isVisible: Bool {
        switch phase {
        case .idle:
            return false
        case .drawing:
            return hasMeaningfulStroke
        case .resolving:
            return hasMeaningfulStroke
        }
    }

    /// Tight bounding rectangle of the drawn stroke in global CoreGraphics top-left coordinates.
    public var boundingCGRect: CGRect? {
        guard let first = points.first else { return nil }
        var minX = first.cgPoint.x
        var maxX = first.cgPoint.x
        var minY = first.cgPoint.y
        var maxY = first.cgPoint.y

        for sample in points.dropFirst() {
            minX = min(minX, sample.cgPoint.x)
            maxX = max(maxX, sample.cgPoint.x)
            minY = min(minY, sample.cgPoint.y)
            maxY = max(maxY, sample.cgPoint.y)
        }

        // Pad near-linear underlines or small circles slightly so AX intersection stays forgiving.
        let rawW = maxX - minX
        let rawH = maxY - minY
        let padX: CGFloat = rawW < 20 ? 12 : 4
        let padY: CGFloat = rawH < 20 ? 12 : 4
        return CGRect(
            x: minX - padX,
            y: minY - padY,
            width: max(16, rawW + padX * 2),
            height: max(16, rawH + padY * 2)
        )
    }

    /// Centroid (mean point) of the drawn stroke in global CG top-left coordinates.
    public var centroidCGPoint: CGPoint? {
        guard !points.isEmpty else { return nil }
        var sumX: CGFloat = 0
        var sumY: CGFloat = 0
        for sample in points {
            sumX += sample.cgPoint.x
            sumY += sample.cgPoint.y
        }
        let count = CGFloat(points.count)
        return CGPoint(x: sumX / count, y: sumY / count)
    }

    /// Returns a `TargetRect` ready to send over HTTP to `/api/command` or `/api/voice/stream-turn`.
    public var lassoTargetRect: TargetRect? {
        guard hasMeaningfulStroke, let box = boundingCGRect else { return nil }
        return TargetRect(
            x: Double(box.origin.x.rounded()),
            y: Double(box.origin.y.rounded()),
            width: Double(box.size.width.rounded()),
            height: Double(box.size.height.rounded())
        )
    }

    /// Begins a new lasso recording anchored at the initial cursor location.
    public mutating func begin(at cgPoint: CGPoint, timestamp: TimeInterval) {
        phase = .drawing
        points = [LassoStrokePoint(cgPoint: cgPoint, timestamp: timestamp)]
        totalPathLength = 0
        resolvedRect = nil
        matchedLabel = nil
    }

    /// Appends a live cursor position while holding the lasso hotkey.
    /// Returns `true` when the point was accepted into the stroke.
    @discardableResult
    public mutating func append(cgPoint: CGPoint, timestamp: TimeInterval) -> Bool {
        guard phase == .drawing else { return false }
        guard cgPoint.x.isFinite && cgPoint.y.isFinite else { return false }

        if let last = points.last {
            let delta = hypot(cgPoint.x - last.cgPoint.x, cgPoint.y - last.cgPoint.y)
            guard delta >= minSampleSpacing else { return false }
            totalPathLength += delta
        }

        points.append(LassoStrokePoint(cgPoint: cgPoint, timestamp: timestamp))
        if points.count > maxPoints {
            points.removeFirst(points.count - maxPoints)
        }
        return true
    }

    /// Finalizes the lasso when the hotkey is released.
    /// Returns the global `TargetRect` when the stroke exceeded the activation threshold, or `nil`.
    @discardableResult
    public mutating func finish(at timestamp: TimeInterval) -> TargetRect? {
        guard phase == .drawing else { return nil }
        guard let rect = lassoTargetRect else {
            reset()
            return nil
        }
        resolvedRect = rect
        phase = .resolving(releasedAt: timestamp)
        return rect
    }

    /// Records the matched AX element label once the engine responds.
    public mutating func setMatchedLabel(_ label: String?) {
        matchedLabel = label
    }

    /// Evaluates fade opacity (`0...1`) at wall time `now`. Returns `0` once fade completes.
    public func opacity(at now: TimeInterval) -> Double {
        switch phase {
        case .idle:
            return 0
        case .drawing:
            return hasMeaningfulStroke ? 1.0 : 0.0
        case .resolving(let releasedAt):
            let elapsed = max(0, now - releasedAt)
            let progress = min(1.0, elapsed / fadeOutDuration)
            // Ease-out dissolve: stays crisp briefly so user sees spatial lock, then vanishes cleanly.
            return pow(1.0 - progress, 1.8)
        }
    }

    /// Returns true once a resolving lasso has completely faded out and can be cleared.
    public func isFadeComplete(at now: TimeInterval) -> Bool {
        guard case .resolving(let releasedAt) = phase else { return false }
        return (now - releasedAt) >= fadeOutDuration
    }

    public mutating func reset() {
        phase = .idle
        points.removeAll(keepingCapacity: false)
        totalPathLength = 0
        resolvedRect = nil
        matchedLabel = nil
    }
}
