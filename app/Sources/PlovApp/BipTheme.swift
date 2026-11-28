import PlovCore
import SwiftUI

/// Plain RGB triple so eye colors can be interpolated by the morph springs.
struct BipRGB: Sendable, Equatable {
    var red: Double
    var green: Double
    var blue: Double

    init(red: Double, green: Double, blue: Double) {
        self.red = red
        self.green = green
        self.blue = blue
    }

    init(hex: UInt32) {
        red = Double((hex >> 16) & 0xFF) / 255.0
        green = Double((hex >> 8) & 0xFF) / 255.0
        blue = Double(hex & 0xFF) / 255.0
    }

    var color: Color { Color(red: red, green: green, blue: blue) }
}

extension Color {
    init(bipHex hex: UInt32, opacity: Double = 1) {
        let rgb = BipRGB(hex: hex)
        self.init(red: rgb.red, green: rgb.green, blue: rgb.blue, opacity: opacity)
    }
}

/// BIP's one material: warm-neutral blacks, porcelain text, one light (see `design/BIP_DESIGN.md`).
enum BipInk {
    /// The notch itself. Pure black so BIP merges with the hardware cutout.
    static let notch = Color.black
    static let ink0 = Color(bipHex: 0x050506)
    static let ink1 = Color(bipHex: 0x0C0C0F)
    static let ink2 = Color(bipHex: 0x141418)
    static let ink3 = Color(bipHex: 0x1C1C21)
    static let line = Color.white.opacity(0.07)
    static let lineStrong = Color.white.opacity(0.14)
    static let bone = Color(bipHex: 0xF2EFE8)
    static let mute = Color(bipHex: 0x8E8B85)
    static let faint = Color(bipHex: 0x55534F)
    static let think = Color(bipHex: 0xFFB547)
    static let danger = Color(bipHex: 0xFF3B4A)
    static let ok = Color(bipHex: 0x5BF2A6)

    static let dangerRGB = BipRGB(hex: 0xFF3B4A)
    static let dangerCoreRGB = BipRGB(hex: 0xFF6A74)
}

extension BipEyeTheme {
    /// Hot center of the eye light.
    var coreRGB: BipRGB {
        switch self {
        case .porcelain: BipRGB(hex: 0xFFF4E6)
        case .ice: BipRGB(hex: 0xE6FAFF)
        case .ember: BipRGB(hex: 0xFFE2C7)
        }
    }

    /// Bloom around the eye light (seen through black smoked glass).
    var glowRGB: BipRGB {
        switch self {
        case .porcelain: BipRGB(hex: 0xFFD9AE)
        case .ice: BipRGB(hex: 0x4FD8FF)
        case .ember: BipRGB(hex: 0xFF7A3D)
        }
    }

    var core: Color { coreRGB.color }
    var glow: Color { glowRGB.color }

    /// Accent for toggles, selection and the primary button.
    var accent: Color {
        switch self {
        case .porcelain: Color(bipHex: 0xF4E4CD)
        case .ice: glow
        case .ember: glow
        }
    }

    /// Text/symbol color that sits on top of an `accent` fill.
    var onAccent: Color { Color(bipHex: 0x0A0806) }

    var swatchFill: AnyShapeStyle {
        AnyShapeStyle(RadialGradient(colors: [core, glow], center: .center, startRadius: 0, endRadius: 9))
    }
}

/// One motion verb: morph. Springs from the design doc (response / damping).
enum BipMotion {
    /// Shape-to-shape morph (~4% overshoot): notch -> pill -> panel, pill -> card.
    static let morph: Animation = .spring(response: 0.42, dampingFraction: 0.8)
    /// Small UI responses: toggles, selection pills, hover.
    static let micro: Animation = .spring(response: 0.25, dampingFraction: 0.9)
    /// Exit is faster than enter: the black flows back up crisply.
    static let exit: Animation = .spring(response: 0.32, dampingFraction: 0.9)
    /// Reduce Motion: morphs become short crossfades.
    static let reduced: Animation = .easeInOut(duration: 0.15)
}

private struct BipSnapshotTimeKey: EnvironmentKey {
    static let defaultValue: Double? = nil
}

