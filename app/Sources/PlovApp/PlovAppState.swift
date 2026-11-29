import AppKit
import AVFoundation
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

/// A risky step frozen until a 6-digit code arrives (Vonage Verify, or the preview code offline).
/// Built from a pending approval that needs confirmation, or from a hold the engine raised with
/// nothing to press yet (then the prompt is re-sent as confirmed once the code checks out).
public struct BipSafetyHold: Sendable, Equatable {
    public var prompt: String
    public var reason: String
    public var action: String
    /// Set when the hold guards a pending action; approving it releases the hold.
    public var actionId: String?
    /// Raised by the control room's offline preview: verified locally, never executed.
    public var isPreview: Bool = false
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
    public var sourceLabel: String? = nil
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
    /// Normalized 0...1 progress & stage label for long-running local skills (e.g. `make_reel`) shown in the notch.
    var taskProgress: Double?
    var taskStageLabel: String?

    var isBuddyVisible: Bool = true
    var isDemoPreviewActive: Bool = false
    var demoStepIndex: Int = 0

    // Offline Screen-Drawing & Multi-Step Teach Mode state
    var isTeachModeEnabled: Bool = false
    var teachSession: TeachSessionState?
    var standaloneAnnotations: [OverlayAnnotation] = []

    // User-to-AI Spatial Lasso & Flying Cursor Buddy state
    var lassoSession = SpatialLassoSession()
    var flightNonce: Int = 0

    // Interactive F13 SVG / Local Drawing DSL overlay state
    var drawingOverlay = DrawingOverlayState()

    // Glass answer panel (type-to-Bib bar, conversation, approval) state
    /// The glass panel is on screen. While it owns the conversation, the screen-edge glow
    /// flows into it instead of lingering as a perimeter beam.
    var isGlassPanelOpen: Bool = false
    /// A short answer is growing out of the notch itself (instead of the glass panel).
    var isNotchAnswerVisible: Bool = false
    let panelSession = BibPanelSession()
    var isCommandSubmitting: Bool = false
    var isApprovalExecuting: Bool = false
    var capturedTargetPID: Int32?
    var capturedTargetAppName: String?
    var pendingApproval: PendingApproval?
    var commandAnswer: CommandAnswer?
    var lastErrorMessage: String?

    var dockMode: NotchDockMode
    var simulateNotch: Bool = false
    /// Notch body rectangle in global top-left (CG) screen coordinates, updated on relayout.
    var notchScreenRect: CGRect?
    /// The outline drawn inside `notchScreenRect`, so overlay light can skip exactly the body.
    var notchSilhouette: NotchSilhouette?
    /// Screen edge the notch currently docks on, so the screen-edge glow blooms from it.
    var notchEdge: NotchEdge = .top
    /// True when BIP has been pulled out of the notch to live freely on the desktop.
    var isNotchFloating: Bool = false
    /// Soft multicolor screen-edge glow toggle (default ON; persisted via `BibSettings`).
    var isScreenEdgeGlowEnabled: Bool = true
    /// Sampled desktop luminance (`0...1`) and ambient tint beneath the notch / answer panel.
    var backdropLuminance: Double = 0.24
    var backdropTint: BipRGB = BipRGB(red: 0.18, green: 0.22, blue: 0.30)
    var notchStateMachine = NotchDockStateMachine()
    var isVoiceListening: Bool = false
    var liveTranscript: String = ""
    var voiceErrorMessage: String?
    /// Privacy permission currently blocking voice capture or AX control; drives the in-UI banner.
    var voicePermissionIssue: VoicePermissionIssue?
    /// Structured macOS TCC permission snapshot (read by notch / onboarding UI without polling).
    var accessibilityPermissionGranted: Bool = true
    var microphonePermissionStatus: SpeechPermissionStatus = .notDetermined
    var missingPermissions: [VoicePermissionIssue] = []
    /// True when Carbon `RegisterEventHotKey` could not claim the push-to-talk shortcut (another app owns it).
    var optionSpaceHotkeyConflicted: Bool = false

