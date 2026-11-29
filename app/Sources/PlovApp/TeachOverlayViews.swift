import PlovCore
import SwiftUI

/// Click-through animated vector overlay layer for Bib's offline Screen Drawing & Teach Mode.
/// Renders progressive, voice-synced spotlights, organic hand-drawn rings, flowing curved Bezier
/// arrows, and auto-positioned numbered step badges anchored strictly to real macOS AX rects.
struct TeachOverlayLayerView: View {
    let annotations: [OverlayAnnotation]
    let screenFrame: CGRect
    let primaryScreenHeight: CGFloat
    let topSafeInset: CGFloat
    let isPrimaryScreen: Bool
    var activeNarrationBeat: Int? = nil
    var isVoiceSpeaking: Bool = false

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        let localItems = mapAnnotationsToLocal()
        let spotlights = localItems.filter { $0.annotation.kind == .spotlight }
        let rings = localItems.filter { $0.annotation.kind == .ring }
        let arrows = localItems.filter { $0.annotation.kind == .arrow }
        let badges = computeBadgePlacements(from: localItems.filter { $0.annotation.kind == .stepBadge })
        let plovikAnchor = CGPoint(x: screenFrame.width * 0.5, y: max(54, topSafeInset + 22))

        ZStack(alignment: .topLeading) {
            ForEach(spotlights) { item in
                let displayStatus = displayStatusFor(item.annotation)
                SpotlightAnnotationView(
                    rect: item.localRect,
                    status: displayStatus,
                    accent: item.annotation.color,
                    revealDelayMs: item.annotation.resolvedRevealDelayMs,
                    reduceMotion: reduceMotion
                )
            }

            ForEach(rings) { item in
                let displayStatus = displayStatusFor(item.annotation)
                OrganicRingAnnotationView(
                    rect: item.localRect,
                    stepSeed: item.annotation.step ?? 1,
                    status: displayStatus,
                    accent: item.annotation.color,
                    revealDelayMs: item.annotation.resolvedRevealDelayMs,
                    reduceMotion: reduceMotion
                )
            }

            ForEach(arrows) { item in
                let displayStatus = displayStatusFor(item.annotation)
                let geometry = AnnotationGeometry.curvedArrow(
                    fromRect: item.localFromRect,
                    to: item.localRect,
                    defaultOrigin: isPrimaryScreen ? plovikAnchor : nil,
                    screenSize: screenFrame.size,
                    topSafeInset: topSafeInset
                )
                CurvedArrowAnnotationView(
                    geometry: geometry,
                    status: displayStatus,
                    accent: item.annotation.color,
                    revealDelayMs: item.annotation.resolvedRevealDelayMs,
                    isVoiceSpeaking: isVoiceSpeaking && displayStatus == .active,
                    isPreviouslyRevealedBeat: isPreviouslyRevealedBeat(item.annotation),
                    reduceMotion: reduceMotion
                )
            }

            ForEach(badges) { placed in
                let displayStatus = displayStatusFor(placed.item.annotation)
                StepBadgeAnnotationView(
                    stepNumber: placed.item.annotation.step,
                    label: placed.item.annotation.label ?? "",
                    status: displayStatus,
                    accent: placed.item.annotation.color,
                    frame: placed.placement.frame,
                    revealDelayMs: placed.item.annotation.resolvedRevealDelayMs,
                    reduceMotion: reduceMotion
                )
            }
        }
        .frame(width: screenFrame.width, height: screenFrame.height)
        .allowsHitTesting(false)
    }

    private func displayStatusFor(_ annotation: OverlayAnnotation) -> AnnotationStepStatus {
        if annotation.status == .completed {
            return .completed
        }
        if let activeNarrationBeat {
            if annotation.resolvedBeatIndex == activeNarrationBeat {
                return .active
            }
            if annotation.resolvedBeatIndex < activeNarrationBeat {
                return .upcoming
            }
        }
        return annotation.status
    }

    private func isPreviouslyRevealedBeat(_ annotation: OverlayAnnotation) -> Bool {
        guard let activeNarrationBeat else { return false }
        return annotation.status != .completed && annotation.resolvedBeatIndex < activeNarrationBeat
    }

    private struct MappedAnnotation: Identifiable {
        let annotation: OverlayAnnotation
        let localRect: CGRect
        let localFromRect: CGRect?

        var id: String { annotation.id }
    }

    private struct PlacedBadge: Identifiable {
        let item: MappedAnnotation
        let placement: StepBadgePlacement

        var id: String { item.id }
    }

    private func mapAnnotationsToLocal() -> [MappedAnnotation] {
        annotations.compactMap { annotation in
            guard let localRect = ScreenCoordinateMapper.cgRectToOverlayLocal(
                annotation.rect.cgRect,
                screenFrame: screenFrame,
                primaryScreenHeight: primaryScreenHeight
            ) else {
                return nil
            }
            let localFromRect = annotation.fromRect.flatMap { from in
                ScreenCoordinateMapper.cgRectToOverlayLocal(
                    from.cgRect,
                    screenFrame: screenFrame,
                    primaryScreenHeight: primaryScreenHeight
                )
            }
            return MappedAnnotation(
                annotation: annotation,
                localRect: localRect,
                localFromRect: localFromRect
            )
        }
    }

    private func computeBadgePlacements(from items: [MappedAnnotation]) -> [PlacedBadge] {
        var occupied: [CGRect] = []
        var placed: [PlacedBadge] = []
        placed.reserveCapacity(items.count)

        for item in items {
            let text = stripLeadingStepNumber(item.annotation.label ?? "", step: item.annotation.step)
            let estimatedWidth = min(250, max(108, CGFloat(text.count) * 7.2 + 54))
            let badgeSize = CGSize(width: estimatedWidth, height: 30)
            let placement = AnnotationGeometry.placeStepBadge(
                for: item.localRect,
                badgeSize: badgeSize,
                screenSize: screenFrame.size,
                topSafeInset: topSafeInset,
                avoiding: occupied
            )
            occupied.append(placement.frame)
            placed.append(PlacedBadge(item: item, placement: placement))
        }
        return placed
    }
}

