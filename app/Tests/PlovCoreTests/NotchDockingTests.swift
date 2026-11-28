import CoreGraphics
import Foundation
import PlovCore
import Testing

@Suite("NotchGeometry")
struct NotchGeometryTests {
    @Test("Detects MacBook Pro 16-inch hardware notch from safe area and auxiliary areas")
    func detectsHardwareNotchFromAuxiliaryAreas() {
        // MacBook Pro 16-inch default scaled resolution: 1728x1117, 38pt notch centered between aux rects.
        let screenFrame = CGRect(x: 0, y: 0, width: 1728, height: 1117)
        let visibleFrame = CGRect(x: 0, y: 0, width: 1728, height: 1079)
        let auxLeft = CGRect(x: 0, y: 1079, width: 760, height: 38)
        let auxRight = CGRect(x: 968, y: 1079, width: 760, height: 38)

        let metrics = ScreenNotchMetrics(
            screenFrame: screenFrame,
            visibleFrame: visibleFrame,
            safeAreaTopInset: 38,
            auxiliaryTopLeftArea: auxLeft,
            auxiliaryTopRightArea: auxRight,
            displayID: 1
        )

        let geometry = NotchGeometry.compute(from: metrics, simulateNotch: false)

        #expect(geometry.kind == .hardware)
        #expect(geometry.hasHardwareNotch)
        #expect(geometry.isNotchShaped)
        #expect(geometry.notchRect == CGRect(x: 760, y: 1079, width: 208, height: 38))
        #expect(geometry.notchRect.maxY == screenFrame.maxY)
        #expect(geometry.cameraClearance == 38)
        #expect(geometry.topEarRadius > 0)
    }

    @Test("Hardware notch takes precedence even if simulateNotch is true")
    func hardwareNotchPrecedenceOverSimulation() {
        let screenFrame = CGRect(x: 0, y: 0, width: 1512, height: 982)
        let metrics = ScreenNotchMetrics(
            screenFrame: screenFrame,
            visibleFrame: CGRect(x: 0, y: 0, width: 1512, height: 950),
            safeAreaTopInset: 32,
            auxiliaryTopLeftArea: CGRect(x: 0, y: 950, width: 666, height: 32),
            auxiliaryTopRightArea: CGRect(x: 846, y: 950, width: 666, height: 32)
        )

        let geometry = NotchGeometry.compute(from: metrics, simulateNotch: true)

        #expect(geometry.kind == .hardware)
        #expect(geometry.notchRect == CGRect(x: 666, y: 950, width: 180, height: 32))
    }

    @Test("Falls back to centered width when safeAreaTopInset > 0 but auxiliary areas are nil")
    func hardwareNotchFallbackWidthWhenAuxiliaryAreasMissing() {
        let screenFrame = CGRect(x: 0, y: 0, width: 1512, height: 982)
        let metrics = ScreenNotchMetrics(
            screenFrame: screenFrame,
            visibleFrame: CGRect(x: 0, y: 0, width: 1512, height: 948),
            safeAreaTopInset: 34,
            auxiliaryTopLeftArea: nil,
            auxiliaryTopRightArea: nil
        )

        let geometry = NotchGeometry.compute(from: metrics)

        #expect(geometry.kind == .hardware)
        #expect(geometry.notchRect.height == 34)
        #expect(geometry.notchRect.maxY == screenFrame.maxY)
        #expect(abs(geometry.notchRect.midX - screenFrame.midX) <= 1.0)
        #expect(geometry.notchRect.width >= 164 && geometry.notchRect.width <= 210)
    }

    @Test("Falls back to top-edge pill on non-notch display (Mac Studio)")
    func nonNotchTopEdgePillFallback() {
        // Studio Display 5K scaled 2560x1440 with 24pt menu bar and zero safeAreaTopInset.
        let screenFrame = CGRect(x: 0, y: 0, width: 2560, height: 1440)
        let visibleFrame = CGRect(x: 0, y: 0, width: 2560, height: 1416)
        let metrics = ScreenNotchMetrics(
            screenFrame: screenFrame,
            visibleFrame: visibleFrame,
            safeAreaTopInset: 0
        )

        let geometry = NotchGeometry.compute(from: metrics, simulateNotch: false)

        #expect(geometry.kind == .topEdgePill)
        #expect(!geometry.hasHardwareNotch)
        #expect(!geometry.isNotchShaped)
        #expect(geometry.topEarRadius == 0)
        #expect(geometry.cameraClearance == 0)
        // Sits cleanly below the 24pt menu bar (6pt gap -> maxY = 1440 - 30 = 1410).
        #expect(geometry.notchRect.maxY == 1410)
        #expect(geometry.topGlowPadding == 12)
        #expect(geometry.panelStageFrame().maxY == 1422)
        #expect(abs(geometry.notchRect.midX - screenFrame.midX) <= 1.0)
    }

