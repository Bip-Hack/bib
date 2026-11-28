import BipOverlayCore
import SwiftUI

struct OverlayCanvasView: View {
    let viewModel: OverlayViewModel

    var body: some View {
        let engine = viewModel.engine
        let now = viewModel.now

        ZStack {
            // Layer 1: Global ⌥⌘L "Lights Out" pitch-black blackout curtain
            Color.black
                .opacity(engine.lightsOutEnabled ? 1.0 : 0.0)
                .animation(.easeInOut(duration: 0.35), value: engine.lightsOutEnabled)
                .ignoresSafeArea()

            // Layer 2: Active visual effect (snap zone, laser target box, focus beam, scroll chevrons, drag trail, action badge)
            ActiveEffectLayerView(
                effect: engine.activeEffect,
                screen: engine.screen,
                cursorPosition: engine.cursorPosition,
                now: now
            )

            // Layer 3: Animated glowing AI cursor / Crimson Lock Shield / Gemini Halo
            if engine.cursorVisible {
                GlowingAICursorView(
                    position: engine.cursorPosition,
                    style: engine.cursorStyle,
                    trail: engine.cursorTrail,
                    crimsonLock: crimsonLockState(from: engine.activeEffect),
                    now: now
                )
                .transition(.opacity.combined(with: .scale(scale: 0.75)))
            }

            // Layer 4: Floating Answer Card toast + Persistent Compact HUD Pill (bottom-center)
            VStack(spacing: 10) {
                Spacer()

                if let card = engine.answerCard {
                    AnswerCardToastView(card: card)
                        .transition(.move(edge: .bottom).combined(with: .opacity))
                }

                HUDPillView(engine: engine, now: now)
            }
            .padding(.bottom, 26)
            .padding(.horizontal, 24)
            .animation(.spring(response: 0.32, dampingFraction: 0.82), value: engine.answerCard != nil)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color.clear)
        .allowsHitTesting(false)
    }

    private func crimsonLockState(from effect: CursorEffect) -> CrimsonLockState? {
        if case let .crimsonLock(state) = effect {
            return state
        }
        return nil
    }
}
