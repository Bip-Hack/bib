import BipOverlayCore
import SwiftUI

struct OverlayCanvasView: View {
    let viewModel: OverlayViewModel

    var body: some View {
        let engine = viewModel.engine
        let now = viewModel.now
        let presentation = viewModel.presentation
        let safeInsets = viewModel.safeInsets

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

            // Layer 4: nothing persistent floats over bottom-center app input bars. Status lives in the
            // menu bar menu; live feedback rides the corner mascot's speech bubble.
            if viewModel.hudPillEnabled {
                // Legacy layout (`--hud-pill`): answer toast stacked on the bottom-center HUD pill.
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
            } else {
                // The bubble carries answers; the toast only steps in when the bubble cannot
                // (mascot or bubbles off, Lights Out) and then docks in the bottom-right corner.
                VStack(alignment: .trailing, spacing: 0) {
                    Spacer()

                    if presentation.answerToastVisible, let card = engine.answerCard {
                        AnswerCardToastView(card: card)
                            .transition(.move(edge: .trailing).combined(with: .opacity))
                    }
                }
                .frame(maxWidth: .infinity, alignment: .trailing)
                .padding(.bottom, 18 + safeInsets.bottom)
                .padding(.trailing, 18 + safeInsets.right)
                .animation(.spring(response: 0.32, dampingFraction: 0.82), value: engine.answerCard != nil)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color.clear)
        .opacity(presentation.overlayVisible ? 1.0 : 0.0)
        .animation(.easeInOut(duration: 0.2), value: presentation.overlayVisible)
        .allowsHitTesting(false)
    }

    private func crimsonLockState(from effect: CursorEffect) -> CrimsonLockState? {
        if case let .crimsonLock(state) = effect {
            return state
        }
        return nil
    }
}
