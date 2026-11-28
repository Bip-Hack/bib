import CoreGraphics
import Foundation
import PlovCore
import Testing

private let macStudio = CGRect(x: 0, y: 0, width: 1920, height: 1080)
private let macBook16 = CGRect(x: 0, y: 0, width: 1728, height: 1117)
private let secondary = CGRect(x: 1920, y: -200, width: 2560, height: 1440)

@Suite("Notch placement on every edge")
struct NotchPlacementTests {
    @Test("Panel sits flush against its edge and centred by default", arguments: NotchEdge.allCases)
    func panelFlushAndCentred(edge: NotchEdge) {
        let frame = NotchLayout.panelFrame(screen: macStudio, edge: edge, alongOffset: 0)
        let size = NotchLayout.panelSize(for: edge)
        #expect(frame.size == size)
        switch edge {
        case .top:
            #expect(frame.maxY == macStudio.maxY)
            #expect(frame.midX == macStudio.midX)
        case .bottom:
            #expect(frame.minY == macStudio.minY)
            #expect(frame.midX == macStudio.midX)
        case .left:
            #expect(frame.minX == macStudio.minX)
            #expect(frame.midY == macStudio.midY)
        case .right:
            #expect(frame.maxX == macStudio.maxX)
            #expect(frame.midY == macStudio.midY)
        }
    }

    @Test("Along offset runs right on horizontal edges and down on vertical ones")
    func alongOffsetDirection() {
        let top = NotchLayout.panelFrame(screen: macStudio, edge: .top, alongOffset: 200)
        #expect(top.midX == macStudio.midX + 200)
        let right = NotchLayout.panelFrame(screen: macStudio, edge: .right, alongOffset: 120)
        #expect(right.midY == macStudio.midY - 120)
    }

    @Test("Offsets are clamped so the whole panel stays on screen", arguments: NotchEdge.allCases)
    func clampsToScreen(edge: NotchEdge) {
        for offset in [-5000.0, 5000.0] {
            let frame = NotchLayout.panelFrame(screen: macStudio, edge: edge, alongOffset: offset)
            #expect(macStudio.contains(frame))
        }
    }

    @Test("Placement works on an offset secondary display")
    func secondaryDisplay() {
        let frame = NotchLayout.panelFrame(screen: secondary, edge: .left, alongOffset: 0)
        #expect(frame.minX == secondary.minX)
        #expect(secondary.contains(frame))
        let bottom = NotchLayout.panelFrame(screen: secondary, edge: .bottom, alongOffset: -400)
        #expect(bottom.minY == secondary.minY)
        #expect(bottom.midX == secondary.midX - 400)
    }

    @Test("Body is centred along the panel and welded to the bezel", arguments: NotchEdge.allCases)
    func bodyWeldedToBezel(edge: NotchEdge) {
        let panel = NotchLayout.panelSize(for: edge)
        let body = NotchLayout.bodySize(edge: edge, presentation: .stage, cutout: nil)
        let rect = NotchLayout.bodyRect(panelSize: panel, edge: edge, body: body)
        switch edge {
        case .top:
            #expect(rect.minY == 0)
            #expect(rect.width == body.length && rect.height == body.depth)
        case .bottom:
            #expect(rect.maxY == panel.height)
        case .left:
            #expect(rect.minX == 0)
            #expect(rect.height == body.length && rect.width == body.depth)
        case .right:
            #expect(rect.maxX == panel.width)
        }
        #expect(abs((edge.isVertical ? rect.midY : rect.midX) - (edge.isVertical ? panel.height : panel.width) / 2) <= 0.5)
    }

    @Test("Cards leave the body away from the bezel and fit in the panel", arguments: NotchEdge.allCases)
    func cardsFitAwayFromBezel(edge: NotchEdge) {
        let panel = NotchLayout.panelSize(for: edge)
        let body = NotchLayout.bodySize(edge: edge, presentation: .stage, cutout: nil)
        let bodyRect = NotchLayout.bodyRect(panelSize: panel, edge: edge, body: body)
        let card = edge.isVertical
            ? NotchLayout.BodySize(length: NotchLayout.planCardSize.depth, depth: NotchLayout.planCardSize.length + 10)
            : NotchLayout.BodySize(length: NotchLayout.planCardSize.length, depth: NotchLayout.planCardSize.depth + 10)
        let cardRect = NotchLayout.cardRect(panelSize: panel, edge: edge, body: body, card: card)
        #expect(CGRect(origin: .zero, size: panel).contains(cardRect))
        #expect(!cardRect.intersects(bodyRect))
        switch edge.cardDirection {
        case .down: #expect(cardRect.minY >= bodyRect.maxY)
        case .up: #expect(cardRect.maxY <= bodyRect.minY)
        case .leading: #expect(cardRect.maxX <= bodyRect.minX)
        case .trailing: #expect(cardRect.minX >= bodyRect.maxX)
        }
    }

