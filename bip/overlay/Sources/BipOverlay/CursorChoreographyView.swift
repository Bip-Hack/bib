import BipOverlayCore
import SwiftUI

// MARK: - Custom 24pt Precision AI Cursor Shape

struct PrecisionCursorArrow: Shape {
    func path(in rect: CGRect) -> Path {
        var path = Path()
        let w = rect.width
        let h = rect.height
        path.move(to: CGPoint(x: w * 0.14, y: h * 0.08))
        path.addLine(to: CGPoint(x: w * 0.88, y: h * 0.48))
        path.addLine(to: CGPoint(x: w * 0.54, y: h * 0.57))
        path.addLine(to: CGPoint(x: w * 0.36, y: h * 0.92))
        path.closeSubpath()
        return path
    }
}

// MARK: - Glowing AI Cursor + Trail + Style Morph

struct GlowingAICursorView: View {
    let position: PointPayload
    let style: CursorVisualStyle
    let trail: [PointPayload]
    let crimsonLock: CrimsonLockState?
    let now: Date

    @State private var pulse = false
    @State private var haloSpin = false

    var body: some View {
        ZStack {
            // Subtle fading trail dots behind the cursor
            ForEach(Array(trail.enumerated()), id: \.offset) { index, pt in
                let fraction = Double(index + 1) / Double(max(1, trail.count + 1))
                Circle()
                    .fill(trailColor.opacity(0.28 * fraction))
                    .frame(width: 6.0 + 5.0 * fraction, height: 6.0 + 5.0 * fraction)
                    .blur(radius: 2.5)
                    .position(x: pt.x, y: pt.y)
            }

            // Main animated cursor / shield / halo node
            cursorCore
                .position(x: position.x, y: position.y)
                .animation(
                    style == .crimsonShield
                        ? .spring(response: 0.24, dampingFraction: 0.72)
                        : .timingCurve(0.22, 1.0, 0.36, 1.0, duration: 0.38),
                    value: position
                )
        }
        .onAppear {
            withAnimation(.easeInOut(duration: 1.0).repeatForever(autoreverses: true)) {
                pulse = true
            }
            withAnimation(.linear(duration: 2.6).repeatForever(autoreverses: false)) {
                haloSpin = true
            }
        }
    }

    private var trailColor: Color {
        switch style {
        case .cyanLocal: return BipTheme.cyan
        case .crimsonShield: return BipTheme.crimson
        case .geminiHalo: return BipTheme.geminiPurple
        }
    }

