import CoreGraphics
import Foundation

/// Single vector primitive inside Bib's compact Drawing DSL.
public struct DrawingDSLShape: Sendable, Equatable, Codable {
    public var type: String
    public var color: String
    public var x: Double?
    public var y: Double?
    public var w: Double?
    public var h: Double?
    public var x1: Double?
    public var y1: Double?
    public var x2: Double?
    public var y2: Double?
    public var cx: Double?
    public var cy: Double?
    public var r: Double?
    public var num: Int?
    public var title: String?
    public var subtitle: String?
    public var label: String?
    public var value: String?
    public var dashed: Bool?

    public init(
        type: String,
        color: String = "ocean",
        x: Double? = nil,
        y: Double? = nil,
        w: Double? = nil,
        h: Double? = nil,
        x1: Double? = nil,
        y1: Double? = nil,
        x2: Double? = nil,
        y2: Double? = nil,
        cx: Double? = nil,
        cy: Double? = nil,
        r: Double? = nil,
        num: Int? = nil,
        title: String? = nil,
        subtitle: String? = nil,
        label: String? = nil,
        value: String? = nil,
        dashed: Bool? = nil
    ) {
        self.type = type
        self.color = color
        self.x = x
        self.y = y
        self.w = w
        self.h = h
        self.x1 = x1
        self.y1 = y1
        self.x2 = x2
        self.y2 = y2
        self.cx = cx
        self.cy = cy
        self.r = r
        self.num = num
        self.title = title
        self.subtitle = subtitle
        self.label = label
        self.value = value
        self.dashed = dashed
    }
}

public struct DrawingDSLPart: Sendable, Equatable, Codable, Identifiable {
    public var id: String
    public var label: String
    public var narration: String?
    public var anchorId: Int?
    public var shapes: [DrawingDSLShape]

    private enum CodingKeys: String, CodingKey {
        case id, label, narration, shapes
        case anchorId = "anchor_id"
    }

    public init(
        id: String,
        label: String,
        narration: String? = nil,
        anchorId: Int? = nil,
        shapes: [DrawingDSLShape] = []
    ) {
        self.id = id
        self.label = label
        self.narration = narration
        self.anchorId = anchorId
        self.shapes = shapes
    }
}

public struct DrawingDSLCanvas: Sendable, Equatable, Codable {
    public var w: Double
    public var h: Double

    public init(w: Double = 640, h: Double = 380) {
        self.w = w
        self.h = h
    }
}

public struct DrawingDSLSpec: Sendable, Equatable, Codable {
    public var kind: String
    public var title: String
    public var summary: String?
    public var canvas: DrawingDSLCanvas
    public var parts: [DrawingDSLPart]

    public init(
        kind: String = "diagram",
        title: String = "Visual Explanation",
        summary: String? = nil,
        canvas: DrawingDSLCanvas = DrawingDSLCanvas(),
        parts: [DrawingDSLPart] = []
    ) {
        self.kind = kind
        self.title = title
        self.summary = summary
        self.canvas = canvas
        self.parts = parts
    }
}

/// Interactive part metadata returned for both F13 SVGs and local DSL diagrams.
public struct InteractiveDrawingPart: Sendable, Equatable, Codable, Identifiable {
    public var id: String
    public var name: String
    public var narration: String?
    public var strokeIndex: Int
    public var cx: Double
    public var cy: Double
    public var cxNorm: Double
    public var cyNorm: Double
    public var color: String?
    public var anchorId: Int?
    public var anchorRect: TargetRect?

    private enum CodingKeys: String, CodingKey {
        case id, name, narration, cx, cy, color
        case strokeIndex = "stroke_index"
        case cxNorm = "cx_norm"
        case cyNorm = "cy_norm"
        case anchorId = "anchor_id"
        case anchorRect = "anchor_rect"
    }

