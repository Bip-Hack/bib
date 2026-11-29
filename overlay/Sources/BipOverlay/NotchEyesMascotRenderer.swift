import BipOverlayCore
import SwiftUI

/// The team's latest look (Bip-Hack/bib notch UI): a black notch with only BIP's live eyes, no body.
/// The eyes are the ported `BipEyesCanvas` and the outline is the team's own `NotchShape` (both copied from
/// Bip-Hack/bib). The mascot panel is draggable; released near the hardware notch it docks into it
/// (`NotchDockPanel`), where this renderer draws the welded band instead of the floating tab.
///
/// State map: idle half-lidded and drifting toward the pointer; listening wide open with a soft
/// cyan rim that swells with the mic level; thinking narrowed and sliding; acting locked on the AI
/// cursor; speaking pulsing; blocked red stern bars with a red rim, and the blue dot's crimson fur
/// bristling out from behind the band (the old ball's Crimson Lock, ~60 ms snap), calming when it ends.
struct NotchEyesMascotRenderer: BipMascotRenderer {
    static let id = "notch"
    static let displayName = "Notch eyes (team UI)"

    init() {}

    func body(context: MascotRenderContext) -> some View {
        NotchEyesView(context: context)
    }
}

/// How the notch eyes are laid out: the floating tab (default), welded into the notch, or the outline hint
/// shown while a drag hovers over the snap zone.
enum NotchEyesStyle: Equatable {
    case floating
    /// `body` is the docked body's size, `band` the solid band's depth (the hardware notch's height).
    case docked(body: CGSize, band: CGFloat)
    case hint(body: CGSize, band: CGFloat)
}

private struct NotchEyesStyleKey: EnvironmentKey {
    static let defaultValue: NotchEyesStyle = .floating
}

extension EnvironmentValues {
    var notchEyesStyle: NotchEyesStyle {
        get { self[NotchEyesStyleKey.self] }
        set { self[NotchEyesStyleKey.self] = newValue }
    }
}

private struct NotchEyesView: View {
    let context: MascotRenderContext
    @Environment(\.notchEyesStyle) private var style

    var body: some View {
        let size = context.size
        let red = context.blend { $0 == .blocked ? 1.0 : 0.0 }
        let listen = context.blend { $0 == .listening ? 1.0 : 0.0 }
        let rimColor = red > 0.5
            ? Color(red: 1.0, green: 0.23, blue: 0.29)
            : Color(red: 0.35, green: 0.85, blue: 1.0)
        let rim = max(red, listen * (0.55 + 0.45 * min(1, context.audioLevel * 3)))
        let fur = NotchRedFur.pose(context: context)

        switch style {
        case .floating:
            let width = size * 0.9
            let height = width * 0.36
            let left = (size - width) / 2
            let top = size - height - size * 0.08
            let shape = NotchShape(edge: .top, flareRadius: height * 0.22, cornerRadius: height * 0.42)
            ZStack(alignment: .topLeading) {
                if let fur {
                    NotchRedFur(pose: fur)
                        .frame(width: width * 1.12, height: height * 2.3)
                        .position(x: size / 2, y: top + height * 0.5)
                }
                band(shape, red: red, rim: rim, rimColor: rimColor)
                    .frame(width: width, height: height)
                    .offset(x: left, y: top)
                eyes(height: height * 0.62)
                    .position(x: size / 2, y: top + height * 0.5)
            }
            .frame(width: size, height: size, alignment: .topLeading)
            .allowsHitTesting(false)

        case .docked(let body, let bandDepth):
            let shape = NotchShape(edge: .top, flareRadius: 10, cornerRadius: min(16, body.height * 0.4))
            let stripDepth = max(8, body.height - bandDepth)
            ZStack(alignment: .top) {
                if let fur {
                    // The coat sits behind the band; its upper half is off the top of the screen, so the
                    // bristles come out of the notch at the sides and below.
                    NotchRedFur(pose: fur)
                        .frame(width: body.width + 56, height: body.height * 2 + 44)
                        .position(x: size / 2, y: 0)
                }
                band(shape, red: red, rim: rim, rimColor: rimColor)
                    .frame(width: body.width, height: body.height)
                eyes(height: min(stripDepth * 0.86, 26))
                    .position(x: size / 2, y: bandDepth + stripDepth * 0.5)
            }
            .frame(width: size, height: size, alignment: .top)
            .allowsHitTesting(false)

        case .hint(let body, _):
            let shape = NotchShape(edge: .top, flareRadius: 10, cornerRadius: min(16, body.height * 0.4))
            ZStack(alignment: .top) {
                shape
                    .fill(Color.black.opacity(0.35))
                    .overlay(
                        shape.stroke(
                            Color(red: 0.35, green: 0.85, blue: 1.0).opacity(0.75 + 0.25 * sin(context.time * 5)),
                            style: StrokeStyle(lineWidth: 2, dash: [6, 4])
                        )
                    )
                    .shadow(color: Color(red: 0.35, green: 0.85, blue: 1.0).opacity(0.6), radius: 8)
                    .frame(width: body.width, height: body.height)
            }
            .frame(width: size, height: size, alignment: .top)
            .allowsHitTesting(false)
        }
    }