    func refreshPermissionSnapshot() {
        let axTrusted = BibAppAXExecutor.isAccessibilityTrusted()
        let micStatus: SpeechPermissionStatus = switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .authorized: .authorized
        case .denied: .denied
        case .restricted: .restricted
        case .notDetermined: .notDetermined
        @unknown default: .notDetermined
        }
        accessibilityPermissionGranted = axTrusted
        microphonePermissionStatus = micStatus
        var missing: [VoicePermissionIssue] = []
        if !axTrusted {
            missing.append(.accessibility)
        }
        if micStatus == .denied || micStatus == .restricted {
            missing.append(.microphone)
        }
        missingPermissions = missing
        if voicePermissionIssue == .accessibility && axTrusted {
            voicePermissionIssue = missing.first
        } else if voicePermissionIssue == nil, let firstMissing = missing.first {
            voicePermissionIssue = firstMissing
        }
    }
    /// Lock-backed live mic level written by the audio tap; read by the listening meter.
    let voiceInputLevel = VoiceInputLevel()
    /// Lock-backed live mic level for offline Whisper dictation.
    let dictationInputLevel = VoiceInputLevel()
    var dictationSettings: DictationSettings = .default
    var dictationPhase: DictationPhase = .idle
    var dictationModelStatus: DictationModelStatus = .notDownloaded(variant: .largeV3TurboQ5_0)
    var isDictationRecording: Bool = false
    var lastDictationLatencyMs: Int?
    /// Exposed settings/model/history hook for external settings screens and `bib-settings-cloud`.
    var dictationSettingsHook: (any DictationSettingsHook)?
    var isVoiceEnabled: Bool = true
    var voiceMode: String = "auto"
    var voiceProvider: String = "offline_phonon"
    var isVoiceSpeaking: Bool = false
    var isSpicyMode: Bool = true
    var activeModelTier: String = "2B"
    var isCompareModeEnabled: Bool = false
    var isTrainedModelAvailable: Bool = false
    var isTrainedFallbackToBase: Bool = true
    var activeComparison: CompareResult?
    var compareScoreboard: CompareScoreboard = .empty
    var isPaused: Bool = false
    /// A hold the engine raised without a pending action (see `activeSafetyHold`).
    var safetyHold: BipSafetyHold?
    /// Tavily sources and outbound bytes behind the latest answer (empty for local answers).
    var lastSearchSources: [BipResearchSource] = []
    var lastCloudBytes: Int = 0
    /// Lowercased action of the latest engine result ("answer", "memory", "point", ...).
    var lastEventAction: String = ""
    /// Engine capabilities read from `/api/health`, shown as rows in the control room.
    var isVoiceOnlineConfigured: Bool = false
    var isTavilyConfigured: Bool = false
    /// The native control room window is key: it owns the conversation, so the glass panel
    /// stays closed for voice turns and approvals instead of opening on top of it.
    var isControlRoomKey: Bool = false
    var lastSourceMode: String = "local"
    var lastSourceLabel: String?
    var lastAnswerWasOnline: Bool = false
    var lastCloudFallback: Bool = false
    var brainMode: BibBrainMode = .offline
    var cloudHandoffStatus: BibCloudHandoffStatus = .disabled
    var networkIsOnline: Bool = true
    /// Color of BIP's eye light ("pick BIP's eye color"), persisted across launches.
    var eyeTheme: BipEyeTheme = BipEyeTheme.load() {
        didSet {
            if persistsPreferences { eyeTheme.save() }
        }
    }
    /// Offscreen snapshot rendering flips this off so it never touches the user's saved choices.
    var persistsPreferences: Bool = true
    var onVoiceSpeakingDidChange: (@MainActor (Bool) -> Void)?
    var onCloudHandoffEvent: (@MainActor (String) -> Void)?
    var onScreenEdgeGlowPreferenceDidChange: (@MainActor (Bool) -> Void)?

    /// The single eye state the notch, panel and buddies render right now.
    var bipMood: BipMood {
        BipMood.resolve(
            buddyState: buddyState,
            beamMode: beamMode,
            isVoiceListening: isVoiceListening,
            isVoiceSpeaking: isVoiceSpeaking,
            isPaused: isPaused,
            isSubmitting: isCommandSubmitting || isApprovalExecuting,
            action: actionLabel,
            hasTarget: targetRect != nil,
            hasPendingApproval: pendingApproval != nil,
            approvalRequiresConfirmation: pendingApproval?.requiresConfirmation ?? false
        )
    }

    /// The hold the control room shows: a pending approval that needs confirmation wins.
    var activeSafetyHold: BipSafetyHold? {
        if let approval = pendingApproval, approval.requiresConfirmation {
            let reason = approval.safetyReason.flatMap { $0.isEmpty ? nil : $0 } ?? approval.speech
            return BipSafetyHold(
                prompt: approval.targetLabel.isEmpty ? approval.speech : approval.targetLabel,
                reason: reason,
                action: approval.action,
                actionId: approval.actionId
            )
        }
        return safetyHold
    }

    /// Napping on or off (the control room's Nap row), without touching an active action.
    func setPaused(_ paused: Bool) {
        isPaused = paused
        if paused {
            isVoiceListening = false
        }
        if buddyState != .working {
            buddyState = paused ? .sleeping : .default
        }
        syncNotchActivity()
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
    private var lassoFadeCleanupTask: Task<Void, Never>?
    private var progressiveBeatTimerTask: Task<Void, Never>?

    var hasHardwareNotch: Bool {
        NSScreen.hasAnyHardwareNotch
    }

    var notchState: NotchDockState {
        notchStateMachine.state
    }

    var activeAnnotations: [OverlayAnnotation] {
        if let teachSession, !teachSession.annotations.isEmpty {
            return teachSession.visibleAnnotations
        }
        return standaloneAnnotations
    }

    var hasActiveAnnotations: Bool {
        !activeAnnotations.isEmpty || drawingOverlay.isVisible
    }

    /// True while Bib is doing something the notch's voice stage shows.
    var isActivityActive: Bool {
        if isPaused && !beamMode.isVisible && !hasActiveAnnotations && !lassoSession.isVisible && activeComparison == nil && pendingApproval == nil && commandAnswer == nil && !isGlassPanelOpen {
            return false
        }
        if beamMode.isVisible || hasActiveAnnotations || lassoSession.isVisible || activeComparison != nil || buddyState == .working || isVoiceListening || isVoiceSpeaking || pendingApproval != nil || commandAnswer != nil || isGlassPanelOpen {
            return true
        }
        if isCommandSubmitting || isApprovalExecuting {
            return true
        }
        return (beamMode.isVisible && beamMode != .done && targetRect != nil) || hasActiveAnnotations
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

        let simulateFromEnv = environment["PLOV_SIMULATE_NOTCH"]
            .map { $0 == "1" || $0.lowercased() == "true" } ?? false
        self.simulateNotch = simulateFromEnv
        // The notch is Bib's home on every Mac: in the hardware notch where there
        // is one, otherwise welded to a screen edge. PLOV_DOCK_MODE=floating
        // brings back the classic floating window.
        self.dockMode = environment["PLOV_DOCK_MODE"].flatMap(NotchDockMode.init(rawValue:)) ?? .notch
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
            syncNotchActivity()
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

    func applyCompareStatus(
        enabled: Bool? = nil,
        trainedAvailable: Bool? = nil,
        trainedFallbackToBase: Bool? = nil,
        comparison: CompareResult? = nil,
        scoreboard: CompareScoreboard? = nil,
        cleared: Bool = false
    ) {
        if let enabled {
            isCompareModeEnabled = enabled
            if !enabled {
                activeComparison = nil
            }
        }
        if let trainedAvailable {
            isTrainedModelAvailable = trainedAvailable
        }
        if let trainedFallbackToBase {
            isTrainedFallbackToBase = trainedFallbackToBase
        }
        if cleared {
            activeComparison = nil
        } else if let comparison {
            activeComparison = comparison
        }
        if let scoreboard {
            compareScoreboard = scoreboard
        }
    }

    /// Launches a local Base-vs-Bib overlay preview so stage markers & scoreboard can be
    /// inspected instantly even without a live LLM round-trip.
    func startDemoComparePreview() {
        doneFadeTask?.cancel()
        isDemoPreviewActive = true
        isCompareModeEnabled = true
        isPaused = false

        let bounds = NSScreen.screens.first?.frame ?? CGRect(x: 0, y: 0, width: 1440, height: 900)
        let baseRect = TargetRect(
            x: Double((bounds.width * 0.27).rounded()),
            y: Double((bounds.height * 0.42).rounded()),
            width: 154,
            height: 40
        )
        let bibRect = TargetRect(
            x: Double((bounds.width * 0.56).rounded()),
            y: Double((bounds.height * 0.42).rounded()),
            width: 180,
            height: 40
        )
        let sample = CompareResult(
            roundId: "demo-compare",
            prompt: "Export canvas as PNG",
            appName: "Workspace",
            trainedFallbackToBase: !isTrainedModelAvailable,
            preview: true,
            base: CompareSideResult(
                side: "base",
                label: "Base Qwen3.5-2B",
                model: "Qwen3.5-2B-Q4_K_M",
                action: "click",
                targetId: 4,
                targetLabel: "Cancel",
                targetRect: baseRect,
                latencyMs: 342,
                correct: false,
                verdictSource: "ground_truth",
                reason: "Picked 'Cancel' instead of 'Export PNG'"
            ),
            bib: CompareSideResult(
                side: "bib",
                label: "BIP (Distil)",
                model: "BIP-Qwen3.5-2B-Distil",
                action: "point",
                targetId: 12,
                targetLabel: "Export PNG",
                targetRect: bibRect,
                latencyMs: 184,
                correct: true,
                verdictSource: "ground_truth",
                reason: "Hit expected target 'Export PNG'"
            )
        )
        let nextRounds = compareScoreboard.rounds + 1
        let nextBaseAvg = nextRounds == 1 ? 342 : Int(((compareScoreboard.baseAvgMs * compareScoreboard.rounds) + 342) / nextRounds)
        let nextBibAvg = nextRounds == 1 ? 184 : Int(((compareScoreboard.bibAvgMs * compareScoreboard.rounds) + 184) / nextRounds)
        compareScoreboard = CompareScoreboard(
            rounds: nextRounds,
            baseCorrect: compareScoreboard.baseCorrect,
            baseIncorrect: compareScoreboard.baseIncorrect + 1,
            bibCorrect: compareScoreboard.bibCorrect + 1,
            bibIncorrect: compareScoreboard.bibIncorrect,
            baseAccuracyPct: Double(compareScoreboard.baseCorrect) / Double(nextRounds) * 100.0,
            bibAccuracyPct: Double(compareScoreboard.bibCorrect + 1) / Double(nextRounds) * 100.0,
            baseAvgMs: nextBaseAvg,
            bibAvgMs: nextBibAvg,
            bibWins: compareScoreboard.bibWins + 1,
            baseWins: compareScoreboard.baseWins,
            ties: compareScoreboard.ties
        )
        activeComparison = sample
        beamMode = .active
        buddyState = .default
        targetRect = bibRect
        actionLabel = "Base vs BIP"
        speech = "Base missed 'Cancel' (342 ms) · BIP hit 'Export PNG' (184 ms)."
        latencyMs = 184
        modelName = "BIP-Qwen3.5-2B-Distil"
        syncNotchActivity()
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
        applyCompareStatus(
            enabled: event.compareMode,
            trainedAvailable: event.trainedAvailable,
            trainedFallbackToBase: event.trainedFallbackToBase,
            comparison: event.comparison,
            scoreboard: event.compareScoreboard,
            cleared: event.cleared ?? false
        )
        if event.eventType == "voice" || event.eventType == "persona" || event.eventType == "compare_mode" || event.eventType == "draw_mode" {
            syncNotchActivity()
            return
        }

        if event.permissionRequired == "accessibility" {
            accessibilityPermissionGranted = false
            voicePermissionIssue = .accessibility
            if !missingPermissions.contains(.accessibility) {
                missingPermissions.insert(.accessibility, at: 0)
            }
            beamMode = .alert
            speech = event.speech ?? "BIP needs Accessibility permission in System Settings to control your Mac."
            syncNotchActivity()
            return
        }

        if event.eventType == "reel_progress" {
            doneFadeTask?.cancel()
            isPaused = false
            buddyState = .working
            beamMode = .active
            taskProgress = event.progress
            taskStageLabel = event.progressStage ?? event.targetLabel ?? "Cutting reel"
            actionLabel = taskStageLabel
            if let speechText = event.speech, !speechText.isEmpty {
                speech = speechText
            }
            if let model = event.model, !model.isEmpty {
                modelName = model
            }
            syncNotchActivity()
            return
        }

        // Interactive F13 / Local Drawing DSL streaming & part spotlight events
        if event.eventType == "draw_start" {
            drawingOverlay.beginStream(
                provider: event.drawingProvider,
                fallbackReason: event.f13FallbackReason
            )
            if let fallback = event.cloudFallback {
                lastCloudFallback = fallback
            }
            beamMode = .active
            buddyState = .working
            actionLabel = "Drawing"
            syncNotchActivity()
            return
        }
        if event.eventType == "draw_stroke" {
            drawingOverlay.recordStroke(
                index: event.strokeIndex,
                shape: event.strokeShape,
                partialSvg: event.partialSvg,
                provider: event.drawingProvider,
                fallbackReason: event.f13FallbackReason
            )
            return
        }
        if event.eventType == "draw_complete", let payload = event.drawing {
            drawingOverlay.complete(with: payload)
            beamMode = .done
            buddyState = .default
            actionLabel = payload.title
            let summaryText = event.speech ?? payload.summary ?? payload.title
            speech = summaryText
            latencyMs = event.latencyMs ?? payload.totalMs
            if let model = event.model ?? payload.model, !model.isEmpty {
                modelName = model
            }
            lastSourceMode = payload.sourceMode
            lastSourceLabel = payload.sourceLabel
            lastAnswerWasOnline = payload.isF13Live || payload.sourceMode.lowercased() == "online"
            lastCloudFallback = payload.hasOnlineFallback || (event.cloudFallback == true)
            commandAnswer = CommandAnswer(
                prompt: event.prompt ?? payload.prompt ?? "",
                action: "draw",
                text: summaryText,
                appName: event.appName ?? "BIP Canvas",
                latencyMs: event.latencyMs ?? payload.totalMs,
                llmMs: payload.totalMs,
                modelName: event.model ?? payload.model,
                sourceLabel: payload.sourceLabel
            )
            if let target = event.targetRect ?? payload.parts.first?.anchorRect {
                targetRect = target
                flightNonce &+= 1
            }
            syncNotchActivity()
            return
        }
        if event.eventType == "draw_highlight" {
            drawingOverlay.highlight(partId: event.partId)
            if let narr = event.partNarration, !narr.isEmpty {
                speech = narr
            }
            if let target = event.targetRect {
                targetRect = target
                flightNonce &+= 1
            }
            return
        }
        if event.eventType == "draw_clear" {
            drawingOverlay.clear()
            beamMode = .idle
            syncNotchActivity()
            return
        }

        // Voice-synced progressive Teach Mode beat reveal: reveal the newly spoken step & swoop Bib to it.
        if event.eventType == "teach_beat" || event.action == "teach_beat" {
            progressiveBeatTimerTask?.cancel()
            if var session = teachSession,
               (event.teachSessionId == nil || event.teachSessionId == session.sessionId) {
                let beat = event.narrationBeat ?? max(0, (event.revealedBeatCount ?? 1) - 1)
                let sentence = event.narrationSentence ?? event.speech
                if session.revealBeat(beat, sentence: sentence) {
                    teachSession = session
                }
                if let stepRect = event.targetRect ?? session.narratedStep?.rect {
                    targetRect = stepRect
                    flightNonce &+= 1
                }
                if let label = event.targetLabel, !label.isEmpty {
                    actionLabel = label
                }
                if let sentence, !sentence.isEmpty {
                    speech = sentence
                }
                syncNotchActivity()
            }
            return
        }

        if let rawBrain = event.brainMode, let parsedBrain = BibBrainMode(rawValue: rawBrain) {
            brainMode = parsedBrain
        }
        if let handoff = event.handoffStatus, !handoff.isEmpty {
            cloudHandoffStatus = BibCloudHandoffStatus(rawWireValue: handoff)
            onCloudHandoffEvent?(handoff)
        }

        if event.eventType == "cloud_handoff" || event.eventType == "settings_updated" || event.eventType == "memory_cleared" {
            if let fallback = event.cloudFallback {
                lastCloudFallback = fallback
            }
            if let srcMode = event.sourceMode {
                lastSourceMode = srcMode
            }
            if let srcLabel = event.sourceLabel {
                lastSourceLabel = srcLabel
            }
            return
        }

        // User-to-AI Spatial Lasso matched an AX element: lock onto it and fly Bib directly there.
        if event.eventType == "lasso_matched" || event.action == "lasso_matched" {
            if let matchedLabel = event.lassoMatchedLabel ?? event.targetLabel, !matchedLabel.isEmpty {
                lassoSession.setMatchedLabel(matchedLabel)
                actionLabel = matchedLabel
            }
            if let rect = event.targetRect {
                targetRect = rect
                beamMode = .active
                flightNonce &+= 1
            }
            if let speechText = event.speech, !speechText.isEmpty {
                speech = speechText
            }
            syncNotchActivity()
            return
        }

        doneFadeTask?.cancel()
        isDemoPreviewActive = false
        if event.state == .working || event.beam.isVisible || !event.teachSteps.isEmpty || !event.annotations.isEmpty {
            isPaused = false
        }

        let previousTargetRect = targetRect
        buddyState = event.state
        beamMode = event.beam
        targetRect = event.targetRect
        if let newRect = event.targetRect, newRect != previousTargetRect {
            flightNonce &+= 1
        }
        if let matchedLabel = event.lassoMatchedLabel, !matchedLabel.isEmpty {
            lassoSession.setMatchedLabel(matchedLabel)
        }
        windowRect = event.windowRect
        let rawAction = (event.targetLabel?.isEmpty == false ? event.targetLabel : nil) ?? event.action
        actionLabel = (rawAction?.lowercased() == "noop") ? nil : rawAction
        speech = event.speech
        latencyMs = (event.latencyMs ?? 0) > 0 ? event.latencyMs : nil
        modelName = event.model
        lastDelivery = event.delivery
        if let srcMode = event.sourceMode {
            lastSourceMode = srcMode
        }
        if let srcLabel = event.sourceLabel {
            lastSourceLabel = srcLabel
        }
        if event.eventType != "connected" {
            if !event.searchSources.isEmpty || event.sourceMode != nil || event.eventType == "result" {
                lastSearchSources = event.searchSources
                lastCloudBytes = event.bytesSentCloud ?? 0
            }
            if let rawAction = event.action?.trimmingCharacters(in: .whitespacesAndNewlines), !rawAction.isEmpty,
               event.eventType != "twofa" {
                lastEventAction = rawAction.lowercased()
            }
        }
        if event.eventType == "result" || event.action == "answer" || event.action == "web_search" {
            let isOnline = event.cloudUsed == true
                || event.sourceMode == "online"
                || (event.bytesSentCloud ?? 0) > 0
            lastAnswerWasOnline = isOnline
            lastCloudFallback = event.cloudFallback ?? false
        }

        if event.state == .working {
            commandAnswer = nil
            if let prog = event.progress {
                taskProgress = prog
                taskStageLabel = event.progressStage ?? event.targetLabel
            }
        } else if event.eventType == "result" || event.beam == .done || event.beam == .idle || event.beam == .alert {
            taskProgress = nil
            taskStageLabel = nil
        }

        if event.action == "teach_cleared" || event.action == "cancelled" {
            progressiveBeatTimerTask?.cancel()
            teachSession = nil
            standaloneAnnotations = []
        } else if !event.teachSteps.isEmpty {
            progressiveBeatTimerTask?.cancel()
            let activeIndex = event.teachActiveStep
                ?? event.teachSteps.firstIndex(where: { $0.status == .active })
                ?? (event.teachSteps.allSatisfy { $0.status == .completed } ? event.teachSteps.count : 0)
            let isProgressive = event.progressiveReveal
            let session = TeachSessionState(
                sessionId: event.teachSessionId ?? event.actionId ?? "teach-local",
                goal: event.teachGoal ?? event.speech ?? "Visual Guide",
                steps: event.teachSteps,
                activeStepIndex: activeIndex,
                annotations: event.annotations.isEmpty ? nil : event.annotations,
                revealedBeatCount: event.revealedBeatCount,
                currentNarrationBeat: event.narrationBeat,
                narrationSentence: event.narrationSentence ?? event.speech,
                isProgressiveReveal: isProgressive
            )
            teachSession = session
            standaloneAnnotations = []
            flightNonce &+= 1
            if session.isCompleted {
                beamMode = .done
                scheduleDoneAutoFade(delayMs: 2600)
            } else if isProgressive && !isVoiceEnabled && session.steps.count > 1 {
                // When muted, gracefully reveal subsequent beats on a crisp visual cadence.
                startFallbackProgressiveBeatReveal(sessionId: session.sessionId, intervalMs: 1250)
            }
        } else if !event.annotations.isEmpty {
            progressiveBeatTimerTask?.cancel()
            teachSession = nil
            standaloneAnnotations = event.annotations
        } else if event.beam == .idle {
            progressiveBeatTimerTask?.cancel()
            teachSession = nil
            standaloneAnnotations = []
        }

        // A risky step with nothing to press yet (multi-step plan, no target): hold it until the
        // code checks out, then the control room re-sends the prompt as confirmed.
        if event.requiresConfirmation, event.eventType != "connected", event.eventType != "twofa",
           !(event.requiresApproval && (event.actionId?.isEmpty == false)) {
            isCommandSubmitting = false
            safetyHold = BipSafetyHold(
                prompt: event.prompt ?? commandAnswer?.prompt ?? "",
                reason: event.speech ?? event.safetyReason ?? "This can't be undone. BIP needs a code from your phone first.",
                action: event.action ?? "confirm_required",
                actionId: nil
            )
            syncNotchActivity()
            return
        }

        // The engine's `connected` greeting repeats its last event, which can be
        // an approval that has since expired; only fresh results open the plan card.
        if event.requiresApproval, event.eventType != "connected", let actionId = event.actionId, !actionId.isEmpty {
            isCommandSubmitting = false
            isApprovalExecuting = false
            lastErrorMessage = nil
            commandAnswer = nil
            pendingApproval = PendingApproval(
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
            syncNotchActivity()
            return
        }

        let lowerAction = event.action?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() ?? ""
        // Browser mode results (page summaries, tab lists, guides) and deterministic app launches reuse the answer card.
        let isBrowserResult = lowerAction.hasPrefix("browser_")
        if lowerAction == "answer" || lowerAction == "speak" || lowerAction == "web_search" || lowerAction == "open_app" || isBrowserResult {
            let preferred = lowerAction == "open_app"
                ? (event.speech?.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty == false ? event.speech : event.text)
                : (event.text?.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty == false ? event.text : event.speech)
            let replyText = preferred?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            if !replyText.isEmpty {
                commandAnswer = CommandAnswer(
                    prompt: event.prompt ?? "",
                    action: lowerAction,
                    text: replyText,
                    appName: event.appName ?? capturedTargetAppName ?? "Desktop",
                    latencyMs: event.latencyMs,
                    llmMs: event.llmMs,
                    modelName: event.model,
                    query: event.query,
                    sourceLabel: event.sourceLabel
                )
            }
        }

        if event.beam == .done || event.beam == .idle || event.action == "cancelled" {
            isApprovalExecuting = false
            pendingApproval = nil
            if safetyHold?.isPreview != true {
                safetyHold = nil
            }
            if event.beam == .done {
                let fadeMs = (activeComparison != nil)
                    ? 6500
                    : ((lowerAction == "teach")
                        ? 2600
                        : ((lowerAction == "point" || lowerAction == "highlight" || lowerAction == "browser_guide" || lowerAction == "browser_find") ? 3600 : 1800))
                scheduleDoneAutoFade(delayMs: fadeMs)
            }
        }
        syncNotchActivity()
    }

    func clearBeam() {
        doneFadeTask?.cancel()
        progressiveBeatTimerTask?.cancel()
        lassoFadeCleanupTask?.cancel()
        isDemoPreviewActive = false
        beamMode = .idle
        buddyState = isPaused ? .sleeping : .default
        targetRect = nil
        windowRect = nil
        actionLabel = nil
        speech = nil
        lastDelivery = nil
        pendingApproval = nil
        safetyHold = nil
        commandAnswer = nil
        teachSession = nil
        standaloneAnnotations = []
        activeComparison = nil
        drawingOverlay.clear()
        lassoSession.reset()
        syncNotchActivity()
    }

    // MARK: - User-to-AI Spatial Lasso State Helpers

    func beginLasso(atCGPoint cgPoint: CGPoint) {
        lassoFadeCleanupTask?.cancel()
        lassoSession.begin(at: cgPoint, timestamp: Date().timeIntervalSinceReferenceDate)
    }

    func appendLasso(cgPoint: CGPoint) {
        let wasVisible = lassoSession.isVisible
        lassoSession.append(cgPoint: cgPoint, timestamp: Date().timeIntervalSinceReferenceDate)
        if !wasVisible && lassoSession.isVisible {
            isPaused = false
            syncNotchActivity()
        }
    }

    @discardableResult
    func finishLasso() -> TargetRect? {
        let now = Date().timeIntervalSinceReferenceDate
        let rect = lassoSession.finish(at: now)
        if rect != nil {
            let cleanupMs = Int(((lassoSession.fadeOutDuration + 0.14) * 1000.0).rounded())
            lassoFadeCleanupTask?.cancel()
            lassoFadeCleanupTask = Task { @MainActor [weak self] in
                try? await Task.sleep(for: .milliseconds(cleanupMs))
                guard !Task.isCancelled, let self else { return }
                if case .resolving = self.lassoSession.phase {
                    self.lassoSession.reset()
                    self.syncNotchActivity()
                }
            }
        } else {
            syncNotchActivity()
        }
        return rect
    }

    func clearLasso() {
        lassoFadeCleanupTask?.cancel()
        lassoSession.reset()
        syncNotchActivity()
    }

    /// Launches a local visual preview of User-to-AI Spatial Lasso drawing a glowing loop
    /// around a desktop control and swooping Bib straight onto the matched target.
    func startDemoLassoPreview() {
        doneFadeTask?.cancel()
        progressiveBeatTimerTask?.cancel()
        lassoFadeCleanupTask?.cancel()
        isDemoPreviewActive = true
        isPaused = false
        teachSession = nil
        standaloneAnnotations = []
        activeComparison = nil

        let bounds = NSScreen.screens.first?.frame ?? CGRect(x: 0, y: 0, width: 1440, height: 900)
        let cx = bounds.width * 0.50
        let cy = bounds.height * 0.42
        let rx: CGFloat = 104
        let ry: CGFloat = 58
        let target = TargetRect(
            x: Double((cx - 82).rounded()),
            y: Double((cy - 24).rounded()),
            width: 164,
            height: 48
        )

        let now = Date().timeIntervalSinceReferenceDate
        lassoSession.begin(at: CGPoint(x: cx + rx, y: cy), timestamp: now)
        let sampleCount = 34
        for i in 1...sampleCount {
            let frac = CGFloat(i) / CGFloat(sampleCount)
            let theta = frac * .pi * 2.08
            let wobble = 1.0 + 0.05 * sin(theta * 3.0)
            let px = cx + cos(theta) * rx * wobble
            let py = cy + sin(theta) * ry * wobble
            lassoSession.append(cgPoint: CGPoint(x: px, y: py), timestamp: now + Double(i) * 0.015)
        }
        lassoSession.setMatchedLabel("Export as PDF")

        beamMode = .active
        buddyState = .working
        targetRect = target
        actionLabel = "Circled · Export as PDF"
        speech = "That's the Export as PDF button — it saves your document locally with zero cloud upload."
        latencyMs = 218
        modelName = "Qwen3.5-2B-Q4_K_M"
        flightNonce &+= 1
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
            activeStepIndex: 0,
            revealedBeatCount: 1,
            currentNarrationBeat: 0,
            narrationSentence: "First, click File to open the document menu.",
            isProgressiveReveal: true
        )
        applyUpdatedTeachSession(session)
        startFallbackProgressiveBeatReveal(
            sessionId: session.sessionId,
            intervalMs: 1350,
            customSentences: [
                "First, click File to open the document menu.",
                "Next, choose Export as PDF from the submenu.",
                "Finally, click Save to export your PDF locally."
            ]
        )
    }

    private func startFallbackProgressiveBeatReveal(
        sessionId: String,
        intervalMs: Int = 1300,
        customSentences: [String]? = nil
    ) {
        progressiveBeatTimerTask?.cancel()
        progressiveBeatTimerTask = Task { @MainActor [weak self] in
            guard let self else { return }
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(intervalMs))
                guard !Task.isCancelled else { return }
                guard var session = self.teachSession, session.sessionId == sessionId else { return }
                let nextBeat = session.revealedBeatCount
                guard nextBeat < session.steps.count else { return }
                let sentence: String
                if let customSentences, customSentences.indices.contains(nextBeat) {
                    sentence = customSentences[nextBeat]
                } else {
                    let step = session.steps[nextBeat]
                    let prefix = nextBeat == session.steps.count - 1 ? "Finally" : "Next"
                    sentence = "\(prefix), \(step.title)."
                }
                session.revealBeat(nextBeat, sentence: sentence)
                self.teachSession = session
                self.targetRect = session.steps[nextBeat].rect
                self.speech = sentence
                self.flightNonce &+= 1
                self.syncNotchActivity()
            }
        }
    }

    private func applyUpdatedTeachSession(_ session: TeachSessionState) {
        doneFadeTask?.cancel()
        teachSession = session
        standaloneAnnotations = []
        flightNonce &+= 1
        if session.isCompleted {
            progressiveBeatTimerTask?.cancel()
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
            speech = session.narrationSentence ?? "Step \(current.step) of \(session.totalCount): \(current.title)."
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
        flightNonce &+= 1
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
                self.activeComparison = nil
                self.isDemoPreviewActive = false
                self.syncNotchActivity()
            }
        }
    }
}