    @Test("Every presentation fits inside the fixed panel", arguments: NotchEdge.allCases)
    func everyPresentationFits(edge: NotchEdge) {
        let panel = NotchLayout.panelSize(for: edge)
        for presentation in NotchPresentation.allCases {
            for cutout in [nil, HardwareCutout(width: 185, height: 32)] {
                let body = NotchLayout.bodySize(edge: edge, presentation: presentation, cutout: cutout)
                let rect = NotchLayout.bodyRect(panelSize: panel, edge: edge, body: body)
                #expect(CGRect(origin: .zero, size: panel).contains(rect))
            }
        }
    }

    @Test("Converts panel-local rects to AppKit global coordinates")
    func globalRectConversion() {
        let panel = CGRect(x: 680, y: 680, width: 560, height: 400)
        let local = CGRect(x: 236, y: 0, width: 88, height: 28)
        let global = NotchLayout.globalRect(local, panelFrame: panel)
        #expect(global == CGRect(x: 916, y: 1052, width: 88, height: 28))
    }
}

@Suite("Hardware notch join")
struct HardwareNotchJoinTests {
    @Test("Measures the camera housing from the menu-bar strips either side")
    func measuresCutout() {
        let cutout = HardwareCutout.measure(
            screenWidth: 1728,
            safeAreaTop: 32,
            auxiliaryLeft: CGRect(x: 0, y: 1085, width: 764, height: 32),
            auxiliaryRight: CGRect(x: 949, y: 1085, width: 779, height: 32)
        )
        #expect(cutout == HardwareCutout(width: 185, height: 32))
    }

    @Test("Keeps the cutout depth when the menu bar auto-hides")
    func keepsDepthWhenSafeAreaCollapses() {
        let cutout = HardwareCutout.measure(
            screenWidth: 1728,
            safeAreaTop: 0,
            auxiliaryLeft: CGRect(x: 0, y: 1085, width: 764, height: 32),
            auxiliaryRight: CGRect(x: 949, y: 1085, width: 779, height: 32)
        )
        #expect(cutout?.height == 32)
    }

    @Test("Displays without auxiliary strips have no cutout")
    func noCutoutOnMacStudio() {
        #expect(HardwareCutout.measure(screenWidth: 1920, safeAreaTop: 0, auxiliaryLeft: nil, auxiliaryRight: nil) == nil)
    }

    @Test("Only the top edge near the middle joins the hardware notch")
    func joinRules() {
        let cutout = HardwareCutout(width: 185, height: 32)
        #expect(NotchLayout.joinsCutout(edge: .top, alongOffset: 0, cutout: cutout))
        #expect(NotchLayout.joinsCutout(edge: .top, alongOffset: 80, cutout: cutout))
        #expect(!NotchLayout.joinsCutout(edge: .top, alongOffset: 300, cutout: cutout))
        #expect(!NotchLayout.joinsCutout(edge: .right, alongOffset: 0, cutout: cutout))
        #expect(!NotchLayout.joinsCutout(edge: .top, alongOffset: 0, cutout: nil))
    }

    @Test("Joined body is exactly as deep as the cutout and wider than it", arguments: [
        NotchPresentation.folded, .peek, .stage
    ])
    func joinedBodyHugsCutout(presentation: NotchPresentation) {
        let cutout = HardwareCutout(width: 185, height: 32)
        let body = NotchLayout.bodySize(edge: .top, presentation: presentation, cutout: cutout)
        #expect(body.depth == cutout.height)
        #expect(body.length > cutout.width + 60)
    }

    @Test("Open deck grows down below the camera")
    func openDeckClearsCamera() {
        let cutout = HardwareCutout(width: 185, height: 32)
        let body = NotchLayout.bodySize(edge: .top, presentation: .open, cutout: cutout)
        #expect(body.depth > cutout.height + 100)
        _ = macBook16
    }
}