    public init(
        id: String,
        name: String,
        narration: String? = nil,
        strokeIndex: Int = 0,
        cx: Double = 320,
        cy: Double = 190,
        cxNorm: Double = 0.5,
        cyNorm: Double = 0.5,
        color: String? = "ocean",
        anchorId: Int? = nil,
        anchorRect: TargetRect? = nil
    ) {
        self.id = id
        self.name = name
        self.narration = narration
        self.strokeIndex = strokeIndex
        self.cx = cx
        self.cy = cy
        self.cxNorm = cxNorm
        self.cyNorm = cyNorm
        self.color = color
        self.anchorId = anchorId
        self.anchorRect = anchorRect
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.id = try c.decode(String.self, forKey: .id)
        self.name = (try? c.decode(String.self, forKey: .name)) ?? self.id
        self.narration = try? c.decodeIfPresent(String.self, forKey: .narration)
        self.strokeIndex = (try? c.decodeIfPresent(Int.self, forKey: .strokeIndex)) ?? 0
        self.cx = (try? c.decodeIfPresent(Double.self, forKey: .cx)) ?? 320
        self.cy = (try? c.decodeIfPresent(Double.self, forKey: .cy)) ?? 190
        self.cxNorm = (try? c.decodeIfPresent(Double.self, forKey: .cxNorm)) ?? 0.5
        self.cyNorm = (try? c.decodeIfPresent(Double.self, forKey: .cyNorm)) ?? 0.5
        self.color = try? c.decodeIfPresent(String.self, forKey: .color)
        self.anchorId = try? c.decodeIfPresent(Int.self, forKey: .anchorId)
        self.anchorRect = try? c.decodeIfPresent(TargetRect.self, forKey: .anchorRect)
    }
}

/// Complete interactive drawing payload emitted by `POST /api/draw` and `WS /ws` (`draw_complete`).
public struct InteractiveDrawingPayload: Sendable, Equatable, Codable {
    public var drawingId: String
    public var prompt: String?
    public var provider: String
    public var model: String?
    public var sourceMode: String
    public var sourceLabel: String?
    public var kind: String
    public var title: String
    public var summary: String?
    public var svg: String
    public var width: Double
    public var height: Double
    public var ttfsMs: Int
    public var totalMs: Int
    public var bytesSentCloud: Int
    public var f13FallbackReason: String?
    public var f13FallbackDetail: String?
    public var parts: [InteractiveDrawingPart]
    public var dsl: DrawingDSLSpec?

    private enum CodingKeys: String, CodingKey {
        case prompt, provider, model, kind, title, summary, svg, width, height, parts, dsl
        case drawingId = "drawing_id"
        case sourceMode = "source_mode"
        case sourceLabel = "source_label"
        case ttfsMs = "ttfs_ms"
        case totalMs = "total_ms"
        case bytesSentCloud = "bytes_sent_cloud"
        case f13FallbackReason = "f13_fallback_reason"
        case f13FallbackDetail = "f13_fallback_detail"
    }

    public init(
        drawingId: String,
        prompt: String? = nil,
        provider: String = "local-dsl",
        model: String? = nil,
        sourceMode: String = "offline",
        sourceLabel: String? = nil,
        kind: String = "diagram",
        title: String = "Visual Explanation",
        summary: String? = nil,
        svg: String = "",
        width: Double = 640,
        height: Double = 380,
        ttfsMs: Int = 0,
        totalMs: Int = 0,
        bytesSentCloud: Int = 0,
        f13FallbackReason: String? = nil,
        f13FallbackDetail: String? = nil,
        parts: [InteractiveDrawingPart] = [],
        dsl: DrawingDSLSpec? = nil
    ) {
        self.drawingId = drawingId
        self.prompt = prompt
        self.provider = provider
        self.model = model
        self.sourceMode = sourceMode
        self.sourceLabel = sourceLabel
        self.kind = kind
        self.title = title
        self.summary = summary
        self.svg = svg
        self.width = width
        self.height = height
        self.ttfsMs = ttfsMs
        self.totalMs = totalMs
        self.bytesSentCloud = bytesSentCloud
        self.f13FallbackReason = f13FallbackReason
        self.f13FallbackDetail = f13FallbackDetail
        self.parts = parts
        self.dsl = dsl
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.drawingId = (try? c.decode(String.self, forKey: .drawingId)) ?? UUID().uuidString
        self.prompt = try? c.decodeIfPresent(String.self, forKey: .prompt)
        self.provider = (try? c.decode(String.self, forKey: .provider)) ?? "local-dsl"
        self.model = try? c.decodeIfPresent(String.self, forKey: .model)
        self.sourceMode = (try? c.decode(String.self, forKey: .sourceMode)) ?? "offline"
        self.sourceLabel = try? c.decodeIfPresent(String.self, forKey: .sourceLabel)
        self.kind = (try? c.decode(String.self, forKey: .kind)) ?? "diagram"
        self.title = (try? c.decode(String.self, forKey: .title)) ?? "Visual Explanation"
        self.summary = try? c.decodeIfPresent(String.self, forKey: .summary)
        self.svg = (try? c.decodeIfPresent(String.self, forKey: .svg)) ?? ""
        self.width = (try? c.decodeIfPresent(Double.self, forKey: .width)) ?? 640
        self.height = (try? c.decodeIfPresent(Double.self, forKey: .height)) ?? 380
        self.ttfsMs = (try? c.decodeIfPresent(Int.self, forKey: .ttfsMs)) ?? 0
        self.totalMs = (try? c.decodeIfPresent(Int.self, forKey: .totalMs)) ?? 0
        self.bytesSentCloud = (try? c.decodeIfPresent(Int.self, forKey: .bytesSentCloud)) ?? 0
        self.f13FallbackReason = try? c.decodeIfPresent(String.self, forKey: .f13FallbackReason)
        self.f13FallbackDetail = try? c.decodeIfPresent(String.self, forKey: .f13FallbackDetail)
        self.parts = (try? c.decodeIfPresent([InteractiveDrawingPart].self, forKey: .parts)) ?? []
        self.dsl = try? c.decodeIfPresent(DrawingDSLSpec.self, forKey: .dsl)
    }

