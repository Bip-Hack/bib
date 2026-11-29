import AppKit
import CoreGraphics
import Darwin
import PlovCore
import SwiftUI

/// BIP's signature iridescent prism palette: luminous glacial cyan, periwinkle, rose-orchid,
/// warm champagne, and mint-pearl harmonized with BIP's eye theme (`Porcelain`, `Ice`, `Ember`).
/// 100% original code & colors (no Apple assets).
enum BipIridescentPalette {
    static func stops(theme: BipEyeTheme, intensity: Double = 1.0) -> [Gradient.Stop] {
        let accent = theme.glow
        return [
            .init(color: Color(red: 0.42, green: 0.88, blue: 1.00).opacity(0.92 * intensity), location: 0.00),
            .init(color: Color(red: 0.50, green: 0.55, blue: 1.00).opacity(0.90 * intensity), location: 0.18),
            .init(color: Color(red: 0.87, green: 0.53, blue: 1.00).opacity(0.92 * intensity), location: 0.36),
            .init(color: accent.opacity(0.96 * intensity), location: 0.54),
            .init(color: Color(red: 1.00, green: 0.77, blue: 0.55).opacity(0.92 * intensity), location: 0.72),
            .init(color: Color(red: 0.49, green: 0.96, blue: 0.87).opacity(0.90 * intensity), location: 0.88),
            .init(color: Color(red: 0.42, green: 0.88, blue: 1.00).opacity(0.92 * intensity), location: 1.00)
        ]
    }

    static func counterStops(theme: BipEyeTheme, intensity: Double = 1.0) -> [Gradient.Stop] {
        [
            .init(color: .clear, location: 0.00),
            .init(color: theme.core.opacity(0.58 * intensity), location: 0.20),
            .init(color: Color(red: 0.52, green: 0.86, blue: 1.00).opacity(0.45 * intensity), location: 0.38),
            .init(color: .clear, location: 0.58),
            .init(color: Color(red: 0.90, green: 0.62, blue: 1.00).opacity(0.48 * intensity), location: 0.80),
            .init(color: .clear, location: 1.00)
        ]
    }
}

/// Real AppKit behind-window vibrancy blur (`NSVisualEffectView`), composited directly by
/// macOS WindowServer at 60/120 fps with native rounded-corner clipping (`cornerRadius`).
struct BipBehindWindowBlurView: NSViewRepresentable {
    var material: NSVisualEffectView.Material = .hudWindow
    var cornerRadius: CGFloat = 0

    func makeNSView(context: Context) -> NSVisualEffectView {
        let view = NSVisualEffectView()
        view.material = material
        view.blendingMode = .behindWindow
        view.state = .active
        view.isEmphasized = true
        view.appearance = NSAppearance(named: .darkAqua)
        view.wantsLayer = true
        view.layer?.cornerRadius = cornerRadius
        view.layer?.cornerCurve = .continuous
        view.layer?.masksToBounds = true
        return view
    }

    func updateNSView(_ nsView: NSVisualEffectView, context: Context) {
        if nsView.material != material {
            nsView.material = material
        }
        if nsView.state != .active {
            nsView.state = .active
        }
        if nsView.layer?.cornerRadius != cornerRadius {
            nsView.layer?.cornerRadius = cornerRadius
            nsView.layer?.cornerCurve = .continuous
            nsView.layer?.masksToBounds = true
        }
    }
}

/// Lightweight below-window backdrop sampler. Samples a tiny 16x16 thumbnail of the screen
/// region directly beneath BIP's notch/panel (`<0.15 ms`, zero TCC prompt) at low frequency
/// only while visible, so the glass tint and text contrast adapt smoothly to light vs dark desktops.
@MainActor
enum BipBackdropSampler {
    private typealias CGWindowListCreateImageFn = @convention(c) (
        CGRect, UInt32, UInt32, UInt32
    ) -> Unmanaged<CGImage>?

    private static let createImageFn: CGWindowListCreateImageFn? = {
        guard let sym = dlsym(UnsafeMutableRawPointer(bitPattern: -2), "CGWindowListCreateImage") else { return nil }
        return unsafeBitCast(sym, to: CGWindowListCreateImageFn.self)
    }()