    @ViewBuilder
    private var cursorCore: some View {
        switch style {
        case .cyanLocal:
            ZStack {
                // Soft radial neon aura
                Circle()
                    .fill(
                        RadialGradient(
                            colors: [BipTheme.cyan.opacity(0.55), BipTheme.cyan.opacity(0.0)],
                            center: .center,
                            startRadius: 2,
                            endRadius: 26
                        )
                    )
                    .frame(width: 52, height: 52)
                    .scaleEffect(pulse ? 1.12 : 0.92)

                // Crisp 24pt vector arrow + glowing white core
                PrecisionCursorArrow()
                    .fill(
                        LinearGradient(
                            colors: [.white, BipTheme.cyan],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        )
                    )
                    .overlay(
                        PrecisionCursorArrow()
                            .stroke(Color.white.opacity(0.95), lineWidth: 1.4)
                    )
                    .frame(width: 24, height: 24)
                    .shadow(color: BipTheme.cyan.opacity(0.95), radius: 8)
                    .shadow(color: BipTheme.cyan.opacity(0.6), radius: 18)
                    .offset(x: 8, y: 8)

                // Exact-point orb right at cursor tip
                Circle()
                    .fill(Color.white)
                    .frame(width: 6, height: 6)
                    .shadow(color: BipTheme.cyan, radius: 5)
            }

        case .crimsonShield:
            let remainingFrac = crimsonLock?.remainingFraction(at: now) ?? 1.0
            ZStack {
                // Expanding red shockwave rings
                Circle()
                    .stroke(BipTheme.crimson.opacity(pulse ? 0.08 : 0.72), lineWidth: 2.5)
                    .frame(width: pulse ? 96 : 44, height: pulse ? 96 : 44)
                Circle()
                    .stroke(BipTheme.crimsonBright.opacity(pulse ? 0.22 : 0.85), lineWidth: 1.5)
                    .frame(width: pulse ? 72 : 36, height: pulse ? 72 : 36)

                // Dark core disk
                Circle()
                    .fill(BipTheme.glassFill)
                    .frame(width: 48, height: 48)
                    .shadow(color: BipTheme.crimson.opacity(0.85), radius: 14)

                // Live 15s countdown progress ring
                Circle()
                    .stroke(BipTheme.crimson.opacity(0.24), lineWidth: 3.5)
                    .frame(width: 52, height: 52)

                Circle()
                    .trim(from: 0.0, to: remainingFrac)
                    .stroke(
                        AngularGradient(
                            colors: [BipTheme.crimsonBright, BipTheme.crimson, BipTheme.crimsonBright],
                            center: .center
                        ),
                        style: StrokeStyle(lineWidth: 3.5, lineCap: .round)
                    )
                    .rotationEffect(.degrees(-90))
                    .frame(width: 52, height: 52)

                // Pulsing Crimson Lock Shield icon
                Image(systemName: "lock.shield.fill")
                    .font(.system(size: 22, weight: .bold))
                    .foregroundStyle(
                        LinearGradient(
                            colors: [.white, BipTheme.crimsonBright, BipTheme.crimson],
                            startPoint: .top,
                            endPoint: .bottom
                        )
                    )
                    .scaleEffect(pulse ? 1.08 : 0.95)
                    .shadow(color: BipTheme.crimson.opacity(0.95), radius: 8)
            }

        case .geminiHalo:
            ZStack {
                // Purple/gold radial glow
                Circle()
                    .fill(
                        RadialGradient(
                            colors: [
                                BipTheme.geminiPurple.opacity(0.55),
                                BipTheme.geminiGold.opacity(0.25),
                                Color.clear,
                            ],
                            center: .center,
                            startRadius: 4,
                            endRadius: 34
                        )
                    )
                    .frame(width: 68, height: 68)

                // Rotating Gemini dual-tone halo ring
                Circle()
                    .stroke(
                        AngularGradient(
                            colors: [
                                BipTheme.geminiPurple,
                                BipTheme.geminiGold,
                                BipTheme.geminiPurple,
                                Color.white.opacity(0.85),
                                BipTheme.geminiPurple,
                            ],
                            center: .center
                        ),
                        lineWidth: 2.5
                    )
                    .frame(width: 40, height: 40)
                    .rotationEffect(.degrees(haloSpin ? 360 : 0))
                    .shadow(color: BipTheme.geminiPurple.opacity(0.9), radius: 8)

                // Cursor vector inside halo
                PrecisionCursorArrow()
                    .fill(
                        LinearGradient(
                            colors: [.white, BipTheme.geminiGold, BipTheme.geminiPurple],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        )
                    )
                    .overlay(
                        PrecisionCursorArrow()
                            .stroke(Color.white, lineWidth: 1.3)
                    )
                    .frame(width: 24, height: 24)
                    .shadow(color: BipTheme.geminiGold.opacity(0.9), radius: 8)
                    .offset(x: 7, y: 7)

                Circle()
                    .fill(Color.white)
                    .frame(width: 7, height: 7)
                    .shadow(color: BipTheme.geminiGold, radius: 6)
            }
        }
    }
}

// MARK: - Effect Layers (Laser Box, Ripples, Focus Beam, Scroll Chevrons, Snap Zone, Gemini Drag)

struct ActiveEffectLayerView: View {
    let effect: CursorEffect
    let screen: ScreenGeometry
    let cursorPosition: PointPayload
    let now: Date

