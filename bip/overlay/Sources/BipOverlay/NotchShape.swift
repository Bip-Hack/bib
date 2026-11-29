// Ported verbatim from Bip-Hack/bib (team repo), app/Sources/PlovApp/Notch/NotchShape.swift; PlovCore types are local (NotchShapeSupport.swift).
import SwiftUI

// Adapted from codenotch's SideNotchShape by Vinz
// (https://github.com/vinzdg/codenotch, MIT License). See THIRD_PARTY_NOTICES.md.
// Bib keeps the flare, corner and edge transforms and drops codenotch's
// drag-through-the-camera-hole geometry.

/// The notch body: a pill welded to one edge of the screen, with *inverse*
/// rounded corners at each end that flare back out to the bezel so it reads as
/// part of the display rather than a floating panel.
///
/// The path is written once, for the right edge, and transformed onto whichever
/// edge it is on. In canonical form `rect` is the whole shape including the
/// flares, and `rect.maxX` is the screen edge.
struct NotchShape: Shape {
    var edge: NotchEdge = .top
    /// How far the flare runs along the bar at each end.
    var flareRadius: CGFloat = NotchLayout.curlRadius
    /// The convex corner on the far side of the body.
    var cornerRadius: CGFloat = NotchLayout.cornerRadius
    /// Depth pushed past the bezel so no wallpaper hairline shows along it.
    var bezelHidden: CGFloat = 1
    /// Convex corner on the bezel side when peeled away into a free-floating squircle/pill (`0` while welded).
    var bezelCornerRadius: CGFloat = 0

    /// Interpolated by the spring, so the flare and corners morph continuously
    /// between the welded notch and the free-floating buddy.
    var animatableData: AnimatablePair<AnimatablePair<CGFloat, CGFloat>, AnimatablePair<CGFloat, CGFloat>> {
        get {
            AnimatablePair(
                AnimatablePair(flareRadius, cornerRadius),
                AnimatablePair(bezelHidden, bezelCornerRadius)
            )
        }
        set {
            flareRadius = newValue.first.first
            cornerRadius = newValue.first.second
            bezelHidden = newValue.second.first
            bezelCornerRadius = newValue.second.second
        }
    }

    func path(in rect: CGRect) -> Path {
        let depth = edge.isVertical ? rect.width : rect.height
        let length = edge.isVertical ? rect.height : rect.width
        let canonical = canonicalPath(in: CGRect(x: 0, y: 0, width: depth, height: length))
        return canonical
            .applying(Self.transform(for: edge, depth: depth))
            .applying(CGAffineTransform(translationX: rect.minX, y: rect.minY))
    }

    /// Canonical (`u` across, `v` along) onto the rect's own coordinates, with
    /// the bezel landing on the right edge for `.right`.
    static func transform(for edge: NotchEdge, depth: CGFloat) -> CGAffineTransform {
        switch edge {
        case .right:
            .identity
        case .left:
            CGAffineTransform(a: -1, b: 0, c: 0, d: 1, tx: depth, ty: 0)
        case .top:
            CGAffineTransform(a: 0, b: -1, c: 1, d: 0, tx: 0, ty: depth)
        case .bottom:
            CGAffineTransform(a: 0, b: 1, c: 1, d: 0, tx: 0, ty: 0)
        }
    }

    /// The handle reach that makes a cubic Bezier trace a circle.
    static let circleReach: CGFloat = 0.5523