    struct Sample: Sendable, Equatable {
        var luminance: Double
        var tint: BipRGB
    }

    static func sampleBelow(windowNumber: Int, globalAppKitRect: CGRect) -> Sample? {
        guard let fn = createImageFn,
              let primaryHeight = NSScreen.screens.first?.frame.height,
              globalAppKitRect.width > 4, globalAppKitRect.height > 4
        else { return nil }

        let cgRect = CGRect(
            x: globalAppKitRect.minX,
            y: primaryHeight - globalAppKitRect.maxY,
            width: globalAppKitRect.width,
            height: globalAppKitRect.height
        )
        // kCGWindowListOptionOnScreenBelowWindow = 1 << 2 (4), kCGWindowImageNominalResolution = 1 << 4 (16)
        let option: UInt32 = windowNumber > 0 ? (1 << 2) : (1 << 0)
        let winID: UInt32 = windowNumber > 0 ? UInt32(windowNumber) : 0
        guard let unmanaged = fn(cgRect, option, winID, 1 << 4) else { return nil }
        let cgImage = unmanaged.takeRetainedValue()
        return averageSample(of: cgImage)
    }

    static func averageSample(of image: CGImage) -> Sample? {
        let side = 16
        var pixels = [UInt8](repeating: 0, count: side * side * 4)
        guard let colorSpace = CGColorSpace(name: CGColorSpace.sRGB),
              let ctx = CGContext(
                  data: &pixels,
                  width: side,
                  height: side,
                  bitsPerComponent: 8,
                  bytesPerRow: side * 4,
                  space: colorSpace,
                  bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
              )
        else { return nil }

        ctx.interpolationQuality = .low
        ctx.draw(image, in: CGRect(x: 0, y: 0, width: side, height: side))

        var rSum = 0.0
        var gSum = 0.0
        var bSum = 0.0
        let count = Double(side * side)
        for idx in stride(from: 0, to: pixels.count, by: 4) {
            let r = Double(pixels[idx]) / 255.0
            let g = Double(pixels[idx + 1]) / 255.0
            let b = Double(pixels[idx + 2]) / 255.0
            rSum += r
            gSum += g
            bSum += b
        }
        let rAvg = rSum / count
        let gAvg = gSum / count
        let bAvg = bSum / count
        let luma = 0.2126 * rAvg + 0.7152 * gAvg + 0.0722 * bAvg
        return Sample(luminance: luma, tint: BipRGB(red: rAvg, green: gAvg, blue: bAvg))
    }
}

/// Seamless Apple-Intelligence-style material that starts solid `#000000` black at the hardware
/// notch / bezel seam and melts smoothly into translucent frosted glass refracting the live desktop.
/// Adapts scrim density and frost luminance to both bright sunlit wallpapers and deep dark desktops.
struct BipNotchToGlassBackground: View {
    var edge: NotchEdge = .top
    /// True when welded to a screen edge or hanging directly from the top notch.
    var isWeldedToBezel: Bool = true
    /// Optional continuous bezel-weld factor (`0` = floating glass pebble, `1` = pure `#000000` notch weld).
    var weldAmount: Double? = nil
    /// Fraction (`0...1`) of the surface along `edge` kept solid black (e.g. the camera cutout band).
    var solidNotchFraction: CGFloat = 0.0
    var backdropLuminance: Double = 0.24
    var backdropTint: BipRGB = BipRGB(red: 0.18, green: 0.22, blue: 0.30)
    var reduceTransparency: Bool = false
    /// Insets the `NSVisualEffectView` inside concave notch flare margins (where the top bezel is already solid black).
    var flareInset: CGFloat = 0
    /// Insets the `NSVisualEffectView` clear of a speech-bubble card tail if present.
    var blurInsets: EdgeInsets = EdgeInsets()
    var cornerRadius: CGFloat = 22

    @Environment(\.bipSnapshotTime) private var snapshotTime
    @Environment(\.bipEyeTheme) private var theme

    private var gradientPoints: (start: UnitPoint, end: UnitPoint) {
        switch edge {
        case .top: (.top, .bottom)
        case .bottom: (.bottom, .top)
        case .left: (.leading, .trailing)
        case .right: (.trailing, .leading)
        }
    }