    public var isF13Live: Bool {
        provider.lowercased() == "f13"
    }

    public var hasOnlineFallback: Bool {
        guard let reason = f13FallbackReason?.trimmingCharacters(in: .whitespacesAndNewlines) else {
            return false
        }
        return !reason.isEmpty
    }
}

// MARK: - Lightweight SVG Vector Scene Parser for F13 Live & Progressive SVG Strokes

public struct SimpleSVGColor: Sendable, Equatable {
    public var red: Double
    public var green: Double
    public var blue: Double
    public var alpha: Double

    public init(red: Double, green: Double, blue: Double, alpha: Double = 1.0) {
        self.red = red
        self.green = green
        self.blue = blue
        self.alpha = alpha
    }

    public static func parse(_ raw: String?) -> SimpleSVGColor? {
        guard let raw = raw?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased(),
              !raw.isEmpty, raw != "none", raw != "transparent", !raw.hasPrefix("url(") else {
            return nil
        }
        if raw == "white" { return SimpleSVGColor(red: 1, green: 1, blue: 1, alpha: 1) }
        if raw == "black" { return SimpleSVGColor(red: 0, green: 0, blue: 0, alpha: 1) }
        if raw.hasPrefix("#") {
            let hex = String(raw.dropFirst())
            if hex.count == 6, let val = UInt32(hex, radix: 16) {
                return SimpleSVGColor(
                    red: Double((val >> 16) & 0xFF) / 255.0,
                    green: Double((val >> 8) & 0xFF) / 255.0,
                    blue: Double(val & 0xFF) / 255.0
                )
            }
            if hex.count == 3, let val = UInt32(hex, radix: 16) {
                return SimpleSVGColor(
                    red: Double((val >> 8) & 0xF) / 15.0,
                    green: Double((val >> 4) & 0xF) / 15.0,
                    blue: Double(val & 0xF) / 15.0
                )
            }
        }
        if raw.hasPrefix("rgba(") || raw.hasPrefix("rgb(") {
            let inner = raw
                .replacingOccurrences(of: "rgba(", with: "")
                .replacingOccurrences(of: "rgb(", with: "")
                .replacingOccurrences(of: ")", with: "")
            let nums = inner.split(separator: ",").compactMap { Double($0.trimmingCharacters(in: .whitespaces)) }
            if nums.count >= 3 {
                return SimpleSVGColor(
                    red: min(1, max(0, nums[0] / 255.0)),
                    green: min(1, max(0, nums[1] / 255.0)),
                    blue: min(1, max(0, nums[2] / 255.0)),
                    alpha: nums.count >= 4 ? min(1, max(0, nums[3])) : 1.0
                )
            }
        }
        return nil
    }
}

public enum SimpleSVGGeometry: Sendable, Equatable {
    case rect(x: Double, y: Double, w: Double, h: Double, rx: Double)
    case circle(cx: Double, cy: Double, r: Double)
    case ellipse(cx: Double, cy: Double, rx: Double, ry: Double)
    case line(x1: Double, y1: Double, x2: Double, y2: Double)
    case polyline(points: [CGPoint], closed: Bool)
    case path(commands: [SimpleSVGPathOp])
    case text(x: Double, y: Double, content: String, fontSize: Double, centered: Bool)
}

