import BipOverlayCore
import SwiftUI

// MARK: - Bip / Switchback

/// Warm coral velvet plush mascot with a crooked signal ear, a glossy backwards black cap,
/// expressive face tracking `context.look`, and a crimson felt lock shield on `blocked`.
/// Pure SwiftUI vector `Canvas` renderer; all plush paths and velvet fibres are baked once.
struct SwitchbackMascotRenderer: BipMascotRenderer {
    static let id = "switchback"
    static let displayName = "Switchback"

    init() {}

    func body(context: MascotRenderContext) -> some View {
        Canvas { graphics, canvasSize in
            SwitchbackMascotPainter(context: context, geometry: SwitchbackGeometry.shared)
                .draw(in: &graphics, size: canvasSize)
        }
    }
}

// MARK: - Deterministic LCG & Contour Arc-Length Sampler (baked once at startup)

private struct SwitchbackLCG {
    private var state: UInt32

    init(seed: UInt32 = 1967) {
        self.state = seed
    }

    mutating func next() -> Double {
        state = state &* 1_664_525 &+ 1_013_904_223
        return Double(state) / 4_294_967_296.0
    }
}

private enum ContourSegment {
    case line(CGPoint)
    case quad(CGPoint, CGPoint)
    case cubic(CGPoint, CGPoint, CGPoint)
}

private struct ContourSampler {
    private let points: [CGPoint]
    private let cumulative: [Double]
    let totalLength: Double

    init(start: CGPoint, segments: [ContourSegment], close: Bool) {
        var pts: [CGPoint] = [start]
        var current = start

        for segment in segments {
            switch segment {
            case let .line(end):
                let steps = 6
                for step in 1...steps {
                    let t = Double(step) / Double(steps)
                    pts.append(CGPoint(
                        x: current.x + (end.x - current.x) * t,
                        y: current.y + (end.y - current.y) * t
                    ))
                }
                current = end

            case let .quad(control, end):
                let steps = 40
                for step in 1...steps {
                    let t = Double(step) / Double(steps)
                    let u = 1.0 - t
                    let x = u * u * current.x + 2.0 * u * t * control.x + t * t * end.x
                    let y = u * u * current.y + 2.0 * u * t * control.y + t * t * end.y
                    pts.append(CGPoint(x: x, y: y))
                }
                current = end

            case let .cubic(c1, c2, end):
                let steps = 48
                for step in 1...steps {
                    let t = Double(step) / Double(steps)
                    let u = 1.0 - t
                    let uu = u * u
                    let tt = t * t
                    let x = uu * u * current.x
                        + 3.0 * uu * t * c1.x
                        + 3.0 * u * tt * c2.x
                        + tt * t * end.x
                    let y = uu * u * current.y
                        + 3.0 * uu * t * c1.y
                        + 3.0 * u * tt * c2.y
                        + tt * t * end.y
                    pts.append(CGPoint(x: x, y: y))
                }
                current = end
            }
        }

        if close, hypot(current.x - start.x, current.y - start.y) > 1e-4 {
            let steps = 6
            for step in 1...steps {
                let t = Double(step) / Double(steps)
                pts.append(CGPoint(
                    x: current.x + (start.x - current.x) * t,
                    y: current.y + (start.y - current.y) * t
                ))
            }
        }

        var lengths: [Double] = [0.0]
        lengths.reserveCapacity(pts.count)
        var running = 0.0
        for index in 1..<pts.count {
            running += hypot(pts[index].x - pts[index - 1].x, pts[index].y - pts[index - 1].y)
            lengths.append(running)
        }

        self.points = pts
        self.cumulative = lengths
        self.totalLength = max(running, 1e-6)
    }

    func point(at rawDistance: Double, wrap: Bool) -> CGPoint {
        let distance: Double
        if wrap {
            let mod = rawDistance.truncatingRemainder(dividingBy: totalLength)
            distance = mod < 0.0 ? mod + totalLength : mod
        } else {
            distance = min(max(rawDistance, 0.0), totalLength)
        }

        var low = 0
        var high = cumulative.count - 1
        while low + 1 < high {
            let mid = (low + high) / 2
            if cumulative[mid] <= distance {
                low = mid
            } else {
                high = mid
            }
        }

        let span = cumulative[high] - cumulative[low]
        guard span > 1e-9 else { return points[low] }
        let ratio = (distance - cumulative[low]) / span
        let a = points[low]
        let b = points[high]
        return CGPoint(x: a.x + (b.x - a.x) * ratio, y: a.y + (b.y - a.y) * ratio)
    }

    static func path(start: CGPoint, segments: [ContourSegment], close: Bool) -> Path {
        var path = Path()
        path.move(to: start)
        for segment in segments {
            switch segment {
            case let .line(end):
                path.addLine(to: end)
            case let .quad(control, end):
                path.addQuadCurve(to: end, control: control)
            case let .cubic(c1, c2, end):
                path.addCurve(to: end, control1: c1, control2: c2)
            }
        }
        if close {
            path.closeSubpath()
        }
        return path
    }
}

// MARK: - Cached Static Geometry (zero per-frame allocation)

private struct SwitchbackGeometry: Sendable {
    static let shared = SwitchbackGeometry()

    let bodyOutline: Path
    let bodyBounds: CGRect
    let bodyFurEdges: [Path]
    let bodyVelvetLight: Path
    let bodyVelvetDark: Path

    let earOutline: Path
    let earBounds: CGRect
    let earFurEdge: Path
    let earVelvet: Path
    let earSignalInset: Path
    let earSignalHighlight: Path

    let leftArm: Path
    let leftArmBounds: CGRect
    let leftArmHairs: Path
    let rightArm: Path
    let rightArmBounds: CGRect
    let rightArmHairs: Path

    let capCrown: Path
    let capCrownBounds: CGRect
    let capBrim: Path
    let capBrimBounds: CGRect
    let capHighlight: Path
    let capBandShadow: Path
    let capOpening: Path

    let leftEye: Path
    let leftEyeBounds: CGRect
    let leftEyeGlint: Path
    let rightEye: Path
    let rightEyeBounds: CGRect
    let rightEyeGlint: Path

    let guardBrows: Path
    let smile: Path
    let talkMouth: Path
    let talkTongue: Path
    let guardMouth: Path

    let shieldShadow: Path
    let shieldBody: Path
    let shieldBounds: CGRect
    let shieldStitching: Path
    let lockShackle: Path
    let lockBody: Path
    let lockKeyhole: Path
    let leftPaw: Path
    let leftPawBounds: CGRect
    let rightPaw: Path
    let rightPawBounds: CGRect

