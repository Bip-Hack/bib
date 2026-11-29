import BipOverlayCore
import AppKit
import SwiftUI

// MARK: - Bip, the funny dot

/// One fuzzy blue ball with two bead eyes and nothing else. The left eye is a little bigger than
/// the right, idle plays a gag every few seconds, the mouth exists only while he speaks, yawns,
/// smiles or frowns, and on a block he turns crimson, bristles and glares.
///
/// The motion lives in `DotMotionModel` (BipOverlayCore), the drawing in `DotMascotPainter`.
/// This file is the glue: each view instance owns one model and runs its own frame clock, at
/// 60 fps while anything moves and at 30 fps when he only breathes.
struct DotMascotRenderer: BipMascotRenderer {
    static let id = "dot"
    static let displayName = "Bip (blue dot)"

    init() {}

    func body(context: MascotRenderContext) -> some View {
        DotMascotLiveView(context: context)
    }
}

/// The single adapter point between the host context and the dot's behavior hints:
/// `(behavior, facing, window velocity in design units per second)`.
private func hints(from context: MascotRenderContext) -> (DotBehavior, Double, CGVector) {
    let behavior = DotBehavior(rawValue: context.behavior.rawValue) ?? .none
    let facing = min(max(context.facing.isFinite ? context.facing : 0.0, -1.0), 1.0)
    let unitsPerPoint = 100.0 / max(1.0, Double(context.size))
    let velocity = CGVector(dx: Double(context.velocity.dx) * unitsPerPoint, dy: Double(context.velocity.dy) * unitsPerPoint)
    return (behavior, facing, velocity)
}

@MainActor
private final class DotMotionBox {
    private var model = DotMotionModel()

    func frame(at date: Date, context: MascotRenderContext) -> (pose: DotPose, atRest: Bool) {
        let (behavior, facing, velocity) = hints(from: context)
        let input = DotMotionInput(
            mood: context.mood,
            look: context.look,
            audioLevel: context.audioLevel,
            behavior: behavior,
            facing: facing,
            velocity: velocity,
            shakeIntensity: context.shakeIntensity,
            bonkImpulse: context.bonkImpulse,
            silentAckPulse: context.silentAckPulse,
            reduceMotion: NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
        )
        let pose = model.advance(to: date.timeIntervalSinceReferenceDate, input: input)
        return (pose, model.isAtRest)
    }
}

private struct DotMascotLiveView: View {
    let context: MascotRenderContext

    @State private var box = DotMotionBox()
    @State private var resting = false

    var body: some View {
        TimelineView(.animation(minimumInterval: resting ? 1.0 / 30.0 : 1.0 / 60.0)) { timeline in
            let frame = box.frame(at: timeline.date, context: context)
            Canvas { graphics, canvasSize in
                DotMascotPainter.draw(frame.pose, in: &graphics, size: canvasSize)
            }
            .onChange(of: frame.atRest) { _, atRest in
                resting = atRest
            }
        }
    }
}