public enum SimpleSVGPathOp: Sendable, Equatable {
    case moveTo(CGPoint)
    case lineTo(CGPoint)
    case quadTo(to: CGPoint, control: CGPoint)
    case cubicTo(to: CGPoint, c1: CGPoint, c2: CGPoint)
    case close
}

public struct SimpleSVGPrimitive: Sendable, Equatable, Identifiable {
    public var id: Int
    public var partId: String?
    public var geometry: SimpleSVGGeometry
    public var fill: SimpleSVGColor?
    public var stroke: SimpleSVGColor?
    public var strokeWidth: Double

    public init(
        id: Int,
        partId: String? = nil,
        geometry: SimpleSVGGeometry,
        fill: SimpleSVGColor? = nil,
        stroke: SimpleSVGColor? = nil,
        strokeWidth: Double = 1.6
    ) {
        self.id = id
        self.partId = partId
        self.geometry = geometry
        self.fill = fill
        self.stroke = stroke
        self.strokeWidth = strokeWidth
    }
}

public struct SimpleSVGScene: Sendable, Equatable {
    public var viewBox: CGRect
    public var primitives: [SimpleSVGPrimitive]

    public init(viewBox: CGRect = CGRect(x: 0, y: 0, width: 640, height: 380), primitives: [SimpleSVGPrimitive] = []) {
        self.viewBox = viewBox
        self.primitives = primitives
    }

    public static func parse(_ rawSVG: String) -> SimpleSVGScene? {
        guard let data = rawSVG.data(using: .utf8), rawSVG.contains("<svg") else { return nil }
        let delegate = _SVGXMLDelegate()
        let parser = XMLParser(data: data)
        parser.delegate = delegate
        _ = parser.parse()
        guard !delegate.primitives.isEmpty else { return nil }
        return SimpleSVGScene(viewBox: delegate.viewBox, primitives: delegate.primitives)
    }

    public static func parsePathOps(_ d: String) -> [SimpleSVGPathOp] {
        var ops: [SimpleSVGPathOp] = []
        let pattern = #"[MmLlHhVvCcQqZz]|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?"#
        guard let regex = try? NSRegularExpression(pattern: pattern) else { return ops }
        let nsRange = NSRange(d.startIndex..<d.endIndex, in: d)
        let tokens = regex.matches(in: d, range: nsRange).compactMap { Range($0.range, in: d).map { String(d[$0]) } }

        var idx = 0
        var cmd: Character = "M"
        var cur = CGPoint.zero
        var start = CGPoint.zero

        func nextNum() -> Double? {
            guard idx < tokens.count, let v = Double(tokens[idx]) else { return nil }
            idx += 1
            return v
        }

        while idx < tokens.count {
            let tok = tokens[idx]
            if tok.count == 1, let ch = tok.first, ch.isLetter {
                cmd = ch
                idx += 1
                if cmd == "Z" || cmd == "z" {
                    ops.append(.close)
                    cur = start
                }
                continue
            }
            switch cmd {
            case "M":
                guard let x = nextNum(), let y = nextNum() else { break }
                cur = CGPoint(x: x, y: y); start = cur
                ops.append(.moveTo(cur)); cmd = "L"
            case "m":
                guard let dx = nextNum(), let dy = nextNum() else { break }
                cur = CGPoint(x: cur.x + dx, y: cur.y + dy); start = cur
                ops.append(.moveTo(cur)); cmd = "l"
            case "L":
                guard let x = nextNum(), let y = nextNum() else { break }
                cur = CGPoint(x: x, y: y); ops.append(.lineTo(cur))
            case "l":
                guard let dx = nextNum(), let dy = nextNum() else { break }
                cur = CGPoint(x: cur.x + dx, y: cur.y + dy); ops.append(.lineTo(cur))
            case "H":
                guard let x = nextNum() else { break }
                cur = CGPoint(x: x, y: cur.y); ops.append(.lineTo(cur))
            case "h":
                guard let dx = nextNum() else { break }
                cur = CGPoint(x: cur.x + dx, y: cur.y); ops.append(.lineTo(cur))
            case "V":
                guard let y = nextNum() else { break }
                cur = CGPoint(x: cur.x, y: y); ops.append(.lineTo(cur))
            case "v":
                guard let dy = nextNum() else { break }
                cur = CGPoint(x: cur.x, y: cur.y + dy); ops.append(.lineTo(cur))
            case "Q":
                guard let cx = nextNum(), let cy = nextNum(), let x = nextNum(), let y = nextNum() else { break }
                cur = CGPoint(x: x, y: y)
                ops.append(.quadTo(to: cur, control: CGPoint(x: cx, y: cy)))
            case "q":
                guard let cx = nextNum(), let cy = nextNum(), let dx = nextNum(), let dy = nextNum() else { break }
                let ctrl = CGPoint(x: cur.x + cx, y: cur.y + cy)
                cur = CGPoint(x: cur.x + dx, y: cur.y + dy)
                ops.append(.quadTo(to: cur, control: ctrl))
            case "C":
                guard let c1x = nextNum(), let c1y = nextNum(), let c2x = nextNum(), let c2y = nextNum(), let x = nextNum(), let y = nextNum() else { break }
                cur = CGPoint(x: x, y: y)
                ops.append(.cubicTo(to: cur, c1: CGPoint(x: c1x, y: c1y), c2: CGPoint(x: c2x, y: c2y)))
            case "c":
                guard let c1x = nextNum(), let c1y = nextNum(), let c2x = nextNum(), let c2y = nextNum(), let dx = nextNum(), let dy = nextNum() else { break }
                let p1 = CGPoint(x: cur.x + c1x, y: cur.y + c1y)
                let p2 = CGPoint(x: cur.x + c2x, y: cur.y + c2y)
                cur = CGPoint(x: cur.x + dx, y: cur.y + dy)
                ops.append(.cubicTo(to: cur, c1: p1, c2: p2))
            default:
                idx += 1
            }
        }
        return ops
    }
}

