import BipOverlayCore
import CoreGraphics
import XCTest

final class CoordinateAndAnchorTests: XCTestCase {
    private let mapper = SemanticAnchorMapper()
    private let formatter = BadgeTextFormatter()
    private let mainScreen = ScreenGeometry(size: CGSize(width: 1440, height: 900))

    func testPrimaryAndMultiDisplayCoordinateConversion() {
        // Primary display (1440x900) in AppKit coords: (0, 0, 1440, 900)
        let primary = ScreenGeometry.fromAppKit(
            screenFrame: CGRect(x: 0, y: 0, width: 1440, height: 900),
            primaryDisplayHeight: 900
        )
        XCTAssertEqual(primary.globalTopLeftOrigin, .zero)
        XCTAssertEqual(primary.toLocal(point: PointPayload(x: 412, y: 188)), PointPayload(x: 412, y: 188))

        // Secondary display to the right of primary: AppKit (1440, 0, 1920, 1080), primary height 900
        // Top edge in AppKit is 1080 -> global AX top edge is 900 - 1080 = -180.
        let rightDisplay = ScreenGeometry.fromAppKit(
            screenFrame: CGRect(x: 1440, y: 0, width: 1920, height: 1080),
            primaryDisplayHeight: 900
        )
        XCTAssertEqual(rightDisplay.globalTopLeftOrigin, CGPoint(x: 1440, y: -180))
        let localRect = rightDisplay.toLocal(rect: RectPayload(x: 1640, y: -80, w: 120, h: 40))
        XCTAssertEqual(localRect, RectPayload(x: 200, y: 100, w: 120, h: 40))

        // Secondary display stacked directly above primary: AppKit (0, 900, 1440, 900)
        let topDisplay = ScreenGeometry.fromAppKit(
            screenFrame: CGRect(x: 0, y: 900, width: 1440, height: 900),
            primaryDisplayHeight: 900
        )
        XCTAssertEqual(topDisplay.globalTopLeftOrigin, CGPoint(x: 0, y: -900))
        XCTAssertEqual(topDisplay.toLocal(point: PointPayload(x: 500, y: -450)), PointPayload(x: 500, y: 450))
    }

    func testCursorClampingKeepsCoordinatesInsideBounds() {
        let clampedLow = mainScreen.clampCursor(PointPayload(x: -40, y: -10), margin: 24)
        XCTAssertEqual(clampedLow, PointPayload(x: 24, y: 24))

        let clampedHigh = mainScreen.clampCursor(PointPayload(x: 2500, y: 1200), margin: 24)
        XCTAssertEqual(clampedHigh, PointPayload(x: 1416, y: 876))
    }