    var body: some View {
        let weld = min(1, max(0, weldAmount ?? (isWeldedToBezel ? 1.0 : 0.0)))
        let params = BipAdaptiveGlassParameters.resolve(
            backdropLuminance: backdropLuminance,
            isWeldedToBezel: isWeldedToBezel,
            weldAmount: weld,
            reduceTransparency: reduceTransparency
        )
        let pts = gradientPoints
        // The melt starts exactly at the band's lower edge. When the band fills most of the
        // surface, the shoulder and mid stops share what is left below it instead of piling up
        // at fixed caps, so a body pulled out of the notch eases from solid black into glass.
        let hold = min(max(0, Double(solidNotchFraction) * weld), 1)
        let shoulderLoc = hold <= 0.68 ? hold + 0.12 + 0.04 * weld : hold + (1 - hold) * 0.5
        let midLoc = shoulderLoc <= 0.63 ? shoulderLoc + 0.30 : shoulderLoc + (1 - shoulderLoc) * 0.81

        ZStack {
            if !reduceTransparency {
                if snapshotTime == nil {
                    BipBehindWindowBlurView(
                        material: .hudWindow,
                        cornerRadius: cornerRadius
                    )
                    .padding(.horizontal, edge.isVertical ? 0 : flareInset)
                    .padding(.vertical, edge.isVertical ? flareInset : 0)
                    .padding(blurInsets)
                } else {
                    LinearGradient(
                        colors: [
                            backdropTint.color.opacity(0.62),
                            Color(
                                red: min(1, backdropTint.red * 0.85 + 0.12),
                                green: min(1, backdropTint.green * 0.85 + 0.13),
                                blue: min(1, backdropTint.blue * 0.85 + 0.16)
                            ).opacity(0.56)
                        ],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    )
                }

                // Subtle ambient desktop hue refraction + frosted glass lift in the lower glass region
                LinearGradient(
                    stops: [
                        .init(color: .clear, location: 0.0),
                        .init(color: .clear, location: hold),
                        .init(color: backdropTint.color.opacity(params.ambientTintOpacity * 0.65), location: shoulderLoc),
                        .init(color: Color.white.opacity(params.frostLiftOpacity), location: midLoc),
                        .init(color: theme.glow.opacity(0.055), location: 1.0)
                    ],
                    startPoint: pts.start,
                    endPoint: pts.end
                )
            }

            // Primary Black-Notch -> Translucent-Glass melt
            LinearGradient(
                stops: [
                    .init(color: Color.black.opacity(params.bezelBlackOpacity), location: 0.0),
                    .init(color: Color.black.opacity(params.bezelBlackOpacity), location: hold),
                    .init(color: Color.black.opacity(params.shoulderBlackOpacity), location: shoulderLoc),
                    .init(color: Color.black.opacity(params.midScrimOpacity), location: midLoc),
                    .init(color: Color.black.opacity(params.bottomScrimOpacity), location: 1.0)
                ],
                startPoint: pts.start,
                endPoint: pts.end
            )
        }
    }
}