    var body: some View {
        switch effect {
        case .none:
            EmptyView()

        case let .clickRipple(id, rect, center, label):
            ZStack {
                if let rect {
                    LaserBoundingBoxView(rect: rect, accent: BipTheme.cyan, isHazard: false)
                        .id(id)
                }
                ExpandingRippleView(center: center, accent: BipTheme.cyan)
                    .id(id)
                AttachedActionPillView(
                    anchor: center,
                    screen: screen,
                    symbol: "cursorarrow.click.2",
                    text: label,
                    accent: BipTheme.cyan,
                    showTypingDots: false
                )
            }

        case let .typingFocus(id, rect, anchor, label):
            ZStack {
                if let rect {
                    TypingFocusBeamView(rect: rect)
                        .id(id)
                }
                AttachedActionPillView(
                    anchor: anchor,
                    screen: screen,
                    symbol: "keyboard",
                    text: label,
                    accent: BipTheme.cyan,
                    showTypingDots: true
                )
            }

        case let .scrollStream(id, direction, center, label):
            ZStack {
                ScrollChevronStreamView(direction: direction, center: center)
                    .id(id)
                AttachedActionPillView(
                    anchor: PointPayload(x: center.x, y: center.y + 52),
                    screen: screen,
                    symbol: direction.symbolName,
                    text: label,
                    accent: BipTheme.cyan,
                    showTypingDots: false
                )
            }

        case let .snapZone(id, rect, _, label):
            ZStack {
                SnapZoneFlashView(rect: rect)
                    .id(id)
                AttachedActionPillView(
                    anchor: rect.center,
                    screen: screen,
                    symbol: "macwindow.on.rectangle",
                    text: label,
                    accent: BipTheme.cyan,
                    showTypingDots: false
                )
            }

        case let .semanticBadge(_, anchor, _, label, symbol):
            AttachedActionPillView(
                anchor: anchor,
                screen: screen,
                symbol: symbol,
                text: label,
                accent: BipTheme.cyan,
                showTypingDots: false
            )

        case let .crimsonLock(lock):
            ZStack {
                if let rect = lock.targetRect {
                    LaserBoundingBoxView(rect: rect, accent: BipTheme.crimson, isHazard: true)
                        .id(lock.id)
                }
                CrimsonLockBannerView(lock: lock, screen: screen, now: now)
            }

        case let .geminiClick(id, rect, target, _, badge):
            ZStack {
                if let rect {
                    LaserBoundingBoxView(rect: rect, accent: BipTheme.geminiPurple, isHazard: false)
                        .id(id)
                }
                ExpandingRippleView(center: target, accent: BipTheme.geminiGold)
                    .id(id)
                GeminiBadgePillView(anchor: target, screen: screen, text: badge)
            }

        case let .geminiDrag(id, from, to, _, badge, startedAt, duration):
            let progress = min(max(now.timeIntervalSince(startedAt) / max(0.05, duration), 0.0), 1.0)
            ZStack {
                GeminiDragTrailView(from: from, to: to, progress: progress)
                    .id(id)
                GeminiBadgePillView(anchor: cursorPosition, screen: screen, text: badge)
            }
        }
    }
}

// MARK: - Sub-Components

struct LaserBoundingBoxView: View {
    let rect: RectPayload
    let accent: Color
    let isHazard: Bool

    @State private var pulse = false

    var body: some View {
        let paddedW = max(24.0, rect.w + 10.0)
        let paddedH = max(20.0, rect.h + 10.0)
        let center = rect.center

        ZStack {
            RoundedRectangle(cornerRadius: 8, style: .continuous)
                .fill(accent.opacity(isHazard ? (pulse ? 0.18 : 0.09) : 0.10))
                .overlay(
                    RoundedRectangle(cornerRadius: 8, style: .continuous)
                        .stroke(
                            accent.opacity(pulse ? 0.95 : 0.65),
                            style: StrokeStyle(
                                lineWidth: isHazard ? 2.4 : 1.8,
                                dash: isHazard ? [8, 4] : []
                            )
                        )
                )
                .shadow(color: accent.opacity(0.8), radius: isHazard ? 14 : 9)

            CornerBracketsShape(cornerLength: min(14.0, min(paddedW, paddedH) * 0.35))
                .stroke(Color.white.opacity(0.95), style: StrokeStyle(lineWidth: 2.2, lineCap: .round))
                .shadow(color: accent, radius: 6)
        }
        .frame(width: paddedW, height: paddedH)
        .position(x: center.x, y: center.y)
        .onAppear {
            withAnimation(.easeInOut(duration: 0.75).repeatForever(autoreverses: true)) {
                pulse = true
            }
        }
    }
}

struct CornerBracketsShape: Shape {
    let cornerLength: CGFloat

