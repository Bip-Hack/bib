import PlovCore
import SwiftUI

/// Settings docked at the open notch: quiet rows, hairline separators, selectors in BIP's eye
/// color. Presentation only; every row calls the same handlers the menu bar uses.
struct BipNotchSettingsCard: View {
    let state: PlovAppState
    let onToggleVoice: @MainActor () -> Void
    let onToggleSpicyMode: @MainActor () -> Void
    let onToggleCompareMode: @MainActor () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("Settings")
                .font(.system(size: 14, weight: .semibold))
                .tracking(-0.2)
                .foregroundStyle(BipInk.bone)
                .padding(.bottom, 6)

            BipHairline()
            BipSettingsRow(title: "Voice replies", detail: state.voiceProviderShortLabel) {
                BipToggle(isOn: state.isVoiceEnabled, label: "Voice replies", action: onToggleVoice)
            }
            BipHairline()
            BipSettingsRow(title: "Personality", detail: nil) {
                BipSegmented(
                    options: ["Spicy", "Clean"],
                    selectedIndex: state.isSpicyMode ? 0 : 1,
                    label: "Personality"
                ) { index in
                    if (index == 0) != state.isSpicyMode {
                        onToggleSpicyMode()
                    }
                }
            }
            BipHairline()
            BipSettingsRow(title: "Compare", detail: "Base vs BIP") {
                BipToggle(isOn: state.isCompareModeEnabled, label: "Compare Base vs BIP", action: onToggleCompareMode)
            }
            BipHairline()
            BipSettingsRow(title: "Teach mode", detail: nil) {
                BipToggle(isOn: state.isTeachModeEnabled, label: "Teach mode") {
                    state.isTeachModeEnabled.toggle()
                }
            }
            BipHairline()
            BipSettingsRow(title: "Edge glow", detail: nil) {
                BipToggle(isOn: state.isScreenEdgeGlowEnabled, label: "Screen-edge glow") {
                    state.isScreenEdgeGlowEnabled.toggle()
                    state.onScreenEdgeGlowPreferenceDidChange?(state.isScreenEdgeGlowEnabled)
                }
            }
            BipHairline()
            BipSettingsRow(title: "Eye color", detail: state.eyeTheme.displayName) {
                BipThemePicker(selection: state.eyeTheme) { theme in
                    state.eyeTheme = theme
                }
            }
            BipHairline()

            HStack(spacing: 5) {
                Image(systemName: "lock.fill")
                    .font(.system(size: 9, weight: .semibold))
                Text("Model ")
                    + Text(state.activeModelTier).font(.system(size: 11, weight: .medium, design: .monospaced))
                    + Text(" · asks before acting · 2FA on risky steps")
            }
            .font(.system(size: 11))
            .foregroundStyle(BipInk.mute)
            .lineLimit(1)
            .minimumScaleFactor(0.85)
            .padding(.top, 9)
        }
    }
}

struct BipHairline: View {
    var body: some View {
        Rectangle().fill(BipInk.line).frame(height: 0.5)
    }
}

private struct BipSettingsRow<Control: View>: View {
    let title: String
    let detail: String?
    @ViewBuilder let control: Control

    var body: some View {
        HStack(spacing: 10) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(title)
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(BipInk.bone)
                if let detail {
                    Text(detail)
                        .font(.system(size: 11.5))
                        .foregroundStyle(BipInk.mute)
                        .lineLimit(1)
                }
            }
            Spacer(minLength: 8)
            control
        }
        .frame(height: 31)
    }
}

/// Switch in BIP's eye color.
struct BipToggle: View {
    let isOn: Bool
    let label: String
    let action: @MainActor () -> Void

    @Environment(\.bipEyeTheme) private var theme