/// Top-center click-through progress strip shown while a multi-step guide is active.
/// Displays progressive beat-by-beat voice narration captions synced to speech.
struct TeachProgressBannerView: View {
    let session: TeachSessionState
    var isVoiceSpeaking: Bool = false

    var body: some View {
        let accent = session.isCompleted
            ? BeamPalette.forMode(.done)
            : BeamPalette.forMode(.active)
        let activeBeatStep = session.narratedStep ?? session.currentStep

        VStack(spacing: 5) {
            HStack(spacing: 10) {
                Image(systemName: session.isCompleted ? "checkmark.circle.fill" : (isVoiceSpeaking ? "waveform" : "pencil.and.outline"))
                    .font(.system(size: 12, weight: .bold))
                    .foregroundStyle(isVoiceSpeaking ? Color(red: 1.0, green: 0.78, blue: 0.34) : accent.highlight)

                if session.isCompleted {
                    Text("Guide Complete · \(session.goal)")
                        .font(.system(size: 12, weight: .semibold, design: .rounded))
                        .foregroundStyle(.white)
                        .lineLimit(1)
                } else if let current = activeBeatStep {
                    Text("Step \(current.step)/\(session.totalCount)")
                        .font(.system(size: 11.5, weight: .bold, design: .monospaced))
                        .monospacedDigit()
                        .foregroundStyle(accent.highlight)

                    Text(current.title)
                        .font(.system(size: 12, weight: .semibold, design: .rounded))
                        .foregroundStyle(.white)
                        .lineLimit(1)
                }

                HStack(spacing: 4) {
                    ForEach(Array(session.steps.enumerated()), id: \.element.id) { idx, step in
                        let isRevealed = !session.isProgressiveReveal || idx < session.revealedBeatCount
                        let isSpokenBeat = idx == session.currentNarrationBeat && !session.isCompleted
                        Circle()
                            .fill(dotColor(for: step.status, isRevealed: isRevealed, isSpokenBeat: isSpokenBeat))
                            .frame(
                                width: (step.status == .active || isSpokenBeat) ? 7.5 : 5.5,
                                height: (step.status == .active || isSpokenBeat) ? 7.5 : 5.5
                            )
                    }
                }

                Text("· Esc to clear")
                    .font(.system(size: 10.5, weight: .medium, design: .rounded))
                    .foregroundStyle(.white.opacity(0.62))
            }

            if let narration = session.narrationSentence, !narration.isEmpty, !session.isCompleted {
                Text(narration)
                    .font(.system(size: 11.5, weight: .medium, design: .rounded))
                    .foregroundStyle(.white.opacity(0.86))
                    .lineLimit(2)
                    .multilineTextAlignment(.center)
                    .frame(maxWidth: 420)
            }
        }
        .padding(.horizontal, 15)
        .padding(.vertical, 8)
        .background(
            RoundedRectangle(cornerRadius: 18, style: .continuous)
                .fill(PlovGlass.obsidianTint.opacity(0.86))
                .overlay(
                    RoundedRectangle(cornerRadius: 18, style: .continuous)
                        .strokeBorder(
                            PlovGlass.specularStroke(accent: isVoiceSpeaking ? Color(red: 1.0, green: 0.78, blue: 0.34) : accent.secondary, opacity: 0.95),
                            lineWidth: 1
                        )
                )
        )
        .shadow(color: .black.opacity(0.45), radius: 16, y: 6)
        .shadow(color: accent.primary.opacity(0.32), radius: 14, y: 4)
        .allowsHitTesting(false)
    }

