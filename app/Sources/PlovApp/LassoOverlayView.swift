import PlovCore
import SwiftUI

/// Smooth quadratic-midpoint spline connecting user spatial lasso points.
private struct SmoothLassoPath: Shape {
    let points: [CGPoint]

    func path(in rect: CGRect) -> Path {
        guard points.count >= 2 else { return Path() }
        var path = Path()
        path.move(to: points[0])

        if points.count == 2 {
            path.addLine(to: points[1])
            return path
        }

        for index in 1..<points.count {
            let prev = points[index - 1]
            let current = points[index]
            let mid = CGPoint(x: (prev.x + current.x) * 0.5, y: (prev.y + current.y) * 0.5)
            path.addQuadCurve(to: mid, control: prev)
        }
        if let last = points.last {
            path.addLine(to: last)
        }
        return path
    }
}

/// Click-through 60fps User-to-AI Spatial Lasso overlay.
///
/// While holding `⌃⌥` (or `⌥Space` Push-to-Talk) and gliding the cursor around any UI region,
/// paints a silky Boreal Aurora Cyan-Cobalt luminous ink ribbon, tracks the live stylus bead,
/// displays a crisp floating hint/match pill, and dissolves gracefully once Bib locks onto
/// the matched AXUIElement.
struct LassoOverlayView: View {
    let session: SpatialLassoSession
    let screenFrame: CGRect
    let primaryScreenHeight: CGFloat
    let topSafeInset: CGFloat
    let liveTranscript: String

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        let localPoints = mapPointsToLocal()
        if localPoints.count >= 2 {
            if case .resolving = session.phase {
                TimelineView(.animation(minimumInterval: 1.0 / 60.0)) { timeline in
                    let now = timeline.date.timeIntervalSinceReferenceDate
                    let fadeOpacity = reduceMotion ? (session.isFadeComplete(at: now) ? 0.0 : 0.85) : session.opacity(at: now)
                    if fadeOpacity > 0.01 {
                        lassoCanvas(localPoints: localPoints, opacity: fadeOpacity, pulse: 1.0)
                    }
                }
            } else if reduceMotion {
                lassoCanvas(localPoints: localPoints, opacity: 1.0, pulse: 1.0)
            } else {
                TimelineView(.animation(minimumInterval: 1.0 / 60.0)) { timeline in
                    let t = timeline.date.timeIntervalSinceReferenceDate
                    let pulse = 0.84 + 0.16 * (0.5 + 0.5 * sin(t * 6.0))
                    lassoCanvas(localPoints: localPoints, opacity: 1.0, pulse: pulse)
                }
            }
        }
    }

    @ViewBuilder
    private func lassoCanvas(localPoints: [CGPoint], opacity: Double, pulse: Double) -> some View {
        let aurora = BeamPalette.forMode(.active)
        let strokeShape = SmoothLassoPath(points: localPoints)
        let localBounds = boundingBox(of: localPoints)
        let isDrawing = session.phase == .drawing
        let tip = localPoints.last

        ZStack(alignment: .topLeading) {
            // Subtle interior highlight tint once the user has swept a clear area.
            if localBounds.width > 24 && localBounds.height > 24 {
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .fill(aurora.secondary.opacity(isDrawing ? 0.055 : 0.085))
                    .overlay(
                        RoundedRectangle(cornerRadius: 12, style: .continuous)
                            .stroke(
                                aurora.secondary.opacity(isDrawing ? 0.24 : 0.42),
                                style: StrokeStyle(lineWidth: 1.0, dash: [5, 5])
                            )
                    )
                    .frame(width: localBounds.width, height: localBounds.height)
                    .position(x: localBounds.midX, y: localBounds.midY)
            }

            // Layer 1: Wide Boreal Cobalt outer glow halo
            strokeShape
                .stroke(
                    LinearGradient(
                        colors: [aurora.primary.opacity(0.28), aurora.secondary.opacity(0.68), aurora.tertiary.opacity(0.55)],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    ),
                    style: StrokeStyle(lineWidth: 13, lineCap: .round, lineJoin: .round)
                )
                .blur(radius: 9)
                .opacity(0.75 * pulse)

            // Dark casing under the ink so the light ribbon still reads on white pages.
            strokeShape
                .stroke(
                    Color.black.opacity(0.28),
                    style: StrokeStyle(lineWidth: 6.4, lineCap: .round, lineJoin: .round)
                )

            // Layer 2: Vivid Glacier Cyan ink ribbon
            strokeShape
                .stroke(
                    LinearGradient(
                        colors: [aurora.primary, aurora.secondary, aurora.tertiary, aurora.highlight],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    ),
                    style: StrokeStyle(lineWidth: 4.0, lineCap: .round, lineJoin: .round)
                )
                .shadow(color: aurora.secondary.opacity(0.65), radius: 5)

            // Layer 3: Crisp ice-white inner specular ink core
            strokeShape
                .stroke(
                    aurora.highlight.opacity(0.92),
                    style: StrokeStyle(lineWidth: 1.6, lineCap: .round, lineJoin: .round)
                )

            // Glowing live stylus bead at the active cursor tip while drawing.
            if isDrawing, let tip {
                ZStack {
                    Circle()
                        .fill(aurora.secondary.opacity(0.35 * pulse))
                        .frame(width: 22, height: 22)
                        .blur(radius: 4)
                    Circle()
                        .fill(aurora.highlight)
                        .overlay(Circle().strokeBorder(Color.black.opacity(0.35), lineWidth: 1))
                        .frame(width: 8, height: 8)
                        .shadow(color: aurora.secondary, radius: 6)
                }
                .position(tip)
            }

            // Compact smoked-glass spatial context pill anchored cleanly outside the lasso loop.
            if let pillText = statusPillText {
                let pillPosition = computePillPosition(around: localBounds)
                HStack(spacing: 6) {
                    Circle()
                        .fill(isDrawing ? aurora.secondary : BeamPalette.forMode(.done).secondary)
                        .frame(width: 6.5, height: 6.5)
                        .shadow(color: aurora.secondary.opacity(0.9), radius: 4)

                    Text(pillText)
                        .font(.system(size: 11.5, weight: .semibold, design: .rounded))
                        .foregroundStyle(.white)
                        .lineLimit(1)
                }
                .padding(.horizontal, 11)
                .padding(.vertical, 5.5)
                .background(
                    Capsule(style: .continuous)
                        .fill(PlovGlass.obsidianTint.opacity(0.88))
                        .overlay(
                            Capsule(style: .continuous)
                                .strokeBorder(PlovGlass.specularStroke(accent: aurora.secondary, opacity: 0.95), lineWidth: 1)
                        )
                )
                .shadow(color: .black.opacity(0.42), radius: 12, y: 4)
                .position(pillPosition)
            }
        }
        .frame(width: screenFrame.width, height: screenFrame.height, alignment: .topLeading)
        .opacity(opacity)
        .allowsHitTesting(false)
    }

    private var statusPillText: String? {
        if let matched = session.matchedLabel, !matched.isEmpty {
            return "BIP · \(matched)"
        }
        if session.phase == .drawing {
            let trimmed = liveTranscript.trimmingCharacters(in: .whitespacesAndNewlines)
            if !trimmed.isEmpty {
                return "“\(trimmed)”"
            }
            return "Lasso · Speak to ask BIP"
        }
        return "Matching circled region..."
    }

    private func mapPointsToLocal() -> [CGPoint] {
        let screenCGOriginX = screenFrame.minX
        let screenCGOriginY = primaryScreenHeight - screenFrame.maxY
        let bounds = CGRect(origin: .zero, size: screenFrame.size).insetBy(dx: -40, dy: -40)

        var mapped: [CGPoint] = []
        mapped.reserveCapacity(session.points.count)
        for sample in session.points {
            let local = CGPoint(
                x: sample.cgPoint.x - screenCGOriginX,
                y: sample.cgPoint.y - screenCGOriginY
            )
            if bounds.contains(local) {
                mapped.append(local)
            }
        }
        return mapped
    }

    private func boundingBox(of points: [CGPoint]) -> CGRect {
        guard let first = points.first else { return .zero }
        var minX = first.x
        var maxX = first.x
        var minY = first.y
        var maxY = first.y
        for p in points.dropFirst() {
            minX = min(minX, p.x)
            maxX = max(maxX, p.x)
            minY = min(minY, p.y)
            maxY = max(maxY, p.y)
        }
        return CGRect(x: minX, y: minY, width: max(12, maxX - minX), height: max(12, maxY - minY))
    }

    private func computePillPosition(around bounds: CGRect) -> CGPoint {
        let safe = ScreenCoordinateMapper.safeOverlayBounds(
            screenSize: screenFrame.size,
            topSafeInset: topSafeInset,
            edgeMargin: 20
        )
        let preferredAbove = bounds.minY - 24
        let y: CGFloat = preferredAbove >= safe.minY + 14
            ? preferredAbove
            : min(safe.maxY - 16, bounds.maxY + 24)
        let x = min(max(bounds.midX, safe.minX + 95), max(safe.minX + 95, safe.maxX - 95))
        return CGPoint(x: x, y: y)
    }
}
