import AppKit
import PlovCore
import SwiftUI

// Ported and adapted from vinzdg/codenotch (MIT License, Copyright (c) 2026 Vinz).
// Source files: SideNotchShape.swift, NotchMotion.swift, TooltipCard.swift, NotchHostingView.swift.
// See THIRD_PARTY_NOTICES.md at the repository root for full license text.

/// Codenotch-style black notch silhouette welded seamlessly to any of the four screen edges
/// (`top`, `right`, `bottom`, `left`), with curvature-ramped concave outer ears (`fluidTurn`)
/// that flow out of the display bezel and circular-arc inner corners.
struct CodenotchShape: Shape {
    var edge: NotchEdge = .top
    var curlRadius: CGFloat = 14
    var cornerRadius: CGFloat = 18
    var bezelHidden: CGFloat = 0
    var filletRamp: CGFloat = 0.5

    var animatableData: AnimatablePair<CGFloat, CGFloat> {
        get { AnimatablePair(cornerRadius, curlRadius) }
        set {
            cornerRadius = newValue.first
            curlRadius = newValue.second
        }
    }

    /// Cubic Bezier handle length tracing a quarter circle (`4/3 * tan(pi/8)`).
    static let circleReach: CGFloat = 0.5523

    func path(in rect: CGRect) -> Path {
        let depth = edge.isVertical ? rect.width : rect.height
        let length = edge.isVertical ? rect.height : rect.width
        guard depth > 0.5, length > 0.5 else { return Path() }

        let canonical = canonicalPath(in: CGRect(x: 0, y: 0, width: depth, height: length))
        return canonical
            .applying(Self.transform(for: edge, depth: depth))
            .applying(CGAffineTransform(translationX: rect.minX, y: rect.minY))
    }

    /// Maps canonical right-edge coordinates (`maxX` = bezel, `y` = along) onto any screen edge.
    static func transform(for edge: NotchEdge, depth: CGFloat) -> CGAffineTransform {
        switch edge {
        case .right:
            return .identity
        case .left:
            return CGAffineTransform(a: -1, b: 0, c: 0, d: 1, tx: depth, ty: 0)
        case .top:
            return CGAffineTransform(a: 0, b: -1, c: 1, d: 0, tx: 0, ty: depth)
        case .bottom:
            return CGAffineTransform(a: 0, b: 1, c: 1, d: 0, tx: 0, ty: 0)
        }
    }

    private func canonicalPath(in rect: CGRect) -> Path {
        let wantedCorner = max(0, min(cornerRadius, rect.width * 0.5))
        let hidden = max(0, min(bezelHidden, rect.width - wantedCorner))
        let curlDepth = max(0, min(curlRadius, rect.width - wantedCorner - hidden))
        let curlAlong = max(0, min(curlDepth, rect.height * 0.28))
        let corner = max(0, min(wantedCorner, (rect.height - curlAlong * 2) * 0.5))

        let bodyTop = rect.minY + curlAlong
        let bodyBottom = rect.maxY - curlAlong

        var path = Path()
        // Start on the physical screen bezel above the leading ear.
        path.move(to: CGPoint(x: rect.maxX, y: rect.minY))
        if hidden > 0 {
            path.addLine(to: CGPoint(x: rect.maxX - hidden, y: rect.minY))
        }

        // Curvature-ramped concave leading ear flaring smoothly out of the display bezel.
        if curlAlong > 0.001 && curlDepth > 0.001 {
            fluidTurn(
                &path,
                to: CGPoint(x: rect.maxX - hidden - curlDepth, y: bodyTop),
                leaving: CGVector(dx: 0, dy: 1),
                arriving: CGVector(dx: -1, dy: 0),
                ramp: filletRamp
            )
        }

        // Leading edge inward to the inner corner.
        path.addLine(to: CGPoint(x: rect.minX + corner, y: bodyTop))
        quarterTurn(
            &path,
            to: CGPoint(x: rect.minX, y: bodyTop + corner),
            leaving: CGVector(dx: -1, dy: 0),
            arriving: CGVector(dx: 0, dy: 1),
            radius: corner
        )

        // Far edge running parallel to the bezel.
        path.addLine(to: CGPoint(x: rect.minX, y: bodyBottom - corner))

        // Trailing inner corner.
        quarterTurn(
            &path,
            to: CGPoint(x: rect.minX + corner, y: bodyBottom),
            leaving: CGVector(dx: 0, dy: 1),
            arriving: CGVector(dx: 1, dy: 0),
            radius: corner
        )

        // Trailing edge back toward the bezel.
        path.addLine(to: CGPoint(x: rect.maxX - hidden - curlDepth, y: bodyBottom))

        // Curvature-ramped concave trailing ear flaring back into the display bezel.
        if curlAlong > 0.001 && curlDepth > 0.001 {
            fluidTurn(
                &path,
                to: CGPoint(x: rect.maxX - hidden, y: rect.maxY),
                leaving: CGVector(dx: 1, dy: 0),
                arriving: CGVector(dx: 0, dy: 1),
                ramp: filletRamp
            )
        }

        if hidden > 0 {
            path.addLine(to: CGPoint(x: rect.maxX, y: rect.maxY))
        }
        path.closeSubpath()
        return path
    }