    private func dotColor(for status: AnnotationStepStatus, isRevealed: Bool, isSpokenBeat: Bool) -> Color {
        if status == .completed {
            return BipInk.ok
        }
        if isSpokenBeat {
            return Color(bipHex: 0xFFE7C8)
        }
        if isRevealed {
            return Color(bipHex: 0xFFC98F).opacity(0.75)
        }
        return .white.opacity(0.22)
    }
}

// MARK: - Spotlight Annotation

private struct SpotlightAnnotationView: View {
    let rect: CGRect
    let status: AnnotationStepStatus
    let accent: AnnotationColorToken
    let revealDelayMs: Int
    let reduceMotion: Bool

    @State private var revealed = false

    var body: some View {
        let palette = paletteFor(accent: accent, status: status)
        let expanded = rect.insetBy(dx: -5, dy: -5)
        let shape = RoundedRectangle(cornerRadius: 11, style: .continuous)

        Group {
            if status == .active && !reduceMotion {
                TimelineView(.animation(minimumInterval: 1.0 / 60.0)) { timeline in
                    let t = timeline.date.timeIntervalSinceReferenceDate
                    let pulse = 0.78 + 0.22 * (0.5 + 0.5 * sin(t * 2.8))
                    spotlightContent(shape: shape, palette: palette, pulse: pulse)
                }
            } else {
                spotlightContent(shape: shape, palette: palette, pulse: 1.0)
            }
        }
        .frame(width: expanded.width, height: expanded.height)
        .scaleEffect(revealed || reduceMotion ? 1.0 : 0.94)
        .opacity(revealed || reduceMotion ? 1.0 : 0.0)
        .position(x: expanded.midX, y: expanded.midY)
        .onAppear {
            if reduceMotion {
                revealed = true
            } else {
                let delay = Double(revealDelayMs) / 1000.0
                withAnimation(PlovMotion.targetSnap.delay(delay)) {
                    revealed = true
                }
            }
        }
    }

    @ViewBuilder
    private func spotlightContent(
        shape: RoundedRectangle,
        palette: BeamPalette,
        pulse: Double
    ) -> some View {
        let baseOpacity: Double = switch status {
        case .active: 1.0 * pulse
        case .completed: 0.48
        case .upcoming: 0.36
        }

        ZStack {
            shape
                .fill(palette.primary.opacity(status == .active ? 0.11 * pulse : 0.05))

            if status == .active {
                shape
                    .stroke(palette.primary.opacity(0.45 * pulse), lineWidth: 8)
                    .blur(radius: 10)
            }

            if status == .upcoming {
                shape
                    .stroke(
                        palette.secondary.opacity(0.7),
                        style: StrokeStyle(lineWidth: 1.6, lineCap: .round, dash: [6, 5])
                    )
            } else {
                shape
                    .stroke(
                        LinearGradient(
                            colors: [palette.highlight, palette.secondary, palette.primary],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        ),
                        lineWidth: status == .active ? 2.2 : 1.5
                    )
            }
        }
        .opacity(baseOpacity)
    }
}

