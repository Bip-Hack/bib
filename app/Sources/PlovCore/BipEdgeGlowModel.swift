import CoreGraphics
import Foundation

/// Semantic lifecycle phase of BIP's screen-edge glow.
///
/// Choreography:
/// 1. `listening`: soft multicolor prism glow blooms outward from BIP's notch/dock anchor
///    and breathes around the display perimeter with live microphone energy.
/// 2. `thinking`: multicolor glow flows smoothly around the display perimeter while BIP reasons.
/// 3. `collapsing`: as soon as the answer arrives, the perimeter glow contracts back into
///    BIP's notch / glass answer panel, handing off to the panel's own flowing iridescent rim.
/// 4. `safetyFreeze`: red safety freeze owns the perimeter independently (crimson lock).
public enum BipEdgeGlowPhase: String, Sendable, Equatable, CaseIterable {
    case idle
    case listening
    case thinking
    case collapsing
    case safetyFreeze

    /// Resolves the target phase from live app state.
    /// Safety freeze always takes precedence, even when the decorative screen-edge glow toggle is off.
    public static func resolve(
        isEnabled: Bool,
        hasExpandedThisTurn: Bool,
        isVoiceListening: Bool,
        isLassoVisible: Bool = false,
        isThinking: Bool,
        hasAnswerOrPanel: Bool,
        isSafetyFreeze: Bool
    ) -> BipEdgeGlowPhase {
        if isSafetyFreeze {
            return .safetyFreeze
        }
        guard isEnabled else {
            return .idle
        }
        if isVoiceListening || isLassoVisible {
            return .listening
        }
        if isThinking && !hasAnswerOrPanel {
            return .thinking
        }
        if hasAnswerOrPanel && hasExpandedThisTurn {
            return .collapsing
        }
        return .idle
    }
}

/// Continuous, interruptible spring-damper kinematics driving the screen-edge glow at 60/120 fps.
/// Always steps from the live on-screen value (`expansion`, `visibility`, `flowTime`), so
/// fast answers mid-bloom or rapid re-triggers reverse cleanly without jumps.
public struct BipEdgeGlowKinematics: Sendable, Equatable {
    /// `0` = contracted onto BIP's notch/panel rect; `1` = expanded to full screen perimeter.
    public private(set) var expansion: Double = 0
    public private(set) var expansionVelocity: Double = 0
    /// Overall optical opacity in `0...1`.
    public private(set) var visibility: Double = 0
    /// Monotonic phase accumulator (seconds) so listening -> thinking speed changes never jump.
    public private(set) var flowTime: Double = 0
    /// Smoothed voice reactivity in `0...1`.
    public private(set) var smoothedVoiceLevel: Double = 0
    /// Current active phase driving shader appearance (`0` listening, `1` thinking, `2` collapsing).
    public private(set) var shaderStyleMix: Double = 0
    /// True once a turn bloomed out so a subsequent answer knows to collapse into the notch/panel.
    public private(set) var hasExpandedThisTurn: Bool = false

    public init() {}

    /// True while the Metal/Canvas layer has visible light to draw (`CADisplayLink` stays paused otherwise).
    public var isRendering: Bool {
        visibility > 0.002
    }