    /// Curvature-ramped quarter turn from `codenotch` (`SideNotchShape.fluidTurn`) so concave
    /// bezel ears join the screen edge with zero curvature discontinuity.
    private func fluidTurn(
        _ path: inout Path,
        to: CGPoint,
        leaving: CGVector,
        arriving: CGVector,
        ramp: CGFloat
    ) {
        guard let from = path.currentPoint else { return }
        let alongReach = (to.x - from.x) * leaving.dx + (to.y - from.y) * leaving.dy
        let acrossReach = (to.x - from.x) * arriving.dx + (to.y - from.y) * arriving.dy
        guard abs(alongReach) > 0.001, abs(acrossReach) > 0.001 else {
            path.addLine(to: to)
            return
        }

        let p = min(max(ramp, 0), 0.5)
        let bend = (CGFloat.pi / 2) / (1 - p)
        let steps = 48
        var heading: CGFloat = 0
        var u: CGFloat = 0
        var v: CGFloat = 0
        var walk: [(CGFloat, CGFloat)] = []
        walk.reserveCapacity(steps + 1)
        walk.append((0, 0))

        for index in 0..<steps {
            let s = (CGFloat(index) + 0.5) / CGFloat(steps)
            let share: CGFloat = if p <= 0 {
                1
            } else if s < p {
                s / p
            } else if s > 1 - p {
                (1 - s) / p
            } else {
                1
            }
            heading += bend * share / CGFloat(steps)
            u += cos(heading) / CGFloat(steps)
            v += sin(heading) / CGFloat(steps)
            walk.append((u, v))
        }

        let (endU, endV) = walk[walk.count - 1]
        guard abs(endU) > 0.0001, abs(endV) > 0.0001 else {
            path.addLine(to: to)
            return
        }
        let alongScale = alongReach / endU
        let acrossScale = acrossReach / endV
        for (wu, wv) in walk.dropFirst() {
            path.addLine(
                to: CGPoint(
                    x: from.x + leaving.dx * wu * alongScale + arriving.dx * wv * acrossScale,
                    y: from.y + leaving.dy * wu * alongScale + arriving.dy * wv * acrossScale
                )
            )
        }
    }

    private func quarterTurn(
        _ path: inout Path,
        to: CGPoint,
        leaving: CGVector,
        arriving: CGVector,
        radius: CGFloat
    ) {
        guard radius > 0.001, let from = path.currentPoint else {
            path.addLine(to: to)
            return
        }
        let dx = to.x - from.x
        let dy = to.y - from.y
        let out = abs(dx * leaving.dx + dy * leaving.dy)
        let into = abs(dx * arriving.dx + dy * arriving.dy)
        guard out > 0.001, into > 0.001 else {
            path.addLine(to: to)
            return
        }
        path.addCurve(
            to: to,
            control1: CGPoint(
                x: from.x + leaving.dx * out * Self.circleReach,
                y: from.y + leaving.dy * out * Self.circleReach
            ),
            control2: CGPoint(
                x: to.x - arriving.dx * into * Self.circleReach,
                y: to.y - arriving.dy * into * Self.circleReach
            )
        )
    }
}