@Suite("Dragging round the screen")
struct NotchDragTests {
    @Test("Stays on its edge until another is clearly nearer")
    func stickyEdgeHysteresis() {
        // Near the top-right corner: still on top until the right edge is 40pt nearer.
        let nearCorner = CGPoint(x: 1890, y: 1050)
        #expect(NotchLayout.stickyEdge(current: .top, pointer: nearCorner, frame: macStudio) == .top)
        let deepRight = CGPoint(x: 1900, y: 700)
        #expect(NotchLayout.stickyEdge(current: .top, pointer: deepRight, frame: macStudio) == .right)
    }

    @Test("Goes round to every edge", arguments: [
        (CGPoint(x: 960, y: 1075), NotchEdge.top),
        (CGPoint(x: 960, y: 5), NotchEdge.bottom),
        (CGPoint(x: 5, y: 540), NotchEdge.left),
        (CGPoint(x: 1915, y: 540), NotchEdge.right)
    ])
    func reachesEveryEdge(pointer: CGPoint, expected: NotchEdge) {
        let current: NotchEdge = expected == .top ? .bottom : .top
        #expect(NotchLayout.stickyEdge(current: current, pointer: pointer, frame: macStudio) == expected)
    }

    @Test("Along offset centres the notch under the pointer")
    func alongOffsetUnderPointer() {
        #expect(NotchLayout.alongOffset(on: .top, at: CGPoint(x: 1160, y: 1070), frame: macStudio) == 200)
        #expect(NotchLayout.alongOffset(on: .left, at: CGPoint(x: 4, y: 340), frame: macStudio) == 200)
    }

    @Test("Saved display wins, then the active one, then the first")
    func screenSelection() {
        let ids: [String?] = ["A", "B", "C"]
        #expect(NotchLayout.selectScreenIndex(identifiers: ids, preferred: "C", fallbackIndex: 1) == 2)
        #expect(NotchLayout.selectScreenIndex(identifiers: ids, preferred: "Z", fallbackIndex: 1) == 1)
        #expect(NotchLayout.selectScreenIndex(identifiers: ids, preferred: nil, fallbackIndex: nil) == 0)
        #expect(NotchLayout.selectScreenIndex(identifiers: [], preferred: "A", fallbackIndex: 0) == nil)
    }

    @Test("Follow spring converges on its target without running away")
    func springConverges() {
        var position: CGFloat = 0
        var velocity: CGFloat = 0
        for _ in 0..<120 {
            let step = NotchLayout.springStep(
                gap: 300 - position, velocity: velocity, elapsed: 1.0 / 60.0,
                response: 0.2, damping: 0.84
            )
            position += step.moved
            velocity = step.velocity
        }
        #expect(abs(position - 300) < 0.5)
        #expect(abs(velocity) < 5)
    }
}