    private init() {
        var rng = SwitchbackLCG(seed: 1967)

        // 1. Body silhouette
        let bodyStart = CGPoint(x: 29.0, y: 36.0)
        let bodySegments: [ContourSegment] = [
            .cubic(CGPoint(x: 50.0, y: 25.0), CGPoint(x: 80.0, y: 29.0), CGPoint(x: 83.0, y: 51.0)),
            .cubic(CGPoint(x: 89.0, y: 62.0), CGPoint(x: 85.0, y: 82.0), CGPoint(x: 74.0, y: 89.0)),
            .quad(CGPoint(x: 62.0, y: 97.0), CGPoint(x: 49.0, y: 92.0)),
            .quad(CGPoint(x: 32.0, y: 98.0), CGPoint(x: 21.0, y: 88.0)),
            .cubic(CGPoint(x: 10.0, y: 79.0), CGPoint(x: 12.0, y: 64.0), CGPoint(x: 15.0, y: 53.0)),
            .quad(CGPoint(x: 16.0, y: 41.0), CGPoint(x: 29.0, y: 36.0)),
        ]
        let bodyOutline = ContourSampler.path(start: bodyStart, segments: bodySegments, close: true)
        self.bodyOutline = bodyOutline
        self.bodyBounds = bodyOutline.boundingRect

        // 2. Body fur edge: 540 short round-ended tufts across 3 compound paths
        let bodySampler = ContourSampler(start: bodyStart, segments: bodySegments, close: true)
        var bodyFurEdges = [Path(), Path(), Path()]
        for k in 0..<3 {
            var p = Path()
            for i in 0..<180 {
                let s = Double(i * 3 + k) / 540.0 * bodySampler.totalLength
                let p1 = bodySampler.point(at: s, wrap: true)
                let p2 = bodySampler.point(at: s + 0.25, wrap: true)
                let dx = p2.x - p1.x
                let dy = p2.y - p1.y
                let n = max(hypot(dx, dy), 1e-6)
                let l = 0.5 + rng.next() * 1.05
                let nx = dy / n
                let ny = -dx / n
                let startPt = CGPoint(x: p1.x - nx * l, y: p1.y - ny * l)
                let endPt = CGPoint(x: startPt.x + nx * l * 1.6, y: startPt.y + ny * l * 1.6)
                p.move(to: startPt)
                p.addLine(to: endPt)
            }
            bodyFurEdges[k] = p
        }
        self.bodyFurEdges = bodyFurEdges

        // 3. Inner velvet: 2,600 fibres split into dark & light compound paths
        var bodyVelvetDark = Path()
        var bodyVelvetLight = Path()
        for k in 0..<4 {
            for _ in 0..<650 {
                let x = 10.0 + rng.next() * 78.0
                let y = 8.0 + rng.next() * 88.0
                let l = 0.4 + rng.next() * 0.85
                let leanX = 0.15 + (x - 48.0) * 0.009
                if k % 2 == 1 {
                    bodyVelvetLight.move(to: CGPoint(x: x, y: y))
                    bodyVelvetLight.addLine(to: CGPoint(x: x + leanX, y: y + l))
                } else {
                    bodyVelvetDark.move(to: CGPoint(x: x, y: y))
                    bodyVelvetDark.addLine(to: CGPoint(x: x + leanX, y: y + l))
                }
            }
        }
        self.bodyVelvetLight = bodyVelvetLight
        self.bodyVelvetDark = bodyVelvetDark

        // 4. Crooked folded ear silhouette, edge tufts, inner velvet & signal inset
        let earStart = CGPoint(x: 29.0, y: 36.0)
        let earSegments: [ContourSegment] = [
            .quad(CGPoint(x: 24.0, y: 30.0), CGPoint(x: 19.0, y: 25.0)),
            .quad(CGPoint(x: 17.0, y: 22.0), CGPoint(x: 22.0, y: 23.0)),
            .line(CGPoint(x: 33.0, y: 25.0)),
            .line(CGPoint(x: 27.0, y: 11.0)),
            .quad(CGPoint(x: 26.0, y: 8.0), CGPoint(x: 30.0, y: 10.0)),
            .line(CGPoint(x: 49.0, y: 21.0)),
            .quad(CGPoint(x: 53.0, y: 24.0), CGPoint(x: 49.0, y: 28.0)),
            .line(CGPoint(x: 43.0, y: 34.0)),
            .line(CGPoint(x: 40.0, y: 39.0)),
        ]
        let earOutline = ContourSampler.path(start: earStart, segments: earSegments, close: true)
        self.earOutline = earOutline
        self.earBounds = earOutline.boundingRect

        let earSampler = ContourSampler(start: earStart, segments: earSegments, close: true)
        var earFurEdge = Path()
        for i in 0..<190 {
            let s = Double(i) / 190.0 * earSampler.totalLength
            let p1 = earSampler.point(at: s, wrap: false)
            let p2 = earSampler.point(at: min(s + 0.2, earSampler.totalLength), wrap: false)
            let dx = p2.x - p1.x
            let dy = p2.y - p1.y
            let n = max(hypot(dx, dy), 1e-6)
            let l = 0.3 + rng.next() * 0.5
            earFurEdge.move(to: p1)
            earFurEdge.addLine(to: CGPoint(x: p1.x + (dy / n) * l, y: p1.y - (dx / n) * l))
        }
        self.earFurEdge = earFurEdge

        var earVelvet = Path()
        for _ in 0..<450 {
            let x = 18.0 + rng.next() * 34.0
            let y = 8.0 + rng.next() * 32.0
            earVelvet.move(to: CGPoint(x: x, y: y))
            earVelvet.addLine(to: CGPoint(x: x + 0.2, y: y + 0.6))
        }
        self.earVelvet = earVelvet

        var earSignalInset = Path()
        earSignalInset.move(to: CGPoint(x: 24.0, y: 26.0))
        earSignalInset.addLine(to: CGPoint(x: 38.0, y: 29.0))
        earSignalInset.addLine(to: CGPoint(x: 32.0, y: 16.0))
        earSignalInset.addLine(to: CGPoint(x: 45.0, y: 24.0))
        earSignalInset.addLine(to: CGPoint(x: 38.0, y: 33.0))
        earSignalInset.addLine(to: CGPoint(x: 34.0, y: 35.0))
        earSignalInset.closeSubpath()
        self.earSignalInset = earSignalInset

        var earSignalHighlight = Path()
        earSignalHighlight.move(to: CGPoint(x: 28.0, y: 27.0))
        earSignalHighlight.addLine(to: CGPoint(x: 38.0, y: 29.0))
        earSignalHighlight.addLine(to: CGPoint(x: 34.0, y: 21.0))
        self.earSignalHighlight = earSignalHighlight

        // 5. Stubby coral arms & highlight hairs
        var leftArm = Path()
        leftArm.move(to: CGPoint(x: 21.0, y: 61.0))
        leftArm.addCurve(to: CGPoint(x: 16.0, y: 78.0), control1: CGPoint(x: 12.0, y: 60.0), control2: CGPoint(x: 10.0, y: 72.0))
        leftArm.addCurve(to: CGPoint(x: 27.0, y: 71.0), control1: CGPoint(x: 20.0, y: 82.0), control2: CGPoint(x: 26.0, y: 77.0))
        leftArm.addQuadCurve(to: CGPoint(x: 21.0, y: 61.0), control: CGPoint(x: 29.0, y: 63.0))
        leftArm.closeSubpath()
        self.leftArm = leftArm
        self.leftArmBounds = leftArm.boundingRect

        var leftArmHairs = Path()
        for (x, y) in [(17.0, 65.0), (20.0, 64.0), (17.0, 70.0), (21.0, 68.0), (19.0, 74.0)] {
            leftArmHairs.move(to: CGPoint(x: x, y: y))
            leftArmHairs.addLine(to: CGPoint(x: x - 1.0, y: y + 2.0))
        }
        self.leftArmHairs = leftArmHairs

        var rightArm = Path()
        rightArm.move(to: CGPoint(x: 77.0, y: 61.0))
        rightArm.addCurve(to: CGPoint(x: 85.0, y: 76.0), control1: CGPoint(x: 86.0, y: 60.0), control2: CGPoint(x: 90.0, y: 69.0))
        rightArm.addCurve(to: CGPoint(x: 72.0, y: 72.0), control1: CGPoint(x: 81.0, y: 82.0), control2: CGPoint(x: 74.0, y: 78.0))
        rightArm.addQuadCurve(to: CGPoint(x: 77.0, y: 61.0), control: CGPoint(x: 70.0, y: 65.0))
        rightArm.closeSubpath()
        self.rightArm = rightArm
        self.rightArmBounds = rightArm.boundingRect

        var rightArmHairs = Path()
        for (x, y) in [(78.0, 65.0), (82.0, 66.0), (77.0, 70.0), (82.0, 71.0)] {
            rightArmHairs.move(to: CGPoint(x: x, y: y))
            rightArmHairs.addLine(to: CGPoint(x: x + 1.0, y: y + 2.0))
        }
        self.rightArmHairs = rightArmHairs

        // 6. Glossy backwards black cap
        var capCrown = Path()
        capCrown.move(to: CGPoint(x: 53.0, y: 34.0))
        capCrown.addQuadCurve(to: CGPoint(x: 64.0, y: 22.0), control: CGPoint(x: 51.0, y: 23.0))
        capCrown.addQuadCurve(to: CGPoint(x: 81.0, y: 32.0), control: CGPoint(x: 77.0, y: 21.0))
        capCrown.addLine(to: CGPoint(x: 79.0, y: 37.0))
        capCrown.addQuadCurve(to: CGPoint(x: 53.0, y: 34.0), control: CGPoint(x: 66.0, y: 39.0))
        capCrown.closeSubpath()
        self.capCrown = capCrown
        self.capCrownBounds = capCrown.boundingRect

        var capBrim = Path()
        capBrim.move(to: CGPoint(x: 75.0, y: 32.0))
        capBrim.addQuadCurve(to: CGPoint(x: 90.0, y: 34.0), control: CGPoint(x: 87.0, y: 29.0))
        capBrim.addQuadCurve(to: CGPoint(x: 78.0, y: 38.0), control: CGPoint(x: 91.0, y: 37.0))
        capBrim.addLine(to: CGPoint(x: 70.0, y: 36.0))
        capBrim.closeSubpath()
        self.capBrim = capBrim
        self.capBrimBounds = capBrim.boundingRect

        var capHighlight = Path()
        capHighlight.move(to: CGPoint(x: 57.0, y: 28.0))
        capHighlight.addQuadCurve(to: CGPoint(x: 67.0, y: 25.0), control: CGPoint(x: 61.0, y: 24.0))
        self.capHighlight = capHighlight

        var capBandShadow = Path()
        capBandShadow.move(to: CGPoint(x: 57.0, y: 35.0))
        capBandShadow.addQuadCurve(to: CGPoint(x: 77.0, y: 35.0), control: CGPoint(x: 67.0, y: 37.0))
        self.capBandShadow = capBandShadow

        var capOpening = Path()
        capOpening.move(to: CGPoint(x: 64.0, y: 33.0))
        capOpening.addQuadCurve(to: CGPoint(x: 72.0, y: 33.0), control: CGPoint(x: 68.0, y: 27.0))
        self.capOpening = capOpening

        // 7. Face: bead eyes, glints, brows, smile, talking mouth, guard mouth
        let leftEyeRect = CGRect(x: 34.0 - 3.9, y: 53.0 - 5.1, width: 7.8, height: 10.2)
        self.leftEye = Path(ellipseIn: leftEyeRect)
        self.leftEyeBounds = leftEyeRect
        self.leftEyeGlint = Path(ellipseIn: CGRect(x: 32.9 - 1.1, y: 51.2 - 1.4, width: 2.2, height: 2.8))

        let rightEyeRect = CGRect(x: 60.0 - 3.9, y: 52.5 - 5.1, width: 7.8, height: 10.2)
        self.rightEye = Path(ellipseIn: rightEyeRect)
        self.rightEyeBounds = rightEyeRect
        self.rightEyeGlint = Path(ellipseIn: CGRect(x: 58.9 - 1.1, y: 50.7 - 1.4, width: 2.2, height: 2.8))

        var guardBrows = Path()
        guardBrows.move(to: CGPoint(x: 29.0, y: 46.0))
        guardBrows.addLine(to: CGPoint(x: 38.0, y: 49.0))
        guardBrows.move(to: CGPoint(x: 56.0, y: 49.0))
        guardBrows.addLine(to: CGPoint(x: 64.0, y: 46.0))
        self.guardBrows = guardBrows

        var smile = Path()
        smile.move(to: CGPoint(x: 42.0, y: 63.0))
        smile.addQuadCurve(to: CGPoint(x: 53.0, y: 62.0), control: CGPoint(x: 47.0, y: 68.0))
        self.smile = smile

        self.talkMouth = Path(ellipseIn: CGRect(x: 47.0 - 4.0, y: 64.0 - 3.6, width: 8.0, height: 7.2))
        self.talkTongue = Path(ellipseIn: CGRect(x: 47.0 - 2.4, y: 65.7 - 1.2, width: 4.8, height: 2.4))

        var guardMouth = Path()
        guardMouth.move(to: CGPoint(x: 43.0, y: 64.0))
        guardMouth.addQuadCurve(to: CGPoint(x: 52.0, y: 64.0), control: CGPoint(x: 47.0, y: 63.0))
        self.guardMouth = guardMouth

        // 8. Guard shield, stitching, embroidered lock & holding paws
        var shieldShadow = Path()
        shieldShadow.move(to: CGPoint(x: 34.0, y: 73.0))
        shieldShadow.addLine(to: CGPoint(x: 48.0, y: 68.0))
        shieldShadow.addLine(to: CGPoint(x: 64.0, y: 73.0))
        shieldShadow.addLine(to: CGPoint(x: 63.0, y: 84.0))
        shieldShadow.addQuadCurve(to: CGPoint(x: 48.0, y: 98.0), control: CGPoint(x: 60.0, y: 94.0))
        shieldShadow.addQuadCurve(to: CGPoint(x: 33.0, y: 84.0), control: CGPoint(x: 35.0, y: 94.0))
        shieldShadow.closeSubpath()
        self.shieldShadow = shieldShadow

        var shieldBody = Path()
        shieldBody.move(to: CGPoint(x: 34.0, y: 72.0))
        shieldBody.addLine(to: CGPoint(x: 48.0, y: 67.0))
        shieldBody.addLine(to: CGPoint(x: 64.0, y: 72.0))
        shieldBody.addLine(to: CGPoint(x: 63.0, y: 83.0))
        shieldBody.addQuadCurve(to: CGPoint(x: 48.0, y: 97.0), control: CGPoint(x: 60.0, y: 93.0))
        shieldBody.addQuadCurve(to: CGPoint(x: 33.0, y: 83.0), control: CGPoint(x: 35.0, y: 93.0))
        shieldBody.closeSubpath()
        self.shieldBody = shieldBody
        self.shieldBounds = shieldBody.boundingRect

        var shieldStitching = Path()
        shieldStitching.move(to: CGPoint(x: 37.0, y: 75.0))
        shieldStitching.addLine(to: CGPoint(x: 48.0, y: 71.0))
        shieldStitching.addLine(to: CGPoint(x: 60.0, y: 75.0))
        shieldStitching.addLine(to: CGPoint(x: 59.0, y: 83.0))
        shieldStitching.addQuadCurve(to: CGPoint(x: 48.0, y: 93.0), control: CGPoint(x: 57.0, y: 90.0))
        shieldStitching.addQuadCurve(to: CGPoint(x: 37.0, y: 83.0), control: CGPoint(x: 39.0, y: 89.0))
        shieldStitching.closeSubpath()
        self.shieldStitching = shieldStitching

        var lockShackle = Path()
        lockShackle.move(to: CGPoint(x: 43.0, y: 80.0))
        lockShackle.addLine(to: CGPoint(x: 43.0, y: 77.0))
        lockShackle.addArc(
            center: CGPoint(x: 48.0, y: 77.0),
            radius: 5.0,
            startAngle: .degrees(180.0),
            endAngle: .degrees(360.0),
            clockwise: false
        )
        lockShackle.addLine(to: CGPoint(x: 53.0, y: 80.0))
        self.lockShackle = lockShackle

        self.lockBody = Path(roundedRect: CGRect(x: 41.0, y: 79.0, width: 14.0, height: 11.0), cornerRadius: 3.0)

        var lockKeyhole = Path()
        lockKeyhole.move(to: CGPoint(x: 48.0, y: 83.0))
        lockKeyhole.addLine(to: CGPoint(x: 48.0, y: 86.0))
        self.lockKeyhole = lockKeyhole

        let leftPawRect = CGRect(x: 33.0 - 4.5, y: 78.0 - 5.0, width: 9.0, height: 10.0)
        self.leftPaw = Path(ellipseIn: leftPawRect)
        self.leftPawBounds = leftPawRect

        let rightPawRect = CGRect(x: 64.0 - 4.5, y: 78.0 - 5.0, width: 9.0, height: 10.0)
        self.rightPaw = Path(ellipseIn: rightPawRect)
        self.rightPawBounds = rightPawRect
    }
}

