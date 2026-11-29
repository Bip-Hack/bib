import PlovCore
import SwiftUI

/// The safety hold. A risky action is frozen until a one-time code from Vonage Verify (or the
/// preview code when the engine is off) proves it's you. It grows out of the voice surface, so
/// the line BIP was saying becomes this card instead of a modal popping over it.
struct BipSafetyHoldCard: View {
    let hold: BipSafetyHold
    let session: BipHoldSession
    let actions: BipControlRoomActions

    static let keys = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "", "0", "del"]

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 8) {
                Circle()
                    .fill(BipInk.danger)
                    .frame(width: 7, height: 7)
                    .shadow(color: BipInk.danger.opacity(0.7), radius: 4)
                Text("Hold. Confirm to continue.")
                    .font(.system(size: 21, weight: .semibold))
                    .tracking(-0.4)
                    .foregroundStyle(BipInk.bone)
            }
            if !hold.prompt.isEmpty {
                Text(verbatim: "“\(hold.prompt)”")
                    .font(.system(size: 13.5, weight: .medium))
                    .foregroundStyle(BipInk.bone.opacity(0.78))
                    .lineLimit(1)
                    .truncationMode(.tail)
                    .padding(.top, 8)
                    .help(hold.prompt)
            }
            Text(hold.reason)
                .font(.system(size: 13))
                .foregroundStyle(BipInk.mute)
                .lineSpacing(2)
                .lineLimit(3)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 4)

            switch session.stage {
            case .intro, .sending:
                introActions
                    .padding(.top, 18)
                    .transition(.opacity)
            case .entering, .verifying:
                verify
                    .padding(.top, 16)
                    .transition(.opacity.combined(with: .offset(y: 6)))
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .animation(BipMotion.morph, value: session.stage)
    }

    private var introActions: some View {
        HStack(spacing: 10) {
            Spacer(minLength: 0)
            Button(action: actions.cancelHold) {
                HStack(spacing: 7) {
                    Text("Cancel")
                    BipKeycap(text: "esc")
                }
            }
            .buttonStyle(BipCapsuleButtonStyle(kind: .secondary))
            Button(action: actions.sendCode) {
                Text(session.stage == .sending ? "Sending…" : "Text me a code")
            }
            .buttonStyle(BipCapsuleButtonStyle(kind: .danger))
            .disabled(session.stage == .sending)
        }
        .overlay(alignment: .leading) {
            if let error = session.error {
                Text(error)
                    .font(.system(size: 12))
                    .foregroundStyle(Color(bipHex: 0xFF8A93))
                    .lineLimit(2)
                    .frame(maxWidth: 200, alignment: .leading)
            }
        }
    }

    private var verify: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(session.challenge?.destination ?? "Engine offline: use the preview code")
                .font(.system(size: 12))
                .foregroundStyle(BipInk.mute)
                .lineLimit(1)

            HStack(spacing: 22) {
                BipCodeSlots(code: session.code, isChecking: session.stage == .verifying, isWrong: session.error != nil)
                    .modifier(BipShake(travel: CGFloat(session.wrongCount)))
                    .animation(.linear(duration: 0.42), value: session.wrongCount)
                Spacer(minLength: 0)
                keypad
            }

            HStack(spacing: 10) {
                Text(statusText)
                    .font(.system(size: 12))
                    .foregroundStyle(session.error != nil ? Color(bipHex: 0xFF8A93) : BipInk.mute)
                    .lineLimit(2)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 8)
                if let hint = session.challenge?.sandboxHint {
                    Button(action: actions.fillPreviewCode) {
                        HStack(spacing: 5) {
                            Text("Use")
                            Text(verbatim: BipSafetyCode.grouped(hint))
                                .font(.system(size: 12, weight: .semibold, design: .monospaced))
                        }
                    }
                    .buttonStyle(BipQuietSmallButtonStyle())
                    .help("Fill the preview code")
                    .disabled(session.stage == .verifying)
                }
                Button("Cancel", action: actions.cancelHold)
                    .buttonStyle(BipQuietSmallButtonStyle())
            }
        }
    }

    private var statusText: String {
        if session.stage == .verifying { return "Checking…" }
        if let error = session.error { return error }
        return "Type the code or tap it in."
    }

    private var keypad: some View {
        VStack(spacing: 6) {
            ForEach(0..<4, id: \.self) { row in
                HStack(spacing: 6) {
                    ForEach(0..<3, id: \.self) { column in
                        keyButton(Self.keys[row * 3 + column])
                    }
                }
            }
        }
    }

    @ViewBuilder
    private func keyButton(_ key: String) -> some View {
        if key.isEmpty {
            Color.clear.frame(width: 52, height: 34)
        } else {
            Button {
                actions.pressKey(key)
            } label: {
                Group {
                    if key == "del" {
                        Image(systemName: "delete.left")
                            .font(.system(size: 13, weight: .medium))
                    } else {
                        Text(key)
                            .font(.system(size: 15, weight: .medium, design: .monospaced))
                    }
                }
                .foregroundStyle(BipInk.bone.opacity(0.9))
                .frame(width: 52, height: 34)
                .background(
                    RoundedRectangle(cornerRadius: 10, style: .continuous)
                        .fill(BipInk.ink2)
                        .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).strokeBorder(BipInk.line, lineWidth: 0.5))
                )
                .contentShape(Rectangle())
            }
            .buttonStyle(BipPressStyle())
            .disabled(session.stage == .verifying)
            .accessibilityLabel(key == "del" ? "Delete last digit" : key)
        }
    }
}

/// Six code slots, grouped 3 + 3, with a caret on the next empty one.
struct BipCodeSlots: View {
    let code: String
    let isChecking: Bool
    let isWrong: Bool

    @Environment(\.bipEyeTheme) private var theme

    var body: some View {
        let digits = Array(code)
        HStack(spacing: 6) {
            ForEach(0..<BipSafetyCode.length, id: \.self) { index in
                let filled = index < digits.count
                let caret = index == digits.count && !isChecking
                ZStack {
                    RoundedRectangle(cornerRadius: 9, style: .continuous)
                        .fill(BipInk.ink2)
                        .overlay(
                            RoundedRectangle(cornerRadius: 9, style: .continuous)
                                .strokeBorder(slotBorder(filled: filled, caret: caret), lineWidth: caret ? 1.2 : 0.75)
                        )
                    if filled {
                        Text(String(digits[index]))
                            .font(.system(size: 20, weight: .semibold, design: .monospaced))
                            .foregroundStyle(BipInk.bone)
                            .transition(.scale(scale: 0.7).combined(with: .opacity))
                    } else if caret {
                        Capsule()
                            .fill(theme.accent)
                            .frame(width: 2, height: 18)
                    }
                }
                .frame(width: 34, height: 44)
                .padding(.leading, index == 3 ? 8 : 0)
            }
        }
        .animation(BipMotion.micro, value: code)
        .accessibilityElement()
        .accessibilityLabel("Code, \(code.count) of 6 digits")
    }

    private func slotBorder(filled: Bool, caret: Bool) -> Color {
        if isWrong { return BipInk.danger.opacity(0.7) }
        if caret { return theme.accent.opacity(0.65) }
        return filled ? BipInk.lineStrong : BipInk.line
    }
}

/// One quick horizontal shake per wrong code.
struct BipShake: GeometryEffect {
    var travel: CGFloat
    var animatableData: CGFloat {
        get { travel }
        set { travel = newValue }
    }

    func effectValue(size: CGSize) -> ProjectionTransform {
        ProjectionTransform(CGAffineTransform(translationX: 7 * sin(travel * .pi * 4), y: 0))
    }
}