@Suite("Voice stage")
struct NotchVoiceStageTests {
    @Test("Activity priority: approval, listening, speaking, thinking, pointing, paused")
    func activityPriority() {
        #expect(BibNotchActivity.resolve(isVoiceListening: true, isWorking: true, isVoiceSpeaking: true,
                                         hasPendingApproval: true, hasVisibleTarget: true, isPaused: true) == .awaitingApproval)
        #expect(BibNotchActivity.resolve(isVoiceListening: true, isWorking: true, isVoiceSpeaking: true,
                                         hasPendingApproval: false, hasVisibleTarget: false, isPaused: false) == .listening)
        #expect(BibNotchActivity.resolve(isVoiceListening: false, isWorking: true, isVoiceSpeaking: true,
                                         hasPendingApproval: false, hasVisibleTarget: false, isPaused: false) == .speaking)
        #expect(BibNotchActivity.resolve(isVoiceListening: false, isWorking: true, isVoiceSpeaking: false,
                                         hasPendingApproval: false, hasVisibleTarget: true, isPaused: false) == .thinking)
        #expect(BibNotchActivity.resolve(isVoiceListening: false, isWorking: false, isVoiceSpeaking: false,
                                         hasPendingApproval: false, hasVisibleTarget: true, isPaused: false) == .pointing)
        #expect(BibNotchActivity.resolve(isVoiceListening: false, isWorking: false, isVoiceSpeaking: false,
                                         hasPendingApproval: false, hasVisibleTarget: false, isPaused: true) == .paused)
        #expect(BibNotchActivity.resolve(isVoiceListening: false, isWorking: false, isVoiceSpeaking: false,
                                         hasPendingApproval: false, hasVisibleTarget: false, isPaused: false) == .idle)
    }

    @Test("Live activity opens the stage whether folded or hovered")
    func liveActivityShowsStage() {
        for activity in BibNotchActivity.allCases where activity.isLive {
            #expect(NotchPresentation.resolve(dockState: .collapsed, activity: activity) == .stage)
            #expect(NotchPresentation.resolve(dockState: .peek, activity: activity) == .stage)
        }
    }

    @Test("Idle notch folds, peeks on hover and opens on click")
    func idlePresentations() {
        #expect(NotchPresentation.resolve(dockState: .collapsed, activity: .idle) == .folded)
        #expect(NotchPresentation.resolve(dockState: .peek, activity: .idle) == .peek)
        #expect(NotchPresentation.resolve(dockState: .expanded, activity: .idle) == .open)
        #expect(NotchPresentation.resolve(dockState: .expanded, activity: .speaking) == .open)
    }

    @Test("A pending approval keeps the compact stage so the plan card leads")
    func approvalKeepsStage() {
        #expect(NotchPresentation.resolve(dockState: .expanded, activity: .awaitingApproval) == .stage)
    }

    @Test("Stage is wider than peek, peek wider than folded", arguments: NotchEdge.allCases)
    func sizesGrowWithPresentation(edge: NotchEdge) {
        let folded = NotchLayout.bodySize(edge: edge, presentation: .folded, cutout: nil)
        let peek = NotchLayout.bodySize(edge: edge, presentation: .peek, cutout: nil)
        let stage = NotchLayout.bodySize(edge: edge, presentation: .stage, cutout: nil)
        #expect(folded.length < peek.length && peek.length < stage.length)
        #expect(folded.depth <= peek.depth && peek.depth <= stage.depth)
    }
}

@Suite("Plan preview card")
struct PlanPreviewTests {
    @Test("Click plan names the target, the app and three steps")
    func clickPlan() {
        let plan = PlanPreview.build(action: "click", targetLabel: "Export", appName: "Pages",
                                     text: nil, keys: nil, query: nil, risk: "safe",
                                     requiresConfirmation: false, safetyReason: nil)
        #expect(plan.steps.count == 3)
        #expect(plan.steps[0] == "Find “Export” in Pages")
        #expect(plan.headline == "I'll press “Export” in Pages")
        #expect(plan.outcome == "“Export” pressed in Pages")
        #expect(plan.approveLabel == "Do it")
        #expect(plan.adjustLabel == "Adjust")
        #expect(plan.declineLabel == "No")
        #expect(!plan.isSerious)
    }

    @Test("Typing plan quotes the text and promises nothing is sent")
    func typePlan() {
        let plan = PlanPreview.build(action: "type", targetLabel: "Search", appName: "Safari",
                                     text: "berlin hack", keys: nil, query: nil, risk: "safe",
                                     requiresConfirmation: false, safetyReason: nil)
        #expect(plan.steps.contains("Type “berlin hack”"))
        #expect(plan.outcome == "Text typed, nothing sent")
    }

    @Test("Risky or 2FA actions switch to serious wording")
    func seriousPlan() {
        let plan = PlanPreview.build(action: "click", targetLabel: "Delete Account", appName: "Settings",
                                     text: nil, keys: nil, query: nil, risk: "high",
                                     requiresConfirmation: true, safetyReason: "Deletes data permanently")
        #expect(plan.isSerious)
        #expect(plan.headline == "This step needs your confirmation")
        #expect(plan.outcomeDetail == "Deletes data permanently")
        #expect(plan.approveLabel == "Confirm")
        #expect(plan.declineLabel == "Cancel")
    }