// MARK: - Painter

private struct SwitchbackMascotPainter {
    let context: MascotRenderContext
    let geometry: SwitchbackGeometry

    // Coral velvet palette
    private static let apricotLight = Color(red: 1.000, green: 0.682, blue: 0.443) // #FFAE71
    private static let hotCoral = Color(red: 1.000, green: 0.475, blue: 0.310)     // #FF794F
    private static let coralShade = Color(red: 0.906, green: 0.318, blue: 0.212)   // #E75136
    private static let deepCoral = Color(red: 0.608, green: 0.173, blue: 0.161)    // #9B2C29

    private static let furEdgeColors: [Color] = [
        Color(red: 1.000, green: 0.620, blue: 0.420), // #FF9E6B
        Color(red: 0.969, green: 0.486, blue: 0.314), // #F77C50
        Color(red: 0.949, green: 0.537, blue: 0.357), // #F2895B
    ]
    private static let velvetGlint = Color(red: 1.000, green: 0.812, blue: 0.608)  // #FFCF9B
    private static let velvetShade = Color(red: 0.557, green: 0.165, blue: 0.157)  // #8E2A28
    private static let earVelvetColor = Color(red: 1.000, green: 0.824, blue: 0.612) // #FFD29C

    private static let armLight = Color(red: 1.000, green: 0.620, blue: 0.396)     // #FF9E65
    private static let armMid = Color(red: 0.976, green: 0.463, blue: 0.294)       // #F9764B
    private static let armDeep = Color(red: 0.722, green: 0.216, blue: 0.165)      // #B8372A
    private static let armRecess = Color(red: 0.529, green: 0.180, blue: 0.157)    // #872E28
    private static let armHair = Color(red: 1.000, green: 0.737, blue: 0.514)      // #FFBC83