private struct BipEyeThemeKey: EnvironmentKey {
    static let defaultValue: BipEyeTheme = .porcelain
}

extension EnvironmentValues {
    /// When set, live views render one deterministic frame at this time (offscreen snapshots).
    var bipSnapshotTime: Double? {
        get { self[BipSnapshotTimeKey.self] }
        set { self[BipSnapshotTimeKey.self] = newValue }
    }

    var bipEyeTheme: BipEyeTheme {
        get { self[BipEyeThemeKey.self] }
        set { self[BipEyeThemeKey.self] = newValue }
    }
}

/// Small rounded keycap used for real shortcut hints (mono is reserved for real technical values).
struct BipKeycap: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.system(size: 10.5, weight: .medium, design: .monospaced))
            .foregroundStyle(BipInk.mute)
            .padding(.horizontal, 6)
            .frame(height: 18)
            .background(
                RoundedRectangle(cornerRadius: 5, style: .continuous)
                    .fill(BipInk.ink3)
                    .overlay(
                        RoundedRectangle(cornerRadius: 5, style: .continuous)
                            .strokeBorder(BipInk.line, lineWidth: 0.5)
                    )
            )
    }
}

/// Quiet circular icon button: ink fill, hairline, symbol in bone; lit in the eye color when active.
struct BipIconButton: View {
    let systemName: String
    var isLit: Bool = false
    var tint: Color? = nil
    var size: CGFloat = 32
    let help: String
    let action: @MainActor () -> Void

    @Environment(\.bipEyeTheme) private var theme
    @State private var isHovering = false

    var body: some View {
        Button(action: action) {
            Image(systemName: systemName)
                .font(.system(size: size * 0.38, weight: .semibold))
                .foregroundStyle(symbolColor)
                .frame(width: size, height: size)
                .background(
                    Circle()
                        .fill(fillColor)
                        .overlay(Circle().strokeBorder(isLit ? litColor.opacity(0.45) : BipInk.line, lineWidth: 0.5))
                )
                .contentShape(Circle())
        }
        .buttonStyle(BipPressStyle())
        .onHover { hovering in
            withAnimation(BipMotion.micro) { isHovering = hovering }
        }
        .help(help)
        .accessibilityLabel(help)
    }

    private var litColor: Color { tint ?? theme.accent }

    private var symbolColor: Color {
        if isLit { return litColor }
        return BipInk.bone.opacity(isHovering ? 1 : 0.82)
    }

    private var fillColor: Color {
        if isLit { return litColor.opacity(0.14) }
        return isHovering ? BipInk.ink3 : BipInk.ink2
    }
}

/// Tactile press: quick scale-down, no bounce.
struct BipPressStyle: ButtonStyle {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .scaleEffect(configuration.isPressed && !reduceMotion ? 0.94 : 1)
            .opacity(configuration.isPressed ? 0.86 : 1)
            .animation(BipMotion.micro, value: configuration.isPressed)
    }
}

/// Capsule action button for the HUD and cards. Primary = the one light; secondary = quiet ink.
struct BipCapsuleButtonStyle: ButtonStyle {
    enum Kind { case primary, secondary, danger }
    let kind: Kind

    @Environment(\.bipEyeTheme) private var theme
    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 12.5, weight: .semibold))
            .foregroundStyle(foreground)
            .padding(.horizontal, 14)
            .frame(height: 30)
            .background(
                Capsule(style: .continuous)
                    .fill(fill.opacity(configuration.isPressed ? 0.82 : 1))
                    .overlay(
                        Capsule(style: .continuous)
                            .strokeBorder(kind == .secondary ? BipInk.lineStrong : Color.white.opacity(0.18), lineWidth: 0.5)
                    )
            )
            .opacity(isEnabled ? 1 : 0.5)
            .scaleEffect(configuration.isPressed && !reduceMotion ? 0.97 : 1)
            .animation(BipMotion.micro, value: configuration.isPressed)
    }

    private var fill: Color {
        switch kind {
        case .primary: theme.accent
        case .secondary: BipInk.ink2
        case .danger: BipInk.danger
        }
    }

    private var foreground: Color {
        switch kind {
        case .primary: theme.onAccent
        case .secondary: BipInk.bone.opacity(0.9)
        case .danger: .white
        }
    }
}
