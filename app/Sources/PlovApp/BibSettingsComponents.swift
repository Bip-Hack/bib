import AppKit
import PlovCore
import SwiftUI

// MARK: - Grouped Glass Card & Rows (Handy-inspired, Bib dark glass aesthetic)

struct BibSettingsSectionCard<Content: View>: View {
    let title: String
    var subtitle: String? = nil
    var trailingHeader: AnyView? = nil
    @ViewBuilder let content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(title)
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(.white.opacity(0.62))
                        .textCase(.uppercase)
                        .tracking(0.6)
                    if let subtitle {
                        Text(subtitle)
                            .font(.system(size: 11.5))
                            .foregroundStyle(.white.opacity(0.42))
                    }
                }
                Spacer(minLength: 8)
                if let trailingHeader {
                    trailingHeader
                }
            }
            .padding(.horizontal, 4)

            VStack(spacing: 0) {
                content()
            }
            .background(
                RoundedRectangle(cornerRadius: 13, style: .continuous)
                    .fill(.white.opacity(0.055))
                    .overlay(
                        RoundedRectangle(cornerRadius: 13, style: .continuous)
                            .strokeBorder(.white.opacity(0.10), lineWidth: 0.8)
                    )
            )
        }
    }
}

struct BibSettingsDivider: View {
    var body: some View {
        Rectangle()
            .fill(.white.opacity(0.08))
            .frame(height: 0.75)
            .padding(.horizontal, 14)
    }
}

struct BibSettingsRow<Trailing: View>: View {
    let title: String
    var subtitle: String? = nil
    var symbolName: String? = nil
    var symbolTint: Color = .white.opacity(0.75)
    @ViewBuilder let trailing: () -> Trailing

    var body: some View {
        HStack(alignment: .center, spacing: 12) {
            if let symbolName {
                Image(systemName: symbolName)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(symbolTint)
                    .frame(width: 24, height: 24)
                    .background(
                        RoundedRectangle(cornerRadius: 6.5, style: .continuous)
                            .fill(symbolTint.opacity(0.14))
                    )
            }
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(.white.opacity(0.94))
                if let subtitle, !subtitle.isEmpty {
                    Text(subtitle)
                        .font(.system(size: 11.5))
                        .foregroundStyle(.white.opacity(0.48))
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 12)
            trailing()
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 11)
    }
}

struct BibSettingsToggleRow: View {
    let title: String
    var subtitle: String? = nil
    var symbolName: String? = nil
    var symbolTint: Color = .white.opacity(0.75)
    @Binding var isOn: Bool
    var isDisabled: Bool = false

    var body: some View {
        BibSettingsRow(
            title: title,
            subtitle: subtitle,
            symbolName: symbolName,
            symbolTint: symbolTint
        ) {
            Toggle("", isOn: $isOn)
                .labelsHidden()
                .toggleStyle(.switch)
                .controlSize(.small)
                .disabled(isDisabled)
        }
        .opacity(isDisabled ? 0.55 : 1)
    }
}

// MARK: - Interactive Shortcut Recorder (Handy-style)

struct BibShortcutRecorderView: View {
    @Binding var combo: BibHotkeyCombo
    let allowBareEscape: Bool

    @State private var isRecording: Bool = false
    @State private var localMonitor: Any?

