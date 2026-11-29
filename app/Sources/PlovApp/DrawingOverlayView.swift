import PlovCore
import SwiftUI

/// Native macOS glass interactive diagram card rendered on Bib's click-through overlay
/// whenever `draw_start` / `draw_stroke` / `draw_complete` / `draw_highlight` arrives.
/// Draws Bib's vector DSL primitives with animated stroke draw-on reveal and a live
/// glowing pointer beacon tracking whichever part Bib is currently explaining.
struct DrawingOverlayCardView: View {
    let drawingState: DrawingOverlayState
    var embeddedInPanel: Bool = false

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

    private func svgColor(_ col: SimpleSVGColor?) -> Color? {
        guard let col else { return nil }
        return Color(red: col.red, green: col.green, blue: col.blue).opacity(col.alpha)
    }

    var body: some View {
        let canvasHeight: CGFloat = embeddedInPanel ? 222 : 285
        VStack(alignment: .leading, spacing: 10) {
            headerBar

            if let drawing {
                diagramCanvas(drawing)
                    .frame(maxWidth: embeddedInPanel ? .infinity : 480)
                    .frame(width: embeddedInPanel ? nil : 480, height: canvasHeight)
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
            } else if !drawingState.streamedShapes.isEmpty || drawingState.partialSvg != nil {
                streamingCanvas
                    .frame(maxWidth: embeddedInPanel ? .infinity : 480)
                    .frame(width: embeddedInPanel ? nil : 480, height: canvasHeight)
                    .background(
                        RoundedRectangle(cornerRadius: 14, style: .continuous)
                            .fill(Color(red: 0.04, green: 0.06, blue: 0.11).opacity(0.92))
                    )
                    .overlay(
                        RoundedRectangle(cornerRadius: 14, style: .continuous)
                            .strokeBorder(Color.white.opacity(0.08), lineWidth: 1)
                    )
                    .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
            } else {
                HStack(spacing: 8) {
                    ProgressView()
                        .controlSize(.small)
                    Text(verbatim: "Streaming vector strokes (\(drawingState.streamedStrokeCount + 1))…")
                        .font(.system(size: 12, weight: .medium))
                        .foregroundStyle(.white.opacity(0.82))
                }
                .frame(maxWidth: embeddedInPanel ? .infinity : 480)
                .frame(width: embeddedInPanel ? nil : 480, height: 140)
            }
        }
        .padding(embeddedInPanel ? 12 : 14)
        .frame(maxWidth: embeddedInPanel ? .infinity : 508)
        .frame(width: embeddedInPanel ? nil : 508)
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
        .shadow(color: .black.opacity(embeddedInPanel ? 0.24 : 0.45), radius: embeddedInPanel ? 14 : 24, y: embeddedInPanel ? 6 : 12)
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
        withAnimation(.easeOut(duration: 0.55)) {
            revealProgress = 1
        }
    }

    private var headerBar: some View {
        let isF13 = drawing?.isF13Live == true || (drawing == nil && drawingState.streamingProvider == "f13")
        return HStack(spacing: 6) {
            Text(
                verbatim: drawingState.isStreaming
                    ? "DRAWING · STROKE \(max(1, drawingState.streamedStrokeCount))"
                    : (isF13 ? "F13 · LIVE SVG" : "4B DSL · 0 B")
            )
            .font(.system(size: 9.5, weight: .bold))
            .tracking(0.6)
            .padding(.horizontal, 8)
            .padding(.vertical, 3)
            .background(
                Capsule()
                    .fill(
                        isF13
                            ? Color.purple.opacity(0.28)
                            : Color(red: 0.31, green: 0.82, blue: 1.0).opacity(0.22)
                    )
            )
            .foregroundStyle(.white)

            if drawingState.hasFallbackBadge {
                Text("FALLBACK · 4B LOCAL")
                    .font(.system(size: 8.5, weight: .bold))
                    .tracking(0.5)
                    .padding(.horizontal, 7)
                    .padding(.vertical, 2.5)
                    .background(
                        Capsule()
                            .fill(Color(red: 0.96, green: 0.77, blue: 0.26).opacity(0.22))
                            .overlay(
                                Capsule()
                                    .strokeBorder(Color(red: 0.96, green: 0.77, blue: 0.26).opacity(0.55), lineWidth: 0.6)
                            )
                    )
                    .foregroundStyle(Color(red: 0.99, green: 0.88, blue: 0.56))
            }

            Text(drawing?.title ?? "Sketching diagram…")
                .font(.system(size: 12.5, weight: .semibold))
                .foregroundStyle(.white)
                .lineLimit(1)

            Spacer(minLength: 4)

            if let drawing {
                Text(verbatim: "TTFS \(drawing.ttfsMs)ms")
                    .font(.system(size: 9.5, weight: .medium, design: .monospaced))
                    .foregroundStyle(.white.opacity(0.65))
            }
        }
    }