    // Cap palette
    private static let capHighlightGrad = Color(red: 0.271, green: 0.275, blue: 0.318) // #454651
    private static let capMidDark = Color(red: 0.098, green: 0.106, blue: 0.137)       // #191B23
    private static let capBlack = Color(red: 0.027, green: 0.035, blue: 0.059)         // #07090F
    private static let capRim = Color(red: 0.161, green: 0.169, blue: 0.208)           // #292B35
    private static let capSheen = Color(red: 0.498, green: 0.498, blue: 0.533)         // #7F7F88
    private static let capOpeningCoral = Color(red: 1.000, green: 0.522, blue: 0.329)  // #FF8554

    // Face & signal palette
    private static let signalCyan = MascotRGB(r: 0.133, g: 0.827, b: 0.933)        // #22D3EE
    private static let lockCrimson = MascotRGB(r: 0.937, g: 0.267, b: 0.267)       // #EF4444
    private static let earHighlight = Color(red: 0.843, green: 0.984, blue: 1.000) // #D7FBFF

    private static let blushInner = Color(red: 0.976, green: 0.651, blue: 0.671)   // #F9A6AB
    private static let blushOuter = Color(red: 0.949, green: 0.525, blue: 0.545)   // #F2868B
    private static let eyeTop = Color(red: 0.235, green: 0.153, blue: 0.169)       // #3C272B
    private static let eyeMid = Color(red: 0.078, green: 0.055, blue: 0.082)       // #140E15
    private static let eyeBead = Color(red: 0.020, green: 0.020, blue: 0.039)      // #05050A
    private static let smileInk = Color(red: 0.137, green: 0.063, blue: 0.071)     // #231012
    private static let guardInk = Color(red: 0.165, green: 0.086, blue: 0.106)     // #2A161B
    private static let talkMouthColor = Color(red: 0.161, green: 0.071, blue: 0.098) // #291219
    private static let talkTongueColor = Color(red: 0.945, green: 0.647, blue: 0.659) // #F1A5A8

    // Shield palette
    private static let shieldShadowColor = Color(red: 0.486, green: 0.125, blue: 0.188) // #7C2030
    private static let feltLight = Color(red: 0.973, green: 0.443, blue: 0.443)         // #F87171
    private static let feltMid = Color(red: 0.937, green: 0.267, blue: 0.267)           // #EF4444
    private static let feltShade = Color(red: 0.647, green: 0.118, blue: 0.196)         // #A51E32
    private static let shieldStroke = Color(red: 0.988, green: 0.588, blue: 0.565)      // #FC9690
    private static let stitchCream = Color(red: 1.000, green: 0.702, blue: 0.647)       // #FFB3A5
    private static let lockThread = Color(red: 1.000, green: 0.882, blue: 0.824)        // #FFE1D2
    private static let keyholeRed = Color(red: 0.729, green: 0.188, blue: 0.251)        // #BA3040

    private static let designWidth = 96.0
    private static let designHeight = 104.0

    private struct Pose {
        var rotDeg: Double
        var bodyY: Double
        var sx: Double
        var sy: Double
        var earDeg: Double
        var gazeX: Double
        var gazeY: Double
        var eyeScaleY: Double
        var armLDeg: Double
        var armRDeg: Double
        var furScale: Double
    }

    private static func hash(_ value: Double) -> Double {
        let raw = sin(value * 12.9898 + 78.233) * 43758.5453
        return raw - raw.rounded(.down)
    }

    private static func blinkFactor(at time: Double) -> Double {
        let period = 4.2
        let slot = (time / period).rounded(.down)
        let offset = 0.6 + hash(slot + 3.0) * 1.4
        let elapsed = time - slot * period - offset
        var factor = 1.0
        if elapsed >= 0.0, elapsed < 0.16 {
            factor = 1.0 - 0.94 * sin(elapsed / 0.16 * .pi)
        } else if hash(slot + 11.0) < 0.30, elapsed >= 0.24, elapsed < 0.40 {
            factor = 1.0 - 0.94 * sin((elapsed - 0.24) / 0.16 * .pi)
        }
        return factor
    }

    private static func clamp(_ value: Double, _ low: Double, _ high: Double) -> Double {
        min(max(value, low), high)
    }