// MARK: - Organic Hand-Drawn Ring Annotation

private struct OrganicRingShape: Shape {
    let points: [CGPoint]

    func path(in rect: CGRect) -> Path {
        guard points.count >= 2 else { return Path() }
        var path = Path()
        path.move(to: points[0])

        for idx in 1..<points.count {
            let prev = points[idx - 1]
            let current = points[idx]
            let mid = CGPoint(x: (prev.x + current.x) * 0.5, y: (prev.y + current.y) * 0.5)
            path.addQuadCurve(to: mid, control: prev)
        }
        if let last = points.last {
            path.addLine(to: last)
        }
        return path
    }
}

private struct OrganicRingAnnotationView: View {
    let rect: CGRect
    let stepSeed: Int
    let status: AnnotationStepStatus
    let accent: AnnotationColorToken
    let revealDelayMs: Int
    let reduceMotion: Bool

    @State private var drawProgress: CGFloat = 0

    var body: some View {
        let palette = paletteFor(accent: accent, status: status)
        let ring = AnnotationGeometry.organicRing(around: rect, seed: stepSeed)
        let shape = OrganicRingShape(points: ring.points)

        ZStack {
            if status == .active && !reduceMotion {
                TimelineView(.animation(minimumInterval: 1.0 / 60.0)) { timeline in
                    let t = timeline.date.timeIntervalSinceReferenceDate
                    let glow = 0.72 + 0.28 * (0.5 + 0.5 * sin(t * 3.1))
                    ringStrokes(shape: shape, palette: palette, glow: glow)
                }
            } else {
                ringStrokes(shape: shape, palette: palette, glow: 1.0)
            }

            if status == .completed {
                Image(systemName: "checkmark.circle.fill")
                    .font(.system(size: 15, weight: .bold))
                    .foregroundStyle(BipInk.ok)
                    .background(Circle().fill(.black.opacity(0.85)).padding(-1))
                    .position(x: ring.boundingRect.maxX - 4, y: ring.boundingRect.minY + 4)
            }
        }
        .onAppear {
            if reduceMotion {
                drawProgress = 1
            } else {
                drawProgress = 0
                let delay = Double(revealDelayMs) / 1000.0
                withAnimation(.timingCurve(0.23, 1.0, 0.32, 1.0, duration: 0.44).delay(delay)) {
                    drawProgress = 1
                }
            }
        }
        .onChange(of: status) { _, _ in
            if reduceMotion {
                drawProgress = 1
            } else if status == .active {
                drawProgress = 0
                withAnimation(.timingCurve(0.23, 1.0, 0.32, 1.0, duration: 0.42)) {
                    drawProgress = 1
                }
            } else {
                drawProgress = 1
            }
        }
    }

    @ViewBuilder
    private func ringStrokes(shape: OrganicRingShape, palette: BeamPalette, glow: Double) -> some View {
        let opacity: Double = switch status {
        case .active: 1.0
        case .completed: 0.58
        case .upcoming: 0.32
        }

        ZStack {
            // Soft outer glow halo
            shape
                .trim(from: 0, to: drawProgress)
                .stroke(
                    palette.primary.opacity(0.55 * glow),
                    style: StrokeStyle(lineWidth: status == .active ? 9 : 5, lineCap: .round, lineJoin: .round)
                )
                .blur(radius: status == .active ? 8 : 5)

            // Crisp luminous pen stroke
            shape
                .trim(from: 0, to: drawProgress)
                .stroke(
                    LinearGradient(
                        colors: [palette.highlight, palette.secondary, palette.primary],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    ),
                    style: StrokeStyle(lineWidth: status == .active ? 2.8 : 2.0, lineCap: .round, lineJoin: .round)
                )
        }
        .opacity(opacity)
    }
}

// MARK: - Curved Bezier Arrow Annotation

