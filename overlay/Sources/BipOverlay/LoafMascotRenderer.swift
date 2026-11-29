import BipOverlayCore
import SwiftUI

/// The team's "Loaf" cat (`BipLoafArt` fur plate) with BIP's live lidded eyes (`BipEyesCanvas`),
/// both ported from Bip-Hack/bib. Opt-in: `BIP_MASCOT=loaf` (or `--mascot loaf`); the default stays
/// the blue dot.
///
/// State map (our `MascotMood` -> the rig's `BipMood`):
/// - idle -> idle: deadpan half-lidded eyes, blinks, saccades, drift toward the pointer;
/// - listening -> listening: lids fully open, taller brighter eyes swelling with the mic level;
/// - thinking -> thinking: narrowed eyes sliding sideways together;
/// - acting -> pointing: eyes locked on the glowing AI cursor;
/// - speaking -> speaking: eyes pulse with syllables;
/// - blocked -> danger: thin, still, red stern bars plus a red tint over the plate.
///
/// A pure function of `MascotRenderContext`: the host's frame clock feeds `context.time` (blinks and
/// saccades), the pose blends from the previous mood with `context.transition`, and `context.look`
/// (pointer or AI cursor, already smoothed by the host) moves the eyes.
struct LoafMascotRenderer: BipMascotRenderer {
    static let id = "loaf"
    static let displayName = "Loaf (team cat)"

    init() {}

    static func bipMood(for mood: MascotMood) -> BipMood {
        switch mood {
        case .idle: .idle
        case .listening: .listening
        case .thinking: .thinking
        case .acting: .pointing
        case .speaking: .speaking
        case .blocked: .danger
        }
    }

    func body(context: MascotRenderContext) -> some View {
        let size = context.size
        // Leave room for the bubble tail at the top and the floor at the bottom.
        let plateWidth = size * 0.96
        let plateHeight = plateWidth * BipLoafArt.aspect
        let top = size - plateHeight - size * 0.02
        let left = (size - plateWidth) / 2
        let eyeMid = CGPoint(
            x: left + (BipLoafArt.leftEye.x + BipLoafArt.rightEye.x) / 2 * plateWidth,
            y: top + (BipLoafArt.leftEye.y + BipLoafArt.rightEye.y) / 2 * plateHeight
        )
        let eyeHeight = plateWidth * 0.175

        let from = BipEyePose.target(for: Self.bipMood(for: context.previousMood), theme: .porcelain)
        let to = BipEyePose.target(for: Self.bipMood(for: context.mood), theme: .porcelain)
        var pose = to - from
        pose.scale(by: min(max(context.transition, 0), 1))
        pose = from + pose

        let red = context.blend { $0 == .blocked ? 1.0 : 0.0 }
        let allowsLife = context.mood != .blocked
        let look = context.look
        let drift = allowsLife
            ? CGVector(dx: max(-1, min(1, look.dx)) * 0.2, dy: max(-1, min(1, look.dy)) * 0.16)
            : .zero
        let level: Double? = context.mood == .listening ? context.audioLevel : nil
        let breath = 1.0 + 0.012 * sin(context.time * 2.0 * .pi / 3.6) * (1.0 - red)

        return ZStack(alignment: .topLeading) {
            // Floor shadow
            Ellipse()
                .fill(
                    RadialGradient(
                        colors: [Color.black.opacity(0.38), Color.black.opacity(0)],
                        center: .center,
                        startRadius: 0,
                        endRadius: plateWidth * 0.42
                    )
                )
                .frame(width: plateWidth * 0.84, height: size * 0.09)
                .offset(x: (size - plateWidth * 0.84) / 2, y: size - size * 0.1)

            plate(width: plateWidth, height: plateHeight, red: red, time: context.time)
                .scaleEffect(x: 1.0, y: breath, anchor: .bottom)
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
            .position(x: eyeMid.x, y: eyeMid.y + top * (breath - 1.0))
        }
        .frame(width: size, height: size, alignment: .topLeading)
        .allowsHitTesting(false)
    }

    @ViewBuilder
    private func plate(width: CGFloat, height: CGFloat, red: Double, time: TimeInterval) -> some View {
        if let image = BipLoafArt.image {
            let base = Image(nsImage: image)
                .resizable()
                .interpolation(.high)
                .frame(width: width, height: height)
            base.overlay {
                if red > 0.01 {
                    // Crimson Lock: a red wash clipped to the fur (the plate's own alpha), pulsing gently.
                    Color(red: 1.0, green: 0.16, blue: 0.22)
                        .opacity(red * (0.46 + 0.08 * sin(time * 6.0)))
                        .mask(base)
                        .blendMode(.multiply)
                    Color(red: 1.0, green: 0.23, blue: 0.29)
                        .opacity(red * 0.22)
                        .mask(base)
                }
            }
        } else {
            // The plate failed to decode: a plain loaf silhouette keeps the eyes readable.
            RoundedRectangle(cornerRadius: height * 0.42, style: .continuous)
                .fill(Color(red: 0.86, green: 0.74 - 0.5 * red, blue: 0.6 - 0.4 * red))
                .frame(width: width, height: height * 0.8)
                .offset(y: height * 0.2)
        }
    }
}
