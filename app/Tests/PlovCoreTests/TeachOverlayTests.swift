import CoreGraphics
import Foundation
import PlovCore
import Testing

@Suite("TeachOverlay")
struct TeachOverlayTests {
    @Test("Decodes teach_steps and all annotation kind aliases while preserving Contract v2 compatibility")
    func decodesTeachEventAndAliases() throws {
        let teachPayload = """
        {
          "state": "default",
          "beam": "active",
          "action": "teach",
          "teach_session_id": "teach_abc123",
          "teach_goal": "Export document as PDF",
          "teach_active_step": 0,
          "target_rect": { "x": 120, "y": 80, "w": 90, "h": 28 },
          "teach_steps": [
            {
              "step": 1,
              "title": "Click File",
              "instruction": "Open the File menu",
              "action": "click",
              "target_id": 4,
              "target_label": "File",
              "rect": { "x": 120, "y": 80, "width": 90, "height": 28 },
              "status": "active",
              "kind": "ring"
            },
            {
              "step": 2,
              "title": "Choose PDF",
              "instruction": "Select Export as PDF",
              "action": "click",
              "target_id": 9,
              "target_label": "Export as PDF",
              "rect": { "x": 140, "y": 148, "width": 160, "height": 26 },
              "status": "upcoming",
              "kind": "spotlight"
            }
          ],
          "annotations": [
            {
              "id": "a1",
              "type": "circle",
              "step": 1,
              "rect": { "x": 120, "y": 80, "width": 90, "height": 28 },
              "status": "active",
              "color": "ocean"
            },
            {
              "id": "a2",
              "type": "highlight",
              "step": 2,
              "rect": { "x": 140, "y": 148, "width": 160, "height": 26 },
              "status": "upcoming",
              "color": "ocean"
            },
            {
              "id": "a3",
              "type": "arrow",
              "step": 2,
              "from_rect": { "x": 120, "y": 80, "width": 90, "height": 28 },
              "rect": { "x": 140, "y": 148, "width": 160, "height": 26 },
              "status": "upcoming",
              "color": "ocean"
            },
            {
              "id": "a4",
              "type": "step_badge",
              "step": 1,
              "rect": { "x": 120, "y": 80, "width": 90, "height": 28 },
              "label": "1. Click File",
              "status": "active",
              "color": "ocean"
            }
          ]
        }
        """

        let event = try JSONDecoder().decode(PlovEvent.self, from: Data(teachPayload.utf8))
        #expect(event.action == "teach")
        #expect(event.teachSessionId == "teach_abc123")
        #expect(event.teachGoal == "Export document as PDF")
        #expect(event.teachActiveStep == 0)
        #expect(event.teachSteps.count == 2)
        #expect(event.teachSteps[0].rect == TargetRect(x: 120, y: 80, width: 90, height: 28))
        #expect(event.annotations.count == 4)
        #expect(event.annotations[0].kind == .ring)
        #expect(event.annotations[1].kind == .spotlight)
        #expect(event.annotations[2].kind == .arrow)
        #expect(event.annotations[2].fromRect == TargetRect(x: 120, y: 80, width: 90, height: 28))
        #expect(event.annotations[3].kind == .stepBadge)
        #expect(event.annotations[3].label == "1. Click File")

        // Legacy Contract v2 payload without teach fields must decode cleanly with empty arrays.
        let legacyPayload = """
        {
          "state": "default",
          "beam": "done",
          "action": "point",
          "target_rect": { "x": 40, "y": 60, "w": 100, "h": 30 }
        }
        """
        let legacy = try JSONDecoder().decode(PlovEvent.self, from: Data(legacyPayload.utf8))
        #expect(legacy.teachSteps.isEmpty)
        #expect(legacy.annotations.isEmpty)
        #expect(legacy.teachSessionId == nil)
    }