    private func canonicalPath(in rect: CGRect) -> Path {
        // The corner is claimed first, out of half the depth, and the flare takes
        // what is left: clamping the other way round squares the corners as soon
        // as the flare is as deep as a folded tab. When `flareRadius == 0` (floating
        // pebble), the full half-length is available for continuous pill/squircle corners.
        let maxLengthCorner = flareRadius > 0.01
            ? max(rect.height / 4, rect.height / 2 - flareRadius)
            : rect.height / 2
        let corner = max(0, min(cornerRadius, rect.width / 2, maxLengthCorner))
        let hidden = max(0, min(bezelHidden, rect.width - corner))
        let flareDepth = max(0, min(flareRadius, rect.width - corner - hidden))
        let flareLength = max(0, min(flareRadius, rect.height / 2 - corner))
        let bodyTop = rect.minY + flareLength
        let bodyBottom = rect.maxY - flareLength
        let far = rect.minX
        let rightX = rect.maxX - hidden
        let hasFlare = flareLength > 0.01 && flareDepth > 0.01
        let bezelCorner = hasFlare
            ? 0
            : max(0, min(bezelCornerRadius, max(0, rightX - far - corner), (bodyBottom - bodyTop) / 2))

        var path = Path()
        if bezelCorner > 0.01 {
            path.move(to: CGPoint(x: rightX, y: bodyTop + bezelCorner))
            turn(
                &path,
                to: CGPoint(x: rightX - bezelCorner, y: bodyTop),
                leaving: CGVector(dx: 0, dy: -1),
                arriving: CGVector(dx: -1, dy: 0),
                radius: bezelCorner
            )
            path.addLine(to: CGPoint(x: far + corner, y: bodyTop))
            turn(
                &path,
                to: CGPoint(x: far, y: bodyTop + corner),
                leaving: CGVector(dx: -1, dy: 0),
                arriving: CGVector(dx: 0, dy: 1),
                radius: corner
            )
            path.addLine(to: CGPoint(x: far, y: bodyBottom - corner))
            turn(
                &path,
                to: CGPoint(x: far + corner, y: bodyBottom),
                leaving: CGVector(dx: 0, dy: 1),
                arriving: CGVector(dx: 1, dy: 0),
                radius: corner
            )
            path.addLine(to: CGPoint(x: rightX - bezelCorner, y: bodyBottom))
            turn(
                &path,
                to: CGPoint(x: rightX, y: bodyBottom - bezelCorner),
                leaving: CGVector(dx: 1, dy: 0),
                arriving: CGVector(dx: 0, dy: -1),
                radius: bezelCorner
            )
            path.closeSubpath()
            return path
        }

        path.move(to: CGPoint(x: rect.maxX, y: rect.minY))
        if hidden > 0 { path.addLine(to: CGPoint(x: rightX, y: rect.minY)) }
        if hasFlare {
            fluidTurn(
                &path,
                to: CGPoint(x: rightX - flareDepth, y: bodyTop),
                leaving: CGVector(dx: 0, dy: 1),
                arriving: CGVector(dx: -1, dy: 0),
                ramp: 0.5
            )
        }
        path.addLine(to: CGPoint(x: far + corner, y: bodyTop))
        turn(&path, to: CGPoint(x: far, y: bodyTop + corner),
             leaving: CGVector(dx: -1, dy: 0), arriving: CGVector(dx: 0, dy: 1), radius: corner)
        path.addLine(to: CGPoint(x: far, y: bodyBottom - corner))
        turn(&path, to: CGPoint(x: far + corner, y: bodyBottom),
             leaving: CGVector(dx: 0, dy: 1), arriving: CGVector(dx: 1, dy: 0), radius: corner)
        path.addLine(to: CGPoint(x: rightX - flareDepth, y: bodyBottom))
        if hasFlare {
            fluidTurn(
                &path,
                to: CGPoint(x: rightX, y: rect.maxY),
                leaving: CGVector(dx: 1, dy: 0),
                arriving: CGVector(dx: 0, dy: 1),
                ramp: 0.5
            )
        }
        if hidden > 0 { path.addLine(to: CGPoint(x: rect.maxX, y: rect.maxY)) }
        path.closeSubpath()
        return path
    }

    /// A quarter turn whose bend ramps in from nothing at both ends, so the
    /// flare meets the bezel with no visible kink. Integrated from its
    /// curvature and walked out as a fine polyline (codenotch's `fluidTurn`).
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
        guard alongReach != 0, acrossReach != 0 else {
            path.addLine(to: to)
            return
        }
        let share = min(max(ramp, 0), 0.5)
        let bend = (CGFloat.pi / 2) / (1 - share)
        let steps = 48
        var heading: CGFloat = 0
        var u: CGFloat = 0
        var v: CGFloat = 0
        var walk: [(CGFloat, CGFloat)] = [(0, 0)]
        for index in 0..<steps {
            let s = (CGFloat(index) + 0.5) / CGFloat(steps)
            let weight: CGFloat = share <= 0 ? 1 : (s < share ? s / share : (s > 1 - share ? (1 - s) / share : 1))
            heading += bend * weight / CGFloat(steps)
            u += cos(heading) / CGFloat(steps)
            v += sin(heading) / CGFloat(steps)
            walk.append((u, v))
        }
        let (endU, endV) = walk[walk.count - 1]
        let alongScale = alongReach / endU
        let acrossScale = acrossReach / endV
        for (wu, wv) in walk.dropFirst() {
            path.addLine(to: CGPoint(
                x: from.x + leaving.dx * wu * alongScale + arriving.dx * wv * acrossScale,
                y: from.y + leaving.dy * wu * alongScale + arriving.dy * wv * acrossScale
            ))
        }
    }

    /// A circular quarter turn from the current point to `to`.
    private func turn(
        _ path: inout Path,
        to: CGPoint,
        leaving: CGVector,
        arriving: CGVector,
        radius: CGFloat
    ) {
        guard radius > 0.01, let from = path.currentPoint else {
            path.addLine(to: to)
            return
        }
        let delta = CGVector(dx: to.x - from.x, dy: to.y - from.y)
        let out = abs(delta.dx * leaving.dx + delta.dy * leaving.dy)
        let into = abs(delta.dx * arriving.dx + delta.dy * arriving.dy)
        guard out > 0, into > 0 else {
            path.addLine(to: to)
            return
        }
        path.addCurve(
            to: to,
            control1: CGPoint(x: from.x + leaving.dx * out * Self.circleReach,
                              y: from.y + leaving.dy * out * Self.circleReach),
            control2: CGPoint(x: to.x - arriving.dx * into * Self.circleReach,
                              y: to.y - arriving.dy * into * Self.circleReach)
        )
    }
}