    func path(in rect: CGRect) -> Path {
        var path = Path()
        let l = cornerLength
        // Top-left
        path.move(to: CGPoint(x: rect.minX, y: rect.minY + l))
        path.addLine(to: CGPoint(x: rect.minX, y: rect.minY))
        path.addLine(to: CGPoint(x: rect.minX + l, y: rect.minY))
        // Top-right
        path.move(to: CGPoint(x: rect.maxX - l, y: rect.minY))
        path.addLine(to: CGPoint(x: rect.maxX, y: rect.minY))
        path.addLine(to: CGPoint(x: rect.maxX, y: rect.minY + l))
        // Bottom-right
        path.move(to: CGPoint(x: rect.maxX, y: rect.maxY - l))
        path.addLine(to: CGPoint(x: rect.maxX, y: rect.maxY))
        path.addLine(to: CGPoint(x: rect.maxX - l, y: rect.maxY))
        // Bottom-left
        path.move(to: CGPoint(x: rect.minX + l, y: rect.maxY))
        path.addLine(to: CGPoint(x: rect.minX, y: rect.maxY))
        path.addLine(to: CGPoint(x: rect.minX, y: rect.maxY - l))
        return path
    }
}

struct ExpandingRippleView: View {
    let center: PointPayload
    let accent: Color

    @State private var expanded = false

    var body: some View {
        ZStack {
            Circle()
                .stroke(accent.opacity(expanded ? 0.0 : 0.9), lineWidth: 2.5)
                .frame(width: expanded ? 86 : 16, height: expanded ? 86 : 16)

            Circle()
                .stroke(Color.white.opacity(expanded ? 0.0 : 0.8), lineWidth: 1.5)
                .frame(width: expanded ? 56 : 10, height: expanded ? 56 : 10)
        }
        .position(x: center.x, y: center.y)
        .onAppear {
            withAnimation(.easeOut(duration: 0.72)) {
                expanded = true
            }
        }
    }
}

struct TypingFocusBeamView: View {
    let rect: RectPayload

    @State private var glow = false

    var body: some View {
        let paddedW = max(36.0, rect.w + 12.0)
        let paddedH = max(24.0, rect.h + 10.0)
        let center = rect.center

        RoundedRectangle(cornerRadius: 9, style: .continuous)
            .fill(BipTheme.cyan.opacity(glow ? 0.14 : 0.06))
            .overlay(
                RoundedRectangle(cornerRadius: 9, style: .continuous)
                    .stroke(
                        LinearGradient(
                            colors: [BipTheme.cyan, .white, BipTheme.cyanDeep],
                            startPoint: glow ? .leading : .trailing,
                            endPoint: glow ? .trailing : .leading
                        ),
                        lineWidth: 2.2
                    )
            )
            .shadow(color: BipTheme.cyan.opacity(0.85), radius: glow ? 14 : 8)
            .frame(width: paddedW, height: paddedH)
            .position(x: center.x, y: center.y)
            .onAppear {
                withAnimation(.easeInOut(duration: 0.8).repeatForever(autoreverses: true)) {
                    glow = true
                }
            }
    }
}

struct ScrollChevronStreamView: View {
    let direction: ScrollDirection
    let center: PointPayload

    @State private var phase: Bool = false

    var body: some View {
        let isVertical = direction == .up || direction == .down
        Group {
            if isVertical {
                VStack(spacing: 4) {
                    chevronList
                }
            } else {
                HStack(spacing: 4) {
                    chevronList
                }
            }
        }
        .position(x: center.x, y: center.y)
        .onAppear {
            withAnimation(.easeInOut(duration: 0.65).repeatForever(autoreverses: true)) {
                phase = true
            }
        }
    }

    @ViewBuilder
    private var chevronList: some View {
        ForEach(0..<3, id: \.self) { index in
            let shift: CGFloat = phase ? 7.0 : -7.0
            let dx: CGFloat = direction == .right ? shift : (direction == .left ? -shift : 0)
            let dy: CGFloat = direction == .down ? shift : (direction == .up ? -shift : 0)
            Image(systemName: direction.symbolName)
                .font(.system(size: 19, weight: .bold))
                .foregroundStyle(BipTheme.cyan.opacity(0.45 + 0.22 * Double(index)))
                .shadow(color: BipTheme.cyan.opacity(0.9), radius: 8)
                .offset(x: dx, y: dy)
        }
    }
}

struct SnapZoneFlashView: View {
    let rect: RectPayload