/// Unified spring motion vocabulary adapted from `codenotch`'s `NotchMotion.swift`.
enum CodenotchMotion {
    /// Fluid liquid unfold when waking from collapsed into peek, plan preview, or chat.
    static let unfold = Animation.spring(response: 0.44, dampingFraction: 0.78)
    /// Crisp critically-damped return into the display bezel.
    static let collapse = Animation.spring(response: 0.30, dampingFraction: 0.90)
    /// Content arriving slightly quicker than the outer black silhouette.
    static let contents = Animation.spring(response: 0.36, dampingFraction: 0.84)
    /// Hover tooltip gliding into view beside the notch.
    static let glide = Animation.spring(response: 0.38, dampingFraction: 0.86)
    /// Magnetic snap-to-edge settle after dragging across monitor edges.
    static let edgeSnap = Animation.spring(response: 0.38, dampingFraction: 0.80)
    /// Fast state crossfade inside an already-open surface.
    static let crossfade = Animation.easeInOut(duration: 0.16)

    static func respectingReduceMotion(_ animation: Animation, reduceMotion: Bool) -> Animation {
        reduceMotion ? .easeInOut(duration: 0.14) : animation
    }
}

/// Tangent-continuous speech-bubble tail adapted from `codenotch`'s `TooltipTail`.
struct CodenotchTooltipTail: Shape {
    let direction: NotchEdge.TooltipDirection

    func path(in rect: CGRect) -> Path {
        let tip: CGPoint
        let a: CGPoint
        let b: CGPoint
        let aShoulder: CGPoint
        let aTip: CGPoint
        let bTip: CGPoint
        let bShoulder: CGPoint

        switch direction {
        case .leading: // Card to the left of right-edge notch -> tip points right
            tip = CGPoint(x: rect.maxX, y: rect.midY)
            a = CGPoint(x: rect.minX, y: rect.minY)
            b = CGPoint(x: rect.minX, y: rect.maxY)
            aShoulder = CGPoint(x: rect.minX, y: rect.minY + rect.height * 0.25)
            aTip = CGPoint(x: rect.maxX - rect.width * 0.42, y: rect.midY - rect.height * 0.12)
            bTip = CGPoint(x: rect.maxX - rect.width * 0.42, y: rect.midY + rect.height * 0.12)
            bShoulder = CGPoint(x: rect.minX, y: rect.maxY - rect.height * 0.25)

        case .trailing: // Card to the right of left-edge notch -> tip points left
            tip = CGPoint(x: rect.minX, y: rect.midY)
            a = CGPoint(x: rect.maxX, y: rect.minY)
            b = CGPoint(x: rect.maxX, y: rect.maxY)
            aShoulder = CGPoint(x: rect.maxX, y: rect.minY + rect.height * 0.25)
            aTip = CGPoint(x: rect.minX + rect.width * 0.42, y: rect.midY - rect.height * 0.12)
            bTip = CGPoint(x: rect.minX + rect.width * 0.42, y: rect.midY + rect.height * 0.12)
            bShoulder = CGPoint(x: rect.maxX, y: rect.maxY - rect.height * 0.25)

        case .down: // Card below top-edge notch -> tip points up
            tip = CGPoint(x: rect.midX, y: rect.minY)
            a = CGPoint(x: rect.minX, y: rect.maxY)
            b = CGPoint(x: rect.maxX, y: rect.maxY)
            aShoulder = CGPoint(x: rect.minX + rect.width * 0.25, y: rect.maxY)
            aTip = CGPoint(x: rect.midX - rect.width * 0.12, y: rect.minY + rect.height * 0.42)
            bTip = CGPoint(x: rect.midX + rect.width * 0.12, y: rect.minY + rect.height * 0.42)
            bShoulder = CGPoint(x: rect.maxX - rect.width * 0.25, y: rect.maxY)

        case .up: // Card above bottom-edge notch -> tip points down
            tip = CGPoint(x: rect.midX, y: rect.maxY)
            a = CGPoint(x: rect.minX, y: rect.minY)
            b = CGPoint(x: rect.maxX, y: rect.minY)
            aShoulder = CGPoint(x: rect.minX + rect.width * 0.25, y: rect.minY)
            aTip = CGPoint(x: rect.midX - rect.width * 0.12, y: rect.maxY - rect.height * 0.42)
            bTip = CGPoint(x: rect.midX + rect.width * 0.12, y: rect.maxY - rect.height * 0.42)
            bShoulder = CGPoint(x: rect.maxX - rect.width * 0.25, y: rect.minY)
        }

        var path = Path()
        path.move(to: a)
        path.addCurve(to: tip, control1: aShoulder, control2: aTip)
        path.addCurve(to: b, control1: bTip, control2: bShoulder)
        path.closeSubpath()
        return path
    }