private final class _SVGXMLDelegate: NSObject, XMLParserDelegate {
    var viewBox = CGRect(x: 0, y: 0, width: 640, height: 380)
    var primitives: [SimpleSVGPrimitive] = []
    private var groupPartStack: [String?] = []
    private var insideDefs = 0
    private var pendingTextAttrs: [String: String]?
    private var pendingTextPart: String?
    private var pendingTextBuf = ""

    private func num(_ s: String?, default def: Double = 0) -> Double {
        guard let s else { return def }
        let cleaned = s.replacingOccurrences(of: "px", with: "").trimmingCharacters(in: .whitespaces)
        return Double(cleaned) ?? def
    }

    func parser(_ parser: XMLParser, didStartElement elementName: String, namespaceURI: String?, qualifiedName qName: String?, attributes: [String: String] = [:]) {
        let tag = elementName.split(separator: ":").last.map(String.init)?.lowercased() ?? elementName.lowercased()
        if tag == "defs" || tag == "pattern" || tag == "style" {
            insideDefs += 1
            return
        }
        guard insideDefs == 0 else { return }

        if tag == "svg" {
            if let vb = attributes["viewBox"] {
                let parts = vb.split(whereSeparator: { $0.isWhitespace || $0 == "," }).compactMap { Double($0) }
                if parts.count == 4, parts[2] > 0, parts[3] > 0 {
                    viewBox = CGRect(x: parts[0], y: parts[1], width: parts[2], height: parts[3])
                    return
                }
            }
            let w = num(attributes["width"], default: 640)
            let h = num(attributes["height"], default: 380)
            if w > 0, h > 0 { viewBox = CGRect(x: 0, y: 0, width: w, height: h) }
            return
        }

        if tag == "g" {
            let pid = attributes["data-part-id"] ?? attributes["id"] ?? groupPartStack.last ?? nil
            groupPartStack.append(pid)
            return
        }

        let currentPart = attributes["data-part-id"] ?? (groupPartStack.last ?? nil)
        let fill = SimpleSVGColor.parse(attributes["fill"])
        let stroke = SimpleSVGColor.parse(attributes["stroke"])
        let sw = max(0.8, num(attributes["stroke-width"], default: 1.6))

        switch tag {
        case "rect":
            let w = num(attributes["width"]), h = num(attributes["height"])
            guard w > 0, h > 0 else { return }
            let x = num(attributes["x"]), y = num(attributes["y"])
            if primitives.isEmpty, x <= 2, y <= 2, w >= viewBox.width * 0.94, h >= viewBox.height * 0.94, stroke == nil {
                return
            }
            primitives.append(SimpleSVGPrimitive(
                id: primitives.count,
                partId: currentPart,
                geometry: .rect(x: x, y: y, w: w, h: h, rx: num(attributes["rx"])),
                fill: fill,
                stroke: stroke,
                strokeWidth: sw
            ))
        case "circle":
            let r = num(attributes["r"])
            guard r > 0 else { return }
            primitives.append(SimpleSVGPrimitive(
                id: primitives.count,
                partId: currentPart,
                geometry: .circle(cx: num(attributes["cx"]), cy: num(attributes["cy"]), r: r),
                fill: fill,
                stroke: stroke,
                strokeWidth: sw
            ))
        case "ellipse":
            let rx = num(attributes["rx"]), ry = num(attributes["ry"])
            guard rx > 0, ry > 0 else { return }
            primitives.append(SimpleSVGPrimitive(
                id: primitives.count,
                partId: currentPart,
                geometry: .ellipse(cx: num(attributes["cx"]), cy: num(attributes["cy"]), rx: rx, ry: ry),
                fill: fill,
                stroke: stroke,
                strokeWidth: sw
            ))
        case "line":
            primitives.append(SimpleSVGPrimitive(
                id: primitives.count,
                partId: currentPart,
                geometry: .line(
                    x1: num(attributes["x1"]),
                    y1: num(attributes["y1"]),
                    x2: num(attributes["x2"]),
                    y2: num(attributes["y2"])
                ),
                fill: nil,
                stroke: stroke ?? SimpleSVGColor(red: 0.31, green: 0.82, blue: 1.0),
                strokeWidth: sw
            ))
        case "polyline", "polygon":
            let nums = (attributes["points"] ?? "")
                .split(whereSeparator: { $0.isWhitespace || $0 == "," })
                .compactMap { Double($0) }
            var pts: [CGPoint] = []
            var i = 0
            while i + 1 < nums.count {
                pts.append(CGPoint(x: nums[i], y: nums[i + 1]))
                i += 2
            }
            guard pts.count >= 2 else { return }
            primitives.append(SimpleSVGPrimitive(
                id: primitives.count,
                partId: currentPart,
                geometry: .polyline(points: pts, closed: tag == "polygon"),
                fill: tag == "polygon" ? fill : nil,
                stroke: stroke,
                strokeWidth: sw
            ))
        case "path":
            guard let d = attributes["d"], !d.isEmpty else { return }
            let ops = SimpleSVGScene.parsePathOps(d)
            guard !ops.isEmpty else { return }
            let resolvedFill = (attributes["fill"] == nil) ? SimpleSVGColor(red: 0.31, green: 0.82, blue: 1.0, alpha: 0.16) : fill
            primitives.append(SimpleSVGPrimitive(
                id: primitives.count,
                partId: currentPart,
                geometry: .path(commands: ops),
                fill: resolvedFill,
                stroke: stroke ?? (resolvedFill == nil ? SimpleSVGColor(red: 0.31, green: 0.82, blue: 1.0) : nil),
                strokeWidth: sw
            ))
        case "text":
            pendingTextAttrs = attributes
            pendingTextPart = currentPart
            pendingTextBuf = ""
        default:
            break
        }
    }