/// Apple-Intelligence-style flowing iridescent rim for both the notch-grown answer surface and
/// the attached/floating glass panel. Masks smoothly to zero along a welded bezel edge so the
/// black notch join remains 100% seamless, and locks to still Crimson on safety holds.
struct BipIridescentRim<S: Shape>: View {
    let shape: S
    /// When non-nil, fades the rim out at the bezel seam so the black notch join has zero line.
    var weldedEdge: NotchEdge? = nil
    /// Continuous strength (`0...1`) of the bezel seam fade (`0` = full 360° rim when floating, `1` = fully masked at bezel).
    var weldStrength: Double = 1.0
    /// Active states (listening, thinking, speaking, streaming) flow smoothly; rest states glow calmly.
    var isFlowing: Bool = true
    var isDanger: Bool = false
    var lineWidth: CGFloat = 1.25
    var innerGlowWidth: CGFloat = 6.5
    /// Fractions from the welded edge over which the rim fades in, keeping it out of a solid
    /// black band (`NotchLayout.rimFadeRange`). `nil` keeps the short bezel-seam fade.
    var bandFade: ClosedRange<CGFloat>? = nil

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.bipSnapshotTime) private var snapshotTime
    @Environment(\.bipEyeTheme) private var theme

    var body: some View {
        Group {
            if isDanger {
                dangerRim
            } else if isFlowing && !reduceMotion && snapshotTime == nil {
                TimelineView(.animation(minimumInterval: 1.0 / 60.0)) { timeline in
                    let t = timeline.date.timeIntervalSinceReferenceDate
                    prismRim(time: t, animated: true)
                }
                .drawingGroup()
            } else {
                prismRim(time: snapshotTime ?? 1.8, animated: false)
            }
        }
        .mask {
            edgeFadeMask
        }
        .allowsHitTesting(false)
    }

    private var dangerRim: some View {
        ZStack {
            shape
                .stroke(BipInk.danger.opacity(0.32), lineWidth: innerGlowWidth)
                .blur(radius: 5)
                .clipShape(shape)
            shape
                .stroke(
                    LinearGradient(
                        colors: [BipInk.danger.opacity(0.95), BipInk.danger.opacity(0.75)],
                        startPoint: .top,
                        endPoint: .bottom
                    ),
                    lineWidth: max(1.2, lineWidth)
                )
        }
    }

    @ViewBuilder
    private func prismRim(time: Double, animated: Bool) -> some View {
        let primaryAngle = Angle.degrees((time * (animated ? 44.0 : 0.0) + 28.0).truncatingRemainder(dividingBy: 360.0))
        let counterAngle = Angle.degrees((-time * (animated ? 29.0 : 0.0) + 140.0).truncatingRemainder(dividingBy: 360.0))
        let intensity = animated ? 1.0 : 0.68

        let primaryGrad = AngularGradient(
            gradient: Gradient(stops: BipIridescentPalette.stops(theme: theme, intensity: intensity)),
            center: .center,
            angle: primaryAngle
        )
        let counterGrad = AngularGradient(
            gradient: Gradient(stops: BipIridescentPalette.counterStops(theme: theme, intensity: intensity)),
            center: .center,
            angle: counterAngle
        )

        ZStack {
            // Soft inward prism refraction hugging the glass rim
            shape
                .stroke(primaryGrad, lineWidth: innerGlowWidth)
                .blur(radius: 5.5)
                .opacity(animated ? 0.50 : 0.28)
                .clipShape(shape)

            if animated {
                shape
                    .stroke(counterGrad, lineWidth: innerGlowWidth * 0.75)
                    .blur(radius: 3.0)
                    .opacity(0.55)
                    .clipShape(shape)
            }

            // Crisp specular prism edge
            shape
                .stroke(primaryGrad, lineWidth: lineWidth)
                .opacity(animated ? 0.94 : 0.62)
        }
    }

    @ViewBuilder
    private var edgeFadeMask: some View {
        let strength = min(1, max(0, weldStrength))
        if let weldedEdge, strength > 0.01 {
            let (start, end): (UnitPoint, UnitPoint) = switch weldedEdge {
            case .top: (.top, .bottom)
            case .bottom: (.bottom, .top)
            case .left: (.leading, .trailing)
            case .right: (.trailing, .leading)
            }
            let topOpacity = 1.0 - strength
            let shoulderOpacity = 1.0 - 0.35 * strength
            if let bandFade {
                LinearGradient(
                    stops: [
                        .init(color: .black.opacity(topOpacity), location: 0.00),
                        .init(color: .black.opacity(topOpacity), location: bandFade.lowerBound),
                        .init(color: .black, location: bandFade.upperBound),
                        .init(color: .black, location: 1.00)
                    ],
                    startPoint: start,
                    endPoint: end
                )
            } else {
                LinearGradient(
                    stops: [
                        .init(color: .black.opacity(topOpacity), location: 0.00),
                        .init(color: .black.opacity(topOpacity), location: 0.05),
                        .init(color: .black.opacity(shoulderOpacity), location: 0.16),
                        .init(color: .black, location: 0.30),
                        .init(color: .black, location: 1.00)
                    ],
                    startPoint: start,
                    endPoint: end
                )
            }
        } else {
            Color.black
        }
    }
}