    private func pose(for mood: MascotMood, isCurrent: Bool) -> Pose {
        let t = context.time
        let age = isCurrent ? context.moodAge : 0.6
        let breath = sin(t * .pi / 2.0)
        let lookX = Self.clamp(Double(context.look.dx) * 2.7, -2.7, 2.7)
        let lookY = Self.clamp(Double(context.look.dy) * 1.8, -1.8, 1.8)

        switch mood {
        case .idle:
            return Pose(
                rotDeg: sin(t * 0.75) * 0.8,
                bodyY: breath * 0.55,
                sx: 1.0 + breath * 0.007,
                sy: 1.0 + breath * 0.012,
                earDeg: sin(t * 1.6) * 1.3,
                gazeX: lookX * 0.85,
                gazeY: lookY * 0.85,
                eyeScaleY: 1.0,
                armLDeg: 0.0,
                armRDeg: 0.0,
                furScale: 1.0
            )

        case .listening:
            let ripple = (sin(t * 8.0) + sin(t * 13.0) * 0.35 + 1.35) / 2.7
            let audio = max(context.audioLevel, ripple * 0.55)
            let perk = isCurrent ? exp(-age * 9.0) * sin(age * 17.0) : 0.0
            return Pose(
                rotDeg: 5.0,
                bodyY: -1.2 - perk * 2.0,
                sx: 0.985,
                sy: 1.025 + perk * 0.035,
                earDeg: -8.0 - audio * 8.0,
                gazeX: Self.clamp(-0.6 + lookX * 0.45, -2.7, 2.7),
                gazeY: Self.clamp(-1.1 + lookY * 0.35, -1.8, 1.8),
                eyeScaleY: 1.12,
                armLDeg: 12.0,
                armRDeg: -13.0,
                furScale: 1.0 + audio * 0.01
            )

        case .thinking:
            let beat = isCurrent ? sin(min(1.0, age / 0.15) * .pi) : 0.0
            let glanceX = isCurrent ? (age < 0.075 ? 2.0 : -1.6) : -1.6
            return Pose(
                rotDeg: -3.0,
                bodyY: beat * 0.8,
                sx: 1.0 + beat * 0.02,
                sy: 1.0 - beat * 0.025,
                earDeg: -5.0 - beat * 12.0,
                gazeX: Self.clamp(glanceX + lookX * 0.35, -2.7, 2.7),
                gazeY: Self.clamp(-0.35 + lookY * 0.35, -1.8, 1.8),
                eyeScaleY: 0.70,
                armLDeg: 0.0,
                armRDeg: 0.0,
                furScale: 1.0
            )

        case .acting:
            let activeX = abs(lookX) > 0.05 ? lookX : sin(t * 1.4) * 1.4
            let activeY = abs(lookY) > 0.05 ? lookY : -0.5
            let arriveDip = isCurrent ? -pow(max(0.0, 1.0 - age / 0.18), 2.0) * 1.5 : 0.0
            let bob = -abs(sin(t * 4.2)) * 0.55
            return Pose(
                rotDeg: activeX * 1.6,
                bodyY: arriveDip + bob,
                sx: 1.0,
                sy: 1.0,
                earDeg: activeX * 2.0,
                gazeX: activeX,
                gazeY: activeY,
                eyeScaleY: (isCurrent && age < 0.12) ? 0.72 : 1.0,
                armLDeg: -activeX * 5.0,
                armRDeg: -activeX * 7.0,
                furScale: 1.0
            )

        case .speaking:
            let talk = 0.32 + max(0.0, sin(t * 11.8)) * 0.68
            return Pose(
                rotDeg: sin(t * 2.4) * 1.5,
                bodyY: -talk * 0.9,
                sx: 1.0 + breath * 0.005,
                sy: 1.0 + talk * 0.012,
                earDeg: sin(t * 5.0) * 2.0,
                gazeX: lookX * 0.65,
                gazeY: lookY * 0.65,
                eyeScaleY: 1.0,
                armLDeg: sin(t * 2.4) * 3.0,
                armRDeg: -12.0 - talk * 9.0,
                furScale: 1.0
            )

        case .blocked:
            return Pose(
                rotDeg: -2.0,
                bodyY: 1.0,
                sx: 1.035,
                sy: 0.975,
                earDeg: -10.0,
                gazeX: -0.8 + lookX * 0.25,
                gazeY: lookY * 0.25,
                eyeScaleY: 0.76,
                armLDeg: 16.0,
                armRDeg: -16.0,
                furScale: 1.014
            )
        }
    }

    private func blendedPose() -> Pose {
        let current = pose(for: context.mood, isCurrent: true)
        // Defense pose snaps immediately so safety is legible within 120 ms.
        if context.mood == .blocked || context.mood == context.previousMood || context.transition >= 0.999 {
            return current
        }
        let prev = pose(for: context.previousMood, isCurrent: false)
        let u = context.transition
        func lerp(_ a: Double, _ b: Double) -> Double { a + (b - a) * u }
        return Pose(
            rotDeg: lerp(prev.rotDeg, current.rotDeg),
            bodyY: lerp(prev.bodyY, current.bodyY),
            sx: lerp(prev.sx, current.sx),
            sy: lerp(prev.sy, current.sy),
            earDeg: lerp(prev.earDeg, current.earDeg),
            gazeX: lerp(prev.gazeX, current.gazeX),
            gazeY: lerp(prev.gazeY, current.gazeY),
            eyeScaleY: lerp(prev.eyeScaleY, current.eyeScaleY),
            armLDeg: lerp(prev.armLDeg, current.armLDeg),
            armRDeg: lerp(prev.armRDeg, current.armRDeg),
            furScale: lerp(prev.furScale, current.furScale)
        )
    }

    // MARK: - Gradient Helpers (matching SVG objectBoundingBox coordinates)

    private func furShading(in rect: CGRect) -> GraphicsContext.Shading {
        .radialGradient(
            Gradient(stops: [
                .init(color: Self.apricotLight, location: 0.0),
                .init(color: Self.hotCoral, location: 0.42),
                .init(color: Self.coralShade, location: 0.78),
                .init(color: Self.deepCoral, location: 1.0),
            ]),
            center: CGPoint(x: rect.minX + 0.28 * rect.width, y: rect.minY + 0.22 * rect.height),
            startRadius: 0.0,
            endRadius: 0.85 * max(rect.width, rect.height)
        )
    }

    private func armShading(in rect: CGRect) -> GraphicsContext.Shading {
        .radialGradient(
            Gradient(stops: [
                .init(color: Self.armLight, location: 0.0),
                .init(color: Self.armMid, location: 0.50),
                .init(color: Self.armDeep, location: 1.0),
            ]),
            center: CGPoint(x: rect.minX + 0.25 * rect.width, y: rect.minY + 0.20 * rect.height),
            startRadius: 0.0,
            endRadius: 0.90 * max(rect.width, rect.height)
        )
    }

    private func capShading(in rect: CGRect) -> GraphicsContext.Shading {
        .linearGradient(
            Gradient(stops: [
                .init(color: Self.capHighlightGrad, location: 0.0),
                .init(color: Self.capMidDark, location: 0.35),
                .init(color: Self.capBlack, location: 0.75),
                .init(color: Self.capRim, location: 1.0),
            ]),
            startPoint: CGPoint(x: rect.minX + 0.1 * rect.width, y: rect.minY),
            endPoint: CGPoint(x: rect.minX + 0.7 * rect.width, y: rect.maxY)
        )
    }

    private func eyeShading(in rect: CGRect) -> GraphicsContext.Shading {
        .radialGradient(
            Gradient(stops: [
                .init(color: Self.eyeTop, location: 0.0),
                .init(color: Self.eyeMid, location: 0.60),
                .init(color: Self.eyeBead, location: 1.0),
            ]),
            center: CGPoint(x: rect.minX + 0.30 * rect.width, y: rect.minY + 0.20 * rect.height),
            startRadius: 0.0,
            endRadius: 0.58 * max(rect.width, rect.height)
        )
    }

    private func shieldShading(in rect: CGRect) -> GraphicsContext.Shading {
        .linearGradient(
            Gradient(stops: [
                .init(color: Self.feltLight, location: 0.0),
                .init(color: Self.feltMid, location: 0.50),
                .init(color: Self.feltShade, location: 1.0),
            ]),
            startPoint: CGPoint(x: rect.minX, y: rect.minY),
            endPoint: CGPoint(x: rect.maxX, y: rect.maxY)
        )
    }

    private func drawSoftEllipse(
        in graphics: inout GraphicsContext,
        center: CGPoint,
        rx: Double,
        ry: Double,
        innerColor: Color,
        outerColor: Color
    ) {
        var ctx = graphics
        ctx.translateBy(x: center.x, y: center.y)
        ctx.scaleBy(x: 1.0, y: ry / max(rx, 1e-6))
        ctx.fill(
            Path(ellipseIn: CGRect(x: -rx, y: -rx, width: rx * 2.0, height: rx * 2.0)),
            with: .radialGradient(
                Gradient(colors: [innerColor, outerColor]),
                center: .zero,
                startRadius: 0.0,
                endRadius: rx
            )
        )
    }