    func parser(_ parser: XMLParser, foundCharacters string: String) {
        if pendingTextAttrs != nil {
            pendingTextBuf += string
        }
    }

    func parser(_ parser: XMLParser, didEndElement elementName: String, namespaceURI: String?, qualifiedName qName: String?) {
        let tag = elementName.split(separator: ":").last.map(String.init)?.lowercased() ?? elementName.lowercased()
        if tag == "defs" || tag == "pattern" || tag == "style" {
            insideDefs = max(0, insideDefs - 1)
            return
        }
        if tag == "g", !groupPartStack.isEmpty {
            _ = groupPartStack.removeLast()
            return
        }
        if tag == "text", let attrs = pendingTextAttrs {
            let trimmed = pendingTextBuf.trimmingCharacters(in: .whitespacesAndNewlines)
            if !trimmed.isEmpty {
                primitives.append(SimpleSVGPrimitive(
                    id: primitives.count,
                    partId: pendingTextPart,
                    geometry: .text(
                        x: num(attrs["x"]),
                        y: num(attrs["y"]),
                        content: trimmed,
                        fontSize: max(8, num(attrs["font-size"], default: 11.5)),
                        centered: attrs["text-anchor"] == "middle"
                    ),
                    fill: SimpleSVGColor.parse(attrs["fill"]) ?? SimpleSVGColor(red: 0.92, green: 0.96, blue: 1.0)
                ))
            }
            pendingTextAttrs = nil
            pendingTextPart = nil
            pendingTextBuf = ""
        }
    }
}