    @Test("Engine safety codes read as sentences")
    func readableSafetyReasons() {
        #expect(PlanPreview.readableSafetyReason("destructive_target:löschen")
                == "“löschen” may not be undoable, so BIP waits for you")
        #expect(PlanPreview.readableSafetyReason("destructive_hotkey:cmd+q")
                == "cmd+q can change things, so BIP waits for you")
        #expect(PlanPreview.readableSafetyReason("unknown_code") == "BIP will not act until you confirm")
        #expect(PlanPreview.readableSafetyReason(nil) == nil)
    }

    @Test("Hotkey, scroll, point and search plans", arguments: ["hotkey", "scroll", "point", "web_search"])
    func otherPlans(action: String) {
        let plan = PlanPreview.build(action: action, targetLabel: "", appName: "",
                                     text: nil, keys: "⌘K", query: "weather", risk: "safe",
                                     requiresConfirmation: false, safetyReason: nil)
        #expect(!plan.steps.isEmpty && plan.steps.count <= 3)
        #expect(!plan.outcome.isEmpty)
        #expect(!plan.headline.contains("“”"))
    }

    @Test("Long text is shortened with an ellipsis")
    func shortensLongText() {
        let long = String(repeating: "a", count: 80)
        let plan = PlanPreview.build(action: "type", targetLabel: "Notes", appName: "Notes",
                                     text: long, keys: nil, query: nil, risk: "safe",
                                     requiresConfirmation: false, safetyReason: nil)
        #expect(plan.headline.contains("…"))
    }
}

@Suite("NotchDockStateMachine")
struct NotchDockStateMachineTests {
    @Test("Hover enters peek and exits cleanly back to collapsed when idle")
    func hoverPeekAndCollapseWhenIdle() {
        var machine = NotchDockStateMachine()
        #expect(machine.state == .collapsed)

        #expect(machine.handle(.hoverEntered) == .peek)
        #expect(machine.isHovering)

        #expect(machine.handle(.hoverExited) == .collapsed)
        #expect(!machine.isHovering)
    }

    @Test("Activity auto-peeks from collapsed and auto-collapses when finished and not hovering")
    func activityAutoPeekAndAutoCollapse() {
        var machine = NotchDockStateMachine()

        #expect(machine.handle(.activityChanged(isActive: true)) == .peek)
        #expect(machine.isActivityActive)

        // Hover enter/exit while active should keep peek visible.
        #expect(machine.handle(.hoverEntered) == .peek)
        #expect(machine.handle(.hoverExited) == .peek)

        // Once activity finishes and cursor is away, collapse back to idle pill.
        #expect(machine.handle(.activityChanged(isActive: false)) == .collapsed)
    }

    @Test("Activity finishing while hovered stays in peek until pointer leaves")
    func activityEndingWhileHoveredWaitsForHoverExit() {
        var machine = NotchDockStateMachine()
        machine.handle(.activityChanged(isActive: true))
        machine.handle(.hoverEntered)

        #expect(machine.handle(.activityChanged(isActive: false)) == .peek)
        #expect(machine.handle(.hoverExited) == .collapsed)
    }

    @Test("Expanded state resists hover exit and collapses cleanly on collapse or toggle")
    func expandedLifecycle() {
        var machine = NotchDockStateMachine()
        machine.handle(.hoverEntered)
        #expect(machine.handle(.expand) == .expanded)

        // Moving cursor off expanded buddy should not unexpectedly close it.
        #expect(machine.handle(.hoverExited) == .expanded)

        // Collapse when idle returns directly to collapsed.
        #expect(machine.handle(.collapse) == .collapsed)

        // Toggle expand opens from collapsed, and closes back to peek when activity is running.
        #expect(machine.handle(.toggleExpand) == .expanded)
        machine.handle(.activityChanged(isActive: true))
        #expect(machine.handle(.toggleExpand) == .peek)

        // Second explicit collapse tucks even an active peek back to collapsed.
        #expect(machine.handle(.collapse) == .collapsed)
    }

    @Test("Dock mode deactivation resets hover and returns to collapsed")
    func dockModeDeactivationResetsState() {
        var machine = NotchDockStateMachine(initialState: .expanded, isHovering: true, isActivityActive: true)
        #expect(machine.handle(.dockModeDeactivated) == .collapsed)
        #expect(!machine.isHovering)
    }

    @Test("Mouse event passthrough contract across states", arguments: [
        (NotchDockState.collapsed, false, true),
        (NotchDockState.collapsed, true, true),
        (NotchDockState.peek, false, true),
        (NotchDockState.peek, true, false),
        (NotchDockState.expanded, false, true),
        (NotchDockState.expanded, true, false)
    ])
    func mouseEventPassthroughContract(
        state: NotchDockState,
        cursorInside: Bool,
        expectedIgnoresMouseEvents: Bool
    ) {
        let machine = NotchDockStateMachine(initialState: state)
        #expect(machine.shouldIgnoreMouseEvents(cursorInInteractiveRect: cursorInside) == expectedIgnoresMouseEvents)
    }
}