    static func size(for direction: NotchEdge.TooltipDirection) -> CGSize {
        switch direction {
        case .leading, .trailing: CGSize(width: 11, height: 22)
        case .up, .down: CGSize(width: 22, height: 11)
        }
    }
}

/// Seamless card + pointed tail silhouette adapted from `codenotch`'s `TooltipSilhouette`.
struct CodenotchTooltipSilhouette: Shape {
    let direction: NotchEdge.TooltipDirection
    var cornerRadius: CGFloat = 14

    func path(in rect: CGRect) -> Path {
        let tail = CodenotchTooltipTail.size(for: direction)
        let cardRect: CGRect
        let tailRect: CGRect

        switch direction {
        case .leading:
            cardRect = CGRect(x: rect.minX, y: rect.minY, width: max(0, rect.width - tail.width), height: rect.height)
            tailRect = CGRect(x: cardRect.maxX - 1, y: rect.midY - tail.height / 2, width: tail.width + 1, height: tail.height)
        case .trailing:
            tailRect = CGRect(x: rect.minX, y: rect.midY - tail.height / 2, width: tail.width + 1, height: tail.height)
            cardRect = CGRect(x: rect.minX + tail.width, y: rect.minY, width: max(0, rect.width - tail.width), height: rect.height)
        case .down:
            tailRect = CGRect(x: rect.midX - tail.width / 2, y: rect.minY, width: tail.width, height: tail.height + 1)
            cardRect = CGRect(x: rect.minX, y: rect.minY + tail.height, width: rect.width, height: max(0, rect.height - tail.height))
        case .up:
            cardRect = CGRect(x: rect.minX, y: rect.minY, width: rect.width, height: max(0, rect.height - tail.height))
            tailRect = CGRect(x: rect.midX - tail.width / 2, y: cardRect.maxY - 1, width: tail.width, height: tail.height + 1)
        }

        return RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)
            .path(in: cardRect)
            .union(CodenotchTooltipTail(direction: direction).path(in: tailRect))
    }
}

/// Click-through container `NSView` adapted from `codenotch`'s `NotchContainerView`.
/// Prevents SwiftUI's ideal size from collapsing the panel while passing through hits outside subviews.
final class CodenotchContainerView: NSView {
    override func hitTest(_ point: NSPoint) -> NSView? {
        let local = convert(point, from: superview)
        guard bounds.contains(local) else { return nil }
        for subview in subviews.reversed() {
            if let hit = subview.hitTest(local) {
                return hit
            }
        }
        return nil
    }
}

/// Click-through `NSHostingView` adapted from `codenotch`'s `NotchHostingView`.
/// Only accepts mouse events inside `interactiveRects` (flipped top-left coordinates).
final class CodenotchHostingView<Content: View>: NSHostingView<Content> {
    var interactiveRects: [CGRect] = []

    override func hitTest(_ point: NSPoint) -> NSView? {
        let local = convert(point, from: superview)
        guard interactiveRects.contains(where: { $0.contains(local) }) else { return nil }
        return super.hitTest(point)
    }

    override func menu(for event: NSEvent) -> NSMenu? {
        let local = convert(event.locationInWindow, from: nil)
        guard interactiveRects.contains(where: { $0.contains(local) }) else { return nil }
        return menu
    }
}