private struct CurvedBezierShaftShape: Shape {
    let geometry: CurvedArrowGeometry

    func path(in rect: CGRect) -> Path {
        var path = Path()
        path.move(to: geometry.start)
        path.addQuadCurve(to: geometry.end, control: geometry.control)
        return path
    }
}

private struct CurvedArrowHeadShape: Shape {
    let geometry: CurvedArrowGeometry

    func path(in rect: CGRect) -> Path {
        var path = Path()
        path.move(to: geometry.leftWing)
        path.addLine(to: geometry.end)
        path.addLine(to: geometry.rightWing)
        return path
    }
}

private struct CurvedArrowAnnotationView: View {
    let geometry: CurvedArrowGeometry
    let status: AnnotationStepStatus
    let accent: AnnotationColorToken
    let revealDelayMs: Int
    let isVoiceSpeaking: Bool
    var isPreviouslyRevealedBeat: Bool = false
    let reduceMotion: Bool

    @State private var drawProgress: CGFloat = 0

    var body: some View {
        let palette = paletteFor(accent: accent, status: status)
        let shaft = CurvedBezierShaftShape(geometry: geometry)
        let head = CurvedArrowHeadShape(geometry: geometry)
        let opacity: Double = switch status {
        case .active: 1.0
        case .completed: 0.48
        case .upcoming: isPreviouslyRevealedBeat ? 0.62 : 0.34
        }
        let headVisible = drawProgress > 0.78

        ZStack {
            if status == .active {
                shaft
                    .trim(from: 0, to: drawProgress)
                    .stroke(
                        palette.primary.opacity(0.56),
                        style: StrokeStyle(lineWidth: 8.5, lineCap: .round, lineJoin: .round)
                    )
                    .blur(radius: 7.5)
            }

            shaft
                .trim(from: 0, to: drawProgress)
                .stroke(
                    LinearGradient(
                        colors: [palette.primary, palette.secondary, palette.highlight],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    ),
                    style: StrokeStyle(
                        lineWidth: status == .active ? 2.9 : (isPreviouslyRevealedBeat ? 2.1 : 1.8),
                        lineCap: .round,
                        lineJoin: .round,
                        dash: (status == .upcoming && !isPreviouslyRevealedBeat) ? [6, 5] : []
                    )
                )

            // Animated travelling luminous pulse gliding down the active Bezier arrow toward the target.
            if status == .active && !reduceMotion && drawProgress > 0.85 {
                TimelineView(.animation(minimumInterval: 1.0 / 60.0)) { timeline in
                    let speed = isVoiceSpeaking ? 1.15 : 0.80
                    let phase = (timeline.date.timeIntervalSinceReferenceDate * speed)
                        .truncatingRemainder(dividingBy: 1.0)
                    let headT = min(1.0, CGFloat(phase))
                    let tailT = max(0.0, headT - 0.24)
                    shaft
                        .trim(from: tailT, to: headT)
                        .stroke(
                            palette.highlight.opacity(0.95),
                            style: StrokeStyle(lineWidth: 3.4, lineCap: .round)
                        )
                        .shadow(color: palette.secondary.opacity(0.9), radius: 5)
                }
            }

            head
                .stroke(
                    palette.highlight,
                    style: StrokeStyle(
                        lineWidth: status == .active ? 2.9 : 1.8,
                        lineCap: .round,
                        lineJoin: .round
                    )
                )
                .shadow(color: palette.primary.opacity(0.82), radius: status == .active ? 6 : 2)
                .opacity(headVisible ? 1 : 0)
        }
        .opacity(opacity)
        .onAppear {
            if reduceMotion {
                drawProgress = 1
            } else {
                drawProgress = 0
                let delay = Double(revealDelayMs) / 1000.0
                withAnimation(.timingCurve(0.23, 1.0, 0.32, 1.0, duration: 0.38).delay(delay)) {
                    drawProgress = 1
                }
            }
        }
        .onChange(of: status) { _, _ in
            if reduceMotion {
                drawProgress = 1
            } else if status == .active {
                drawProgress = 0
                withAnimation(.timingCurve(0.23, 1.0, 0.32, 1.0, duration: 0.38)) {
                    drawProgress = 1
                }
            } else {
                drawProgress = 1
            }
        }
    }
}

