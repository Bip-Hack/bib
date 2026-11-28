import AppKit
import Foundation
import Observation
import PlovCore

public enum EngineConnectionState: String, Sendable, Equatable {
    case disconnected = "Offline"
    case connecting = "Connecting"
    case connected = "Engine Connected"
}

/// Pending action awaiting explicit user approval on the native Approval Card before AXPress execution.
public struct PendingApproval: Sendable, Equatable {
    public var actionId: String
    public var action: String
    public var targetLabel: String
    public var appName: String
    public var speech: String
    public var text: String?
    public var keys: String?
    public var query: String?
    public var risk: String
    public var requiresConfirmation: Bool
    public var safetyReason: String?
    public var latencyMs: Int?
    public var axMs: Int?
    public var llmMs: Int?
    public var modelName: String?

    public var isPointOnly: Bool {
        action == "point" || action == "highlight"
    }
}

/// Conversational reply or local answer displayed inside the native Ask Plovik HUD.
public struct CommandAnswer: Sendable, Equatable {
    public var prompt: String
    public var action: String
    public var text: String
    public var appName: String
    public var latencyMs: Int?
    public var llmMs: Int?
    public var modelName: String?
    public var query: String?
}

/// Shared UI state for the Plov macOS shell.
@MainActor
@Observable
final class PlovAppState {
    var connectionState: EngineConnectionState = .disconnected
    var beamMode: BeamMode = .idle
    var buddyState: BuddyActivityState = .default
    var targetRect: TargetRect?
    var windowRect: TargetRect?
    var actionLabel: String?
    var speech: String?
    var latencyMs: Int?
    var modelName: String?
    var lastDelivery: String?

    var isBuddyVisible: Bool = true
    var isDemoPreviewActive: Bool = false
    var demoStepIndex: Int = 0

    // Offline Screen-Drawing & Multi-Step Teach Mode state
    var isTeachModeEnabled: Bool = false
    var teachSession: TeachSessionState?
    var standaloneAnnotations: [OverlayAnnotation] = []

    // Interactive Ask HUD + Approval Card + Answer Card state
    var isCommandHUDOpen: Bool = false
    var isCommandSubmitting: Bool = false
    var isApprovalExecuting: Bool = false
    var capturedTargetPID: Int32?
    var capturedTargetAppName: String?
    var pendingApproval: PendingApproval?
    var commandAnswer: CommandAnswer?
    var lastErrorMessage: String?

    var dockMode: NotchDockMode
    var simulateNotch: Bool = false
    var notchEdge: NotchEdge = .top
    var notchAlongOffsets: [NotchEdge: CGFloat] = [:]
    var notchDisplayID: UInt32?
    var isDraggingNotch: Bool = false
    var shouldFocusNotchChatInput: Bool = false
    var notchStateMachine = NotchDockStateMachine()
    var notchGeometry: NotchGeometry
    var planPreviewState = PlanPreviewInteractionState()
    var isVoiceListening: Bool = false
    var voiceInputLevel: Double = 0.0
    var liveTranscript: String = ""
    var voiceErrorMessage: String?
    var isVoiceEnabled: Bool = true
    var voiceMode: String = "auto"
    var voiceProvider: String = "offline_phonon"
    var isVoiceSpeaking: Bool = false
    var isSpicyMode: Bool = true
    var activeModelTier: String = "2B"
    var isPaused: Bool = false
    var onVoiceSpeakingDidChange: (@MainActor (Bool) -> Void)?

    var isThinking: Bool {
        if isCommandSubmitting || isApprovalExecuting {
            return true
        }
        return buddyState == .working && !isVoiceListening && !isVoiceSpeaking && pendingApproval == nil
    }

    var liveNotchPresentation: BibNotchLiveStage.Presentation {
        BibNotchLiveStage.presentation(
            isVoiceListening: isVoiceListening,
            isVoiceSpeaking: isVoiceSpeaking,
            isThinking: isThinking,
            hasPendingApproval: pendingApproval != nil || planPreviewState.plan != nil,
            isHighRiskApproval: planPreviewState.plan?.isHighRisk ?? (pendingApproval?.requiresConfirmation ?? false),
            activeModelTier: activeModelTier,
            liveTranscript: liveTranscript,
            speech: speech,
            hasActiveAnnotations: hasActiveAnnotations
        )
    }

    var liveNotchStage: BibNotchLiveStage {
        liveNotchPresentation.stage
    }