    /// Advances kinematics by one display frame (`dt` seconds).
    @discardableResult
    public mutating func step(
        dt rawDt: Double,
        isEnabled: Bool,
        isVoiceListening: Bool,
        isLassoVisible: Bool = false,
        isThinking: Bool,
        hasAnswerOrPanel: Bool,
        isSafetyFreeze: Bool,
        micLevel: Double = 0,
        reduceMotion: Bool = false
    ) -> BipEdgeGlowPhase {
        let dt = min(max(rawDt.isFinite ? rawDt : (1.0 / 60.0), 0.0005), 0.05)
        let clampedMic = min(1, max(0, micLevel.isFinite ? micLevel : 0))
        let micRate = clampedMic > smoothedVoiceLevel ? 14.0 : 5.5
        smoothedVoiceLevel += (clampedMic - smoothedVoiceLevel) * (1 - exp(-micRate * dt))

        let phase = BipEdgeGlowPhase.resolve(
            isEnabled: isEnabled,
            hasExpandedThisTurn: hasExpandedThisTurn,
            isVoiceListening: isVoiceListening,
            isLassoVisible: isLassoVisible,
            isThinking: isThinking,
            hasAnswerOrPanel: hasAnswerOrPanel,
            isSafetyFreeze: isSafetyFreeze
        )

        if reduceMotion {
            return stepReducedMotion(dt: dt, phase: phase)
        }

        switch phase {
        case .listening:
            hasExpandedThisTurn = true
            advanceSpring(target: 1.0, response: 0.36, damping: 1.0, dt: dt)
            visibility += (1.0 - visibility) * (1 - exp(-dt / 0.055))
            shaderStyleMix += (0.0 - shaderStyleMix) * (1 - exp(-dt / 0.16))
            flowTime += dt * (0.32 + 0.22 * smoothedVoiceLevel)

        case .thinking:
            hasExpandedThisTurn = true
            advanceSpring(target: 1.0, response: 0.34, damping: 1.0, dt: dt)
            visibility += (1.0 - visibility) * (1 - exp(-dt / 0.055))
            shaderStyleMix += (1.0 - shaderStyleMix) * (1 - exp(-dt / 0.18))
            flowTime += dt * 1.05

        case .collapsing:
            advanceSpring(target: 0.0, response: 0.42, damping: 0.96, dt: dt)
            shaderStyleMix += (0.65 - shaderStyleMix) * (1 - exp(-dt / 0.14))
            flowTime += dt * 0.75
            // Stay luminous while contracting across the screen, then melt into the notch/panel rim.
            let targetVisibility = expansion > 0.28 ? 0.95 : max(0, expansion / 0.28)
            let fadeTau = expansion > 0.28 ? 0.09 : 0.065
            visibility += (targetVisibility - visibility) * (1 - exp(-dt / fadeTau))
            if expansion < 0.018 && visibility < 0.012 {
                resetToRest()
                return .idle
            }

        case .idle, .safetyFreeze:
            hasExpandedThisTurn = false
            let fadeTau = phase == .safetyFreeze ? 0.045 : 0.09
            visibility += (0.0 - visibility) * (1 - exp(-dt / fadeTau))
            advanceSpring(target: max(0, expansion - 0.15), response: 0.40, damping: 1.0, dt: dt)
            if visibility <= 0.002 {
                resetToRest()
            }
        }

        visibility = min(1, max(0, visibility))
        expansion = min(1.04, max(0, expansion))
        return phase
    }

    private mutating func stepReducedMotion(dt: Double, phase: BipEdgeGlowPhase) -> BipEdgeGlowPhase {
        switch phase {
        case .listening, .thinking:
            hasExpandedThisTurn = true
            expansion = 1.0
            expansionVelocity = 0
            shaderStyleMix = phase == .thinking ? 1.0 : 0.0
            visibility = min(1.0, visibility + dt / 0.16)
        case .collapsing, .idle, .safetyFreeze:
            expansion = 1.0
            expansionVelocity = 0
            visibility = max(0.0, visibility - dt / 0.16)
            if visibility <= 0.002 {
                resetToRest()
                return phase == .safetyFreeze ? .safetyFreeze : .idle
            }
        }
        return phase
    }

    private mutating func advanceSpring(target: Double, response: Double, damping: Double, dt: Double) {
        let omega = 2.0 * .pi / max(0.08, response)
        let subSteps = 2
        let subDt = dt / Double(subSteps)
        for _ in 0..<subSteps {
            let gap = target - expansion
            let accel = omega * omega * gap - 2.0 * damping * omega * expansionVelocity
            expansionVelocity += accel * subDt
            expansion += expansionVelocity * subDt
        }
    }