    @State private var flash = false

    var body: some View {
        RoundedRectangle(cornerRadius: 16, style: .continuous)
            .fill(BipTheme.cyan.opacity(flash ? 0.14 : 0.06))
            .overlay(
                RoundedRectangle(cornerRadius: 16, style: .continuous)
                    .stroke(BipTheme.cyan.opacity(flash ? 0.92 : 0.55), lineWidth: 2.5)
            )
            .overlay(
                CornerBracketsShape(cornerLength: 26)
                    .stroke(Color.white.opacity(0.9), style: StrokeStyle(lineWidth: 2.5, lineCap: .round))
                    .padding(6)
            )
            .shadow(color: BipTheme.cyan.opacity(0.65), radius: 18)
            .frame(width: max(40, rect.w), height: max(40, rect.h))
            .position(x: rect.center.x, y: rect.center.y)
            .onAppear {
                withAnimation(.easeInOut(duration: 0.65).repeatForever(autoreverses: true)) {
                    flash = true
                }
            }
    }
}

struct GeminiDragTrailView: View {
    let from: PointPayload
    let to: PointPayload
    let progress: Double

    var body: some View {
        let current = from.interpolated(to: to, progress: progress)
        ZStack {
            // Dashed full guide path from -> to
            Path { path in
                path.move(to: from.cgPoint)
                path.addLine(to: to.cgPoint)
            }
            .stroke(
                LinearGradient(
                    colors: [BipTheme.geminiPurple.opacity(0.55), BipTheme.geminiGold.opacity(0.85)],
                    startPoint: .leading,
                    endPoint: .trailing
                ),
                style: StrokeStyle(lineWidth: 2.5, lineCap: .round, dash: [8, 6])
            )
            .shadow(color: BipTheme.geminiPurple.opacity(0.8), radius: 6)

            // Active luminous traveled beam
            Path { path in
                path.move(to: from.cgPoint)
                path.addLine(to: current.cgPoint)
            }
            .stroke(
                LinearGradient(
                    colors: [BipTheme.geminiPurple, BipTheme.geminiGold],
                    startPoint: .leading,
                    endPoint: .trailing
                ),
                style: StrokeStyle(lineWidth: 3.5, lineCap: .round)
            )
            .shadow(color: BipTheme.geminiGold.opacity(0.9), radius: 8)

            // Origin ring
            Circle()
                .fill(BipTheme.geminiPurple.opacity(0.35))
                .overlay(Circle().stroke(BipTheme.geminiPurple, lineWidth: 2))
                .frame(width: 14, height: 14)
                .position(x: from.x, y: from.y)

            // Destination target ring
            Circle()
                .stroke(BipTheme.geminiGold, lineWidth: 2)
                .frame(width: 22, height: 22)
                .shadow(color: BipTheme.geminiGold.opacity(0.9), radius: 8)
                .position(x: to.x, y: to.y)
        }
    }
}

// MARK: - Attached Floating Pills & Crimson Banner

struct AttachedActionPillView: View {
    let anchor: PointPayload
    let screen: ScreenGeometry
    let symbol: String
    let text: String
    let accent: Color
    let showTypingDots: Bool

    @State private var dotPhase = false

    var body: some View {
        let placed = smartPillPosition(anchor: anchor, screen: screen, estimatedWidth: 220, yOffset: 36)

        HStack(spacing: 8) {
            Image(systemName: symbol)
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(accent)

            Text(text)
                .font(.system(size: 12.5, weight: .semibold, design: .rounded))
                .foregroundStyle(BipTheme.textPrimary)
                .lineLimit(1)

            if showTypingDots {
                HStack(spacing: 3) {
                    ForEach(0..<3, id: \.self) { idx in
                        Circle()
                            .fill(accent)
                            .frame(width: 4.5, height: 4.5)
                            .opacity(dotPhase ? (idx == 2 ? 1.0 : 0.35) : (idx == 0 ? 1.0 : 0.35))
                    }
                }
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 7)
        .background(
            Capsule(style: .continuous)
                .fill(BipTheme.glassFill)
                .overlay(
                    Capsule(style: .continuous)
                        .stroke(accent.opacity(0.65), lineWidth: 1.2)
                )
        )
        .shadow(color: accent.opacity(0.35), radius: 12)
        .position(x: placed.x, y: placed.y)
        .animation(.timingCurve(0.22, 1.0, 0.36, 1.0, duration: 0.32), value: placed)
        .onAppear {
            if showTypingDots {
                withAnimation(.easeInOut(duration: 0.5).repeatForever(autoreverses: true)) {
                    dotPhase = true
                }
            }
        }
    }
}

struct GeminiBadgePillView: View {
    let anchor: PointPayload
    let screen: ScreenGeometry
    let text: String

