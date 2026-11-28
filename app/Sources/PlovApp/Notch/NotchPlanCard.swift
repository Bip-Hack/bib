import PlovCore
import SwiftUI

/// The plan-preview approval card docked at the notch (after HeyClicky's
/// "THE PLAN / YOU'LL GET / Do it · Adjust · Nah" card), drawn in Bib's own
/// black-notch style with its tail welded to the notch body.
struct NotchPlanCard: View {
    let plan: PlanPreview
    let direction: NotchCardDirection
    let isExecuting: Bool
    let errorMessage: String?
    let actions: BibNotchActions

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.notchRendersSettled) private var rendersSettled
    @State private var revealed = false

    private var accent: Color {
        plan.isSerious
            ? Color(red: 1.0, green: 0.36, blue: 0.36)
            : Color(red: 1.0, green: 0.79, blue: 0.38)
    }

    var body: some View {
        let shape = NotchCardShape(direction: direction, cornerRadius: 20)
        ZStack {
            shape.fill(Color.black)
            shape.stroke(
                LinearGradient(
                    colors: [.white.opacity(0.16), .white.opacity(0.05)],
                    startPoint: .top,
                    endPoint: .bottom
                ),
                lineWidth: 0.75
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
                Text(plan.isSerious ? "CONFIRM FIRST" : "THE PLAN")
                    .font(.system(size: 10.5, weight: .bold, design: .rounded))
                    .tracking(1.3)
                Spacer(minLength: 8)
                Text("On this Mac")
                    .font(.system(size: 9.5, weight: .semibold, design: .rounded))
                    .foregroundStyle(.white.opacity(0.5))
            }
            .foregroundStyle(accent)

            Text(plan.headline)
                .font(.system(size: 14.5, weight: .semibold, design: .rounded))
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
                .fill(.white.opacity(0.08))
                .frame(height: 0.75)
                .padding(.vertical, 10)

            VStack(alignment: .leading, spacing: 2) {
                Text("YOU'LL GET")
                    .font(.system(size: 9.5, weight: .bold, design: .rounded))
                    .tracking(1.2)
                    .foregroundStyle(accent.opacity(0.85))
                Text(plan.outcome)
                    .font(.system(size: 13, weight: .semibold, design: .rounded))
                    .foregroundStyle(.white.opacity(0.95))
                    .lineLimit(1)
                Text(errorMessage ?? plan.outcomeDetail)
                    .font(.system(size: 10.5, weight: .medium, design: .rounded))
                    .foregroundStyle(errorMessage == nil ? .white.opacity(0.5) : Color(red: 1, green: 0.5, blue: 0.5))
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
                    .font(.system(size: 12.5, weight: .semibold, design: .rounded))
                    .foregroundStyle(plan.isSerious ? Color.white : Color.black)
                    .padding(.horizontal, 16)
                    .frame(height: 30)
                    .background(Capsule(style: .continuous).fill(plan.isSerious ? accent : Color.white))
                    .contentShape(Capsule())
                }
                .buttonStyle(NotchPressStyle())
                .keyboardShortcut(.defaultAction)
                .disabled(isExecuting)

                Button(action: actions.onAdjust) {
                    Text(plan.adjustLabel)
                        .font(.system(size: 12.5, weight: .semibold, design: .rounded))
                        .foregroundStyle(.white.opacity(0.9))
                        .padding(.horizontal, 14)
                        .frame(height: 30)
                        .background(Capsule(style: .continuous).fill(.white.opacity(0.06)))
                        .overlay(Capsule(style: .continuous).strokeBorder(.white.opacity(0.22), lineWidth: 0.75))
                        .contentShape(Capsule())
                }
                .buttonStyle(NotchPressStyle())
                .disabled(isExecuting)

                Button(action: actions.onDecline) {
                    Text(plan.declineLabel)
                        .font(.system(size: 12.5, weight: .medium, design: .rounded))
                        .foregroundStyle(.white.opacity(0.55))
                        .padding(.horizontal, 8)
                        .frame(height: 30)
                        .contentShape(Rectangle())
                }
                .buttonStyle(NotchPressStyle())
                .keyboardShortcut(.cancelAction)

                Spacer(minLength: 0)

                Text("↵ · esc")
                    .font(.system(size: 9.5, weight: .medium, design: .rounded))
                    .foregroundStyle(.white.opacity(0.32))
            }
            .opacity(isRevealed(4) ? 1 : 0)
            .animation(rowAnimation(4), value: revealed)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private func stepRow(number: Int, text: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text("\(number)")
                .font(.system(size: 10.5, weight: .bold, design: .rounded))
                .foregroundStyle(accent)
                .frame(width: 18, height: 18)
                .background(Circle().fill(accent.opacity(0.16)))
                .alignmentGuide(.firstTextBaseline) { dimensions in dimensions[.bottom] - 5 }
            Text(text)
                .font(.system(size: 12.5, weight: .regular, design: .rounded))
                .foregroundStyle(.white.opacity(0.86))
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
