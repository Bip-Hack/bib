import PlovCore
import SwiftUI

/// Click-through animated vector overlay layer for Plov's offline Screen Drawing & Teach Mode.
/// Renders spotlights, organic hand-drawn rings, curved Bezier arrows, and auto-positioned
/// numbered step badges anchored strictly to real macOS AX rects.
struct TeachOverlayLayerView: View {
    let annotations: [OverlayAnnotation]
    let screenFrame: CGRect
    let primaryScreenHeight: CGFloat
    let topSafeInset: CGFloat
    let isPrimaryScreen: Bool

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
                SpotlightAnnotationView(
                    rect: item.localRect,
                    status: item.annotation.status,
                    accent: item.annotation.color,
                    reduceMotion: reduceMotion
                )
            }

            ForEach(rings) { item in
                OrganicRingAnnotationView(
                    rect: item.localRect,
                    stepSeed: item.annotation.step ?? 1,
                    status: item.annotation.status,
                    accent: item.annotation.color,
                    reduceMotion: reduceMotion
                )
            }

            ForEach(arrows) { item in
                let geometry = AnnotationGeometry.curvedArrow(
                    fromRect: item.localFromRect,
                    to: item.localRect,
                    defaultOrigin: isPrimaryScreen ? plovikAnchor : nil,
                    screenSize: screenFrame.size,
                    topSafeInset: topSafeInset
                )
                CurvedArrowAnnotationView(
                    geometry: geometry,
                    status: item.annotation.status,
                    accent: item.annotation.color,
                    reduceMotion: reduceMotion
                )
            }

            ForEach(badges) { placed in
                StepBadgeAnnotationView(
                    stepNumber: placed.item.annotation.step,
                    label: placed.item.annotation.label ?? "",
                    status: placed.item.annotation.status,
                    accent: placed.item.annotation.color,
                    frame: placed.placement.frame,
                    reduceMotion: reduceMotion
                )
            }
        }
        .frame(width: screenFrame.width, height: screenFrame.height)
        .allowsHitTesting(false)
    }

    private struct MappedAnnotation: Identifiable {
        let annotation: OverlayAnnotation
        let localRect: CGRect
        let localFromRect: CGRect?

        var id: String { "\(annotation.id)-\(annotation.status.rawValue)" }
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
struct TeachProgressBannerView: View {
    let session: TeachSessionState

    var body: some View {
        let accent = session.isCompleted
            ? BeamPalette.forMode(.done)
            : BeamPalette.forMode(.active)

        HStack(spacing: 10) {
            Image(systemName: session.isCompleted ? "checkmark.circle.fill" : "pencil.and.outline")
                .font(.system(size: 12, weight: .bold))
                .foregroundStyle(accent.highlight)

            if session.isCompleted {
                Text("Guide Complete · \(session.goal)")
                    .font(.system(size: 12, weight: .semibold, design: .rounded))
                    .foregroundStyle(.white)
                    .lineLimit(1)
            } else if let current = session.currentStep {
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
                ForEach(session.steps) { step in
                    Circle()
                        .fill(dotColor(for: step.status))
                        .frame(width: step.status == .active ? 7 : 5.5, height: step.status == .active ? 7 : 5.5)
                }
            }

            Text("· Esc to clear")
                .font(.system(size: 10.5, weight: .medium, design: .rounded))
                .foregroundStyle(.white.opacity(0.62))
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 7)
        .background(
            Capsule(style: .continuous)
                .fill(.black.opacity(0.78))
                .overlay(
                    Capsule(style: .continuous)
                        .strokeBorder(accent.secondary.opacity(0.65), lineWidth: 1)
                )
        )
        .shadow(color: accent.primary.opacity(0.35), radius: 14, y: 4)
        .allowsHitTesting(false)
    }

    private func dotColor(for status: AnnotationStepStatus) -> Color {
        switch status {
        case .completed: Color(red: 0.19, green: 0.82, blue: 0.35)
        case .active: Color(red: 0.45, green: 0.84, blue: 1.0)
        case .upcoming: .white.opacity(0.28)
        }
    }
}

// MARK: - Spotlight Annotation

private struct SpotlightAnnotationView: View {
    let rect: CGRect
    let status: AnnotationStepStatus
    let accent: AnnotationColorToken
    let reduceMotion: Bool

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
        .position(x: expanded.midX, y: expanded.midY)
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
                    .foregroundStyle(Color(red: 0.19, green: 0.82, blue: 0.35))
                    .background(Circle().fill(.black.opacity(0.85)).padding(-1))
                    .position(x: ring.boundingRect.maxX - 4, y: ring.boundingRect.minY + 4)
            }
        }
        .onAppear {
            if reduceMotion {
                drawProgress = 1
            } else {
                drawProgress = 0
                withAnimation(.easeOut(duration: 0.52)) {
                    drawProgress = 1
                }
            }
        }
        .onChange(of: status) { _, _ in
            if reduceMotion {
                drawProgress = 1
            } else if status == .active {
                drawProgress = 0
                withAnimation(.easeOut(duration: 0.48)) {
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
    let reduceMotion: Bool

    @State private var drawProgress: CGFloat = 0

    var body: some View {
        let palette = paletteFor(accent: accent, status: status)
        let shaft = CurvedBezierShaftShape(geometry: geometry)
        let head = CurvedArrowHeadShape(geometry: geometry)
        let opacity: Double = switch status {
        case .active: 1.0
        case .completed: 0.42
        case .upcoming: 0.34
        }
        let headVisible = drawProgress > 0.82

        ZStack {
            if status == .active {
                shaft
                    .trim(from: 0, to: drawProgress)
                    .stroke(
                        palette.primary.opacity(0.55),
                        style: StrokeStyle(lineWidth: 8, lineCap: .round, lineJoin: .round)
                    )
                    .blur(radius: 7)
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
                        lineWidth: status == .active ? 2.8 : 1.8,
                        lineCap: .round,
                        lineJoin: .round,
                        dash: status == .upcoming ? [6, 5] : []
                    )
                )

            head
                .stroke(
                    palette.highlight,
                    style: StrokeStyle(
                        lineWidth: status == .active ? 2.8 : 1.8,
                        lineCap: .round,
                        lineJoin: .round
                    )
                )
                .shadow(color: palette.primary.opacity(0.8), radius: status == .active ? 6 : 2)
                .opacity(headVisible ? 1 : 0)
        }
        .opacity(opacity)
        .onAppear {
            if reduceMotion {
                drawProgress = 1
            } else {
                drawProgress = 0
                withAnimation(.easeOut(duration: 0.46)) {
                    drawProgress = 1
                }
            }
        }
        .onChange(of: status) { _, _ in
            if reduceMotion {
                drawProgress = 1
            } else if status == .active {
                drawProgress = 0
                withAnimation(.easeOut(duration: 0.44)) {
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
                            ? Color(red: 0.19, green: 0.82, blue: 0.35)
                            : (status == .active ? palette.primary : Color.white.opacity(0.18))
                    )
                    .frame(width: 20, height: 20)

                if status == .completed {
                    Image(systemName: "checkmark")
                        .font(.system(size: 10, weight: .bold))
                        .foregroundStyle(.white)
                } else if let stepNumber {
                    Text("\(stepNumber)")
                        .font(.system(size: 11, weight: .bold, design: .rounded))
                        .monospacedDigit()
                        .foregroundStyle(.white)
                }
            }

            if !displayLabel.isEmpty {
                Text(displayLabel)
                    .font(.system(size: 12, weight: .semibold, design: .rounded))
                    .foregroundStyle(.white.opacity(status == .completed ? 0.78 : 0.96))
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
                .fill(.black.opacity(status == .active ? 0.84 : 0.68))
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
        .scaleEffect(appeared || reduceMotion ? (status == .active ? 1.02 : 0.96) : 0.88)
        .opacity(appeared || reduceMotion ? opacity : 0)
        .position(x: frame.midX, y: frame.midY)
        .onAppear {
            if reduceMotion {
                appeared = true
            } else {
                withAnimation(.spring(response: 0.30, dampingFraction: 0.80)) {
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