    var body: some View {
        let placed = smartPillPosition(anchor: anchor, screen: screen, estimatedWidth: 320, yOffset: 44)

        HStack(spacing: 8) {
            Image(systemName: "sparkles")
                .font(.system(size: 12.5, weight: .bold))
                .foregroundStyle(BipTheme.geminiGold)

            Text(text)
                .font(.system(size: 12.5, weight: .semibold, design: .rounded))
                .foregroundStyle(BipTheme.textPrimary)
                .lineLimit(1)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .background(
            Capsule(style: .continuous)
                .fill(BipTheme.glassFill)
                .overlay(
                    Capsule(style: .continuous)
                        .stroke(BipTheme.geminiGradient, lineWidth: 1.6)
                )
        )
        .shadow(color: BipTheme.geminiPurple.opacity(0.55), radius: 14)
        .position(x: placed.x, y: placed.y)
    }
}

struct CrimsonLockBannerView: View {
    let lock: CrimsonLockState
    let screen: ScreenGeometry
    let now: Date

    var body: some View {
        let secondsLeft = lock.remainingSeconds(at: now)
        let placed = smartPillPosition(anchor: lock.anchor, screen: screen, estimatedWidth: 340, yOffset: -64)

        HStack(spacing: 12) {
            Image(systemName: "lock.shield.fill")
                .font(.system(size: 18, weight: .bold))
                .foregroundStyle(BipTheme.crimsonBright)

            VStack(alignment: .leading, spacing: 2) {
                Text(lock.bannerTitle)
                    .font(.system(size: 13, weight: .bold, design: .rounded))
                    .foregroundStyle(Color.white)
                    .lineLimit(1)

                if lock.summary != lock.bannerTitle {
                    Text(lock.summary)
                        .font(.system(size: 11.5, weight: .medium, design: .rounded))
                        .foregroundStyle(BipTheme.textSecondary)
                        .lineLimit(2)
                }
            }

            Spacer(minLength: 4)

            Text("\(secondsLeft)s")
                .font(.system(size: 13, weight: .bold, design: .monospaced))
                .monospacedDigit()
                .foregroundStyle(Color.white)
                .padding(.horizontal, 8)
                .padding(.vertical, 4)
                .background(
                    Capsule(style: .continuous)
                        .fill(BipTheme.crimson.opacity(0.35))
                        .overlay(
                            Capsule(style: .continuous)
                                .stroke(BipTheme.crimsonBright, lineWidth: 1)
                        )
                )
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
        .frame(maxWidth: 370)
        .background(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .fill(BipTheme.glassFill)
                .overlay(
                    RoundedRectangle(cornerRadius: 14, style: .continuous)
                        .stroke(BipTheme.crimson.opacity(0.9), lineWidth: 1.8)
                )
        )
        .shadow(color: BipTheme.crimson.opacity(0.55), radius: 18)
        .position(x: placed.x, y: placed.y)
    }
}

/// Keeps cursor-attached badges and banners cleanly inside screen bounds near all 4 edges.
private func smartPillPosition(
    anchor: PointPayload,
    screen: ScreenGeometry,
    estimatedWidth: Double,
    yOffset: Double
) -> PointPayload {
    let halfW = estimatedWidth / 2.0 + 16.0
    let clampedX = min(max(anchor.x, halfW), max(halfW, screen.width - halfW))

    var candidateY = anchor.y + yOffset
    let minY = screen.menuBarHeight + 34.0
    let maxY = max(minY, screen.height - 110.0)
    if candidateY < minY {
        candidateY = anchor.y + abs(yOffset)
    } else if candidateY > maxY {
        candidateY = anchor.y - abs(yOffset)
    }
    let clampedY = min(max(candidateY, minY), maxY)
    return PointPayload(x: clampedX, y: clampedY)
}
