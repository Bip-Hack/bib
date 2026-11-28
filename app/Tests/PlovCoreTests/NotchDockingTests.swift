import CoreGraphics
import Foundation
import PlovCore
import Testing

@Suite("NotchGeometry")
struct NotchGeometryTests {
    @Test("Detects MacBook Pro 16-inch hardware notch from safe area and auxiliary areas")
    func detectsHardwareNotchFromAuxiliaryAreas() {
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
        #expect(geometry.edge == .top)
        #expect(geometry.hasHardwareNotch)
        #expect(geometry.hasCameraCutout)
        #expect(geometry.isNotchShaped)
        #expect(geometry.notchRect == CGRect(x: 760, y: 1079, width: 208, height: 38))
        #expect(geometry.notchRect.maxY == screenFrame.maxY)
        #expect(geometry.cameraClearance == 38)
        #expect(geometry.earCurlRadius > 0)
    }

    @Test("Detects hardware notch cutout height even when menu bar auto-hide sets safeAreaTopInset to 0")
    func detectsHardwareNotchWithAutoHiddenMenuBar() {
        let screenFrame = CGRect(x: 0, y: 0, width: 1512, height: 982)
        let metrics = ScreenNotchMetrics(
            screenFrame: screenFrame,
            visibleFrame: screenFrame,
            safeAreaTopInset: 0,
            auxiliaryTopLeftArea: CGRect(x: 0, y: 944, width: 666, height: 38),
            auxiliaryTopRightArea: CGRect(x: 846, y: 944, width: 666, height: 38)
        )

        let geometry = NotchGeometry.compute(from: metrics, simulateNotch: false)

        #expect(geometry.kind == .hardware)
        #expect(geometry.cameraClearance == 38)
        #expect(geometry.notchRect.height == 38)
        #expect(geometry.notchRect.width == 180)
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

    @Test("Welds cleanly to all four edges (top, right, bottom, left) on a non-notch Studio Display", arguments: NotchEdge.allCases)
    func weldsToAllFourScreenEdges(edge: NotchEdge) {
        let screenFrame = CGRect(x: 0, y: 0, width: 2560, height: 1440)
        let visibleFrame = CGRect(x: 0, y: 0, width: 2560, height: 1416)
        let metrics = ScreenNotchMetrics(
            screenFrame: screenFrame,
            visibleFrame: visibleFrame,
            safeAreaTopInset: 0,
            displayID: 42
        )

        let geometry = NotchGeometry.compute(from: metrics, simulateNotch: false, edge: edge, alongOffset: 0)
        let stage = geometry.panelStageFrame()
        let collapsed = geometry.interactiveRect(for: .collapsed)
        let peek = geometry.interactiveRect(for: .peek)
        let plan = geometry.interactiveRect(for: .planPreview)
        let expanded = geometry.interactiveRect(for: .expanded)

        #expect(geometry.kind == .edgeDocked)
        #expect(geometry.edge == edge)
        #expect(geometry.isNotchShaped)
        #expect(geometry.earCurlRadius > 0)

        switch edge {
        case .top:
            #expect(stage.maxY == screenFrame.maxY)
            #expect(collapsed.maxY == screenFrame.maxY)
            #expect(plan.maxY == screenFrame.maxY)
            #expect(expanded.maxY == screenFrame.maxY)
            #expect(geometry.hoverTooltipAppKitRect().maxY < peek.minY)
        case .bottom:
            #expect(stage.minY == screenFrame.minY)
            #expect(collapsed.minY == screenFrame.minY)
            #expect(plan.minY == screenFrame.minY)
            #expect(expanded.minY == screenFrame.minY)
            #expect(geometry.hoverTooltipAppKitRect().minY > peek.maxY)
        case .right:
            #expect(stage.maxX == screenFrame.maxX)
            #expect(collapsed.maxX == screenFrame.maxX)
            #expect(plan.maxX == screenFrame.maxX)
            #expect(expanded.maxX == screenFrame.maxX)
            #expect(geometry.hoverTooltipAppKitRect().maxX < peek.minX)
        case .left:
            #expect(stage.minX == screenFrame.minX)
            #expect(collapsed.minX == screenFrame.minX)
            #expect(plan.minX == screenFrame.minX)
            #expect(expanded.minX == screenFrame.minX)
            #expect(geometry.hoverTooltipAppKitRect().minX > peek.maxX)
        }

        // Progressive growth from collapsed -> peek -> expanded.
        #expect(collapsed.width <= peek.width)
        #expect(peek.width <= expanded.width)
        #expect(collapsed.height <= peek.height)
        #expect(peek.height <= expanded.height)

        // Hover activation rect encompasses collapsed surface.
        #expect(geometry.hoverActivationRect.contains(collapsed))
    }

    @Test("NotchPlacement round-trips along/across coordinates accurately on all four edges", arguments: NotchEdge.allCases)
    func placementStackSpaceRoundTrip(edge: NotchEdge) {
        let panelSize = CGSize(width: 420, height: 320)
        let placement = NotchPlacement(edge: edge, panelSize: panelSize)
        let point = placement.point(along: 110, across: 24)

        #expect(abs(placement.along(of: point) - 110) < 0.001)
        #expect(abs(placement.across(of: point) - 24) < 0.001)
    }

    @Test("Magnetic edge snapper snaps across top, right, bottom, left, hardware notch, and multiple displays")
    func multiDisplayAndMultiEdgeMagneticSnapping() throws {
        let laptop = ScreenNotchMetrics(
            screenFrame: CGRect(x: 0, y: 0, width: 1728, height: 1117),
            visibleFrame: CGRect(x: 0, y: 0, width: 1728, height: 1079),
            safeAreaTopInset: 38,
            auxiliaryTopLeftArea: CGRect(x: 0, y: 1079, width: 760, height: 38),
            auxiliaryTopRightArea: CGRect(x: 968, y: 1079, width: 760, height: 38),
            displayID: 10
        )
        let external = ScreenNotchMetrics(
            screenFrame: CGRect(x: 1728, y: -120, width: 2560, height: 1440),
            visibleFrame: CGRect(x: 1728, y: -120, width: 2560, height: 1416),
            safeAreaTopInset: 0,
            displayID: 20
        )
        let displays = [laptop, external]

        // 1. Near top-center of notched MacBook -> snaps magnetically into hardware notch (offset 0).
        let snapHardware = try #require(NotchEdgeSnapper.snap(appKitPoint: CGPoint(x: 910, y: 1105), screens: displays))
        #expect(snapHardware.screen.displayID == 10)
        #expect(snapHardware.edge == .top)
        #expect(snapHardware.snappedToHardwareNotch)
        #expect(snapHardware.alongOffset == 0)

        // 2. Near left edge of laptop -> snaps to .left with preserved vertical offset.
        let snapLeft = try #require(NotchEdgeSnapper.snap(appKitPoint: CGPoint(x: 22, y: 400), screens: displays))
        #expect(snapLeft.screen.displayID == 10)
        #expect(snapLeft.edge == .left)
        #expect(!snapLeft.snappedToHardwareNotch)

        // 3. Near bottom edge of laptop -> snaps to .bottom.
        let snapBottom = try #require(NotchEdgeSnapper.snap(appKitPoint: CGPoint(x: 860, y: 18), screens: displays))
        #expect(snapBottom.screen.displayID == 10)
        #expect(snapBottom.edge == .bottom)

        // 4. Dragged onto right edge of secondary external display -> snaps to display 20 .right.
        let snapExternalRight = try #require(NotchEdgeSnapper.snap(appKitPoint: CGPoint(x: 4270, y: 600), screens: displays))
        #expect(snapExternalRight.screen.displayID == 20)
        #expect(snapExternalRight.edge == .right)
        #expect(!snapExternalRight.snappedToHardwareNotch)

        // 5. Dragged near top of non-notch external display -> snaps to display 20 .top with custom alongOffset.
        let snapExternalTop = try #require(NotchEdgeSnapper.snap(appKitPoint: CGPoint(x: 3300, y: 1300), screens: displays))
        #expect(snapExternalTop.screen.displayID == 20)
        #expect(snapExternalTop.edge == .top)
        #expect(!snapExternalTop.snappedToHardwareNotch)
        #expect(snapExternalTop.alongOffset > 0)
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
        #expect(geometry.hasCameraCutout)
        #expect(geometry.isNotchShaped)
        #expect(geometry.notchRect.width == 210)
        #expect(geometry.notchRect.height == 32)
        #expect(geometry.notchRect.maxY == screenFrame.maxY)
        #expect(abs(geometry.notchRect.midX - screenFrame.midX) <= 1.0)
        #expect(geometry.cameraClearance == 32)
    }

    @Test("Selects preferred display ID across screen reconfigurations and falls back cleanly when unplugged")
    func selectsTargetScreenWithDisplayPinning() {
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

        #expect(NotchGeometry.selectTargetScreen(from: [primary, external], activeScreenIndex: 0, preferredDisplayID: 20)?.displayID == 20)
        // If display 20 is unplugged, gracefully falls back to primary.
        #expect(NotchGeometry.selectTargetScreen(from: [primary], activeScreenIndex: 0, preferredDisplayID: 20)?.displayID == 10)
        #expect(NotchGeometry.selectTargetScreen(from: [primary, external], activeScreenIndex: 99)?.displayID == 10)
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

        #expect(machine.handle(.hoverEntered) == .peek)
        #expect(machine.handle(.hoverExited) == .peek)

        #expect(machine.handle(.activityChanged(isActive: false)) == .collapsed)
    }

    @Test("Plan-Preview Card takes precedence over peek and restores cleanly when dismissed")
    func planPreviewLifecycle() {
        var machine = NotchDockStateMachine()
        #expect(machine.handle(.planPreviewPresented) == .planPreview)
        #expect(machine.hasPendingPlan)

        // Moving pointer away must not dismiss a pending approval card.
        #expect(machine.handle(.hoverExited) == .planPreview)

        // Dismissing plan preview when idle returns directly to collapsed.
        #expect(machine.handle(.planPreviewDismissed) == .collapsed)
        #expect(!machine.hasPendingPlan)

        // Dismissing plan preview while voice/activity is still active drops gracefully to peek.
        machine.handle(.activityChanged(isActive: true))
        #expect(machine.handle(.planPreviewPresented) == .planPreview)
        #expect(machine.handle(.planPreviewDismissed) == .peek)
    }

    @Test("Dragging folds notch during edge drag and restores active state on release")
    func dragToEdgeLifecycle() {
        var machine = NotchDockStateMachine(initialState: .peek, isActivityActive: true)
        #expect(machine.handle(.dragStarted) == .collapsed)
        #expect(machine.isDragging)

        // Hover events while dragging are ignored.
        #expect(machine.handle(.hoverEntered) == .collapsed)

        // Ending drag restores active voice stage peek.
        #expect(machine.handle(.dragEnded) == .peek)
        #expect(!machine.isDragging)
    }

    @Test("Pin (Keep Open) holds peek open across hover exit until unpinned")
    func pinKeepsNotchOpen() {
        var machine = NotchDockStateMachine()
        #expect(machine.handle(.togglePin) == .peek)
        #expect(machine.isPinned)
        #expect(machine.handle(.hoverExited) == .peek)
        #expect(machine.handle(.togglePin) == .collapsed)
        #expect(!machine.isPinned)
    }

    @Test("Expanded state resists hover exit and collapses cleanly on collapse or toggle")
    func expandedLifecycle() {
        var machine = NotchDockStateMachine()
        machine.handle(.hoverEntered)
        #expect(machine.handle(.expand) == .expanded)
        #expect(machine.handle(.hoverExited) == .expanded)
        #expect(machine.handle(.collapse) == .collapsed)

        #expect(machine.handle(.toggleExpand) == .expanded)
        machine.handle(.activityChanged(isActive: true))
        #expect(machine.handle(.toggleExpand) == .peek)
        #expect(machine.handle(.collapse) == .collapsed)
    }

    @Test("Mouse event passthrough contract across all states", arguments: [
        (NotchDockState.collapsed, false, true),
        (NotchDockState.collapsed, true, true),
        (NotchDockState.peek, false, true),
        (NotchDockState.peek, true, false),
        (NotchDockState.planPreview, false, true),
        (NotchDockState.planPreview, true, false),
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

@Suite("BibLiveVoiceStage & PlanPreview")
struct BibLiveVoiceStageAndPlanPreviewTests {
    @Test("Resolves live voice stages with exact copy for listening, 2B/8B thinking, speaking + Clear, and waitingForApproval")
    func resolvesAllLiveVoiceStages() {
        // 1. Idle
        let idle = BibNotchLiveStage.presentation(
            isVoiceListening: false,
            isVoiceSpeaking: false,
            isThinking: false,
            hasPendingApproval: false
        )
        #expect(idle.stage == .idle)
        #expect(!idle.showsInputWaveform)
        #expect(!idle.showsSpeakingWaveform)
        #expect(!idle.showsClearPill)

        // 2. Listening (audio input waveform + "Listening..." + Stop pill)
        let listening = BibNotchLiveStage.presentation(
            isVoiceListening: true,
            isVoiceSpeaking: false,
            isThinking: false,
            hasPendingApproval: false
        )
        #expect(listening.stage == .listening)
        #expect(listening.headline == "Listening...")
        #expect(listening.showsInputWaveform)
        #expect(listening.showsClearPill)

        // 3. Thinking on 2B vs 8B tier
        let thinking2B = BibNotchLiveStage.presentation(
            isVoiceListening: false,
            isVoiceSpeaking: false,
            isThinking: true,
            hasPendingApproval: false,
            activeModelTier: "2B"
        )
        #expect(thinking2B.stage == .thinking)
        #expect(thinking2B.headline == "Bib thinking...")
        #expect(thinking2B.showsThinkingShimmer)

        let thinking8B = BibNotchLiveStage.presentation(
            isVoiceListening: false,
            isVoiceSpeaking: false,
            isThinking: true,
            hasPendingApproval: false,
            activeModelTier: "8B"
        )
        #expect(thinking8B.stage == .thinking)
        #expect(thinking8B.headline == "8B · One sec...")
        #expect(thinking8B.showsThinkingShimmer)

        // 4. Speaking (warm waveform + "Clear" pill)
        let speaking = BibNotchLiveStage.presentation(
            isVoiceListening: false,
            isVoiceSpeaking: true,
            isThinking: false,
            hasPendingApproval: false,
            speech: "Done exporting locally."
        )
        #expect(speaking.stage == .speaking)
        #expect(speaking.showsSpeakingWaveform)
        #expect(speaking.showsClearPill)
        #expect(speaking.clearPillLabel == "Clear")

        // 5. Waiting for Approval (normal vs 2FA high-risk)
        let approval2FA = BibNotchLiveStage.presentation(
            isVoiceListening: false,
            isVoiceSpeaking: false,
            isThinking: false,
            hasPendingApproval: true,
            isHighRiskApproval: true
        )
        #expect(approval2FA.stage == .waitingForApproval)
        #expect(approval2FA.isUrgent)
        #expect(approval2FA.badge == "2FA Hold")
    }

    @Test("Plan-Preview Card builds THE PLAN, YOU'LL GET, and Do it / Adjust / Nah interactions cleanly")
    func planPreviewCardNormalInteractions() {
        let preview = BibPlanPreview.make(
            actionId: "act-42",
            action: "click",
            targetLabel: "Export PDF",
            appName: "Preview",
            speech: "Ready to export your PDF locally.",
            risk: "safe",
            requiresConfirmation: false,
            latencyMs: 220,
            axMs: 40,
            llmMs: 180,
            modelName: "Qwen3.5-2B-Distil"
        )

        #expect(!preview.isHighRisk)
        #expect(preview.planSteps.count == 3)
        #expect(!preview.expectedOutcome.isEmpty)
        #expect(preview.primaryActionLabel == "Do it")
        #expect(preview.adjustActionLabel == "Adjust")
        #expect(preview.dismissActionLabel == "Nah")
        #expect(preview.safetyNotice == nil)

        // Test Do it
        var state = PlanPreviewInteractionState()
        state.handle(.present(preview))
        let approveEffect = state.handle(.doIt)
        #expect(approveEffect == .approveAndExecute(actionId: "act-42", confirmed: true))
        #expect(state.isExecuting)
        state.handle(.executionFinished)
        #expect(state.plan == nil)
        #expect(!state.isExecuting)

        // Test Adjust flow
        state.handle(.present(preview))
        state.handle(.beginAdjust)
        #expect(state.isAdjusting)
        state.handle(.updateAdjustText("Save to Desktop instead"))
        let adjustEffect = state.handle(.submitAdjust)
        #expect(adjustEffect == .submitAdjustedPrompt(actionId: "act-42", adjustedPrompt: "Save to Desktop instead"))
        #expect(state.plan == nil)
        #expect(!state.isAdjusting)

        // Test Nah flow
        state.handle(.present(preview))
        let cancelEffect = state.handle(.nah)
        #expect(cancelEffect == .cancelPending(actionId: "act-42"))
        #expect(state.plan == nil)
    }

    @Test("Plan-Preview Card enforces serious, joke-free confirmation copy for 2FA and destructive actions")
    func planPreviewCardStrictSafetyForHighRiskActions() {
        let highRisk = BibPlanPreview.make(
            actionId: "act-2fa-9",
            action: "confirm_2fa",
            targetLabel: "Delete Production Key",
            appName: "Keychain Access",
            speech: "Confirm deletion.",
            risk: "high_2fa",
            requiresConfirmation: true,
            safetyReason: "Permanent credential removal requires explicit confirmation."
        )

        #expect(highRisk.isHighRisk)
        #expect(highRisk.primaryActionLabel == "Confirm & Execute")
        #expect(highRisk.dismissActionLabel == "Cancel")
        #expect(highRisk.primaryActionLabel != "Do it")
        #expect(highRisk.dismissActionLabel != "Nah")
        #expect(highRisk.safetyNotice == "Permanent credential removal requires explicit confirmation.")
    }
}
