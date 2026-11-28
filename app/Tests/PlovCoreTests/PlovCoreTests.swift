import CoreGraphics
import Foundation
import PlovCore
import Testing

@Suite("PlovCore")
struct PlovCoreTests {
    @Test("Decodes engine WebSocket event with w/h target_rect")
    func decodesEngineEventShortRectKeys() throws {
        let payload = """
        {
          "state": "working",
          "beam": "active",
          "action": "click",
          "target_rect": { "x": 420, "y": 180, "w": 160, "h": 40 },
          "latency_ms": 239,
          "speech": "Clicking Search bar",
          "model": "qwen3.5-0.8b-distil"
        }
        """

        let event = try JSONDecoder().decode(PlovEvent.self, from: Data(payload.utf8))
        #expect(event.state == .working)
        #expect(event.beam == .active)
        #expect(event.action == "click")
        #expect(event.targetRect == TargetRect(x: 420, y: 180, width: 160, height: 40))
        #expect(event.latencyMs == 239)
        #expect(event.speech == "Clicking Search bar")
        #expect(event.model == "qwen3.5-0.8b-distil")
    }

    @Test("Synthesizes target rect from bare x/y coordinates and promotes base model to amber beam")
    func synthesizesPointRectAndBaseBeam() throws {
        let payload = """
        {
          "state": "working",
          "beam": "active",
          "x": 500,
          "y": 300,
          "latency_ms": 312.6,
          "model": "base-0.8b"
        }
        """

        let event = try JSONDecoder().decode(PlovEvent.self, from: Data(payload.utf8))
        #expect(event.beam == .base)
        #expect(event.latencyMs == 313)
        #expect(event.targetRect == TargetRect(x: 476, y: 276, width: 48, height: 48))
    }

    @Test("Maps CG top-left rects onto primary and stacked secondary screens")
    func mapsMultiScreenCoordinates() throws {
        // Primary display: 1728x1117 at (0, 0).
        let primaryFrame = CGRect(x: 0, y: 0, width: 1728, height: 1117)
        let primaryRect = CGRect(x: 100, y: 80, width: 200, height: 44)

        let mappedPrimary = try #require(
            ScreenCoordinateMapper.cgRectToOverlayLocal(
                primaryRect,
                screenFrame: primaryFrame,
                primaryScreenHeight: primaryFrame.height
            )
        )
        #expect(mappedPrimary == CGRect(x: 100, y: 80, width: 200, height: 44))

        // Secondary display placed directly to the right, 2560x1440 aligned at top (AppKit y = 1117 - 1440 = -323).
        let secondaryFrame = CGRect(x: 1728, y: -323, width: 2560, height: 1440)
        let secondaryRect = CGRect(x: 1900, y: 120, width: 140, height: 36)

        let mappedSecondary = try #require(
            ScreenCoordinateMapper.cgRectToOverlayLocal(
                secondaryRect,
                screenFrame: secondaryFrame,
                primaryScreenHeight: primaryFrame.height
            )
        )
        #expect(mappedSecondary == CGRect(x: 172, y: 120, width: 140, height: 36))

        // Should not render on primary screen when exclusively on secondary.
        #expect(
            ScreenCoordinateMapper.cgRectToOverlayLocal(
                secondaryRect,
                screenFrame: primaryFrame,
                primaryScreenHeight: primaryFrame.height
            ) == nil
        )
    }
}