    @ViewBuilder
    private var streamingCanvas: some View {
        GeometryReader { geo in
            let scaleX = geo.size.width / 640.0
            let scaleY = geo.size.height / 380.0
            ZStack(alignment: .topLeading) {
                if !drawingState.streamedShapes.isEmpty {
                    ForEach(Array(drawingState.streamedShapes.enumerated()), id: \.offset) { _, shape in
                        LiveStrokeAppear(reduceMotion: reduceMotion) { progress in
                            renderShape(shape, scaleX: scaleX, scaleY: scaleY, strokeProgress: progress)
                        }
                    }
                } else if let partialSvg = drawingState.partialSvg,
                          let scene = SimpleSVGScene.parse(partialSvg) {
                    renderSVGScene(scene, in: geo.size, activePartId: nil, progressive: true)
                }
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
                                renderShape(shape, scaleX: scaleX, scaleY: scaleY, strokeProgress: revealProgress)
                            }
                        }
                        .opacity(isHighlighted ? 1.0 : 0.38)
                        .animation(.easeInOut(duration: 0.2), value: activeId)
                    }
                } else if let scene = SimpleSVGScene.parse(drawing.svg) {
                    renderSVGScene(scene, in: geo.size, activePartId: activeId, progressive: false)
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
    private func renderSVGScene(
        _ scene: SimpleSVGScene,
        in size: CGSize,
        activePartId: String?,
        progressive: Bool
    ) -> some View {
        let vb = scene.viewBox
        let sx = size.width / max(1, vb.width)
        let sy = size.height / max(1, vb.height)
        ZStack(alignment: .topLeading) {
            ForEach(scene.primitives) { prim in
                let highlighted = activePartId == nil || prim.partId == nil || prim.partId == activePartId
                Group {
                    if progressive {
                        LiveStrokeAppear(reduceMotion: reduceMotion) { progress in
                            renderSVGPrimitive(prim, vb: vb, sx: sx, sy: sy, progress: progress)
                        }
                    } else {
                        renderSVGPrimitive(prim, vb: vb, sx: sx, sy: sy, progress: revealProgress)
                    }
                }
                .opacity(highlighted ? 1.0 : 0.38)
            }
        }
    }

    @ViewBuilder
    private func renderSVGPrimitive(
        _ prim: SimpleSVGPrimitive,
        vb: CGRect,
        sx: CGFloat,
        sy: CGFloat,
        progress: CGFloat
    ) -> some View {
        let fillCol = svgColor(prim.fill)
        let strokeCol = svgColor(prim.stroke)
        let lw = max(1.0, CGFloat(prim.strokeWidth) * min(sx, sy))
        switch prim.geometry {
        case let .rect(x, y, w, h, rx):
            let rect = CGRect(x: (CGFloat(x) - vb.minX) * sx, y: (CGFloat(y) - vb.minY) * sy, width: CGFloat(w) * sx, height: CGFloat(h) * sy)
            let cr = CGFloat(rx) * min(sx, sy)
            ZStack {
                if let fillCol {
                    RoundedRectangle(cornerRadius: cr, style: .continuous).fill(fillCol)
                }
                if let strokeCol {
                    RoundedRectangle(cornerRadius: cr, style: .continuous)
                        .trim(from: 0, to: progress)
                        .stroke(strokeCol, lineWidth: lw)
                }
            }
            .frame(width: max(2, rect.width), height: max(2, rect.height))
            .offset(x: rect.minX, y: rect.minY)

        case let .circle(cx, cy, r):
            let rad = CGFloat(r) * min(sx, sy)
            ZStack {
                if let fillCol { Circle().fill(fillCol) }
                if let strokeCol { Circle().trim(from: 0, to: progress).stroke(strokeCol, lineWidth: lw) }
            }
            .frame(width: rad * 2, height: rad * 2)
            .position(x: (CGFloat(cx) - vb.minX) * sx, y: (CGFloat(cy) - vb.minY) * sy)

        case let .ellipse(cx, cy, rx, ry):
            let w = CGFloat(rx * 2) * sx, h = CGFloat(ry * 2) * sy
            ZStack {
                if let fillCol { Ellipse().fill(fillCol) }
                if let strokeCol { Ellipse().trim(from: 0, to: progress).stroke(strokeCol, lineWidth: lw) }
            }
            .frame(width: w, height: h)
            .position(x: (CGFloat(cx) - vb.minX) * sx, y: (CGFloat(cy) - vb.minY) * sy)

        case let .line(x1, y1, x2, y2):
            Path { p in
                p.move(to: CGPoint(x: (CGFloat(x1) - vb.minX) * sx, y: (CGFloat(y1) - vb.minY) * sy))
                p.addLine(to: CGPoint(x: (CGFloat(x2) - vb.minX) * sx, y: (CGFloat(y2) - vb.minY) * sy))
            }
            .trim(from: 0, to: progress)
            .stroke(strokeCol ?? Color(red: 0.31, green: 0.82, blue: 1.0), style: StrokeStyle(lineWidth: lw, lineCap: .round))

        case let .polyline(points, closed):
            let path = Path { p in
                guard let first = points.first else { return }
                p.move(to: CGPoint(x: (first.x - vb.minX) * sx, y: (first.y - vb.minY) * sy))
                for pt in points.dropFirst() {
                    p.addLine(to: CGPoint(x: (pt.x - vb.minX) * sx, y: (pt.y - vb.minY) * sy))
                }
                if closed { p.closeSubpath() }
            }
            ZStack {
                if closed, let fillCol { path.fill(fillCol.opacity(Double(progress))) }
                if let strokeCol { path.trim(from: 0, to: progress).stroke(strokeCol, lineWidth: lw) }
            }

        case let .path(ops):
            let path = Path { p in
                for op in ops {
                    switch op {
                    case let .moveTo(pt):
                        p.move(to: CGPoint(x: (pt.x - vb.minX) * sx, y: (pt.y - vb.minY) * sy))
                    case let .lineTo(pt):
                        p.addLine(to: CGPoint(x: (pt.x - vb.minX) * sx, y: (pt.y - vb.minY) * sy))
                    case let .quadTo(to, ctrl):
                        p.addQuadCurve(
                            to: CGPoint(x: (to.x - vb.minX) * sx, y: (to.y - vb.minY) * sy),
                            control: CGPoint(x: (ctrl.x - vb.minX) * sx, y: (ctrl.y - vb.minY) * sy)
                        )
                    case let .cubicTo(to, c1, c2):
                        p.addCurve(
                            to: CGPoint(x: (to.x - vb.minX) * sx, y: (to.y - vb.minY) * sy),
                            control1: CGPoint(x: (c1.x - vb.minX) * sx, y: (c1.y - vb.minY) * sy),
                            control2: CGPoint(x: (c2.x - vb.minX) * sx, y: (c2.y - vb.minY) * sy)
                        )
                    case .close:
                        p.closeSubpath()
                    }
                }
            }
            ZStack {
                if let fillCol { path.fill(fillCol.opacity(Double(progress))) }
                if let strokeCol {
                    path.trim(from: 0, to: progress)
                        .stroke(strokeCol, style: StrokeStyle(lineWidth: lw, lineCap: .round, lineJoin: .round))
                }
            }

        case let .text(x, y, content, fontSize, centered):
            let px = (CGFloat(x) - vb.minX) * sx
            let py = (CGFloat(y) - vb.minY) * sy
            let fs = max(8.5, CGFloat(fontSize) * min(sx, sy))
            Text(content)
                .font(.system(size: fs, weight: .semibold))
                .foregroundStyle(fillCol ?? .white)
                .lineLimit(1)
                .opacity(Double(progress))
                .position(x: centered ? px : px + CGFloat(content.count) * fs * 0.26, y: py - fs * 0.3)
        }
    }

    @ViewBuilder
    private func renderShape(
        _ shape: DrawingDSLShape,
        scaleX: CGFloat,
        scaleY: CGFloat,
        strokeProgress: CGFloat = 1.0
    ) -> some View {
        let col = paletteColor(shape.color)
        switch shape.type {
        case "box", "bar":
            let x = CGFloat(shape.x ?? 40) * scaleX
            let y = CGFloat(shape.y ?? 60) * scaleY
            let w = CGFloat(shape.w ?? 150) * scaleX
            let h = CGFloat(shape.h ?? 78) * scaleY
            ZStack(alignment: .center) {
                RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .fill(col.opacity(0.16 * Double(strokeProgress)))
                RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .trim(from: 0, to: strokeProgress)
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
                .opacity(Double(strokeProgress))
            }
            .frame(width: max(20, w), height: max(18, h))
            .offset(x: x, y: y)

        case "arrow", "line":
            let x1 = CGFloat(shape.x1 ?? 80) * scaleX
            let y1 = CGFloat(shape.y1 ?? 180) * scaleY
            let x2 = CGFloat(shape.x2 ?? 220) * scaleX
            let y2 = CGFloat(shape.y2 ?? 180) * scaleY
            ZStack(alignment: .topLeading) {
                Path { path in
                    path.move(to: CGPoint(x: x1, y: y1))
                    path.addLine(to: CGPoint(x: x2, y: y2))
                }
                .trim(from: 0, to: strokeProgress)
                .stroke(col, style: StrokeStyle(lineWidth: 2, lineCap: .round))

                if shape.type == "arrow" && strokeProgress > 0.75 {
                    let angle = atan2(y2 - y1, x2 - x1)
                    let head: CGFloat = 7
                    Path { p in
                        p.move(to: CGPoint(x: x2 - cos(angle - 0.5) * head, y: y2 - sin(angle - 0.5) * head))
                        p.addLine(to: CGPoint(x: x2, y: y2))
                        p.addLine(to: CGPoint(x: x2 - cos(angle + 0.5) * head, y: y2 - sin(angle + 0.5) * head))
                    }
                    .stroke(col, style: StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round))
                }
            }

        case "circle":
            let cx = CGFloat(shape.cx ?? shape.x ?? 320) * scaleX
            let cy = CGFloat(shape.cy ?? shape.y ?? 190) * scaleY
            let r = CGFloat(shape.r ?? 34) * min(scaleX, scaleY)
            ZStack {
                Circle()
                    .fill(col.opacity(0.16 * Double(strokeProgress)))
                Circle()
                    .trim(from: 0, to: strokeProgress)
                    .stroke(col, lineWidth: 1.8)
                if let lbl = shape.label ?? shape.title {
                    Text(lbl)
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(.white)
                        .lineLimit(1)
                        .opacity(Double(strokeProgress))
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
                .opacity(Double(strokeProgress))
                .offset(x: x, y: y)
        }
    }
}

private struct LiveStrokeAppear<Content: View>: View {
    let reduceMotion: Bool
    @ViewBuilder let content: (CGFloat) -> Content

    @State private var progress: CGFloat = 0
    @Environment(\.bipSnapshotTime) private var snapshotTime

    var body: some View {
        content(snapshotTime != nil || reduceMotion ? 1.0 : progress)
            .onAppear {
                if reduceMotion || snapshotTime != nil {
                    progress = 1.0
                } else {
                    withAnimation(.easeOut(duration: 0.28)) {
                        progress = 1.0
                    }
                }
            }
    }
}
