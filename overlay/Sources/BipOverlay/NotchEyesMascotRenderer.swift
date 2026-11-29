import BipOverlayCore
import SwiftUI

/// The team's latest look (Bip-Hack/bib notch UI): a black notch with only BIP's live eyes, no body.
/// The eyes are the ported `BipEyesCanvas`; the notch is drawn here (flat top, rounded bottom, like
/// the MacBook's hardware notch). The mascot panel stays draggable as before.
///
/// State map: idle half-lidded and drifting toward the pointer; listening wide open with a soft
/// cyan rim that swells with the mic level; thinking narrowed and sliding; acting locked on the AI
/// cursor; speaking pulsing; blocked red stern bars with a red rim.
struct NotchEyesMascotRenderer: BipMascotRenderer {
    static let id = "notch"
    static let displayName = "Notch eyes (team UI)"

    init() {}

    func body(context: MascotRenderContext) -> some View {
        let size = context.size
        let width = size * 0.9
        let height = width * 0.36
        let left = (size - width) / 2
        let top = size - height - size * 0.08

        let from = BipEyePose.target(for: LoafMascotRenderer.bipMood(for: context.previousMood), theme: .porcelain)
        let to = BipEyePose.target(for: LoafMascotRenderer.bipMood(for: context.mood), theme: .porcelain)
        var pose = to - from
        pose.scale(by: min(max(context.transition, 0), 1))
        pose = from + pose

        let red = context.blend { $0 == .blocked ? 1.0 : 0.0 }
        let listen = context.blend { $0 == .listening ? 1.0 : 0.0 }
        let allowsLife = context.mood != .blocked
        let look = context.look
        let drift = allowsLife
            ? CGVector(dx: max(-1, min(1, look.dx)) * 0.25, dy: max(-1, min(1, look.dy)) * 0.18)
            : .zero
        let level: Double? = context.mood == .listening ? context.audioLevel : nil
        let eyeHeight = height * 0.62
        let rimColor = red > 0.5
            ? Color(red: 1.0, green: 0.23, blue: 0.29)
            : Color(red: 0.35, green: 0.85, blue: 1.0)
        let rim = max(red, listen * (0.55 + 0.45 * min(1, (context.audioLevel) * 3)))
        let shape = NotchPillShape(bottomRadius: height * 0.48, topRadius: height * 0.14)

        return ZStack(alignment: .topLeading) {
            shape
                .fill(Color.black)
                .overlay(
                    shape.stroke(rimColor.opacity(0.85 * rim), lineWidth: 1.5)
                )
                .shadow(color: rimColor.opacity(0.55 * rim), radius: 10)
                .shadow(color: .black.opacity(0.35), radius: 10, y: 4)
                .overlay {
                    if red > 0.01 {
                        shape.fill(Color(red: 1.0, green: 0.16, blue: 0.22).opacity(red * (0.18 + 0.06 * sin(context.time * 6.0))))
                    }
                }
                .frame(width: width, height: height)
                .offset(x: left, y: top)

            BipEyesCanvas(
                pose: pose,
                time: context.time,
                level: level,
                moodStart: nil,
                drift: drift,
                allowsLife: allowsLife
            )
            .frame(width: eyeHeight * BipEyes.widthRatio, height: eyeHeight * BipEyes.heightRatio)
            .position(x: size / 2, y: top + height * 0.5)
        }
        .frame(width: size, height: size, alignment: .topLeading)
        .allowsHitTesting(false)
    }
}

/// Hardware-notch outline: small outward flare at the top corners, large rounded bottom corners.
struct NotchPillShape: Shape {
    var bottomRadius: CGFloat
    var topRadius: CGFloat

    func path(in rect: CGRect) -> Path {
        let br = min(bottomRadius, rect.height / 2, rect.width / 2)
        let tr = min(topRadius, rect.height / 3)
        var p = Path()
        p.move(to: CGPoint(x: rect.minX, y: rect.minY))
        p.addLine(to: CGPoint(x: rect.maxX, y: rect.minY))
        p.addQuadCurve(to: CGPoint(x: rect.maxX - tr, y: rect.minY + tr), control: CGPoint(x: rect.maxX - tr, y: rect.minY))
        p.addLine(to: CGPoint(x: rect.maxX - tr, y: rect.maxY - br))
        p.addQuadCurve(to: CGPoint(x: rect.maxX - tr - br, y: rect.maxY), control: CGPoint(x: rect.maxX - tr, y: rect.maxY))
        p.addLine(to: CGPoint(x: rect.minX + tr + br, y: rect.maxY))
        p.addQuadCurve(to: CGPoint(x: rect.minX + tr, y: rect.maxY - br), control: CGPoint(x: rect.minX + tr, y: rect.maxY))
        p.addLine(to: CGPoint(x: rect.minX + tr, y: rect.minY + tr))
        p.addQuadCurve(to: CGPoint(x: rect.minX, y: rect.minY), control: CGPoint(x: rect.minX + tr, y: rect.minY))
        p.closeSubpath()
        return p
    }
}