    var body: some View {
        Button(action: action) {
            ZStack(alignment: isOn ? .trailing : .leading) {
                Capsule(style: .continuous)
                    .fill(isOn ? theme.accent : BipInk.ink3)
                    .overlay(Capsule(style: .continuous).strokeBorder(isOn ? Color.clear : BipInk.lineStrong, lineWidth: 0.5))
                Circle()
                    .fill(isOn ? BipInk.ink0 : BipInk.mute)
                    .frame(width: 15, height: 15)
                    .shadow(color: .black.opacity(0.35), radius: 1.5, y: 1)
                    .padding(2.5)
            }
            .frame(width: 34, height: 20)
            .contentShape(Capsule())
        }
        .buttonStyle(BipPressStyle())
        .animation(BipMotion.micro, value: isOn)
        .accessibilityLabel(label)
        .accessibilityValue(isOn ? "On" : "Off")
    }
}

/// Two-to-three option selector; the selected pill slides between options.
struct BipSegmented: View {
    let options: [String]
    let selectedIndex: Int
    let label: String
    let onSelect: @MainActor (Int) -> Void

    @Environment(\.bipEyeTheme) private var theme
    @Namespace private var selectionNamespace

    var body: some View {
        HStack(spacing: 0) {
            ForEach(Array(options.enumerated()), id: \.offset) { index, option in
                let isSelected = index == selectedIndex
                Button {
                    onSelect(index)
                } label: {
                    Text(option)
                        .font(.system(size: 11.5, weight: isSelected ? .semibold : .regular))
                        .foregroundStyle(isSelected ? BipInk.bone : BipInk.mute)
                        .padding(.horizontal, 10)
                        .frame(height: 22)
                        .background {
                            if isSelected {
                                Capsule(style: .continuous)
                                    .fill(theme.accent.opacity(0.2))
                                    .overlay(Capsule(style: .continuous).strokeBorder(theme.accent.opacity(0.45), lineWidth: 0.5))
                                    .matchedGeometryEffect(id: "selection", in: selectionNamespace)
                            }
                        }
                        .contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("\(label): \(option)")
                .accessibilityAddTraits(isSelected ? .isSelected : [])
            }
        }
        .padding(2)
        .background(
            Capsule(style: .continuous)
                .fill(BipInk.ink2)
                .overlay(Capsule(style: .continuous).strokeBorder(BipInk.line, lineWidth: 0.5))
        )
        .animation(BipMotion.micro, value: selectedIndex)
    }
}

/// Ember / Ice / Pearl swatches.
struct BipThemePicker: View {
    let selection: BipEyeTheme
    let onSelect: @MainActor (BipEyeTheme) -> Void

    var body: some View {
        HStack(spacing: 6) {
            ForEach(BipEyeTheme.allCases, id: \.self) { theme in
                let isSelected = theme == selection
                Button {
                    onSelect(theme)
                } label: {
                    Circle()
                        .fill(theme.swatchFill)
                        .frame(width: 15, height: 15)
                        .overlay(Circle().strokeBorder(Color.white.opacity(0.18), lineWidth: 0.5))
                        .padding(3)
                        .overlay(
                            Circle().strokeBorder(isSelected ? BipInk.bone.opacity(0.85) : Color.clear, lineWidth: 1.2)
                        )
                        .contentShape(Circle())
                }
                .buttonStyle(BipPressStyle())
                .help(theme.displayName)
                .accessibilityLabel("Eye color \(theme.displayName)")
                .accessibilityAddTraits(isSelected ? .isSelected : [])
            }
        }
        .animation(BipMotion.micro, value: selection)
    }
}

/// Quiet text link used in the settings footer.
struct BipTextButton: View {
    let title: String
    let help: String
    let action: @MainActor () -> Void
    @State private var isHovering = false

    var body: some View {
        Button(action: action) {
            Text(title)
                .font(.system(size: 11.5, weight: .medium))
                .foregroundStyle(isHovering ? BipInk.bone : BipInk.mute)
        }
        .buttonStyle(.plain)
        .onHover { hovering in
            withAnimation(BipMotion.micro) { isHovering = hovering }
        }
        .help(help)
    }
}