    var body: some View {
        Button {
            if isRecording {
                stopRecording()
            } else {
                startRecording()
            }
        } label: {
            HStack(spacing: 6) {
                if isRecording {
                    Circle()
                        .fill(Color(red: 0.35, green: 0.72, blue: 1.0))
                        .frame(width: 6, height: 6)
                    Text("Press keys…")
                        .font(.system(size: 11.5, weight: .semibold, design: .rounded))
                        .foregroundStyle(Color(red: 0.65, green: 0.86, blue: 1.0))
                } else {
                    Text(combo.displayString)
                        .font(.system(size: 12, weight: .semibold, design: .monospaced))
                        .foregroundStyle(.white.opacity(0.92))
                }
            }
            .padding(.horizontal, 11)
            .frame(minWidth: 88, minHeight: 26)
            .background(
                RoundedRectangle(cornerRadius: 7, style: .continuous)
                    .fill(isRecording ? Color(red: 0.24, green: 0.56, blue: 1.0).opacity(0.22) : .white.opacity(0.09))
                    .overlay(
                        RoundedRectangle(cornerRadius: 7, style: .continuous)
                            .strokeBorder(
                                isRecording ? Color(red: 0.44, green: 0.76, blue: 1.0).opacity(0.85) : .white.opacity(0.16),
                                lineWidth: isRecording ? 1.1 : 0.8
                            )
                    )
            )
        }
        .buttonStyle(.plain)
        .help(isRecording ? "Press desired shortcut (or click to cancel)" : "Click to record a new shortcut")
        .onDisappear {
            stopRecording()
        }
    }

    private func startRecording() {
        stopRecording()
        isRecording = true
        localMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
            let mods = Self.extractModifiers(from: event.modifierFlags)
            let keyCode = event.keyCode

            // Bare Escape cancels recording unless this row specifically binds Cancel.
            if keyCode == 53 && mods.isEmpty && !allowBareEscape {
                stopRecording()
                return nil
            }

            // Require at least one modifier for non-Escape shortcuts to avoid hijacking normal typing.
            if mods.isEmpty && keyCode != 53 {
                return nil
            }

            let label = BibHotkeyCombo.label(
                forKeyCode: keyCode,
                fallbackCharacters: event.charactersIgnoringModifiers
            )
            combo = BibHotkeyCombo(keyCode: keyCode, modifiers: mods, keyLabel: label)
            stopRecording()
            return nil
        }
    }

    private func stopRecording() {
        isRecording = false
        if let localMonitor {
            NSEvent.removeMonitor(localMonitor)
            self.localMonitor = nil
        }
    }

    static func extractModifiers(from flags: NSEvent.ModifierFlags) -> BibHotkeyCombo.Modifiers {
        var result: BibHotkeyCombo.Modifiers = []
        if flags.contains(.control) { result.insert(.control) }
        if flags.contains(.option) { result.insert(.option) }
        if flags.contains(.shift) { result.insert(.shift) }
        if flags.contains(.command) { result.insert(.command) }
        return result
    }
}

// MARK: - Language Chips (DE / EN / TR)

struct BibLanguageChipsView: View {
    @Binding var selected: BibLanguage
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        HStack(spacing: 8) {
            ForEach(BibLanguage.allCases) { lang in
                let isSelected = selected == lang
                Button {
                    withAnimation(reduceMotion ? BibPanelMotion.reduced : BibPanelMotion.control) {
                        selected = lang
                    }
                } label: {
                    HStack(spacing: 5) {
                        Text(lang.chipLabel)
                            .font(.system(size: 11.5, weight: .bold, design: .rounded))
                            .lineLimit(1)
                        Text(lang.displayName)
                            .font(.system(size: 11.5, weight: .medium))
                            .foregroundStyle(isSelected ? .black.opacity(0.75) : .white.opacity(0.65))
                            .lineLimit(1)
                    }
                    .fixedSize(horizontal: true, vertical: false)
                    .foregroundStyle(isSelected ? .black.opacity(0.92) : .white.opacity(0.90))
                    .padding(.horizontal, 11)
                    .frame(height: 28)
                    .background(
                        Capsule(style: .continuous)
                            .fill(isSelected ? Color.white.opacity(0.94) : Color.white.opacity(0.08))
                            .overlay(
                                Capsule(style: .continuous)
                                    .strokeBorder(.white.opacity(isSelected ? 0 : 0.14), lineWidth: 0.8)
                            )
                    )
                }
                .buttonStyle(.plain)
                .fixedSize(horizontal: true, vertical: false)
            }
        }
    }
}

// MARK: - Offline / Online Cloud Handoff Banner (The Demo Story)

