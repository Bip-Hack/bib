import Foundation
import PlovCore
import Testing

@Suite("DrawingOverlay")
struct DrawingOverlayTests {
    @Test("Decodes draw_complete WebSocket event with DSL shapes, parts, and latency metrics")
    func decodesDrawCompleteEvent() throws {
        let json = """
        {
          "type": "draw_complete",
          "state": "default",
          "beam": "done",
          "action": "draw",
          "drawing_id": "draw-91ab23",
          "speech": "Users own Orders via user_id foreign key.",
          "latency_ms": 212,
          "drawing": {
            "drawing_id": "draw-91ab23",
            "prompt": "Explain how these tables relate",
            "provider": "local-dsl",
            "model": "Qwen3.5-4B",
            "source_mode": "offline",
            "source_label": "OFFLINE · Qwen3.5-4B DSL",
            "kind": "schema",
            "title": "Table Relationships",
            "summary": "Users own Orders via user_id.",
            "svg": "<svg viewBox=\\"0 0 640 380\\"></svg>",
            "width": 640,
            "height": 380,
            "ttfs_ms": 68,
            "total_ms": 212,
            "bytes_sent_cloud": 0,
            "parts": [
              {
                "id": "p1",
                "name": "users",
                "narration": "users holds primary key id.",
                "stroke_index": 0,
                "cx": 120,
                "cy": 180,
                "cx_norm": 0.1875,
                "cy_norm": 0.4737,
                "color": "ocean",
                "anchor_id": 7,
                "anchor_rect": { "x": 100, "y": 200, "w": 180, "h": 40 }
              },
              {
                "id": "p2",
                "name": "orders",
                "narration": "orders references users.id.",
                "stroke_index": 1,
                "cx": 360,
                "cy": 180,
                "cx_norm": 0.5625,
                "cy_norm": 0.4737,
                "color": "emerald"
              }
            ],
            "dsl": {
              "kind": "schema",
              "title": "Table Relationships",
              "canvas": { "w": 640, "h": 380 },
              "parts": [
                {
                  "id": "p1",
                  "label": "users",
                  "narration": "users holds primary key id.",
                  "anchor_id": 7,
                  "shapes": [
                    { "type": "box", "color": "ocean", "x": 40, "y": 120, "w": 160, "h": 90, "title": "users" }
                  ]
                }
              ]
            }
          }
        }
        """

        let event = try JSONDecoder().decode(PlovEvent.self, from: Data(json.utf8))
        #expect(event.eventType == "draw_complete")
        #expect(event.beam == .done)
        #expect(event.drawing?.drawingId == "draw-91ab23")
        #expect(event.drawing?.isF13Live == false)
        #expect(event.drawing?.ttfsMs == 68)
        #expect(event.drawing?.bytesSentCloud == 0)
        #expect(event.drawing?.parts.count == 2)
        #expect(event.drawing?.parts.first?.anchorId == 7)
        #expect(event.drawing?.parts.first?.anchorRect?.width == 180)
        #expect(event.drawing?.dsl?.parts.first?.shapes.first?.type == "box")
    }

    @Test("DrawingOverlayState tracks progressive strokes, part highlighting, and clear")
    func tracksProgressiveStreamAndHighlight() {
        var state = DrawingOverlayState()
        #expect(!state.isVisible)

        state.beginStream()
        #expect(state.isVisible)
        #expect(state.isStreaming)
        #expect(state.streamedStrokeCount == 0)

        state.recordStroke(index: 0)
        state.recordStroke(index: 2)
        #expect(state.streamedStrokeCount == 3)

        let payload = InteractiveDrawingPayload(
            drawingId: "draw-f13-1",
            provider: "f13",
            sourceMode: "online",
            title: "Code Flow",
            ttfsMs: 410,
            totalMs: 1650,
            bytesSentCloud: 184,
            parts: [
                InteractiveDrawingPart(id: "p1", name: "Parser", narration: "Parses input"),
                InteractiveDrawingPart(id: "p2", name: "Router", narration: "Routes request"),
            ]
        )
        state.complete(with: payload)
        #expect(!state.isStreaming)
        #expect(state.activeDrawing?.isF13Live == true)
        #expect(state.activePart?.id == "p1")

        state.highlight(partId: "p2")
        #expect(state.activePart?.id == "p2")
        #expect(state.activePart?.name == "Router")

        state.clear()
        #expect(!state.isVisible)
        #expect(state.activeDrawing == nil)
    }
}