    public mutating func resetToRest() {
        expansion = 0
        expansionVelocity = 0
        visibility = 0
        hasExpandedThisTurn = false
    }
}

/// Computes the exact screen-local anchor point and origin/target rectangle for BIP's glow
/// across notched MacBooks, non-notch Macs, and top/left/right/bottom edge docks.
public struct BipGlowGeometry: Sendable, Equatable {
    public var originRect: CGRect
    public var originCornerRadius: CGFloat
    /// Normalized point (`0...1` x `0...1` in top-left screen coords) where the bloom originates.
    public var normalizedAnchor: CGPoint

    public static func resolve(
        screenSize: CGSize,
        notchLocalRect: CGRect?,
        panelLocalRect: CGRect?,
        edge: NotchEdge,
        prefersPanelTarget: Bool,
        isFloatingFreely: Bool = false
    ) -> BipGlowGeometry {
        let safeW = max(1, screenSize.width)
        let safeH = max(1, screenSize.height)
        let screenBounds = CGRect(origin: .zero, size: CGSize(width: safeW, height: safeH))

        let fallbackNotch: CGRect = switch edge {
        case .top:
            CGRect(x: safeW / 2 - 110, y: 0, width: 220, height: 32)
        case .bottom:
            CGRect(x: safeW / 2 - 110, y: safeH - 32, width: 220, height: 32)
        case .left:
            CGRect(x: 0, y: safeH / 2 - 60, width: 32, height: 120)
        case .right:
            CGRect(x: safeW - 32, y: safeH / 2 - 60, width: 32, height: 120)
        }

        let baseNotch = notchLocalRect.flatMap { screenBounds.intersects($0) ? $0 : nil } ?? fallbackNotch
        let activeRect: CGRect
        if prefersPanelTarget, let panel = panelLocalRect, screenBounds.intersects(panel) {
            // Union with the top notch cap when attached on the top edge so collapse wraps the one combined shape.
            activeRect = (!isFloatingFreely && edge == .top && notchLocalRect != nil) ? panel.union(baseNotch) : panel
        } else {
            activeRect = baseNotch
        }

        let clampedOrigin = CGRect(
            x: min(max(0, activeRect.minX), max(0, safeW - activeRect.width)),
            y: min(max(0, activeRect.minY), max(0, safeH - activeRect.height)),
            width: min(max(24, activeRect.width), safeW),
            height: min(max(20, activeRect.height), safeH)
        )

        let anchorPoint: CGPoint
        if isFloatingFreely {
            anchorPoint = CGPoint(
                x: min(max(0.03, clampedOrigin.midX / safeW), 0.97),
                y: min(max(0.03, clampedOrigin.midY / safeH), 0.97)
            )
        } else {
            anchorPoint = switch edge {
            case .top:
                CGPoint(x: min(max(0.05, clampedOrigin.midX / safeW), 0.95), y: 0.0)
            case .bottom:
                CGPoint(x: min(max(0.05, clampedOrigin.midX / safeW), 0.95), y: 1.0)
            case .left:
                CGPoint(x: 0.0, y: min(max(0.05, clampedOrigin.midY / safeH), 0.95))
            case .right:
                CGPoint(x: 1.0, y: min(max(0.05, clampedOrigin.midY / safeH), 0.95))
            }
        }

        let radius = min(34, min(clampedOrigin.width, clampedOrigin.height) * 0.45)
        return BipGlowGeometry(
            originRect: clampedOrigin,
            originCornerRadius: max(10, radius),
            normalizedAnchor: anchorPoint
        )
    }