/// Pure state machine managing progressive draw-on streaming & active part spotlighting.
public struct DrawingOverlayState: Sendable, Equatable {
    public var isStreaming: Bool = false
    public var streamedStrokeCount: Int = 0
    public var streamedShapes: [DrawingDSLShape] = []
    public var partialSvg: String?
    public var streamingProvider: String?
    public var fallbackReason: String?
    public var activeDrawing: InteractiveDrawingPayload?
    public var highlightedPartId: String?

    public init(
        isStreaming: Bool = false,
        streamedStrokeCount: Int = 0,
        streamedShapes: [DrawingDSLShape] = [],
        partialSvg: String? = nil,
        streamingProvider: String? = nil,
        fallbackReason: String? = nil,
        activeDrawing: InteractiveDrawingPayload? = nil,
        highlightedPartId: String? = nil
    ) {
        self.isStreaming = isStreaming
        self.streamedStrokeCount = streamedStrokeCount
        self.streamedShapes = streamedShapes
        self.partialSvg = partialSvg
        self.streamingProvider = streamingProvider
        self.fallbackReason = fallbackReason
        self.activeDrawing = activeDrawing
        self.highlightedPartId = highlightedPartId
    }

    public var isVisible: Bool {
        isStreaming || activeDrawing != nil
    }

    public var hasFallbackBadge: Bool {
        if activeDrawing?.hasOnlineFallback == true {
            return true
        }
        guard let reason = fallbackReason?.trimmingCharacters(in: .whitespacesAndNewlines) else {
            return false
        }
        return !reason.isEmpty
    }

    public var activePart: InteractiveDrawingPart? {
        guard let parts = activeDrawing?.parts, !parts.isEmpty else { return nil }
        if let highlightedPartId, let found = parts.first(where: { $0.id == highlightedPartId }) {
            return found
        }
        return parts.first
    }

    public mutating func beginStream(provider: String? = nil, fallbackReason: String? = nil) {
        isStreaming = true
        streamedStrokeCount = 0
        streamedShapes = []
        partialSvg = nil
        activeDrawing = nil
        highlightedPartId = nil
        streamingProvider = provider
        if let fallbackReason, !fallbackReason.isEmpty {
            self.fallbackReason = fallbackReason
        } else if provider != "local-dsl" {
            self.fallbackReason = nil
        }
    }

    public mutating func recordStroke(
        index: Int?,
        shape: DrawingDSLShape? = nil,
        partialSvg: String? = nil,
        provider: String? = nil,
        fallbackReason: String? = nil
    ) {
        isStreaming = true
        if let index {
            streamedStrokeCount = max(streamedStrokeCount, index + 1)
        } else {
            streamedStrokeCount += 1
        }
        if let shape {
            streamedShapes.append(shape)
        }
        if let partialSvg, !partialSvg.isEmpty {
            self.partialSvg = partialSvg
        }
        if let provider, !provider.isEmpty {
            self.streamingProvider = provider
        }
        if let fallbackReason, !fallbackReason.isEmpty {
            self.fallbackReason = fallbackReason
        }
    }

    public mutating func complete(with drawing: InteractiveDrawingPayload) {
        isStreaming = false
        activeDrawing = drawing
        highlightedPartId = drawing.parts.first?.id
        streamedStrokeCount = max(streamedStrokeCount, drawing.parts.count)
        if let reason = drawing.f13FallbackReason, !reason.isEmpty {
            fallbackReason = reason
        }
    }

    public mutating func highlight(partId: String?) {
        highlightedPartId = partId
    }

    public mutating func clear() {
        isStreaming = false
        streamedStrokeCount = 0
        streamedShapes = []
        partialSvg = nil
        streamingProvider = nil
        fallbackReason = nil
        activeDrawing = nil
        highlightedPartId = nil
    }
}
