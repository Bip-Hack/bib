import AppKit
import PlovCore
import SwiftUI

// The control room's small control vocabulary, shared by every row: one switch, one segmented
// control, one quiet row with a hairline. Selection thumbs slide (one element moving); they
// never blink across.

/// Toggle in BIP's eye color. The knob springs across; the track fills with the one light.
struct BipRoomSwitch: View {
    let isOn: Bool
    let label: String
    var isEnabled: Bool = true
    let onChange: (Bool) -> Void

    @Environment(\.bipEyeTheme) private var theme
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        Button {
            onChange(!isOn)
        } label: {
            ZStack(alignment: isOn ? .trailing : .leading) {
                Capsule(style: .continuous)
                    .fill(isOn ? theme.accent : BipInk.ink3)
                    .overlay(Capsule(style: .continuous).strokeBorder(isOn ? Color.white.opacity(0.18) : BipInk.lineStrong, lineWidth: 0.5))
                Circle()
                    .fill(isOn ? theme.onAccent : BipInk.bone.opacity(0.86))
                    .frame(width: 16, height: 16)
                    .padding(2.5)
                    .shadow(color: .black.opacity(0.35), radius: 1.5, y: 1)
            }
            .frame(width: 38, height: 21)
            .contentShape(Capsule())
            .animation(reduceMotion ? BipMotion.reduced : BipMotion.micro, value: isOn)
        }
        .buttonStyle(BipPressStyle())
        .disabled(!isEnabled)
        .opacity(isEnabled ? 1 : 0.45)
        .accessibilityLabel(label)
        .accessibilityValue(isOn ? "On" : "Off")
        .accessibilityAddTraits(.isButton)
        .help(label)
    }
}

/// Two or three options with one sliding thumb.
struct BipRoomSegmented<Value: Hashable>: View {
    let options: [(value: Value, label: String)]
    let selection: Value
    let label: String
    var tone: Tone = .eye
    let onChange: (Value) -> Void

    enum Tone { case eye, danger }

    @Environment(\.bipEyeTheme) private var theme
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private let segmentWidth: CGFloat = 66

    var body: some View {
        let index = options.firstIndex(where: { $0.value == selection }) ?? 0
        ZStack(alignment: .leading) {
            Capsule(style: .continuous)
                .fill(BipInk.ink2)
                .overlay(Capsule(style: .continuous).strokeBorder(BipInk.line, lineWidth: 0.5))
            Capsule(style: .continuous)
                .fill(BipInk.ink3)
                .overlay(Capsule(style: .continuous).strokeBorder(thumbRim, lineWidth: 0.5))
                .frame(width: segmentWidth - 4, height: 22)
                .offset(x: CGFloat(index) * segmentWidth + 2)
                .animation(reduceMotion ? BipMotion.reduced : BipMotion.micro, value: index)
            HStack(spacing: 0) {
                ForEach(Array(options.enumerated()), id: \.offset) { offset, option in
                    Button {
                        onChange(option.value)
                    } label: {
                        Text(option.label)
                            .font(.system(size: 11.5, weight: offset == index ? .semibold : .medium))
                            .foregroundStyle(offset == index ? BipInk.bone : BipInk.mute)
                            .lineLimit(1)
                            .frame(width: segmentWidth, height: 26)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(offset == index ? [.isSelected] : [])
                }
            }
        }
        .frame(width: segmentWidth * CGFloat(options.count), height: 26)
        .accessibilityElement(children: .contain)
        .accessibilityLabel(label)
    }

    private var thumbRim: Color {
        tone == .danger ? BipInk.danger.opacity(0.5) : theme.accent.opacity(0.35)
    }
}

/// Quiet settings row: name and a mute description on the left, the control on the right,
/// a hairline below (omitted on the last row of a section).
struct BipRoomRow<Trailing: View>: View {
    let title: String
    var keyHint: String? = nil
    let detail: String
    var showsHairline: Bool = true
    @ViewBuilder let trailing: () -> Trailing

    var body: some View {
        VStack(spacing: 0) {
            HStack(alignment: .center, spacing: 14) {
                VStack(alignment: .leading, spacing: 3) {
                    HStack(spacing: 7) {
                        Text(title)
                            .font(.system(size: 13, weight: .medium))
                            .foregroundStyle(BipInk.bone)
                        if let keyHint {
                            BipKeycap(text: keyHint)
                        }
                    }
                    Text(detail)
                        .font(.system(size: 11.5))
                        .foregroundStyle(BipInk.mute)
                        .lineLimit(2)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                trailing()
            }
            .padding(.vertical, 11)
            if showsHairline {
                BipHairline()
            }
        }
    }
}

/// Small section heading ("Settings", "On this Mac", "Earlier").
struct BipRoomSectionTitle: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.system(size: 11, weight: .semibold))
            .tracking(0.6)
            .textCase(.uppercase)
            .foregroundStyle(BipInk.faint)
    }
}

/// Text-only button in the rail ("Clear", "All settings").
struct BipLinkButton: View {
    let title: String
    var systemImage: String? = nil
    let action: () -> Void
    @State private var isHovering = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: 4) {
                Text(title)
                if let systemImage {
                    Image(systemName: systemImage).font(.system(size: 9, weight: .semibold))
                }
            }
            .font(.system(size: 12, weight: .medium))
            .foregroundStyle(isHovering ? BipInk.bone : BipInk.mute)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hovering in
            withAnimation(BipMotion.micro) { isHovering = hovering }
        }
    }
}

/// Small quiet capsule button ("Demo", "Use runtime hint", "Ask BIP about today").
struct BipQuietSmallButtonStyle: ButtonStyle {
    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 12, weight: .medium))
            .foregroundStyle(BipInk.bone.opacity(0.88))
            .padding(.horizontal, 11)
            .frame(height: 26)
            .background(
                Capsule(style: .continuous)
                    .fill(configuration.isPressed ? BipInk.ink3 : BipInk.ink2)
                    .overlay(Capsule(style: .continuous).strokeBorder(BipInk.lineStrong, lineWidth: 0.5))
            )
            .opacity(isEnabled ? 1 : 0.45)
            .scaleEffect(configuration.isPressed && !reduceMotion ? 0.97 : 1)
            .animation(BipMotion.micro, value: configuration.isPressed)
    }
}

/// A scroll view live, a clipped stack in offscreen snapshots (`ImageRenderer` can't draw
/// AppKit-backed scroll views).
struct BipRoomScroll<Content: View>: View {
    var anchorsBottom: Bool = false
    @ViewBuilder let content: () -> Content
    @Environment(\.bipSnapshotTime) private var snapshotTime

    var body: some View {
        if snapshotTime != nil {
            // An overlay never pushes on its container's size, like a real scroll view.
            Color.clear
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .overlay(alignment: anchorsBottom ? .bottom : .top) {
                    content().fixedSize(horizontal: false, vertical: true)
                }
                .clipped()
        } else {
            ScrollView(.vertical) {
                content()
            }
            .scrollIndicators(.never)
            .defaultScrollAnchor(anchorsBottom ? .bottom : .top)
        }
    }
}
