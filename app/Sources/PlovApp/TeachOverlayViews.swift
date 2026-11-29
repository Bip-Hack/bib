import PlovCore
import SwiftUI

/// Click-through animated vector overlay layer for Bib's offline Screen Drawing & Teach Mode.
/// Renders progressive, voice-synced spotlights, organic hand-drawn rings, flowing curved Bezier
/// arrows, and auto-positioned numbered step badges anchored strictly to real macOS AX rects.
///
/// Legibility: every coloured stroke sits on a thin dark casing, and a soft dim with a cut-out
/// frames the active step, so the drawings read on white documents as well as dark apps.
/// GPU: glows are filter-free stacked strokes; only opacity breathes, and the one per-frame
/// `TimelineView` left is the small comet on the active arrow.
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
        let activeFocus = (spotlights + rings).first { displayStatusFor($0.annotation) == .active }
        let activeFocusRect = activeFocus?.localRect

        ZStack(alignment: .topLeading) {
            TeachSpotlightScrimView(
                holeRect: activeFocusRect?.insetBy(dx: -9, dy: -9),
                screenSize: screenFrame.size,
                reduceMotion: reduceMotion
            )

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
                    screenSize: screenFrame.size,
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

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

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
                        .contentTransition(.numericText())

                    Text(current.title)
                        .font(.system(size: 12, weight: .semibold, design: .rounded))
                        .foregroundStyle(.white)
                        .lineLimit(1)
                        .contentTransition(.opacity)
                }

                HStack(spacing: 4) {
                    ForEach(Array(session.steps.enumerated()), id: \.element.id) { idx, step in
                        let isRevealed = !session.isProgressiveReveal || idx < session.revealedBeatCount
                        let isSpokenBeat = idx == session.currentNarrationBeat && !session.isCompleted
                        Capsule(style: .continuous)
                            .fill(dotColor(for: step.status, isRevealed: isRevealed, isSpokenBeat: isSpokenBeat))
                            .frame(
                                // The spoken beat stretches into a short pill so the eye finds it.
                                width: isSpokenBeat ? 14 : ((step.status == .active) ? 7.5 : 5.5),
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
                    .contentTransition(.opacity)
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
        .animation(reduceMotion ? PlovMotion.reducedFade : PlovMotion.targetSnap, value: session.currentNarrationBeat)
        .animation(reduceMotion ? PlovMotion.reducedFade : PlovMotion.glassSettle, value: session.narrationSentence)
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

// MARK: - Shared drawing primitives

/// Motion for Teach drawings. Draw-on strokes use a strong ease-out so the pen starts fast and
/// settles onto the target; entrances reuse the app's critically damped springs.
private enum TeachMotion {
    static let arrowDrawOnSeconds: Double = 0.46
    static let arrowDrawOn: Animation = .timingCurve(0.23, 1.0, 0.32, 1.0, duration: arrowDrawOnSeconds)
    static let ringDrawOn: Animation = .timingCurve(0.23, 1.0, 0.32, 1.0, duration: 0.48)
    static let breathe: Animation = .easeInOut(duration: 1.5).repeatForever(autoreverses: true)

    /// Transaction for resetting a draw-on to zero without animating backwards.
    static var instant: Transaction {
        var transaction = Transaction()
        transaction.disablesAnimations = true
        return transaction
    }
    /// Thin dark casing under every coloured stroke: invisible on dark apps, a crisp edge on white.
    static let casing = Color.black.opacity(0.32)
    static let casingExtraWidth: CGFloat = 2.2
}

/// Filter-free glow: four widening, fading strokes of the same path. Close to a blur halo,
/// but plain vector strokes, so breathing it costs no per-frame blur pass on the GPU that
/// `llama-server` shares.
private struct SoftGlowStroke<S: Shape>: View {
    let shape: S
    let color: Color
    let width: CGFloat

    var body: some View {
        ZStack {
            shape.stroke(color.opacity(0.07), style: Self.style(width))
            shape.stroke(color.opacity(0.10), style: Self.style(width * 0.7))
            shape.stroke(color.opacity(0.14), style: Self.style(width * 0.45))
            shape.stroke(color.opacity(0.20), style: Self.style(width * 0.22))
        }
    }

    private static func style(_ lineWidth: CGFloat) -> StrokeStyle {
        StrokeStyle(lineWidth: lineWidth, lineCap: .round, lineJoin: .round)
    }
}

/// Slow breathing for the active step's halo. Only opacity animates, through SwiftUI's
/// animation system, so the body is not re-evaluated every frame the way a 60fps
/// `TimelineView` is. Holds still under Reduce Motion.
private struct BreathingGlow<Content: View>: View {
    let reduceMotion: Bool
    let content: Content

    @State private var breathing = false

    init(reduceMotion: Bool, @ViewBuilder content: () -> Content) {
        self.reduceMotion = reduceMotion
        self.content = content()
    }

    var body: some View {
        content
            .opacity(reduceMotion ? 0.85 : (breathing ? 1.0 : 0.45))
            .onAppear {
                guard !reduceMotion else { return }
                withAnimation(TeachMotion.breathe) {
                    breathing = true
                }
            }
    }
}

// MARK: - Spotlight Scrim

/// Full-screen rectangle with a rounded cut-out. The hole is animatable, so it glides from
/// step to step instead of jumping.
private struct SpotlightScrimShape: Shape {
    var hole: CGRect
    let cornerRadius: CGFloat

    var animatableData: CGRect.AnimatableData {
        get { hole.animatableData }
        set { hole.animatableData = newValue }
    }

    func path(in rect: CGRect) -> Path {
        var path = Path(rect)
        if hole.width > 1 && hole.height > 1 {
            path.addRoundedRect(
                in: hole,
                cornerSize: CGSize(width: cornerRadius, height: cornerRadius),
                style: .continuous
            )
        }
        return path
    }
}

/// Soft coach-mark dim around the active step. It gives the glowing strokes contrast on light
/// windows and barely registers on dark ones. One static vector fill with no blur filter,
/// so it costs nothing per frame once settled.
private struct TeachSpotlightScrimView: View {
    let holeRect: CGRect?
    let screenSize: CGSize
    let reduceMotion: Bool

    /// Last hole shown, kept so the dim fades out around it instead of snapping shut.
    @State private var lastHole: CGRect = .zero

    var body: some View {
        let hole = holeRect ?? lastHole

        SpotlightScrimShape(hole: hole, cornerRadius: 14)
            .fill(Color.black.opacity(0.18), style: FillStyle(eoFill: true))
            // Under Reduce Motion the hole moves without gliding; only the dim fades.
            .animation(reduceMotion ? nil : PlovMotion.glassSettle, value: hole)
            .opacity(holeRect == nil ? 0 : 1)
            .animation(reduceMotion ? PlovMotion.reducedFade : PlovMotion.glassSettle, value: holeRect == nil)
            .frame(width: screenSize.width, height: screenSize.height)
            .allowsHitTesting(false)
            .onAppear {
                if let holeRect { lastHole = holeRect }
            }
            .onChange(of: holeRect) { _, newValue in
                if let newValue { lastHole = newValue }
            }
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
        let expanded = rect.insetBy(dx: -6, dy: -6)
        let shape = RoundedRectangle(cornerRadius: 11, style: .continuous)
        let isActive = status == .active
        let opacity: Double = switch status {
        case .active: 1.0
        case .completed: 0.5
        case .upcoming: 0.4
        }

        ZStack {
            shape
                .fill(palette.primary.opacity(isActive ? 0.08 : 0.04))

            if isActive {
                BreathingGlow(reduceMotion: reduceMotion) {
                    SoftGlowStroke(shape: shape, color: palette.secondary, width: 14)
                }
            }

            if status == .upcoming {
                let dashed = StrokeStyle(lineWidth: 1.6, lineCap: .round, dash: [6, 5])
                shape.stroke(TeachMotion.casing, style: StrokeStyle(lineWidth: 1.6 + TeachMotion.casingExtraWidth, lineCap: .round, dash: [6, 5]))
                shape.stroke(palette.secondary.opacity(0.75), style: dashed)
            } else {
                let lineWidth: CGFloat = isActive ? 2.0 : 1.4
                shape.stroke(TeachMotion.casing, lineWidth: lineWidth + TeachMotion.casingExtraWidth)
                shape.stroke(
                    LinearGradient(
                        colors: [palette.highlight, palette.secondary, palette.primary],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    ),
                    lineWidth: lineWidth
                )
            }
        }
        .opacity(opacity)
        .frame(width: expanded.width, height: expanded.height)
        .scaleEffect(revealed || reduceMotion ? 1.0 : 0.96)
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
        let drawn = OrganicRingShape(points: ring.points).trim(from: 0, to: drawProgress)
        let isActive = status == .active
        let lineWidth: CGFloat = isActive ? 2.8 : 2.0
        let penStyle = StrokeStyle(lineWidth: lineWidth, lineCap: .round, lineJoin: .round)
        let casingStyle = StrokeStyle(lineWidth: lineWidth + TeachMotion.casingExtraWidth, lineCap: .round, lineJoin: .round)
        let opacity: Double = switch status {
        case .active: 1.0
        case .completed: 0.6
        case .upcoming: 0.34
        }

        ZStack {
            if isActive {
                BreathingGlow(reduceMotion: reduceMotion) {
                    SoftGlowStroke(shape: drawn, color: palette.secondary, width: 16)
                }
            }

            drawn.stroke(TeachMotion.casing, style: casingStyle)

            // Crisp luminous pen stroke
            drawn.stroke(
                LinearGradient(
                    colors: [palette.highlight, palette.secondary, palette.primary],
                    startPoint: .topLeading,
                    endPoint: .bottomTrailing
                ),
                style: penStyle
            )

            if status == .completed {
                Image(systemName: "checkmark.circle.fill")
                    .font(.system(size: 15, weight: .bold))
                    .foregroundStyle(BipInk.ok)
                    .background(Circle().fill(.black.opacity(0.85)).padding(-1))
                    .position(x: ring.boundingRect.maxX - 4, y: ring.boundingRect.minY + 4)
                    .transition(
                        reduceMotion ? .opacity : .scale(scale: 0.6).combined(with: .opacity)
                    )
            }
        }
        .opacity(opacity)
        .onAppear {
            drawOn(after: Double(revealDelayMs) / 1000.0)
        }
        .onChange(of: status) { _, newStatus in
            if newStatus == .active {
                drawOn(after: 0)
            } else {
                drawProgress = 1
            }
        }
    }

    private func drawOn(after delay: Double) {
        guard !reduceMotion else {
            drawProgress = 1
            return
        }
        // Reset first, animate on the next main-actor turn: set in one update, SwiftUI folds
        // 1 -> 0 -> 1 into no change and the re-draw on a newly active step never shows.
        withTransaction(TeachMotion.instant) {
            drawProgress = 0
        }
        Task { @MainActor in
            withAnimation(TeachMotion.ringDrawOn.delay(delay)) {
                drawProgress = 1
            }
        }
    }
}

// MARK: - Curved Bezier Arrow Annotation

/// The shaft drawn up to `progress`. Uses the exact sub-curve (de Casteljau split), so the
/// growing stroke keeps the final curve's shape.
private struct ArrowShaftShape: Shape {
    let geometry: CurvedArrowGeometry
    var progress: CGFloat

    var animatableData: CGFloat {
        get { progress }
        set { progress = newValue }
    }

    func path(in rect: CGRect) -> Path {
        var path = Path()
        guard progress > 0.001 else { return path }
        path.move(to: geometry.start)
        path.addQuadCurve(
            to: geometry.samplePoint(at: progress),
            control: geometry.partialControlPoint(upTo: progress)
        )
        return path
    }
}

/// The arrowhead riding the drawing tip, turned along the curve. It grows in over the first
/// fifth of the stroke so it never shows up as a lone chevron at the target before the shaft.
private struct ArrowHeadShape: Shape {
    let geometry: CurvedArrowGeometry
    var progress: CGFloat

    var animatableData: CGFloat {
        get { progress }
        set { progress = newValue }
    }

    func path(in rect: CGRect) -> Path {
        var path = Path()
        let scale = min(1, progress / 0.2)
        guard scale > 0.01 else { return path }
        let wings = geometry.headWings(at: progress, scale: scale)
        path.move(to: wings.left)
        path.addLine(to: geometry.samplePoint(at: progress))
        path.addLine(to: wings.right)
        return path
    }
}

private struct CurvedArrowAnnotationView: View {
    let geometry: CurvedArrowGeometry
    let screenSize: CGSize
    let status: AnnotationStepStatus
    let accent: AnnotationColorToken
    let revealDelayMs: Int
    let isVoiceSpeaking: Bool
    var isPreviouslyRevealedBeat: Bool = false
    let reduceMotion: Bool

    @State private var drawProgress: CGFloat = 0
    /// True once the draw-on has landed; gates the travelling comet.
    @State private var isDrawn = false
    /// Bumped on every draw-on so a stale finish cannot start the comet early.
    @State private var drawToken = 0

    var body: some View {
        let palette = paletteFor(accent: accent, status: status)
        let isActive = status == .active
        let isDashed = status == .upcoming && !isPreviouslyRevealedBeat
        let lineWidth: CGFloat = isActive ? 2.8 : (isPreviouslyRevealedBeat ? 2.1 : 1.8)
        let dash: [CGFloat] = isDashed ? [6, 5] : []
        let shaft = ArrowShaftShape(geometry: geometry, progress: drawProgress)
        let head = ArrowHeadShape(geometry: geometry, progress: drawProgress)
        let shaftStyle = StrokeStyle(lineWidth: lineWidth, lineCap: .round, lineJoin: .round, dash: dash)
        let shaftCasing = StrokeStyle(lineWidth: lineWidth + TeachMotion.casingExtraWidth, lineCap: .round, lineJoin: .round, dash: dash)
        let headStyle = StrokeStyle(lineWidth: lineWidth, lineCap: .round, lineJoin: .round)
        let headCasing = StrokeStyle(lineWidth: lineWidth + TeachMotion.casingExtraWidth, lineCap: .round, lineJoin: .round)
        // Brightens toward the target, so the arrow reads as flowing into the control.
        let flow = LinearGradient(
            colors: [palette.primary.opacity(0.75), palette.secondary, palette.highlight],
            startPoint: unitPoint(geometry.start),
            endPoint: unitPoint(geometry.end)
        )
        let opacity: Double = switch status {
        case .active: 1.0
        case .completed: 0.48
        case .upcoming: isPreviouslyRevealedBeat ? 0.62 : 0.34
        }

        ZStack {
            if isActive {
                SoftGlowStroke(shape: shaft, color: palette.secondary, width: 12)
            }

            shaft.stroke(TeachMotion.casing, style: shaftCasing)
            head.stroke(TeachMotion.casing, style: headCasing)
            shaft.stroke(flow, style: shaftStyle)
            head.stroke(palette.highlight, style: headStyle)

            if isActive && isDrawn && !reduceMotion {
                ArrowCometView(
                    geometry: geometry,
                    core: palette.highlight,
                    glow: palette.secondary,
                    cycleSeconds: isVoiceSpeaking ? 1.6 : 2.4
                )
                .transition(.opacity)
            }
        }
        .opacity(opacity)
        .onAppear {
            drawOn(after: Double(revealDelayMs) / 1000.0)
        }
        .onChange(of: status) { _, newStatus in
            if newStatus == .active {
                drawOn(after: 0)
            } else {
                isDrawn = false
                drawProgress = 1
            }
        }
    }

    private func drawOn(after delay: Double) {
        guard !reduceMotion else {
            drawProgress = 1
            isDrawn = true
            return
        }
        // Reset first, animate on the next main-actor turn (see OrganicRingAnnotationView.drawOn).
        drawToken &+= 1
        let token = drawToken
        withTransaction(TeachMotion.instant) {
            isDrawn = false
            drawProgress = 0
        }
        Task { @MainActor in
            withAnimation(TeachMotion.arrowDrawOn.delay(delay)) {
                drawProgress = 1
            }
            try? await Task.sleep(for: .seconds(delay + TeachMotion.arrowDrawOnSeconds))
            // A newer draw-on owns the comet now.
            guard token == drawToken else { return }
            withAnimation(PlovMotion.reducedFade) {
                isDrawn = true
            }
        }
    }

    private func unitPoint(_ point: CGPoint) -> UnitPoint {
        UnitPoint(
            x: min(max(0, point.x / max(1, screenSize.width)), 1),
            y: min(max(0, point.y / max(1, screenSize.height)), 1)
        )
    }
}

/// A short bright dash that glides down the active arrow toward the target, then rests.
/// Only this small stroke redraws per frame; there is no blur or shadow filter on it.
private struct ArrowCometView: View {
    let geometry: CurvedArrowGeometry
    let core: Color
    let glow: Color
    let cycleSeconds: Double

    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 60.0)) { timeline in
            let phase = (timeline.date.timeIntervalSinceReferenceDate / cycleSeconds)
                .truncatingRemainder(dividingBy: 1.0)
            // Glide over the first 60% of the cycle with ease-in-out, then rest.
            let travel = min(1.0, phase / 0.6)
            let eased = travel * travel * (3.0 - 2.0 * travel)
            let fade = phase < 0.6 ? sin(Double.pi * travel) : 0.0
            let headT = CGFloat(eased)
            let tailT = max(0, headT - 0.2)
            let path = ArrowShaftShape(geometry: geometry, progress: 1)

            ZStack {
                path.trim(from: tailT, to: headT)
                    .stroke(glow.opacity(0.32 * fade), style: StrokeStyle(lineWidth: 7, lineCap: .round))
                path.trim(from: tailT, to: headT)
                    .stroke(core.opacity(0.95 * fade), style: StrokeStyle(lineWidth: 2.6, lineCap: .round))
            }
        }
        .allowsHitTesting(false)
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
        let isActive = status == .active
        let opacity: Double = switch status {
        case .active: 1.0
        case .completed: 0.72
        case .upcoming: 0.6
        }
        let numberFill: Color = switch status {
        case .completed: BipInk.ok
        case .active: palette.primary
        case .upcoming: Color.white.opacity(0.14)
        }

        HStack(spacing: 7) {
            ZStack {
                Circle()
                    .fill(numberFill)
                    .overlay(
                        Circle().strokeBorder(Color.white.opacity(status == .upcoming ? 0.28 : 0.18), lineWidth: 1)
                    )
                    .frame(width: 20, height: 20)

                if status == .completed {
                    Image(systemName: "checkmark")
                        .font(.system(size: 10, weight: .heavy))
                        .foregroundStyle(BipInk.ink0)
                        .transition(reduceMotion ? .opacity : .scale(scale: 0.5).combined(with: .opacity))
                } else if let stepNumber {
                    Text("\(stepNumber)")
                        .font(.system(size: 11, weight: .bold, design: .rounded))
                        .monospacedDigit()
                        // Dark ink on the warm light (white on peach was unreadable).
                        .foregroundStyle(status == .active ? BipInk.ink0 : .white)
                        .transition(.opacity)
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
                            isActive
                                ? AnyShapeStyle(palette.secondary.opacity(0.85))
                                : AnyShapeStyle(PlovGlass.specularStroke(opacity: 0.8)),
                            lineWidth: isActive ? 1.2 : 1
                        )
                )
        )
        .shadow(color: .black.opacity(0.35), radius: 8, y: 3)
        .shadow(color: isActive ? palette.primary.opacity(0.38) : .clear, radius: 12, y: 2)
        // Rest at exactly 1.0 so the label text stays pixel-crisp; scale only during entrance.
        .scaleEffect(appeared || reduceMotion ? 1.0 : 0.92)
        .offset(y: appeared || reduceMotion ? 0 : 4)
        // Nearly opaque at every status so text behind the pill cannot bleed into the label.
        .opacity(appeared || reduceMotion ? max(opacity, 0.92) : 0)
        .animation(reduceMotion ? PlovMotion.reducedFade : PlovMotion.targetSnap, value: status)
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
