import PlovCore
import SwiftUI

/// Native macOS glass interactive diagram card rendered on Bib's click-through overlay
/// whenever `draw_start` / `draw_stroke` / `draw_complete` / `draw_highlight` arrives.
/// Draws Bib's vector DSL primitives with animated stroke draw-on reveal and a live
/// glowing pointer beacon tracking whichever part Bib is currently explaining.
struct DrawingOverlayCardView: View {
    let drawingState: DrawingOverlayState

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var revealProgress: CGFloat = 0

    private var drawing: InteractiveDrawingPayload? {
        drawingState.activeDrawing
    }

    private func paletteColor(_ token: String?) -> Color {
        switch (token ?? "ocean").lowercased() {
        case "amber": Color(red: 0.96, green: 0.77, blue: 0.26)
        case "emerald": Color(red: 0.20, green: 0.83, blue: 0.60)
        case "crimson": Color(red: 0.98, green: 0.44, blue: 0.52)
        case "violet": Color(red: 0.65, green: 0.55, blue: 0.98)
        case "slate": Color(red: 0.58, green: 0.64, blue: 0.72)
        default: Color(red: 0.31, green: 0.82, blue: 1.0)
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            headerBar

            if let drawing {
                diagramCanvas(drawing)
                    .frame(width: 480, height: 285)
                    .background(
                        RoundedRectangle(cornerRadius: 14, style: .continuous)
                            .fill(Color(red: 0.04, green: 0.06, blue: 0.11).opacity(0.92))
                    )
                    .overlay(
                        RoundedRectangle(cornerRadius: 14, style: .continuous)
                            .strokeBorder(Color.white.opacity(0.08), lineWidth: 1)
                    )
                    .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))

                if let active = drawingState.activePart {
                    HStack(spacing: 8) {
                        Text(active.name)
                            .font(.system(size: 11.5, weight: .bold))
                            .foregroundStyle(Color(red: 0.49, green: 0.83, blue: 0.99))
                        Text(active.narration ?? drawing.summary ?? "")
                            .font(.system(size: 11.5, weight: .medium))
                            .foregroundStyle(.white.opacity(0.88))
                            .lineLimit(2)
                    }
                    .padding(.horizontal, 10)
                    .padding(.vertical, 6)
                    .background(
                        RoundedRectangle(cornerRadius: 10, style: .continuous)
                            .fill(Color(red: 0.31, green: 0.82, blue: 1.0).opacity(0.10))
                    )
                }
            } else {
                HStack(spacing: 8) {
                    ProgressView()
                        .controlSize(.small)
                    Text("Streaming vector strokes (\(drawingState.streamedStrokeCount + 1))…")
                        .font(.system(size: 12, weight: .medium))
                        .foregroundStyle(.white.opacity(0.82))
                }
                .frame(width: 480, height: 140)
            }
        }
        .padding(14)
        .frame(width: 508)
        .background(
            RoundedRectangle(cornerRadius: 20, style: .continuous)
                .fill(.ultraThinMaterial)
                .overlay(
                    RoundedRectangle(cornerRadius: 20, style: .continuous)
                        .fill(Color(red: 0.05, green: 0.07, blue: 0.13).opacity(0.76))
                )
        )
        .overlay(
            RoundedRectangle(cornerRadius: 20, style: .continuous)
                .strokeBorder(Color(red: 0.31, green: 0.82, blue: 1.0).opacity(0.32), lineWidth: 1)
        )
        .shadow(color: .black.opacity(0.45), radius: 24, y: 12)
        .onAppear {
            triggerReveal()
        }
        .onChange(of: drawing?.drawingId) { _, _ in
            triggerReveal()
        }
    }

    private func triggerReveal() {
        if reduceMotion {
            revealProgress = 1
            return
        }
        revealProgress = 0
        withAnimation(.easeOut(duration: 0.65)) {
            revealProgress = 1
        }
    }

    private var headerBar: some View {
        HStack(spacing: 8) {
            Text(
                drawingState.isStreaming
                    ? "DRAWING · STROKE \(drawingState.streamedStrokeCount + 1)"
                    : (drawing?.isF13Live == true ? "F13 · LIVE SVG" : "LOCAL DSL · 0 B")
            )
            .font(.system(size: 9.5, weight: .bold))
            .tracking(0.6)
            .padding(.horizontal, 8)
            .padding(.vertical, 3)
            .background(
                Capsule()
                    .fill(
                        drawing?.isF13Live == true
                            ? Color.purple.opacity(0.28)
                            : Color(red: 0.31, green: 0.82, blue: 1.0).opacity(0.22)
                    )
            )
            .foregroundStyle(.white)

            Text(drawing?.title ?? "Visual Explanation")
                .font(.system(size: 13, weight: .semibold))
                .foregroundStyle(.white)
                .lineLimit(1)

            Spacer()

            if let drawing {
                Text("TTFS \(drawing.ttfsMs)ms · \(drawing.totalMs)ms")
                    .font(.system(size: 10, weight: .medium, design: .monospaced))
                    .foregroundStyle(.white.opacity(0.65))
            }
        }
    }

    @ViewBuilder
    private func diagramCanvas(_ drawing: InteractiveDrawingPayload) -> some View {
        GeometryReader { geo in
            let scaleX = geo.size.width / max(1, drawing.width)
            let scaleY = geo.size.height / max(1, drawing.height)
            let activeId = drawingState.activePart?.id

            ZStack(alignment: .topLeading) {
                if let dsl = drawing.dsl {
                    ForEach(dsl.parts) { part in
                        let isHighlighted = activeId == nil || activeId == part.id
                        ZStack(alignment: .topLeading) {
                            ForEach(Array(part.shapes.enumerated()), id: \.offset) { _, shape in
                                renderShape(shape, scaleX: scaleX, scaleY: scaleY)
                            }
                        }
                        .opacity(isHighlighted ? 1.0 : 0.38)
                        .animation(.easeInOut(duration: 0.2), value: activeId)
                    }
                } else {
                    // Fallback schematic node rendering for raw F13 SVGs without DSL payload
                    ForEach(drawing.parts) { part in
                        let isHighlighted = activeId == nil || activeId == part.id
                        let col = paletteColor(part.color)
                        Text(part.name)
                            .font(.system(size: 11, weight: .semibold))
                            .foregroundStyle(.white)
                            .padding(.horizontal, 10)
                            .padding(.vertical, 6)
                            .background(
                                RoundedRectangle(cornerRadius: 10, style: .continuous)
                                    .fill(col.opacity(0.20))
                                    .overlay(
                                        RoundedRectangle(cornerRadius: 10, style: .continuous)
                                            .stroke(col, lineWidth: isHighlighted ? 2 : 1)
                                    )
                            )
                            .position(
                                x: CGFloat(part.cxNorm) * geo.size.width,
                                y: CGFloat(part.cyNorm) * geo.size.height
                            )
                            .opacity(isHighlighted ? 1.0 : 0.42)
                    }
                }

                // Glowing Bib pointer beacon over the active part
                if let active = drawingState.activePart {
                    Circle()
                        .stroke(Color(red: 0.31, green: 0.82, blue: 1.0).opacity(0.85), lineWidth: 2)
                        .frame(width: 22, height: 22)
                        .overlay(
                            Circle()
                                .fill(.white)
                                .frame(width: 7, height: 7)
                                .shadow(color: Color(red: 0.31, green: 0.82, blue: 1.0), radius: 6)
                        )
                        .position(
                            x: CGFloat(active.cxNorm) * geo.size.width,
                            y: CGFloat(active.cyNorm) * geo.size.height
                        )
                        .animation(.spring(response: 0.36, dampingFraction: 0.82), value: active.id)
                }
            }
        }
    }

    @ViewBuilder
    private func renderShape(_ shape: DrawingDSLShape, scaleX: CGFloat, scaleY: CGFloat) -> some View {
        let col = paletteColor(shape.color)
        switch shape.type {
        case "box", "bar":
            let x = CGFloat(shape.x ?? 40) * scaleX
            let y = CGFloat(shape.y ?? 60) * scaleY
            let w = CGFloat(shape.w ?? 150) * scaleX
            let h = CGFloat(shape.h ?? 78) * scaleY
            ZStack(alignment: .center) {
                RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .fill(col.opacity(0.16))
                RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .trim(from: 0, to: revealProgress)
                    .stroke(col, lineWidth: 1.6)
                VStack(spacing: 2) {
                    Text(shape.title ?? shape.value ?? shape.label ?? "")
                        .font(.system(size: 11, weight: .bold))
                        .foregroundStyle(.white)
                        .lineLimit(1)
                    if let sub = shape.subtitle ?? (shape.type == "bar" ? shape.label : nil), !sub.isEmpty {
                        Text(sub)
                            .font(.system(size: 9.5, weight: .medium))
                            .foregroundStyle(.white.opacity(0.75))
                            .lineLimit(1)
                    }
                }
                .padding(.horizontal, 6)
            }
            .frame(width: max(20, w), height: max(18, h))
            .offset(x: x, y: y)

        case "arrow", "line":
            let x1 = CGFloat(shape.x1 ?? 80) * scaleX
            let y1 = CGFloat(shape.y1 ?? 180) * scaleY
            let x2 = CGFloat(shape.x2 ?? 220) * scaleX
            let y2 = CGFloat(shape.y2 ?? 180) * scaleY
            Path { path in
                path.move(to: CGPoint(x: x1, y: y1))
                path.addLine(to: CGPoint(x: x2, y: y2))
            }
            .trim(from: 0, to: revealProgress)
            .stroke(col, style: StrokeStyle(lineWidth: 2, lineCap: .round))

        case "circle":
            let cx = CGFloat(shape.cx ?? 320) * scaleX
            let cy = CGFloat(shape.cy ?? 190) * scaleY
            let r = CGFloat(shape.r ?? 34) * min(scaleX, scaleY)
            ZStack {
                Circle()
                    .fill(col.opacity(0.16))
                Circle()
                    .trim(from: 0, to: revealProgress)
                    .stroke(col, lineWidth: 1.8)
                if let lbl = shape.label ?? shape.title {
                    Text(lbl)
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(.white)
                        .lineLimit(1)
                }
            }
            .frame(width: r * 2, height: r * 2)
            .position(x: cx, y: cy)

        default:
            let x = CGFloat(shape.x ?? 40) * scaleX
            let y = CGFloat(shape.y ?? 40) * scaleY
            Text(shape.label ?? shape.title ?? "")
                .font(.system(size: 10, weight: .semibold))
                .foregroundStyle(.white)
                .padding(.horizontal, 8)
                .padding(.vertical, 4)
                .background(
                    Capsule()
                        .fill(col.opacity(0.22))
                        .overlay(Capsule().stroke(col, lineWidth: 1.2))
                )
                .offset(x: x, y: y)
        }
    }
}
