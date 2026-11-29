import PlovCore
import SwiftUI

/// The plan-preview approval card docked at the notch (after HeyClicky's
/// "THE PLAN / YOU'LL GET / Do it · Adjust · Nah" card), drawn in Bib's own
/// black-notch style with its tail welded to the notch body (BIP: one light, crimson when serious).
struct NotchPlanCard: View {
    let plan: PlanPreview
    let direction: NotchCardDirection
    let isExecuting: Bool
    let errorMessage: String?
    let actions: BibNotchActions

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    @Environment(\.notchRendersSettled) private var rendersSettled
    @Environment(\.bipEyeTheme) private var theme
    @State private var revealed = false

    /// One light: BIP's eye color, or crimson when the step is serious.
    private var accent: Color {
        plan.isSerious ? BipInk.danger : theme.glow
    }

    var body: some View {
        let shape = NotchCardShape(direction: direction, cornerRadius: 20)
        ZStack {
            BipNotchToGlassBackground(
                edge: .top,
                isWeldedToBezel: false,
                solidNotchFraction: 0,
                backdropLuminance: 0.26,
                reduceTransparency: reduceTransparency,
                blurInsets: shape.contentInsets,
                cornerRadius: 20
            )
            .clipShape(shape)

            BipIridescentRim(
                shape: shape,
                weldedEdge: nil,
                isFlowing: !plan.isSerious,
                isDanger: plan.isSerious,
                lineWidth: plan.isSerious ? 1.3 : 1.0,
                innerGlowWidth: 5.0
            )
            content
                .padding(.horizontal, 16)
                .padding(.vertical, 14)
                .padding(shape.contentInsets)
        }
        .shadow(color: .black.opacity(0.35), radius: 16, y: 6)
        .onAppear(perform: reveal)
        .onChange(of: plan) { _, _ in reveal() }
    }

    private var content: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 6) {
                Image(systemName: plan.isSerious ? "lock.shield.fill" : "sparkle")
                    .font(.system(size: 10, weight: .bold))
                Text(plan.isSerious ? "Confirm first" : "The plan")
                    .font(.system(size: 11.5, weight: .semibold))
                Spacer(minLength: 8)
                Text("On this Mac")
                    .font(.system(size: 10.5))
                    .foregroundStyle(BipInk.mute)
            }
            .foregroundStyle(accent)

            Text(plan.headline)
                .font(.system(size: 14.5, weight: .semibold))
                .foregroundStyle(.white)
                .lineLimit(2)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 7)

            VStack(alignment: .leading, spacing: 6) {
                ForEach(Array(plan.steps.prefix(3).enumerated()), id: \.offset) { index, step in
                    stepRow(number: index + 1, text: step)
                        .opacity(isRevealed(index) ? 1 : 0)
                        .offset(y: isRevealed(index) ? 0 : 4)
                        .blur(radius: isRevealed(index) ? 0 : 2)
                        .animation(rowAnimation(index), value: revealed)
                }
            }
            .padding(.top, 10)

            Rectangle()
                .fill(BipInk.line)
                .frame(height: 0.5)
                .padding(.vertical, 10)

            VStack(alignment: .leading, spacing: 2) {
                Text("You'll get")
                    .font(.system(size: 10.5, weight: .medium))
                    .foregroundStyle(BipInk.mute)
                Text(plan.outcome)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(.white.opacity(0.95))
                    .lineLimit(1)
                Text(errorMessage ?? plan.outcomeDetail)
                    .font(.system(size: 10.5, weight: .medium))
                    .foregroundStyle(errorMessage == nil ? BipInk.mute : BipInk.danger)
                    .lineLimit(1)
            }
            .opacity(isRevealed(3) ? 1 : 0)
            .animation(rowAnimation(3), value: revealed)

            Spacer(minLength: 10)

            HStack(spacing: 8) {
                Button(action: actions.onApprove) {
                    HStack(spacing: 5) {
                        if isExecuting {
                            ProgressView()
                                .controlSize(.mini)
                                .tint(plan.isSerious ? .white : .black)
                        }
                        Text(plan.approveLabel)
                    }
                    .font(.system(size: 12.5, weight: .semibold))
                    .foregroundStyle(plan.isSerious ? Color.white : theme.onAccent)
                    .padding(.horizontal, 16)
                    .frame(height: 30)
                    .background(Capsule(style: .continuous).fill(plan.isSerious ? BipInk.danger : theme.accent))
                    .contentShape(Capsule())
                }
                .buttonStyle(NotchPressStyle())
                .keyboardShortcut(.defaultAction)
                .disabled(isExecuting)

                Button(action: actions.onAdjust) {
                    Text(plan.adjustLabel)
                        .font(.system(size: 12.5, weight: .semibold))
                        .foregroundStyle(BipInk.bone.opacity(0.9))
                        .padding(.horizontal, 14)
                        .frame(height: 30)
                        .background(Capsule(style: .continuous).fill(BipInk.ink2))
                        .overlay(Capsule(style: .continuous).strokeBorder(BipInk.lineStrong, lineWidth: 0.5))
                        .contentShape(Capsule())
                }
                .buttonStyle(NotchPressStyle())
                .disabled(isExecuting)

                Button(action: actions.onDecline) {
                    Text(plan.declineLabel)
                        .font(.system(size: 12.5, weight: .medium))
                        .foregroundStyle(BipInk.mute)
                        .padding(.horizontal, 8)
                        .frame(height: 30)
                        .contentShape(Rectangle())
                }
                .buttonStyle(NotchPressStyle())
                .keyboardShortcut(.cancelAction)

                Spacer(minLength: 0)

                Text("↵ · esc")
                    .font(.system(size: 9.5, weight: .medium))
                    .foregroundStyle(BipInk.faint)
            }
            .opacity(isRevealed(4) ? 1 : 0)
            .animation(rowAnimation(4), value: revealed)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private func stepRow(number: Int, text: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text("\(number)")
                .font(.system(size: 10.5, weight: .bold))
                .foregroundStyle(accent)
                .frame(width: 18, height: 18)
                .background(Circle().fill(accent.opacity(0.16)))
                .alignmentGuide(.firstTextBaseline) { dimensions in dimensions[.bottom] - 5 }
            Text(text)
                .font(.system(size: 12.5, weight: .regular))
                .foregroundStyle(BipInk.bone.opacity(0.9))
                .lineLimit(1)
                .truncationMode(.middle)
        }
    }

    private func isRevealed(_ index: Int) -> Bool {
        reduceMotion || rendersSettled || revealed
    }

    private func rowAnimation(_ index: Int) -> Animation? {
        guard !reduceMotion, revealed else { return nil }
        return NotchMotion.stagger(index: index).delay(0.10)
    }

    /// Steps land one beat after another so the plan reads in order, then the
    /// outcome, then the answers. Each row carries its own delayed spring.
    private func reveal() {
        revealed = false
        DispatchQueue.main.async {
            revealed = true
        }
    }
}

private struct NotchRendersSettledKey: EnvironmentKey {
    static let defaultValue = false
}

extension EnvironmentValues {
    /// Snapshots draw every staged reveal in its final state, since an
    /// offscreen render never runs `onAppear` animations.
    var notchRendersSettled: Bool {
        get { self[NotchRendersSettledKey.self] }
        set { self[NotchRendersSettledKey.self] = newValue }
    }
}