    var spicyStatusPillText: String {
        isSpicyMode ? "Spicy" : "Clean"
    }

    var voiceProviderShortLabel: String {
        switch voiceProvider {
        case "online_gradium": "Gradium"
        case "macos_say": "macOS"
        default: "Phonon"
        }
    }

    var voiceStatusPillText: String {
        if !isVoiceEnabled {
            return "Muted"
        }
        if isVoiceSpeaking {
            return "Speaking"
        }
        return voiceProvider == "online_gradium" ? "Online Voice" : "Offline Voice"
    }

    var onNotchStateDidChange: (@MainActor () -> Void)?

    let buddyOverlayURL: URL
    let fullHUDURL: URL
    let engineWebSocketURL: URL
    let engineBaseURL: URL

    private var doneFadeTask: Task<Void, Never>?

    var hasHardwareNotch: Bool {
        notchGeometry.hasHardwareNotch
    }

    var notchState: NotchDockState {
        notchStateMachine.state
    }

    var activeAnnotations: [OverlayAnnotation] {
        if let teachSession, !teachSession.annotations.isEmpty {
            return teachSession.annotations
        }
        return standaloneAnnotations
    }

    var hasActiveAnnotations: Bool {
        !activeAnnotations.isEmpty
    }

    var isActivityActive: Bool {
        if isPaused && !beamMode.isVisible && !hasActiveAnnotations && pendingApproval == nil && commandAnswer == nil && !isCommandHUDOpen && !isVoiceSpeaking {
            return false
        }
        if beamMode.isVisible || hasActiveAnnotations || buddyState == .working || isVoiceListening || isVoiceSpeaking || isCommandSubmitting || pendingApproval != nil || commandAnswer != nil || isCommandHUDOpen {
            return true
        }
        if let speech, !speech.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            return true
        }
        return false
    }

    init(environment: [String: String] = ProcessInfo.processInfo.environment) {
        let baseUI = environment["PLOV_UI_BASE_URL"] ?? "http://127.0.0.1:5173"
        let overlayRaw = environment["PLOV_UI_URL"] ?? "\(baseUI)/?mode=overlay"
        let wsRaw = environment["PLOV_WS_URL"] ?? "ws://127.0.0.1:8765/ws"
        let engineRaw = environment["PLOV_ENGINE_URL"] ?? "http://127.0.0.1:8765"

        self.fullHUDURL = URL(string: baseUI) ?? URL(string: "http://127.0.0.1:5173")!
        self.buddyOverlayURL = URL(string: overlayRaw) ?? URL(string: "http://127.0.0.1:5173/?mode=overlay")!
        self.engineWebSocketURL = URL(string: wsRaw) ?? URL(string: "ws://127.0.0.1:8765/ws")!
        self.engineBaseURL = URL(string: engineRaw) ?? URL(string: "http://127.0.0.1:8765")!

        let metrics = NSScreen.activeNotchMetrics()
        let simulateFromEnv = environment["PLOV_SIMULATE_NOTCH"]
            .map { $0 == "1" || $0.lowercased() == "true" } ?? false
        self.simulateNotch = simulateFromEnv
        // Unified codenotch home works seamlessly on notched MacBooks AND any edge of non-notch displays.
        self.dockMode = .notch
        let savedEdgeRaw = UserDefaults.standard.string(forKey: "bib.notch.edge")
        let initialEdge = savedEdgeRaw.flatMap(NotchEdge.init(rawValue:)) ?? .top
        self.notchEdge = initialEdge
        self.notchGeometry = NotchGeometry.compute(
            from: metrics,
            simulateNotch: simulateFromEnv,
            edge: initialEdge,
            alongOffset: 0
        )
    }

    func refreshNotchGeometry(from metrics: ScreenNotchMetrics) {
        let offset = notchAlongOffsets[notchEdge] ?? 0
        notchGeometry = NotchGeometry.compute(
            from: metrics,
            simulateNotch: simulateNotch,
            edge: notchEdge,
            alongOffset: offset
        )
    }

    func selectNotchEdge(_ edge: NotchEdge) {
        notchEdge = edge
        UserDefaults.standard.set(edge.rawValue, forKey: "bib.notch.edge")
        let metrics = NSScreen.activeNotchMetrics(preferredDisplayID: notchDisplayID)
        refreshNotchGeometry(from: metrics)
    }

    func recentreCurrentNotchEdge() {
        notchAlongOffsets[notchEdge] = 0
        let metrics = NSScreen.activeNotchMetrics(preferredDisplayID: notchDisplayID)
        refreshNotchGeometry(from: metrics)
    }

    func applyNotchSnap(_ snap: NotchSnapResult) {
        notchEdge = snap.edge
        notchAlongOffsets[snap.edge] = snap.alongOffset
        notchDisplayID = snap.screen.displayID
        UserDefaults.standard.set(snap.edge.rawValue, forKey: "bib.notch.edge")
        notchGeometry = NotchGeometry.compute(
            from: snap.screen,
            simulateNotch: simulateNotch,
            edge: snap.edge,
            alongOffset: snap.alongOffset
        )
    }

    func presentPlanPreview(from approval: PendingApproval, explicitSteps: [String] = []) {
        let preview = BibPlanPreview.make(
            actionId: approval.actionId,
            action: approval.action,
            targetLabel: approval.targetLabel,
            appName: approval.appName,
            speech: approval.speech,
            text: approval.text,
            keys: approval.keys,
            query: approval.query,
            risk: approval.risk,
            requiresConfirmation: approval.requiresConfirmation,
            safetyReason: approval.safetyReason,
            latencyMs: approval.latencyMs,
            axMs: approval.axMs,
            llmMs: approval.llmMs,
            modelName: approval.modelName,
            explicitSteps: explicitSteps
        )
        planPreviewState.handle(.present(preview))
        handleNotchEvent(.planPreviewPresented)
    }

    func beginPlanAdjustment() {
        _ = planPreviewState.handle(.beginAdjust)
    }

    func updatePlanAdjustmentText(_ text: String) {
        _ = planPreviewState.handle(.updateAdjustText(text))
    }

    func cancelPlanAdjustment() {
        _ = planPreviewState.handle(.cancelAdjust)
    }

    func startDemoPlanPreview(highRisk: Bool = false) {
        let demoApproval = PendingApproval(
            actionId: "demo-plan-\(highRisk ? "2fa" : "axpress")",
            action: highRisk ? "confirm_2fa" : "click",
            targetLabel: highRisk ? "Delete Production Key" : "Export PDF",
            appName: highRisk ? "Keychain Access" : "Preview",
            speech: highRisk
                ? "Confirm destructive action before execution."
                : "Ready to export your document as a local PDF.",
            text: nil,
            keys: nil,
            query: nil,
            risk: highRisk ? "high_2fa" : "safe",
            requiresConfirmation: highRisk,
            safetyReason: highRisk
                ? "This action permanently modifies a credential. Verify and confirm explicitly."
                : nil,
            latencyMs: 228,
            axMs: 42,
            llmMs: 186,
            modelName: "Qwen3.5-2B-Distil"
        )
        pendingApproval = demoApproval
        beamMode = highRisk ? .alert : .active
        buddyState = .working
        presentPlanPreview(
            from: demoApproval,
            explicitSteps: highRisk
                ? [
                    "Verify explicit user approval for deleting \"Delete Production Key\"",
                    "Complete 2FA confirmation gate before dispatching AXPress",
                    "Record immutable audit trace locally in chDB"
                ]
                : [
                    "Focus \"File\" menu in Preview via local Accessibility",
                    "Select \"Export as PDF…\" locally (0 bytes uploaded)",
                    "Save cleanly to your current Documents folder"
                ]
        )
        syncNotchActivity()
    }

    func handleNotchEvent(_ event: NotchDockStateMachine.Event) {
        let previous = notchStateMachine.state
        notchStateMachine.handle(event)
        if notchStateMachine.state != previous {
            onNotchStateDidChange?()
        }
    }

    func syncNotchActivity() {
        handleNotchEvent(.activityChanged(isActive: isActivityActive))
    }

    func toggleVoiceListening() {
        isVoiceListening.toggle()
        if isVoiceListening {
            isPaused = false
        }
        syncNotchActivity()
    }

    /// Stops an active action if running; otherwise toggles paused/sleeping posture.
    /// Returns `true` when an active beam was cleared so callers can sync the WebView.
    @discardableResult
    func togglePauseOrStop() -> Bool {
        if beamMode.isVisible || hasActiveAnnotations || buddyState == .working {
            isVoiceListening = false
            clearBeam()
            return true
        }
        isPaused.toggle()
        buddyState = isPaused ? .sleeping : .default
        syncNotchActivity()
        return false
    }

    func applyVoiceStatus(
        enabled: Bool?,
        mode: String? = nil,
        provider: String? = nil,
        speaking: Bool? = nil
    ) {
        let wasSpeaking = isVoiceSpeaking
        if let enabled {
            isVoiceEnabled = enabled
            if !enabled {
                isVoiceSpeaking = false
            }
        }
        if let mode, !mode.isEmpty {
            voiceMode = mode
        }
        if let provider, !provider.isEmpty {
            voiceProvider = provider
        }
        if let speaking {
            isVoiceSpeaking = isVoiceEnabled && speaking
        }
        if isVoiceSpeaking != wasSpeaking {
            onVoiceSpeakingDidChange?(isVoiceSpeaking)
        }
    }

    func applyPersonaAndTierStatus(
        spicyMode: Bool? = nil,
        activeTier: String? = nil
    ) {
        if let spicyMode {
            isSpicyMode = spicyMode
        }
        if let activeTier, !activeTier.isEmpty {
            activeModelTier = activeTier
        }
    }

    func apply(event: PlovEvent) {
        applyVoiceStatus(
            enabled: event.voiceEnabled,
            mode: event.voiceMode,
            provider: event.voiceProvider,
            speaking: event.voiceSpeaking
        )
        applyPersonaAndTierStatus(
            spicyMode: event.spicyMode,
            activeTier: event.activeTier ?? event.routedTier
        )
        if event.eventType == "voice" || event.eventType == "persona" {
            syncNotchActivity()
            return
        }

        doneFadeTask?.cancel()
        isDemoPreviewActive = false
        if event.state == .working || event.beam.isVisible || !event.teachSteps.isEmpty || !event.annotations.isEmpty {
            isPaused = false
        }

        buddyState = event.state
        beamMode = event.beam
        targetRect = event.targetRect
        windowRect = event.windowRect
        let rawAction = (event.targetLabel?.isEmpty == false ? event.targetLabel : nil) ?? event.action
        actionLabel = (rawAction?.lowercased() == "noop") ? nil : rawAction
        speech = event.speech
        latencyMs = (event.latencyMs ?? 0) > 0 ? event.latencyMs : nil
        modelName = event.model
        lastDelivery = event.delivery

        if event.state == .working {
            commandAnswer = nil
        }

        if event.action == "teach_cleared" || event.action == "cancelled" {
            teachSession = nil
            standaloneAnnotations = []
        } else if !event.teachSteps.isEmpty {
            let activeIndex = event.teachActiveStep
                ?? event.teachSteps.firstIndex(where: { $0.status == .active })
                ?? (event.teachSteps.allSatisfy { $0.status == .completed } ? event.teachSteps.count : 0)
            let session = TeachSessionState(
                sessionId: event.teachSessionId ?? event.actionId ?? "teach-local",
                goal: event.teachGoal ?? event.speech ?? "Visual Guide",
                steps: event.teachSteps,
                activeStepIndex: activeIndex,
                annotations: event.annotations.isEmpty ? nil : event.annotations
            )
            teachSession = session
            standaloneAnnotations = []
            if session.isCompleted {
                beamMode = .done
                scheduleDoneAutoFade(delayMs: 2600)
            }
        } else if !event.annotations.isEmpty {
            teachSession = nil
            standaloneAnnotations = event.annotations
        } else if event.beam == .idle {
            teachSession = nil
            standaloneAnnotations = []
        }

        if event.requiresApproval, let actionId = event.actionId, !actionId.isEmpty {
            isCommandSubmitting = false
            isApprovalExecuting = false
            lastErrorMessage = nil
            commandAnswer = nil
            let approval = PendingApproval(
                actionId: actionId,
                action: event.action ?? "click",
                targetLabel: event.targetLabel ?? "",
                appName: event.appName ?? capturedTargetAppName ?? "Active App",
                speech: event.speech ?? "Ready to act.",
                text: event.text,
                keys: event.keys,
                query: event.query,
                risk: event.risk ?? "safe",
                requiresConfirmation: event.requiresConfirmation,
                safetyReason: event.safetyReason,
                latencyMs: event.latencyMs,
                axMs: event.axMs,
                llmMs: event.llmMs,
                modelName: event.model
            )
            pendingApproval = approval
            presentPlanPreview(from: approval)
            syncNotchActivity()
            return
        }

        let lowerAction = event.action?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() ?? ""
        if lowerAction == "answer" || lowerAction == "speak" || lowerAction == "web_search" {
            let replyText = (event.text?.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty == false
                ? event.text
                : event.speech)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            if !replyText.isEmpty {
                commandAnswer = CommandAnswer(
                    prompt: event.prompt ?? "",
                    action: lowerAction,
                    text: replyText,
                    appName: event.appName ?? capturedTargetAppName ?? "Desktop",
                    latencyMs: event.latencyMs,
                    llmMs: event.llmMs,
                    modelName: event.model,
                    query: event.query
                )
            }
        }

        if event.beam == .done || event.beam == .idle || event.action == "cancelled" {
            isApprovalExecuting = false
            pendingApproval = nil
            _ = planPreviewState.handle(.executionFinished)
            handleNotchEvent(.planPreviewDismissed)
            if event.beam == .done {
                let fadeMs = (lowerAction == "teach")
                    ? 2600
                    : ((lowerAction == "point" || lowerAction == "highlight") ? 3600 : 1800)
                scheduleDoneAutoFade(delayMs: fadeMs)
            }
        }
        syncNotchActivity()
    }

    func clearBeam() {
        doneFadeTask?.cancel()
        isDemoPreviewActive = false
        beamMode = .idle
        buddyState = isPaused ? .sleeping : .default
        targetRect = nil
        windowRect = nil
        actionLabel = nil
        speech = nil
        lastDelivery = nil
        pendingApproval = nil
        _ = planPreviewState.handle(.executionFinished)
        handleNotchEvent(.planPreviewDismissed)
        commandAnswer = nil
        teachSession = nil
        standaloneAnnotations = []
        syncNotchActivity()
    }

    /// Advances the active multi-step teach session by one step.
    /// Returns the session ID if synced progression occurred so callers can notify the engine.
    @discardableResult
    func advanceTeachStep() -> String? {
        guard var session = teachSession else { return nil }
        guard session.advance() else { return nil }
        applyUpdatedTeachSession(session)
        return session.sessionId
    }

    /// Steps back one step in the active teach session.
    func previousTeachStep() {
        guard var session = teachSession else { return }
        guard session.previous() else { return }
        applyUpdatedTeachSession(session)
    }

    /// Processes a click-through global mouse down in CG top-left coordinates.
    /// Returns the session ID when the click landed on the active step's AX rect and advanced it.
    @discardableResult
    func handleTeachClick(atCGPoint point: CGPoint) -> String? {
        guard var session = teachSession, !session.isCompleted else { return nil }
        guard session.handleClick(atCGPoint: point, slop: 10) else { return nil }
        applyUpdatedTeachSession(session)
        return session.sessionId
    }

    /// Launches a 100% offline 3-step visual teaching preview so the animated arrows,
    /// organic rings, spotlights, and step badges can be inspected without a live LLM.
    func startDemoTeachPreview() {
        doneFadeTask?.cancel()
        isDemoPreviewActive = true
        isPaused = false

        let bounds = NSScreen.screens.first?.frame ?? CGRect(x: 0, y: 0, width: 1440, height: 900)
        let step1Rect = TargetRect(
            x: Double((bounds.width * 0.24).rounded()),
            y: Double((bounds.height * 0.28).rounded()),
            width: 148,
            height: 36
        )
        let step2Rect = TargetRect(
            x: Double((bounds.width * 0.44).rounded()),
            y: Double((bounds.height * 0.44).rounded()),
            width: 176,
            height: 38
        )
        let step3Rect = TargetRect(
            x: Double((bounds.width * 0.64).rounded()),
            y: Double((bounds.height * 0.56).rounded()),
            width: 164,
            height: 40
        )

        let steps = [
            TeachStep(
                step: 1,
                title: "Click File",
                instruction: "Open the File menu to start exporting.",
                action: "click",
                targetId: 1,
                targetLabel: "File",
                rect: step1Rect,
                status: .active,
                kind: .ring
            ),
            TeachStep(
                step: 2,
                title: "Choose Export PDF",
                instruction: "Select Export as PDF from the submenu.",
                action: "click",
                targetId: 2,
                targetLabel: "Export as PDF",
                rect: step2Rect,
                status: .upcoming,
                kind: .spotlight
            ),
            TeachStep(
                step: 3,
                title: "Click Save",
                instruction: "Confirm the destination and save locally.",
                action: "click",
                targetId: 3,
                targetLabel: "Save",
                rect: step3Rect,
                status: .upcoming,
                kind: .ring
            )
        ]

        let session = TeachSessionState(
            sessionId: "demo-teach-local",
            goal: "Export document as PDF",
            steps: steps,
            activeStepIndex: 0
        )
        applyUpdatedTeachSession(session)
    }

    private func applyUpdatedTeachSession(_ session: TeachSessionState) {
        doneFadeTask?.cancel()
        teachSession = session
        standaloneAnnotations = []
        if session.isCompleted {
            beamMode = .done
            buddyState = .default
            targetRect = session.steps.last?.rect
            actionLabel = "Guide Complete"
            speech = "Guide complete: \(session.goal)."
            scheduleDoneAutoFade(delayMs: 2600)
        } else if let current = session.currentStep {
            beamMode = .active
            buddyState = .default
            targetRect = current.rect
            actionLabel = "Step \(current.step)/\(session.totalCount) · \(current.title)"
            speech = "Step \(current.step) of \(session.totalCount): \(current.title)."
        }
        syncNotchActivity()
    }

    /// Toggles a live local BorderBeam + AXFrame target preview so teammates can
    /// inspect every libraries.dev/beam state even when the Python engine is stopped.
    func toggleDemoPreview() {
        if isDemoPreviewActive {
            clearBeam()
        } else {
            demoStepIndex = 0
            applyDemoStep(index: demoStepIndex)
        }
    }

    /// Advances through Ocean (Distil Active) -> Amber (Base) -> Crimson (2FA) -> Emerald (Done) -> Idle.
    func cycleDemoPreview() {
        if !isDemoPreviewActive {
            demoStepIndex = 0
            applyDemoStep(index: 0)
            return
        }
        let nextIndex = demoStepIndex + 1
        if nextIndex >= 4 {
            clearBeam()
        } else {
            demoStepIndex = nextIndex
            applyDemoStep(index: nextIndex)
        }
    }

    private func applyDemoStep(index: Int) {
        doneFadeTask?.cancel()
        isDemoPreviewActive = true

        let primaryBounds = NSScreen.screens.first?.frame ?? CGRect(x: 0, y: 0, width: 1440, height: 900)
        let sampleTarget = TargetRect(
            x: Double(primaryBounds.width * 0.5 - 120),
            y: Double(primaryBounds.height * 0.34),
            width: 240,
            height: 56
        )

        switch index {
        case 0:
            beamMode = .active
            buddyState = .working
            targetRect = sampleTarget
            windowRect = nil
            actionLabel = "AXButton · Search"
            speech = "Local Qwen3.5-2B pointing at target (0 bytes cloud)"
            latencyMs = 239
            modelName = "Qwen3.5-2B-Q4_K_M"
        case 1:
            beamMode = .base
            buddyState = .working
            targetRect = TargetRect(
                x: sampleTarget.x + 18,
                y: sampleTarget.y + 12,
                width: 210,
                height: 48
            )
            windowRect = nil
            actionLabel = "Base 2B A/B"
            speech = "Comparing Base Qwen3.5-2B prediction"
            latencyMs = 312
            modelName = "Qwen3.5-2B-base"
        case 2:
            beamMode = .alert
            buddyState = .working
            targetRect = sampleTarget
            windowRect = nil
            actionLabel = "Safety Guard Hold"
            speech = "High-risk action paused — awaiting approval"
            latencyMs = 198
            modelName = "safety-gate"
        default:
            beamMode = .done
            buddyState = .default
            targetRect = sampleTarget
            windowRect = nil
            actionLabel = "AXPress Complete"
            speech = "Completed cleanly on local Metal GPU"
            latencyMs = 224
            modelName = "Qwen3.5-2B-Q4_K_M"
            lastDelivery = "ax_press"
            scheduleDoneAutoFade()
        }

        isPaused = false
        syncNotchActivity()
    }

    private func scheduleDoneAutoFade(delayMs: Int = 1800) {
        doneFadeTask?.cancel()
        doneFadeTask = Task { [weak self] in
            try? await Task.sleep(for: .milliseconds(delayMs))
            guard !Task.isCancelled, let self else { return }
            if self.beamMode == .done && self.pendingApproval == nil {
                self.beamMode = .idle
                self.targetRect = nil
                self.windowRect = nil
                self.lastDelivery = nil
                self.actionLabel = nil
                self.speech = nil
                self.teachSession = nil
                self.standaloneAnnotations = []
                self.isDemoPreviewActive = false
                self.syncNotchActivity()
            }
        }
    }
}