struct BibCloudHandoffBannerView: View {
    let status: BibCloudHandoffStatus
    let isNetworkOnline: Bool
    let interfaceLabel: String
    let providerLabel: String
    let fallbackCount: Int
    let cloudAnswersCount: Int

    var body: some View {
        HStack(alignment: .center, spacing: 12) {
            ZStack {
                Circle()
                    .fill(accentColor.opacity(0.22))
                    .frame(width: 34, height: 34)
                Image(systemName: iconName)
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(accentColor)
            }

            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 7) {
                    Text(status.badgeTitle)
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(.white.opacity(0.96))

                    networkChip

                    if status == .cloudOnline || status == .resumedOnline || status == .cloudReady {
                        Text(providerLabel)
                            .font(.system(size: 10.5, weight: .semibold))
                            .foregroundStyle(Color(red: 0.65, green: 0.86, blue: 1.0))
                            .padding(.horizontal, 7)
                            .padding(.vertical, 2)
                            .background(
                                Capsule(style: .continuous)
                                    .fill(Color(red: 0.28, green: 0.62, blue: 1.0).opacity(0.18))
                            )
                    }
                }

                Text(status.detailText)
                    .font(.system(size: 11.5))
                    .foregroundStyle(.white.opacity(0.62))
                    .fixedSize(horizontal: false, vertical: true)

                if fallbackCount > 0 || cloudAnswersCount > 0 {
                    Text(verbatim: "Session handoffs: \(cloudAnswersCount) cloud · \(fallbackCount) auto-fallback to local")
                        .font(.system(size: 10.5, weight: .medium))
                        .foregroundStyle(.white.opacity(0.42))
                        .monospacedDigit()
                }
            }

            Spacer(minLength: 0)
        }
        .padding(13)
        .background(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .fill(accentColor.opacity(0.10))
                .overlay(
                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                        .strokeBorder(accentColor.opacity(0.32), lineWidth: 0.9)
                )
        )
    }

    private var networkChip: some View {
        HStack(spacing: 4) {
            Circle()
                .fill(isNetworkOnline ? Color(red: 0.24, green: 0.84, blue: 0.45) : Color(red: 1.0, green: 0.65, blue: 0.16))
                .frame(width: 6, height: 6)
            Text(isNetworkOnline ? interfaceLabel : "Offline")
                .font(.system(size: 10.5, weight: .semibold))
                .foregroundStyle(.white.opacity(0.78))
        }
        .padding(.horizontal, 7)
        .padding(.vertical, 2)
        .background(Capsule(style: .continuous).fill(.white.opacity(0.08)))
    }

    private var accentColor: Color {
        switch status {
        case .disabled: Color(red: 0.30, green: 0.82, blue: 0.52)
        case .unconfigured: Color(red: 0.65, green: 0.72, blue: 0.85)
        case .cloudReady: Color(red: 0.36, green: 0.74, blue: 1.0)
        case .cloudOnline, .resumedOnline: Color(red: 0.34, green: 0.82, blue: 1.0)
        case .offlineFallback: Color(red: 1.0, green: 0.66, blue: 0.18)
        }
    }

    private var iconName: String {
        switch status {
        case .disabled: "lock.fill"
        case .unconfigured: "key.fill"
        case .cloudReady: "cloud.fill"
        case .cloudOnline: "sparkles"
        case .offlineFallback: "wifi.slash"
        case .resumedOnline: "arrow.triangle.2.circlepath.circle.fill"
        }
    }
}

// MARK: - Compact Status Pill Helper

struct BibStatusPill: View {
    let text: String
    let tint: Color

    var body: some View {
        Text(text)
            .font(.system(size: 10.5, weight: .semibold))
            .foregroundStyle(tint)
            .padding(.horizontal, 8)
            .padding(.vertical, 3)
            .background(
                Capsule(style: .continuous)
                    .fill(tint.opacity(0.16))
                    .overlay(
                        Capsule(style: .continuous)
                            .strokeBorder(tint.opacity(0.32), lineWidth: 0.6)
                    )
            )
    }
}