    private func band(_ shape: NotchShape, red: Double, rim: Double, rimColor: Color) -> some View {
        shape
            .fill(Color.black)
            .overlay(shape.stroke(rimColor.opacity(0.85 * rim), lineWidth: 1.5))
            .shadow(color: rimColor.opacity(0.55 * rim), radius: 10)
            .shadow(color: .black.opacity(0.35), radius: 10, y: 4)
            .overlay {
                if red > 0.01 {
                    shape.fill(Color(red: 1.0, green: 0.16, blue: 0.22).opacity(red * (0.18 + 0.06 * sin(context.time * 6.0))))
                }
            }
    }

    private func eyes(height eyeHeight: CGFloat) -> some View {
        let from = BipEyePose.target(for: LoafMascotRenderer.bipMood(for: context.previousMood), theme: .porcelain)
        let to = BipEyePose.target(for: LoafMascotRenderer.bipMood(for: context.mood), theme: .porcelain)
        var pose = to - from
        pose.scale(by: min(max(context.transition, 0), 1))
        pose = from + pose
        let allowsLife = context.mood != .blocked
        let look = context.look
        let drift = allowsLife
            ? CGVector(dx: max(-1, min(1, look.dx)) * 0.25, dy: max(-1, min(1, look.dy)) * 0.18)
            : .zero
        let level: Double? = context.mood == .listening ? context.audioLevel : nil
        return BipEyesCanvas(
            pose: pose,
            time: context.time,
            level: level,
            moodStart: nil,
            drift: drift,
            allowsLife: allowsLife
        )
        .frame(width: eyeHeight * BipEyes.widthRatio, height: eyeHeight * BipEyes.heightRatio)
    }
}

/// The blue dot's own fur (`DotMascotPainter.drawFur`) in crimson, bristling: the Crimson Lock coat worn
/// behind the notch band while Bip is blocked.
struct NotchRedFur: View {
    let pose: DotPose

    var body: some View {
        Canvas { graphics, size in
            DotMascotPainter.drawFur(pose, in: &graphics, rect: CGRect(origin: .zero, size: size))
        }
        // `grow` carries the fade-out: the coat stays crimson and only its opacity drops after a block.
        .opacity(min(1, max(0, pose.grow)))
    }

    /// The coat's pose for this frame, `nil` when there is nothing to draw. The bristle snaps in about 60 ms
    /// with the dot's 1.25 overshoot, then quivers; after the block it lies down and fades with the mood blend.
    static func pose(context: MascotRenderContext) -> DotPose? {
        let red: Double
        let bristle: Double
        if context.mood == .blocked {
            let age = max(0, context.moodAge)
            red = 1
            bristle = age < 0.06 ? 1.25 * age / 0.06 : 1 + 0.25 * exp(-(age - 0.06) * 10)
        } else {
            red = min(1, max(0, context.blend { $0 == .blocked ? 1.0 : 0.0 }))
            bristle = red
        }
        guard red > 0.01 else { return nil }
        var pose = DotPose()
        pose.red = 1
        pose.bristle = bristle
        pose.furRipple = DotPose.Ripple(amplitude: 0.08 * red, phase: context.time * 7)
        pose.furWind = CGVector(dx: sin(context.time * 23) * 0.6 * red, dy: 0)
        pose.grow = red
        return pose
    }
}