    func testAll21ToolsHaveSemanticAnchorsAcrossAllZones() {
        let expectedZones: [(String, AnchorZone)] = [
            // Menu bar (1)
            ("invoke_menu", .menuBar),
            // Control Center (3)
            ("system_toggle", .controlCenter),
            ("set_volume", .controlCenter),
            ("media_control", .controlCenter),
            // Launch center (4)
            ("open_app", .launchCenter),
            ("quit_app", .launchCenter),
            ("find_files", .launchCenter),
            ("open_file", .launchCenter),
            // Productivity / Timer top-right (4)
            ("create_reminder", .productivityTopRight),
            ("create_event", .productivityTopRight),
            ("create_note", .productivityTopRight),
            ("start_timer", .productivityTopRight),
            // Browser / Answer top-center (3)
            ("open_url", .browserTopCenter),
            ("web_search", .browserTopCenter),
            ("web_answer", .browserTopCenter),
            // Spatial / UI / Escalation (6)
            ("arrange_window", .snapZone),
            ("scroll", .screenCenter),
            ("press_keys", .screenCenter),
            ("click", .targetElement),
            ("type_text", .targetElement),
            ("escalate", .targetElement),
        ]

        XCTAssertEqual(expectedZones.count, 21, "All 21 Bip tools must be mapped")

        for (tool, expectedZone) in expectedZones {
            XCTAssertEqual(mapper.anchorZone(for: tool), expectedZone, "Wrong zone for \(tool)")
            let pt = mapper.anchorPoint(forTool: tool, in: mainScreen)
            XCTAssertTrue(pt.x > 0 && pt.x < mainScreen.width, "Anchor X out of bounds for \(tool)")
            XCTAssertTrue(pt.y > 0 && pt.y < mainScreen.height, "Anchor Y out of bounds for \(tool)")
            XCTAssertFalse(mapper.symbolName(forTool: tool).isEmpty)
        }

        // Verify exact semantic percentages/coordinates for the 5 non-rect zones
        let menuPt = mapper.anchorPoint(for: .menuBar, in: mainScreen)
        XCTAssertEqual(menuPt.x, 1440 * 0.14, accuracy: 0.1)
        XCTAssertEqual(menuPt.y, 36.0, accuracy: 0.1)

        let ccPt = mapper.anchorPoint(for: .controlCenter, in: mainScreen)
        XCTAssertEqual(ccPt.x, 1440 * 0.88, accuracy: 0.1)
        XCTAssertEqual(ccPt.y, 44.0, accuracy: 0.1)

        let launchPt = mapper.anchorPoint(for: .launchCenter, in: mainScreen)
        XCTAssertEqual(launchPt.x, 1440 * 0.50, accuracy: 0.1)
        XCTAssertEqual(launchPt.y, 900 * 0.24, accuracy: 0.1)

        let prodPt = mapper.anchorPoint(for: .productivityTopRight, in: mainScreen)
        XCTAssertEqual(prodPt.x, 1440 * 0.82, accuracy: 0.1)
        XCTAssertEqual(prodPt.y, 900 * 0.18, accuracy: 0.1)

        let browserPt = mapper.anchorPoint(for: .browserTopCenter, in: mainScreen)
        XCTAssertEqual(browserPt.x, 1440 * 0.50, accuracy: 0.1)
        XCTAssertEqual(browserPt.y, 900 * 0.16, accuracy: 0.1)
    }

    func testSnapZoneRectanglesAreDistinctAndNonOverlappingForHalves() {
        let left = mapper.snapZoneRect(layout: "left_half", in: mainScreen)
        let right = mapper.snapZoneRect(layout: "right_half", in: mainScreen)
        let maxRect = mapper.snapZoneRect(layout: "maximize", in: mainScreen)
        let center = mapper.snapZoneRect(layout: "center", in: mainScreen)
        let nextDisplay = mapper.snapZoneRect(layout: "next_display", in: mainScreen)

        XCTAssertTrue(left.isValid && right.isValid && maxRect.isValid && center.isValid && nextDisplay.isValid)
        XCTAssertLessThan(left.x + left.w, right.x, "left_half and right_half must not overlap")
        XCTAssertGreaterThan(maxRect.w, left.w * 1.9)
        XCTAssertEqual(center.center.x, mainScreen.width / 2.0, accuracy: 1.0)
        XCTAssertGreaterThan(nextDisplay.center.x, mainScreen.width * 0.80)
    }

    func testBadgeTextDerivationAndExplicitOverride() {
        XCTAssertEqual(
            formatter.badge(for: ToolEvent(tool: "system_toggle", args: ["target": .string("dark_mode"), "state": .string("on")])),
            "Dark Mode ON"
        )
        XCTAssertEqual(
            formatter.badge(for: ToolEvent(tool: "set_volume", args: ["level": .int(25)])),
            "Volume 25%"
        )
        XCTAssertEqual(
            formatter.badge(for: ToolEvent(tool: "start_timer", args: ["seconds": .int(300)])),
            "Timer 5:00"
        )
        XCTAssertEqual(
            formatter.badge(for: ToolEvent(tool: "create_reminder", args: ["time": .string("13:15")])),
            "Reminder 13:15"
        )
        XCTAssertEqual(
            formatter.badge(for: ToolEvent(tool: "open_app", args: ["app": .string("Chrome")])),
            "Opening Chrome"
        )
        XCTAssertEqual(
            formatter.badge(for: ToolEvent(tool: "escalate", redactedPIIBoxes: 2)),
            "2 PII boxes redacted locally -> Gemini 4"
        )
        XCTAssertEqual(
            formatter.badge(for: ToolEvent(tool: "web_answer", badgeText: "Tavily Cache · 4 ms")),
            "Tavily Cache · 4 ms"
        )
    }
}