    /// Interpolates between `originRect` (`expansion = 0`) and `screenRect` (`expansion = 1`).
    public func interpolatedRect(screenSize: CGSize, expansion: Double, screenInset: CGFloat = 2.0) -> (rect: CGRect, cornerRadius: CGFloat) {
        let t = CGFloat(min(max(expansion, 0), 1.05))
        let full = CGRect(origin: .zero, size: screenSize).insetBy(dx: screenInset, dy: screenInset)
        let rect = CGRect(
            x: originRect.minX + (full.minX - originRect.minX) * t,
            y: originRect.minY + (full.minY - originRect.minY) * t,
            width: originRect.width + (full.width - originRect.width) * t,
            height: originRect.height + (full.height - originRect.height) * t
        )
        let screenCorner: CGFloat = 16
        let corner = originCornerRadius + (screenCorner - originCornerRadius) * min(1, max(0, t))
        return (rect, corner)
    }
}

/// Pure contrast & gradient tuning for BIP's black-notch-to-translucent-glass surfaces.
/// Ensures seamless solid `#000000` attachment at the hardware notch while keeping translucent
/// glass vivid on dark desktops and text high-contrast on bright sunlit desktops.
public struct BipAdaptiveGlassParameters: Sendable, Equatable {
    /// Opacity of black at the bezel / notch join (`1.0` when welded to the notch).
    public let bezelBlackOpacity: Double
    /// Opacity at the upper transition shoulder just below the notch band.
    public let shoulderBlackOpacity: Double
    /// Opacity of the smoked scrim in the middle of the glass body.
    public let midScrimOpacity: Double
    /// Opacity of the smoked scrim near the bottom of the glass body.
    public let bottomScrimOpacity: Double
    /// Subtle white frost lift so dark wallpapers still show rich glass depth rather than flat black.
    public let frostLiftOpacity: Double
    /// How strongly the ambient wallpaper hue tints the glass interior.
    public let ambientTintOpacity: Double
    /// Subtle drop-shadow behind foreground text for crisp legibility over bright wallpapers.
    public let textShadowOpacity: Double

    public static func resolve(
        backdropLuminance rawLuminance: Double,
        isWeldedToBezel: Bool,
        weldAmount: Double? = nil,
        reduceTransparency: Bool = false
    ) -> BipAdaptiveGlassParameters {
        let luma = min(1, max(0, rawLuminance.isFinite ? rawLuminance : 0.25))
        let weld = min(1, max(0, weldAmount ?? (isWeldedToBezel ? 1.0 : 0.0)))

        if reduceTransparency {
            return BipAdaptiveGlassParameters(
                bezelBlackOpacity: 1.0,
                shoulderBlackOpacity: 0.96,
                midScrimOpacity: 0.92,
                bottomScrimOpacity: 0.90,
                frostLiftOpacity: 0.04,
                ambientTintOpacity: 0.04,
                textShadowOpacity: 0.20
            )
        }

        // Brighter desktops get a slightly deeper smoked scrim so light text keeps >= 7:1 contrast,
        // while still letting bright desktop hues & window shapes refract clearly through the lower glass.
        // Darker desktops get a lighter scrim plus a subtle frosted luminance lift so the glass never
        // disappears as flat black.
        let freeBezel = 0.72 + 0.14 * luma
        let freeShoulder = 0.56 + 0.18 * luma
        let weldedShoulder = 0.72 + 0.12 * luma
        let bezel = freeBezel + (1.0 - freeBezel) * weld
        let shoulder = freeShoulder + (weldedShoulder - freeShoulder) * weld
        let mid = (0.34 + 0.28 * luma) * (1 - weld) + (0.26 + 0.28 * luma) * weld
        let bottom = (0.24 + 0.24 * luma) * (1 - weld) + (0.16 + 0.24 * luma) * weld
        let frostLift = 0.095 * (1.0 - 0.55 * luma)
        let ambientTint = 0.12 + 0.06 * (1.0 - abs(luma - 0.5) * 2.0)
        let textShadow = 0.22 + 0.30 * luma

        return BipAdaptiveGlassParameters(
            bezelBlackOpacity: bezel,
            shoulderBlackOpacity: shoulder,
            midScrimOpacity: mid,
            bottomScrimOpacity: bottom,
            frostLiftOpacity: frostLift,
            ambientTintOpacity: ambientTint,
            textShadowOpacity: textShadow
        )
    }
}