    @Test("Non-notch top-edge pill docks near top when menu bar is auto-hidden")
    func nonNotchAutoHiddenMenuBarFallback() {
        let screenFrame = CGRect(x: 0, y: 0, width: 2560, height: 1440)
        let metrics = ScreenNotchMetrics(
            screenFrame: screenFrame,
            visibleFrame: screenFrame,
            safeAreaTopInset: 0
        )

        let geometry = NotchGeometry.compute(from: metrics, simulateNotch: false)

        #expect(geometry.kind == .topEdgePill)
        #expect(geometry.menuBarHeight == 0)
        #expect(geometry.notchRect.maxY == screenFrame.maxY - 8)
    }

    @Test("Supports simulated MacBook Pro notch preview on non-notch Mac Studio display")
    func simulatedNotchModeOnNonNotchDisplay() {
        let screenFrame = CGRect(x: 0, y: 0, width: 2560, height: 1440)
        let visibleFrame = CGRect(x: 0, y: 0, width: 2560, height: 1416)
        let metrics = ScreenNotchMetrics(
            screenFrame: screenFrame,
            visibleFrame: visibleFrame,
            safeAreaTopInset: 0
        )

        let geometry = NotchGeometry.compute(from: metrics, simulateNotch: true)

        #expect(geometry.kind == .simulated)
        #expect(!geometry.hasHardwareNotch)
        #expect(geometry.isNotchShaped)
        #expect(geometry.notchRect.width == 210)
        #expect(geometry.notchRect.height == 32)
        #expect(geometry.notchRect.maxY == screenFrame.maxY)
        #expect(abs(geometry.notchRect.midX - screenFrame.midX) <= 1.0)
        #expect(geometry.cameraClearance == 32)
    }

    @Test("Computes aligned panel stage frame and state hit rects on offset secondary screen")
    func offsetSecondaryScreenGeometryAndHitRects() {
        let secondaryFrame = CGRect(x: 1728, y: -323, width: 2560, height: 1440)
        let visibleFrame = CGRect(x: 1728, y: -323, width: 2560, height: 1416)
        let metrics = ScreenNotchMetrics(
            screenFrame: secondaryFrame,
            visibleFrame: visibleFrame,
            safeAreaTopInset: 0
        )

        let geometry = NotchGeometry.compute(from: metrics, simulateNotch: true)
        let stage = geometry.panelStageFrame()
        let collapsedRect = geometry.interactiveRect(for: .collapsed)
        let peekRect = geometry.interactiveRect(for: .peek)
        let expandedRect = geometry.interactiveRect(for: .expanded)

        #expect(stage.maxY == secondaryFrame.maxY)
        #expect(stage.minX >= secondaryFrame.minX)
        #expect(stage.maxX <= secondaryFrame.maxX)

        #expect(collapsedRect.maxY == secondaryFrame.maxY)
        #expect(peekRect.maxY == secondaryFrame.maxY)
        #expect(expandedRect.maxY == secondaryFrame.maxY)

        // Progressive growth: collapsed < peek < expanded in both width and height.
        #expect(collapsedRect.width < peekRect.width)
        #expect(peekRect.width < expandedRect.width)
        #expect(collapsedRect.height < peekRect.height)
        #expect(peekRect.height < expandedRect.height)

        // Hover activation rect encompasses the entire collapsed surface and the exact top screen edge.
        #expect(geometry.hoverActivationRect.contains(collapsedRect))
        #expect(geometry.hoverActivationRect.contains(CGPoint(x: geometry.notchRect.midX, y: secondaryFrame.maxY)))
    }

    @Test("Selects active display when valid and falls back to primary screen")
    func selectsTargetScreen() {
        let primary = ScreenNotchMetrics(
            screenFrame: CGRect(x: 0, y: 0, width: 1728, height: 1117),
            visibleFrame: CGRect(x: 0, y: 0, width: 1728, height: 1079),
            safeAreaTopInset: 38,
            displayID: 10
        )
        let external = ScreenNotchMetrics(
            screenFrame: CGRect(x: 1728, y: 0, width: 2560, height: 1440),
            visibleFrame: CGRect(x: 1728, y: 0, width: 2560, height: 1416),
            safeAreaTopInset: 0,
            displayID: 20
        )

        #expect(NotchGeometry.selectTargetScreen(from: [primary, external], activeScreenIndex: 1)?.displayID == 20)
        #expect(NotchGeometry.selectTargetScreen(from: [primary, external], activeScreenIndex: 99)?.displayID == 10)
        #expect(NotchGeometry.selectTargetScreen(from: [primary, external], activeScreenIndex: nil)?.displayID == 10)
        #expect(NotchGeometry.selectTargetScreen(from: [], activeScreenIndex: 0) == nil)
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