    private struct BehaviorOverlay {
        var flipX: Double = 1.0
        var offsetY: Double = 0.0
        var extraRotDeg: Double = 0.0
        var spinDeg: Double = 0.0
        var scaleX: Double = 1.0
        var scaleY: Double = 1.0
        var eyeScaleMultiplier: Double = 1.0
        var extraGazeX: Double = 0.0
        var extraEarDeg: Double = 0.0
        var extraArmLDeg: Double = 0.0
        var extraArmRDeg: Double = 0.0
        var yawnOpen: Double = 0.0
        var shadowScale: Double = 1.0
        var shadowAlpha: Double = 1.0
    }

    private func behaviorOverlay() -> BehaviorOverlay {
        var overlay = BehaviorOverlay()
        let age = context.behaviorAge
        let t = context.time

        // Smooth horizontal flip when facing left (`facing < -0.05`); neutral & right stay `+1.0`.
        if context.facing < -0.05 {
            let u = Self.clamp((-context.facing - 0.05) / 0.30, 0.0, 1.0)
            let raw = 1.0 - 2.0 * u
            overlay.flipX = raw >= 0.0 ? max(0.22, raw) : min(-0.22, raw)
        }

        switch context.behavior {
        case .none:
            break

        case .walking:
            let phase = age * 9.5
            let hop = abs(sin(phase))
            overlay.offsetY = -hop * 5.2
            overlay.extraRotDeg = sin(phase) * 4.2
            overlay.scaleX = 1.0 + (1.0 - hop) * 0.045 - hop * 0.03
            overlay.scaleY = 1.0 - (1.0 - hop) * 0.045 + hop * 0.045
            overlay.extraEarDeg = sin(phase * 1.1) * 5.5
            overlay.extraArmLDeg = sin(phase) * 14.0
            overlay.extraArmRDeg = -sin(phase) * 14.0
            overlay.shadowScale = 1.0 - hop * 0.16
            overlay.shadowAlpha = 1.0 - hop * 0.25

        case .lookingAround:
            let scan = sin(age * 2.6)
            overlay.extraRotDeg = scan * 4.5
            overlay.extraGazeX = scan * 2.2
            overlay.extraEarDeg = scan * 4.0

        case .celebrating:
            let bounce = abs(sin(age * 11.0))
            overlay.offsetY = -bounce * 7.5
            overlay.scaleX = 1.0 - bounce * 0.05 + (1.0 - bounce) * 0.05
            overlay.scaleY = 1.0 + bounce * 0.07 - (1.0 - bounce) * 0.05
            overlay.eyeScaleMultiplier = 1.14
            overlay.extraArmLDeg = 26.0 + bounce * 10.0
            overlay.extraArmRDeg = -26.0 - bounce * 10.0
            overlay.extraEarDeg = -8.0 - bounce * 6.0
            overlay.shadowScale = 1.0 - bounce * 0.22
            overlay.shadowAlpha = 1.0 - bounce * 0.32

        case .yawning:
            let yawnCurve = sin(Self.clamp(age / 2.0, 0.0, 1.0) * .pi)
            overlay.scaleX = 1.0 - yawnCurve * 0.04
            overlay.scaleY = 1.0 + yawnCurve * 0.05
            overlay.eyeScaleMultiplier = 1.0 - yawnCurve * 0.72
            overlay.extraEarDeg = yawnCurve * 7.0
            overlay.yawnOpen = yawnCurve

        case .dozing:
            let slowBreath = sin(t * 1.4)
            overlay.offsetY = 2.0 + slowBreath * 0.5
            overlay.scaleX = 1.045 + slowBreath * 0.015
            overlay.scaleY = 0.94 - slowBreath * 0.015
            overlay.eyeScaleMultiplier = 0.12
            overlay.extraEarDeg = 10.0

        case .dragged:
            let vx = Double(context.velocity.dx)
            let vy = Double(context.velocity.dy)
            let shake = context.shakeIntensity
            let tilt = Self.clamp(vx / 32.0, -22.0, 22.0) + sin(t * 50.0) * 10.0 * shake
            let stretchExtra = min(0.08, hypot(vx, vy) / 4500.0)
            overlay.offsetY = -4.0
            overlay.extraRotDeg = tilt
            overlay.scaleX = 0.91 - stretchExtra * 0.4 + sin(t * 60.0) * 0.05 * shake
            overlay.scaleY = 1.11 + stretchExtra - sin(t * 60.0) * 0.05 * shake
            overlay.eyeScaleMultiplier = 1.22
            overlay.extraArmLDeg = 24.0 + sin(t * (16.0 + shake * 24.0)) * (10.0 + shake * 14.0)
            overlay.extraArmRDeg = -24.0 - sin(t * (16.0 + shake * 24.0)) * (10.0 + shake * 14.0)
            overlay.extraEarDeg = -6.0 - tilt * 0.35
            overlay.shadowScale = 0.72
            overlay.shadowAlpha = 0.45

        case .flung:
            let vx = Double(context.velocity.dx)
            let vy = Double(context.velocity.dy)
            let speed = hypot(vx, vy)
            let bonk = context.bonkImpulse
            let tilt = Self.clamp(vx / 26.0, -26.0, 26.0) + sin(age * 16.0) * 6.0 * min(1.0, speed / 400.0)
            let stretch = min(0.11, speed / 3200.0)
            overlay.offsetY = -5.0 + bonk * 4.0
            overlay.extraRotDeg = tilt
            overlay.scaleX = (0.90 - stretch * 0.35) + bonk * 0.24
            overlay.scaleY = (1.12 + stretch) - bonk * 0.24
            overlay.eyeScaleMultiplier = bonk > 0.3 ? 0.45 : 1.26
            overlay.extraArmLDeg = 32.0 + sin(t * 22.0) * 12.0
            overlay.extraArmRDeg = -32.0 - sin(t * 22.0) * 12.0
            overlay.extraEarDeg = -10.0 - tilt * 0.4
            overlay.shadowScale = 0.68 + bonk * 0.22
            overlay.shadowAlpha = 0.42 + bonk * 0.25

        case .dizzy:
            let strength = max(context.shakeIntensity, Self.clamp(1.0 - age / 2.2, 0.0, 1.0))
            let sway = sin(age * 5.2) * strength
            overlay.extraRotDeg = sway * 14.0
            overlay.offsetY = sin(age * 9.0) * 1.4 * strength
            overlay.scaleX = 1.0 + cos(age * 8.0) * 0.045 * strength
            overlay.scaleY = 1.0 - cos(age * 8.0) * 0.045 * strength
            overlay.eyeScaleMultiplier = 0.78 + sin(age * 11.0) * 0.22 * strength
            overlay.extraGazeX = cos(age * 7.5) * 2.4 * strength
            overlay.extraEarDeg = sin(age * 6.5) * 12.0 * strength
            overlay.extraArmLDeg = 14.0 * strength + sin(age * 7.0) * 12.0 * strength
            overlay.extraArmRDeg = -14.0 * strength - cos(age * 7.0) * 12.0 * strength

        case .landing:
            let p = Self.clamp(age / 0.48, 0.0, 1.0)
            let spring = exp(-p * 6.0) * sin(p * 3.0 * .pi)
            overlay.scaleX = 1.0 + spring * 0.19
            overlay.scaleY = 1.0 - spring * 0.17
            overlay.offsetY = max(0.0, spring * 2.5)
            overlay.extraEarDeg = spring * 9.0
            overlay.shadowScale = 1.0 + spring * 0.14

        case .spinning:
            let p = Self.clamp(age / 0.60, 0.0, 1.0)
            let eased = p < 0.5 ? 2.0 * p * p : 1.0 - pow(-2.0 * p + 2.0, 2.0) / 2.0
            let arc = sin(p * .pi)
            overlay.spinDeg = eased * 360.0
            overlay.offsetY = -arc * 10.5
            overlay.scaleX = 1.0 - arc * 0.05
            overlay.scaleY = 1.0 + arc * 0.06
            overlay.eyeScaleMultiplier = 1.15
            overlay.extraArmLDeg = 28.0
            overlay.extraArmRDeg = -28.0
            overlay.shadowScale = 1.0 - arc * 0.28
            overlay.shadowAlpha = 1.0 - arc * 0.40
        }

        return overlay
    }