    @Test("Maps AX top-left rects and AppKit mouse coordinates accurately across notched & multi-monitor layouts")
    func mapsCoordinatesAcrossNotchedAndMultiMonitorDisplays() throws {
        // Primary notched MacBook Pro 16" (1728x1117 points, 2x Retina backing scale uses identical point space).
        let primaryFrame = CGRect(x: 0, y: 0, width: 1728, height: 1117)
        // Secondary external 4K scaled display (2560x1440 points) positioned ABOVE primary (AppKit y = 1117).
        let upperFrame = CGRect(x: -416, y: 1117, width: 2560, height: 1440)

        // AX rect on the upper display: top of upper display in CG coords is primaryHeight - upperFrame.maxY = 1117 - 2557 = -1440.
        let upperAXRect = CGRect(x: 100, y: -1200, width: 180, height: 40)
        let localOnUpper = try #require(
            ScreenCoordinateMapper.cgRectToOverlayLocal(
                upperAXRect,
                screenFrame: upperFrame,
                primaryScreenHeight: primaryFrame.height
            )
        )
        #expect(localOnUpper == CGRect(x: 516, y: 240, width: 180, height: 40))

        // Must not leak onto primary screen.
        #expect(
            ScreenCoordinateMapper.cgRectToOverlayLocal(
                upperAXRect,
                screenFrame: primaryFrame,
                primaryScreenHeight: primaryFrame.height
            ) == nil
        )

        // AppKit <-> CG global round-trip (used for passive click-through hit-testing).
        let appKitClick = CGPoint(x: 640, y: 817) // 300 pt down from top of 1117 pt primary screen
        let cgClick = ScreenCoordinateMapper.appKitPointToCGGlobal(appKitClick, primaryScreenHeight: primaryFrame.height)
        #expect(cgClick == CGPoint(x: 640, y: 300))
        let backToAppKit = ScreenCoordinateMapper.cgPointToAppKitGlobal(cgClick, primaryScreenHeight: primaryFrame.height)
        #expect(backToAppKit == appKitClick)

        // Safe bounds respect MacBook notch top inset.
        let safe = ScreenCoordinateMapper.safeOverlayBounds(
            screenSize: primaryFrame.size,
            topSafeInset: 38,
            edgeMargin: 12
        )
        #expect(safe.minY == 50)
        #expect(safe.minX == 12)
        #expect(safe.maxX == 1716)
        #expect(safe.maxY == 1105)
    }

    @Test("Curved Bezier arrow attaches outside target perimeter, stays in-bounds, and produces valid arrowhead")
    func curvedArrowGeometryInvariants() {
        let screenSize = CGSize(width: 1440, height: 900)
        let fromRect = CGRect(x: 200, y: 220, width: 140, height: 36)
        let targetRect = CGRect(x: 620, y: 460, width: 180, height: 44)

        let arrow = AnnotationGeometry.curvedArrow(
            fromRect: fromRect,
            to: targetRect,
            screenSize: screenSize,
            topSafeInset: 38,
            targetPadding: 10
        )

        // Start and end match quadratic Bezier endpoints at t = 0 and t = 1.
        #expect(arrow.samplePoint(at: 0) == arrow.start)
        #expect(arrow.samplePoint(at: 1) == arrow.end)

        // Arrowhead must terminate outside the actual target button (never covering its interior).
        #expect(!targetRect.contains(arrow.end))

        // Midpoint should curve away from the straight chord (non-zero perpendicular lift).
        let chordMid = CGPoint(x: (arrow.start.x + arrow.end.x) * 0.5, y: (arrow.start.y + arrow.end.y) * 0.5)
        let curveMid = arrow.samplePoint(at: 0.5)
        #expect(hypot(curveMid.x - chordMid.x, curveMid.y - chordMid.y) > 8)

        // Both arrowhead wings must lie behind the tip along the incoming tangent.
        let leftDist = hypot(arrow.leftWing.x - arrow.end.x, arrow.leftWing.y - arrow.end.y)
        let rightDist = hypot(arrow.rightWing.x - arrow.end.x, arrow.rightWing.y - arrow.end.y)
        #expect(abs(leftDist - 12) < 0.01)
        #expect(abs(rightDist - 12) < 0.01)

        // Edge case: arrow targeting near top-right corner stays inside screen bounds.
        let cornerTarget = CGRect(x: 1320, y: 54, width: 100, height: 30)
        let cornerArrow = AnnotationGeometry.curvedArrow(
            fromRect: nil,
            to: cornerTarget,
            defaultOrigin: CGPoint(x: 720, y: 60),
            screenSize: screenSize,
            topSafeInset: 38
        )
        let fullBounds = CGRect(origin: .zero, size: screenSize)
        #expect(fullBounds.contains(cornerArrow.start))
        #expect(fullBounds.contains(cornerArrow.control))
        #expect(fullBounds.contains(cornerArrow.end))
    }

    @Test("Arrow draw-on: partial shaft follows the full curve and the head rides the tip")
    func curvedArrowDrawOnGeometry() {
        let arrow = AnnotationGeometry.curvedArrow(
            fromRect: CGRect(x: 200, y: 220, width: 140, height: 36),
            to: CGRect(x: 620, y: 460, width: 180, height: 44),
            screenSize: CGSize(width: 1440, height: 900),
            topSafeInset: 38
        )
        func near(_ a: CGPoint, _ b: CGPoint) -> Bool { hypot(a.x - b.x, a.y - b.y) < 0.01 }

        // Sub-curve control collapses to the start at t = 0 and equals the full control at t = 1.
        #expect(near(arrow.partialControlPoint(upTo: 0), arrow.start))
        #expect(near(arrow.partialControlPoint(upTo: 1), arrow.control))

        // The midpoint of the [0, 0.5] sub-curve matches the full curve at t = 0.25.
        let half = arrow.partialControlPoint(upTo: 0.5)
        let tip = arrow.samplePoint(at: 0.5)
        let subMid = CGPoint(
            x: 0.25 * arrow.start.x + 0.5 * half.x + 0.25 * tip.x,
            y: 0.25 * arrow.start.y + 0.5 * half.y + 0.25 * tip.y
        )
        #expect(near(subMid, arrow.samplePoint(at: 0.25)))

        // At t = 1 the riding head is exactly the final arrowhead.
        #expect(abs(arrow.tangentAngle(at: 1) - arrow.tipAngleRadians) < 0.0001)
        let finalWings = arrow.headWings(at: 1)
        #expect(near(finalWings.left, arrow.leftWing))
        #expect(near(finalWings.right, arrow.rightWing))

        // Scale 0 collapses the head onto the tip.
        let hidden = arrow.headWings(at: 0.4, scale: 0)
        #expect(near(hidden.left, arrow.samplePoint(at: 0.4)))
        #expect(near(hidden.right, arrow.samplePoint(at: 0.4)))
    }

    @Test("Organic ring geometry encloses target rect with smooth overstroke waypoints")
    func organicRingWrapsTarget() {
        let target = CGRect(x: 400, y: 300, width: 160, height: 38)
        let ring = AnnotationGeometry.organicRing(around: target, seed: 2, paddingX: 12, paddingY: 8)

        #expect(ring.points.count >= 30)
        #expect(ring.boundingRect.contains(target))
        #expect(ring.boundingRect.width == target.width + 24)
        #expect(ring.boundingRect.height == target.height + 16)
    }

    @Test("Step badge placement clamps inside safe notch bounds, never covers target, and avoids sibling collisions")
    func stepBadgeClampingAndDeconfliction() {
        let screenSize = CGSize(width: 1440, height: 900)
        let topSafeInset: CGFloat = 38
        let safeBounds = ScreenCoordinateMapper.safeOverlayBounds(
            screenSize: screenSize,
            topSafeInset: topSafeInset,
            edgeMargin: 12
        )
        let badgeSize = CGSize(width: 170, height: 30)

        // 1. Target right under the MacBook notch / menu bar -> cannot place above, must place right or below.
        let topEdgeTarget = CGRect(x: 640, y: 46, width: 140, height: 28)
        let topPlaced = AnnotationGeometry.placeStepBadge(
            for: topEdgeTarget,
            badgeSize: badgeSize,
            screenSize: screenSize,
            topSafeInset: topSafeInset
        )
        #expect(safeBounds.contains(topPlaced.frame))
        #expect(!topPlaced.frame.intersects(topEdgeTarget))
        #expect(topPlaced.side != .above)

        // 2. Target flush against bottom-right corner -> must stay strictly on-screen and not cover button.
        let bottomRightTarget = CGRect(x: 1310, y: 844, width: 120, height: 36)
        let brPlaced = AnnotationGeometry.placeStepBadge(
            for: bottomRightTarget,
            badgeSize: badgeSize,
            screenSize: screenSize,
            topSafeInset: topSafeInset
        )
        #expect(safeBounds.contains(brPlaced.frame))
        #expect(!brPlaced.frame.intersects(bottomRightTarget))

        // 3. Two adjacent buttons -> second badge must avoid overlapping the first badge.
        let firstButton = CGRect(x: 300, y: 360, width: 120, height: 34)
        let secondButton = CGRect(x: 320, y: 396, width: 120, height: 34)
        let firstPlaced = AnnotationGeometry.placeStepBadge(
            for: firstButton,
            badgeSize: badgeSize,
            screenSize: screenSize,
            topSafeInset: topSafeInset
        )
        let secondPlaced = AnnotationGeometry.placeStepBadge(
            for: secondButton,
            badgeSize: badgeSize,
            screenSize: screenSize,
            topSafeInset: topSafeInset,
            avoiding: [firstPlaced.frame]
        )
        #expect(safeBounds.contains(firstPlaced.frame))
        #expect(safeBounds.contains(secondPlaced.frame))
        #expect(!secondPlaced.frame.intersects(secondButton))
        #expect(!secondPlaced.frame.intersects(firstPlaced.frame))
    }

    @Test("TeachSessionState progresses through multi-step click-through clicks to completion")
    func multiStepSessionProgression() {
        let steps = [
            TeachStep(
                step: 1,
                title: "Click File",
                rect: TargetRect(x: 100, y: 100, width: 80, height: 30)
            ),
            TeachStep(
                step: 2,
                title: "Choose Export",
                rect: TargetRect(x: 120, y: 180, width: 140, height: 30)
            ),
            TeachStep(
                step: 3,
                title: "Click Save",
                rect: TargetRect(x: 420, y: 320, width: 100, height: 32)
            )
        ]

        var session = TeachSessionState(
            sessionId: "teach_test",
            goal: "Export file",
            steps: steps
        )

        #expect(session.activeStepIndex == 0)
        #expect(!session.isCompleted)
        #expect(session.currentStep?.step == 1)
        #expect(session.steps[0].status == .active)
        #expect(session.steps[1].status == .upcoming)
        #expect(session.steps[2].status == .upcoming)
        #expect(session.annotations.contains { $0.kind == .arrow && $0.step == 1 })
        #expect(session.annotations.contains { $0.kind == .ring && $0.step == 1 })
        #expect(session.annotations.contains { $0.kind == .spotlight && $0.step == 2 })
        #expect(session.annotations.contains { $0.kind == .stepBadge && $0.step == 3 })

        // Click outside step 1 rect -> no advance.
        #expect(session.handleClick(atCGPoint: CGPoint(x: 500, y: 500)) == false)
        #expect(session.activeStepIndex == 0)

        // Click inside step 1 rect -> advances to step 2; step 1 becomes completed & emerald.
        #expect(session.handleClick(atCGPoint: CGPoint(x: 140, y: 115)) == true)
        #expect(session.activeStepIndex == 1)
        #expect(session.steps[0].status == .completed)
        #expect(session.steps[1].status == .active)
        #expect(session.steps[2].status == .upcoming)
        #expect(session.annotations.contains { $0.step == 1 && $0.status == .completed && $0.color == .emerald })

        // Step backward works cleanly.
        #expect(session.previous() == true)
        #expect(session.activeStepIndex == 0)
        #expect(session.steps[0].status == .active)

        // Advance through all 3 steps -> completed.
        #expect(session.advance() == true)
        #expect(session.advance() == true)
        #expect(session.advance() == true)
        #expect(session.isCompleted)
        #expect(session.currentStep == nil)
        #expect(session.progressFraction == 1.0)
        #expect(session.steps.allSatisfy { $0.status == .completed })
        #expect(session.advance() == false)
    }
}
