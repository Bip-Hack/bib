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
        self.svg = (try? c.decode(String.self, forKey: .svg)) ?? ""
        self.width = (try? c.decodeIfPresent(Double.self, forKey: .width)) ?? 640
        self.height = (try? c.decodeIfPresent(Double.self, forKey: .height)) ?? 380
        self.ttfsMs = (try? c.decodeIfPresent(Int.self, forKey: .ttfsMs)) ?? 0
        self.totalMs = (try? c.decodeIfPresent(Int.self, forKey: .totalMs)) ?? 0
        self.bytesSentCloud = (try? c.decodeIfPresent(Int.self, forKey: .bytesSentCloud)) ?? 0
        self.parts = (try? c.decodeIfPresent([InteractiveDrawingPart].self, forKey: .parts)) ?? []
        self.dsl = try? c.decodeIfPresent(DrawingDSLSpec.self, forKey: .dsl)
    }

    public var isF13Live: Bool {
        provider.lowercased() == "f13"
    }
}

/// Pure state machine managing progressive draw-on streaming & active part spotlighting.
public struct DrawingOverlayState: Sendable, Equatable {
    public var isStreaming: Bool = false
    public var streamedStrokeCount: Int = 0
    public var activeDrawing: InteractiveDrawingPayload?
    public var highlightedPartId: String?

    public init(
        isStreaming: Bool = false,
        streamedStrokeCount: Int = 0,
        activeDrawing: InteractiveDrawingPayload? = nil,
        highlightedPartId: String? = nil
    ) {
        self.isStreaming = isStreaming
        self.streamedStrokeCount = streamedStrokeCount
        self.activeDrawing = activeDrawing
        self.highlightedPartId = highlightedPartId
    }

    public var isVisible: Bool {
        isStreaming || activeDrawing != nil
    }

    public var activePart: InteractiveDrawingPart? {
        guard let parts = activeDrawing?.parts, !parts.isEmpty else { return nil }
        if let highlightedPartId, let found = parts.first(where: { $0.id == highlightedPartId }) {
            return found
        }
        return parts.first
    }

    public mutating func beginStream() {
        isStreaming = true
        streamedStrokeCount = 0
    }

    public mutating func recordStroke(index: Int?) {
        isStreaming = true
        if let index {
            streamedStrokeCount = max(streamedStrokeCount, index + 1)
        } else {
            streamedStrokeCount += 1
        }
    }

    public mutating func complete(with drawing: InteractiveDrawingPayload) {
        isStreaming = false
        activeDrawing = drawing
        highlightedPartId = drawing.parts.first?.id
        streamedStrokeCount = max(streamedStrokeCount, drawing.parts.count)
    }

    public mutating func highlight(partId: String?) {
        highlightedPartId = partId
    }

    public mutating func clear() {
        isStreaming = false
        streamedStrokeCount = 0
        activeDrawing = nil
        highlightedPartId = nil
    }
}