// MARK: - Auto-Positioned Numbered Step Badge

private struct StepBadgeAnnotationView: View {
    let stepNumber: Int?
    let label: String
    let status: AnnotationStepStatus
    let accent: AnnotationColorToken
    let frame: CGRect
    let revealDelayMs: Int
    let reduceMotion: Bool

    @State private var appeared = false

    var body: some View {
        let palette = paletteFor(accent: accent, status: status)
        let displayLabel = stripLeadingStepNumber(label, step: stepNumber)
        let opacity: Double = switch status {
        case .active: 1.0
        case .completed: 0.68
        case .upcoming: 0.56
        }

        HStack(spacing: 7) {
            ZStack {
                Circle()
                    .fill(
                        status == .completed
                            ? BipInk.ok
                            : (status == .active ? palette.primary : Color.white.opacity(0.18))
                    )
                    .frame(width: 20, height: 20)

                if status == .completed {
                    Image(systemName: "checkmark")
                        .font(.system(size: 10, weight: .bold))
                        .foregroundStyle(BipInk.ink0)
                } else if let stepNumber {
                    Text("\(stepNumber)")
                        .font(.system(size: 11, weight: .bold, design: .rounded))
                        .monospacedDigit()
                        // Dark ink on the warm light (white on peach was unreadable).
                        .foregroundStyle(status == .active ? BipInk.ink0 : .white)
                }
            }

            if !displayLabel.isEmpty {
                Text(displayLabel)
                    .font(.system(size: 12, weight: .semibold, design: .rounded))
                    .foregroundStyle(.white.opacity(status == .completed ? 0.62 : (status == .active ? 0.96 : 0.7)))
                    .strikethrough(status == .completed, color: .white.opacity(0.45))
                    .lineLimit(1)
            }
        }
        .padding(.leading, 5)
        .padding(.trailing, 11)
        .padding(.vertical, 5)
        .frame(maxWidth: frame.width, minHeight: frame.height)
        .background(
            Capsule(style: .continuous)
                // Opaque ink: a see-through pill let the text behind it bleed into the label.
                .fill(BipInk.ink1)
                .overlay(
                    Capsule(style: .continuous)
                        .strokeBorder(
                            status == .active ? palette.secondary.opacity(0.85) : Color.white.opacity(0.22),
                            lineWidth: status == .active ? 1.3 : 0.9
                        )
                )
        )
        .shadow(
            color: status == .active ? palette.primary.opacity(0.42) : .black.opacity(0.3),
            radius: status == .active ? 12 : 6,
            y: 3
        )
        .scaleEffect(appeared || reduceMotion ? (status == .active ? 1.02 : 0.97) : 0.93)
        .opacity(appeared || reduceMotion ? max(opacity, 0.92) : 0)
        .blur(radius: appeared || reduceMotion ? 0 : 3)
        .position(x: frame.midX, y: frame.midY)
        .onAppear {
            if reduceMotion {
                appeared = true
            } else {
                let delay = Double(revealDelayMs) / 1000.0
                withAnimation(PlovMotion.glassSettle.delay(delay)) {
                    appeared = true
                }
            }
        }
    }
}

// MARK: - Helpers

private func paletteFor(accent: AnnotationColorToken, status: AnnotationStepStatus) -> BeamPalette {
    if status == .completed {
        return BeamPalette.forMode(.done)
    }
    switch accent {
    case .ocean: return BeamPalette.forMode(.active)
    case .amber: return BeamPalette.forMode(.base)
    case .crimson: return BeamPalette.forMode(.alert)
    case .emerald: return BeamPalette.forMode(.done)
    }
}

private func stripLeadingStepNumber(_ label: String, step: Int?) -> String {
    let trimmed = label.trimmingCharacters(in: .whitespacesAndNewlines)
    guard let step else { return trimmed }
    let prefix = "\(step)."
    if trimmed.hasPrefix(prefix) {
        return String(trimmed.dropFirst(prefix.count)).trimmingCharacters(in: .whitespaces)
    }
    return trimmed
}