    // MARK: - Main Draw Pass (96 x 104 design space)

    func draw(in graphics: inout GraphicsContext, size: CGSize) {
        let unit = min(size.width / Self.designWidth, size.height / Self.designHeight)
        graphics.translateBy(
            x: (size.width - Self.designWidth * unit) / 2.0,
            y: (size.height - Self.designHeight * unit) / 2.0
        )
        graphics.scaleBy(x: unit, y: unit)

        let t = context.time
        let pose = blendedPose()
        let behavior = behaviorOverlay()

        // Guard transitions rapidly (~90 ms) on blocked, eases back out cleanly.
        let guardWeight: Double
        if context.mood == .blocked {
            guardWeight = min(1.0, 0.35 + context.moodAge / 0.09)
        } else if context.previousMood == .blocked {
            guardWeight = max(0.0, 1.0 - context.transition)
        } else {
            guardWeight = 0.0
        }

        // G38: silent action-success micro-nod + cheerful blink (< 300 ms), suppressed on blocked.
        let ack = Self.clamp(context.silentAckPulse, 0.0, 1.0) * (1.0 - guardWeight)
        let ackOffsetY = -2.6 * ack
        let ackRotDeg = 2.4 * ack
        let ackScaleX = 1.0 - 0.032 * ack
        let ackScaleY = 1.0 + 0.045 * ack
        let ackEarDeg = -7.0 * ack
        let ackEyeScale = 1.0 - 0.85 * ack
        let ackShadowScale = 1.0 - 0.08 * ack

        let talkWeight = max(context.blend { $0 == .speaking ? 1.0 : 0.0 }, behavior.yawnOpen * (1.0 - guardWeight))
        let talkOpen = behavior.yawnOpen > 0.05
            ? (0.45 + behavior.yawnOpen * 0.75)
            : (0.32 + max(0.0, sin(t * 11.8)) * 0.68)

        // 1. Contact shadow at (48, 97), radii 31 x 3 (soft radial feather avoids offscreen blur)
        drawSoftEllipse(
            in: &graphics,
            center: CGPoint(x: 48.0, y: 97.0),
            rx: 34.0 * behavior.shadowScale * ackShadowScale,
            ry: 4.5 * behavior.shadowScale * ackShadowScale,
            innerColor: Color.black.opacity(0.42 * behavior.shadowAlpha),
            outerColor: Color.black.opacity(0.0)
        )

        // 2. Body transform group around (48, 90), with optional 360° spin around center (48, 60)
        var body = graphics
        if abs(behavior.spinDeg) > 0.01 {
            body.translateBy(x: 48.0, y: 60.0 + pose.bodyY + behavior.offsetY + ackOffsetY)
            body.rotate(by: .degrees(behavior.spinDeg))
            body.translateBy(x: -48.0, y: -(60.0 + pose.bodyY + behavior.offsetY + ackOffsetY))
        }
        body.translateBy(x: 48.0, y: 90.0 + pose.bodyY + behavior.offsetY + ackOffsetY)
        body.rotate(by: .degrees(pose.rotDeg + behavior.extraRotDeg + ackRotDeg))
        body.scaleBy(x: pose.sx * behavior.scaleX * ackScaleX * behavior.flipX, y: pose.sy * behavior.scaleY * ackScaleY)
        body.translateBy(x: -48.0, y: -90.0)

        // 2a. Body fill
        body.fill(geometry.bodyOutline, with: furShading(in: geometry.bodyBounds))

        // 2b. Velvety fur edge halo (expands and thickens on blocked)
        var furEdgeCtx = body
        furEdgeCtx.translateBy(x: 48.0, y: 55.0)
        furEdgeCtx.scaleBy(x: pose.furScale, y: pose.furScale)
        furEdgeCtx.translateBy(x: -48.0, y: -55.0)
        let furEdgeStyle = StrokeStyle(lineWidth: 0.65 + 0.85 * guardWeight, lineCap: .round)
        for index in 0..<geometry.bodyFurEdges.count {
            furEdgeCtx.stroke(
                geometry.bodyFurEdges[index],
                with: .color(Self.furEdgeColors[index].opacity(0.8)),
                style: furEdgeStyle
            )
        }

        // 2c. Clipped inner velvet fibres
        var velvetCtx = body
        velvetCtx.clip(to: geometry.bodyOutline)
        let velvetStyle = StrokeStyle(lineWidth: 0.35, lineCap: .round)
        velvetCtx.stroke(geometry.bodyVelvetDark, with: .color(Self.velvetShade.opacity(0.11)), style: velvetStyle)
        velvetCtx.stroke(geometry.bodyVelvetLight, with: .color(Self.velvetGlint.opacity(0.17)), style: velvetStyle)

        // 3. Crooked folded ear (independent rigid pivot at (38, 35))
        var earCtx = body
        earCtx.translateBy(x: 38.0, y: 35.0)
        earCtx.rotate(by: .degrees(pose.earDeg + behavior.extraEarDeg + ackEarDeg))
        earCtx.translateBy(x: -38.0, y: -35.0)

        earCtx.fill(geometry.earOutline, with: furShading(in: geometry.earBounds))
        earCtx.stroke(
            geometry.earFurEdge,
            with: .color(Self.furEdgeColors[0].opacity(0.8)),
            style: StrokeStyle(lineWidth: 0.65, lineCap: .round)
        )
        var earVelvetCtx = earCtx
        earVelvetCtx.clip(to: geometry.earOutline)
        earVelvetCtx.stroke(geometry.earVelvet, with: .color(Self.earVelvetColor.opacity(0.24)), style: velvetStyle)

        let earSignalRGB = Self.signalCyan.mixed(with: Self.lockCrimson, amount: guardWeight)
        earCtx.fill(geometry.earSignalInset, with: .color(earSignalRGB.color))
        earCtx.stroke(
            geometry.earSignalHighlight,
            with: .color(Self.earHighlight.opacity(0.30 * (1.0 - 0.35 * guardWeight))),
            style: StrokeStyle(lineWidth: 1.0, lineCap: .round)
        )

        // 4. Arm recesses
        drawSoftEllipse(
            in: &body,
            center: CGPoint(x: 23.0, y: 74.0),
            rx: 9.0,
            ry: 12.0,
            innerColor: Self.armRecess.opacity(0.35),
            outerColor: Self.armRecess.opacity(0.0)
        )
        drawSoftEllipse(
            in: &body,
            center: CGPoint(x: 75.0, y: 74.0),
            rx: 9.0,
            ry: 12.0,
            innerColor: Self.armRecess.opacity(0.35),
            outerColor: Self.armRecess.opacity(0.0)
        )

        // 5. Stubby coral arms (hidden on blocked; shield holding paws replace them)
        let armAlpha = max(0.0, 1.0 - guardWeight)
        if armAlpha > 0.01 {
            let armHairStyle = StrokeStyle(lineWidth: 0.65, lineCap: .round)

            var leftArmCtx = body
            leftArmCtx.opacity = armAlpha
            leftArmCtx.translateBy(x: 23.0, y: 64.0)
            leftArmCtx.rotate(by: .degrees(pose.armLDeg + behavior.extraArmLDeg))
            leftArmCtx.translateBy(x: -23.0, y: -64.0)
            leftArmCtx.fill(geometry.leftArm, with: armShading(in: geometry.leftArmBounds))
            leftArmCtx.stroke(geometry.leftArmHairs, with: .color(Self.armHair.opacity(0.40)), style: armHairStyle)

            var rightArmCtx = body
            rightArmCtx.opacity = armAlpha
            rightArmCtx.translateBy(x: 76.0, y: 64.0)
            rightArmCtx.rotate(by: .degrees(pose.armRDeg + behavior.extraArmRDeg))
            rightArmCtx.translateBy(x: -76.0, y: -64.0)
            rightArmCtx.fill(geometry.rightArm, with: armShading(in: geometry.rightArmBounds))
            rightArmCtx.stroke(geometry.rightArmHairs, with: .color(Self.armHair.opacity(0.40)), style: armHairStyle)
        }

        // 6. Glossy backwards black cap, rotated 14 deg around (67, 33)
        var capCtx = body
        capCtx.translateBy(x: 67.0, y: 33.0)
        capCtx.rotate(by: .degrees(14.0))
        capCtx.translateBy(x: -67.0, y: -33.0)
        capCtx.fill(geometry.capCrown, with: capShading(in: geometry.capCrownBounds))
        capCtx.fill(geometry.capBrim, with: capShading(in: geometry.capBrimBounds))
        capCtx.stroke(
            geometry.capHighlight,
            with: .color(Self.capSheen.opacity(0.55)),
            style: StrokeStyle(lineWidth: 1.3, lineCap: .round)
        )
        capCtx.stroke(geometry.capBandShadow, with: .color(.black), lineWidth: 2.0)
        capCtx.stroke(geometry.capOpening, with: .color(Self.capOpeningCoral), lineWidth: 2.2)

        // 7. Face directly on fur (tracks context.look via pose.gazeX / gazeY)
        var faceCtx = body
        let signedGazeX = (pose.gazeX * (behavior.flipX < 0 ? -1.0 : 1.0)) + behavior.extraGazeX
        faceCtx.translateBy(x: Self.clamp(signedGazeX, -3.2, 3.2), y: pose.gazeY)

        // Soft pink cheek blush
        drawSoftEllipse(
            in: &faceCtx,
            center: CGPoint(x: 28.0, y: 61.0),
            rx: 8.0,
            ry: 5.0,
            innerColor: Self.blushInner.opacity(0.85),
            outerColor: Self.blushOuter.opacity(0.0)
        )
        drawSoftEllipse(
            in: &faceCtx,
            center: CGPoint(x: 67.0, y: 61.0),
            rx: 8.0,
            ry: 5.0,
            innerColor: Self.blushInner.opacity(0.85),
            outerColor: Self.blushOuter.opacity(0.0)
        )

        // Bead eyes with white glint, blinking naturally except on blocked
        let rawBlink = Self.blinkFactor(at: t)
        let blink = rawBlink + (1.0 - rawBlink) * guardWeight
        let eyeScale = max(0.06, pose.eyeScaleY * behavior.eyeScaleMultiplier * blink * ackEyeScale)

        var leftEyeCtx = faceCtx
        leftEyeCtx.translateBy(x: 34.0, y: 53.0)
        leftEyeCtx.scaleBy(x: 1.0, y: eyeScale)
        leftEyeCtx.translateBy(x: -34.0, y: -53.0)
        leftEyeCtx.fill(geometry.leftEye, with: eyeShading(in: geometry.leftEyeBounds))
        leftEyeCtx.fill(geometry.leftEyeGlint, with: .color(.white))

        var rightEyeCtx = faceCtx
        rightEyeCtx.translateBy(x: 60.0, y: 52.5)
        rightEyeCtx.scaleBy(x: 1.0, y: eyeScale)
        rightEyeCtx.translateBy(x: -60.0, y: -52.5)
        rightEyeCtx.fill(geometry.rightEye, with: eyeShading(in: geometry.rightEyeBounds))
        rightEyeCtx.fill(geometry.rightEyeGlint, with: .color(.white))

        // Stern brows on blocked
        if guardWeight > 0.01 {
            faceCtx.stroke(
                geometry.guardBrows,
                with: .color(Self.guardInk.opacity(guardWeight)),
                style: StrokeStyle(lineWidth: 2.3, lineCap: .round)
            )
        }

        // Mouth: smile in idle/listening/thinking/acting, animated oval in speaking, firm line in blocked
        let smileAlpha = max(0.0, (1.0 - guardWeight) * (1.0 - talkWeight))
        if smileAlpha > 0.01 {
            faceCtx.stroke(
                geometry.smile,
                with: .color(Self.smileInk.opacity(smileAlpha)),
                style: StrokeStyle(lineWidth: 2.0, lineCap: .round)
            )
        }

        let speakingMouthAlpha = talkWeight * (1.0 - guardWeight)
        if speakingMouthAlpha > 0.01 {
            var talkCtx = faceCtx
            talkCtx.opacity = speakingMouthAlpha
            talkCtx.translateBy(x: 47.0, y: 64.0)
            talkCtx.scaleBy(x: 1.0, y: talkOpen)
            talkCtx.translateBy(x: -47.0, y: -64.0)
            talkCtx.fill(geometry.talkMouth, with: .color(Self.talkMouthColor))
            talkCtx.fill(geometry.talkTongue, with: .color(Self.talkTongueColor))
        }

        if guardWeight > 0.01 {
            faceCtx.stroke(
                geometry.guardMouth,
                with: .color(Self.guardInk.opacity(guardWeight)),
                style: StrokeStyle(lineWidth: 2.0, lineCap: .round)
            )
        }

        // 8. Guard only: solid crimson felt shield with embroidered lock & holding paws (below face)
        if guardWeight > 0.01 {
            var shieldCtx = body
            shieldCtx.opacity = guardWeight

            // Soft layered shadow under the shield
            var shadowOuter = shieldCtx
            shadowOuter.translateBy(x: 0.0, y: 1.6)
            shadowOuter.fill(geometry.shieldShadow, with: .color(Self.shieldShadowColor.opacity(0.20)))
            var shadowInner = shieldCtx
            shadowInner.translateBy(x: 0.0, y: 0.9)
            shadowInner.fill(geometry.shieldShadow, with: .color(Self.shieldShadowColor.opacity(0.26)))

            // Solid felt shield body & rim
            shieldCtx.fill(geometry.shieldBody, with: shieldShading(in: geometry.shieldBounds))
            shieldCtx.stroke(
                geometry.shieldBody,
                with: .color(Self.shieldStroke),
                style: StrokeStyle(lineWidth: 1.2, lineJoin: .round)
            )

            // Cream dashed felt stitching
            shieldCtx.stroke(
                geometry.shieldStitching,
                with: .color(Self.stitchCream.opacity(0.40)),
                style: StrokeStyle(lineWidth: 1.0, lineCap: .round, dash: [1.0, 2.0])
            )

            // Embroidered lock shackle, body & keyhole
            shieldCtx.stroke(geometry.lockShackle, with: .color(Self.lockThread), lineWidth: 2.4)
            shieldCtx.fill(geometry.lockBody, with: .color(Self.lockThread))
            shieldCtx.stroke(
                geometry.lockKeyhole,
                with: .color(Self.keyholeRed),
                style: StrokeStyle(lineWidth: 2.3, lineCap: .round)
            )

            // Coral holding paws gripping the shield sides
            shieldCtx.fill(geometry.leftPaw, with: armShading(in: geometry.leftPawBounds))
            shieldCtx.fill(geometry.rightPaw, with: armShading(in: geometry.rightPawBounds))
        }
    }
}
