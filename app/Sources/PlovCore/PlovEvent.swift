import CoreGraphics
import Foundation

/// Visual border beam state aligned with libraries.dev/beam color semantics.
public enum BeamMode: String, Sendable, CaseIterable, Equatable {
    /// Clean desktop with zero mounted beam layers.
    case idle
    /// Cobalt-indigo ocean beam while the local distilled AI is acting.
    case active
    /// Warm amber sunset beam for Base-model A/B comparison.
    case base
    /// Urgent crimson breathing wash for 2FA / safety freeze or errors.
    case alert
    /// Crisp emerald completion pulse that fades out automatically.
    case done

    public init(rawWireValue: String?) {
        switch rawWireValue?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() {
        case "active", "working", "ocean", "distil", "running", "acting":
            self = .active
        case "base", "amber", "sunset", "compare", "comparison":
            self = .base
        case "alert", "crimson", "freeze", "2fa", "safety", "danger", "error", "blocked":
            self = .alert
        case "done", "complete", "completed", "success", "emerald":
            self = .done
        default:
            self = .idle
        }
    }

    public var isVisible: Bool {
        self != .idle
    }

    public var label: String {
        switch self {
        case .idle: "Idle"
        case .active: "Local AI Active"
        case .base: "Base Model Compare"
        case .alert: "Safety Freeze"
        case .done: "Action Complete"
        }
    }
}

/// Companion buddy activity state broadcast by the local engine.
public enum BuddyActivityState: String, Sendable, Equatable {
    case `default`
    case working
    case sleeping

    public init(rawWireValue: String?) {
        switch rawWireValue?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() {
        case "working", "thinking", "acting", "busy":
            self = .working
        case "sleeping", "paused", "offline":
            self = .sleeping
        default:
            self = .default
        }
    }
}

/// CoreGraphics global top-left rectangle emitted by AXUIElement capture.
public struct TargetRect: Sendable, Equatable, Codable {
    public var x: Double
    public var y: Double
    public var width: Double
    public var height: Double

    public init(x: Double, y: Double, width: Double, height: Double) {
        self.x = x
        self.y = y
        self.width = width
        self.height = height
    }

    public var cgRect: CGRect {
        CGRect(x: x, y: y, width: width, height: height)
    }

    public var isNonEmpty: Bool {
        width > 0 && height > 0
    }

    private enum CodingKeys: String, CodingKey {
        case x, y, w, h, width, height
    }

    public init(from decoder: Decoder) throws {
        if var arrayContainer = try? decoder.unkeyedContainer(), arrayContainer.count == 4 {
            self.x = try arrayContainer.decode(Double.self)
            self.y = try arrayContainer.decode(Double.self)
            self.width = try arrayContainer.decode(Double.self)
            self.height = try arrayContainer.decode(Double.self)
            return
        }

        let container = try decoder.container(keyedBy: CodingKeys.self)
        self.x = try container.decode(Double.self, forKey: .x)
        self.y = try container.decode(Double.self, forKey: .y)
        if let w = try container.decodeIfPresent(Double.self, forKey: .w) {
            self.width = w
        } else {
            self.width = try container.decode(Double.self, forKey: .width)
        }
        if let h = try container.decodeIfPresent(Double.self, forKey: .h) {
            self.height = h
        } else {
            self.height = try container.decode(Double.self, forKey: .height)
        }
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(x, forKey: .x)
        try container.encode(y, forKey: .y)
        try container.encode(width, forKey: .w)
        try container.encode(height, forKey: .h)
    }
}

/// Live event broadcast over `ws://127.0.0.1:8765/ws` by `engine/server.py`.
public struct PlovEvent: Sendable, Equatable, Decodable {
    public var eventType: String?
    public var state: BuddyActivityState
    public var beam: BeamMode
    public var action: String?
    public var actionId: String?
    public var targetRect: TargetRect?
    public var windowRect: TargetRect?
    public var targetLabel: String?
    public var appName: String?
    public var latencyMs: Int?
    public var axMs: Int?
    public var llmMs: Int?
    public var speech: String?
    public var model: String?
    public var risk: String?
    public var text: String?
    public var keys: String?
    public var query: String?
    public var delivery: String?
    public var executed: Bool
    public var notInstalled: Bool
    public var requiresApproval: Bool
    public var requiresConfirmation: Bool
    public var safetyReason: String?
    public var prompt: String?
    public var teachSessionId: String?
    public var teachGoal: String?
    public var teachActiveStep: Int?
    public var teachSteps: [TeachStep]
    public var annotations: [OverlayAnnotation]
    public var progressiveReveal: Bool
    public var narrationBeat: Int?
    public var revealedBeatCount: Int?
    public var narrationSentence: String?
    public var lassoRect: TargetRect?
    public var lassoMatchedLabel: String?
    public var voiceEnabled: Bool?
    public var voiceMode: String?
    public var voiceProvider: String?
    public var voiceSpeaking: Bool?
    public var spicyMode: Bool?
    public var personaMode: String?
    public var activeTier: String?
    public var routedTier: String?
    public var fillerSpeech: String?
    public var compareMode: Bool?
    public var trainedAvailable: Bool?
    public var trainedFallbackToBase: Bool?
    public var comparison: CompareResult?
    public var compareScoreboard: CompareScoreboard?
    public var drawingId: String?
    public var drawing: InteractiveDrawingPayload?
    public var partId: String?
    public var partName: String?
    public var partNarration: String?
    public var strokeIndex: Int?
    public var strokeShape: DrawingDSLShape?
    public var partialSvg: String?
    public var drawingProvider: String?
    public var f13FallbackReason: String?
    public var cleared: Bool?
    public var sourceMode: String?
    public var sourceLabel: String?
    public var cloudUsed: Bool?
    public var cloudFallback: Bool?
    public var cloudProvider: String?
    public var handoffStatus: String?
    public var brainMode: String?
    public var bytesSentCloud: Int?
    /// Normalized 0...1 task progress emitted by long-running local skills (e.g. `make_reel`).
    public var progress: Double?
    /// Short stage label paired with `progress` (e.g. `"Whisper captions"`, `"Exporting 9:16"`).
    public var progressStage: String?
    /// Non-nil when an action could not run because a macOS TCC permission (e.g. `"accessibility"`) is missing.
    public var permissionRequired: String?
    /// Web sources behind an Online Research answer (Tavily), empty for local answers.
    public var searchSources: [BipResearchSource] = []

    public init(
        eventType: String? = nil,
        state: BuddyActivityState = .default,
        beam: BeamMode = .idle,
        action: String? = nil,
        actionId: String? = nil,
        targetRect: TargetRect? = nil,
        windowRect: TargetRect? = nil,
        targetLabel: String? = nil,
        appName: String? = nil,
        latencyMs: Int? = nil,
        axMs: Int? = nil,
        llmMs: Int? = nil,
        speech: String? = nil,
        model: String? = nil,
        risk: String? = nil,
        text: String? = nil,
        keys: String? = nil,
        query: String? = nil,
        delivery: String? = nil,
        executed: Bool = false,
        notInstalled: Bool = false,
        requiresApproval: Bool = false,
        requiresConfirmation: Bool = false,
        safetyReason: String? = nil,
        prompt: String? = nil,
        teachSessionId: String? = nil,
        teachGoal: String? = nil,
        teachActiveStep: Int? = nil,
        teachSteps: [TeachStep] = [],
        annotations: [OverlayAnnotation] = [],
        progressiveReveal: Bool = false,
        narrationBeat: Int? = nil,
        revealedBeatCount: Int? = nil,
        narrationSentence: String? = nil,
        lassoRect: TargetRect? = nil,
        lassoMatchedLabel: String? = nil,
        voiceEnabled: Bool? = nil,
        voiceMode: String? = nil,
        voiceProvider: String? = nil,
        voiceSpeaking: Bool? = nil,
        spicyMode: Bool? = nil,
        personaMode: String? = nil,
        activeTier: String? = nil,
        routedTier: String? = nil,
        fillerSpeech: String? = nil,
        compareMode: Bool? = nil,
        trainedAvailable: Bool? = nil,
        trainedFallbackToBase: Bool? = nil,
        comparison: CompareResult? = nil,
        compareScoreboard: CompareScoreboard? = nil,
        drawingId: String? = nil,
        drawing: InteractiveDrawingPayload? = nil,
        partId: String? = nil,
        partName: String? = nil,
        partNarration: String? = nil,
        strokeIndex: Int? = nil,
        strokeShape: DrawingDSLShape? = nil,
        partialSvg: String? = nil,
        drawingProvider: String? = nil,
        f13FallbackReason: String? = nil,
        cleared: Bool? = nil,
        sourceMode: String? = nil,
        sourceLabel: String? = nil,
        cloudUsed: Bool? = nil,
        cloudFallback: Bool? = nil,
        cloudProvider: String? = nil,
        handoffStatus: String? = nil,
        brainMode: String? = nil,
        bytesSentCloud: Int? = nil,
        progress: Double? = nil,
        progressStage: String? = nil
    ) {
        self.eventType = eventType
        self.state = state
        self.beam = beam
        self.action = action
        self.actionId = actionId
        self.targetRect = targetRect
        self.windowRect = windowRect
        self.targetLabel = targetLabel
        self.appName = appName
        self.latencyMs = latencyMs
        self.axMs = axMs
        self.llmMs = llmMs
        self.speech = speech
        self.model = model
        self.risk = risk
        self.text = text
        self.keys = keys
        self.query = query
        self.delivery = delivery
        self.executed = executed
        self.notInstalled = notInstalled
        self.requiresApproval = requiresApproval
        self.requiresConfirmation = requiresConfirmation
        self.safetyReason = safetyReason
        self.prompt = prompt
        self.teachSessionId = teachSessionId
        self.teachGoal = teachGoal
        self.teachActiveStep = teachActiveStep
        self.teachSteps = teachSteps
        self.annotations = annotations
        self.progressiveReveal = progressiveReveal
        self.narrationBeat = narrationBeat
        self.revealedBeatCount = revealedBeatCount
        self.narrationSentence = narrationSentence
        self.lassoRect = lassoRect
        self.lassoMatchedLabel = lassoMatchedLabel
        self.voiceEnabled = voiceEnabled
        self.voiceMode = voiceMode
        self.voiceProvider = voiceProvider
        self.voiceSpeaking = voiceSpeaking
        self.spicyMode = spicyMode
        self.personaMode = personaMode
        self.activeTier = activeTier
        self.routedTier = routedTier
        self.fillerSpeech = fillerSpeech
        self.compareMode = compareMode
        self.trainedAvailable = trainedAvailable
        self.trainedFallbackToBase = trainedFallbackToBase
        self.comparison = comparison
        self.compareScoreboard = compareScoreboard
        self.drawingId = drawingId
        self.drawing = drawing
        self.partId = partId
        self.partName = partName
        self.partNarration = partNarration
        self.strokeIndex = strokeIndex
        self.strokeShape = strokeShape
        self.partialSvg = partialSvg
        self.drawingProvider = drawingProvider
        self.f13FallbackReason = f13FallbackReason
        self.cleared = cleared
        self.sourceMode = sourceMode
        self.sourceLabel = sourceLabel
        self.cloudUsed = cloudUsed
        self.cloudFallback = cloudFallback
        self.cloudProvider = cloudProvider
        self.handoffStatus = handoffStatus
        self.brainMode = brainMode
        self.bytesSentCloud = bytesSentCloud
        self.progress = progress
        self.progressStage = progressStage
    }

    private enum CodingKeys: String, CodingKey {
        case eventType = "type"
        case state
        case beam
        case action
        case actionId = "action_id"
        case targetRect = "target_rect"
        case windowRect = "window_rect"
        case targetLabel = "target_label"
        case appName = "app"
        case latencyMs = "latency_ms"
        case axMs = "ax_ms"
        case llmMs = "llm_ms"
        case speech
        case model
        case risk
        case text
        case keys
        case hotkey
        case query
        case delivery
        case executed
        case notInstalled = "not_installed"
        case requiresApproval = "requires_approval"
        case requiresConfirmation = "requires_confirmation"
        case safetyReason = "safety_reason"
        case prompt
        case teachSessionId = "teach_session_id"
        case teachGoal = "teach_goal"
        case teachActiveStep = "teach_active_step"
        case teachSteps = "teach_steps"
        case annotations
        case progressiveReveal = "progressive_reveal"
        case narrationBeat = "narration_beat"
        case revealedBeatCount = "revealed_beat_count"
        case narrationSentence = "narration_sentence"
        case lassoRect = "lasso_rect"
        case lassoMatchedLabel = "lasso_matched_label"
        case voiceEnabled = "voice_enabled"
        case voiceMode = "voice_mode"
        case voiceProvider = "voice_provider"
        case voiceSpeaking = "voice_speaking"
        case spicyMode = "spicy_mode"
        case spicy
        case personaMode = "persona_mode"
        case activeTier = "active_tier"
        case routedTier = "routed_tier"
        case fillerSpeech = "filler_speech"
        case compareMode = "compare_mode"
        case trainedAvailable = "trained_available"
        case trainedFallbackToBase = "trained_fallback_to_base"
        case comparison
        case compareScoreboard = "compare_scoreboard"
        case drawingId = "drawing_id"
        case drawing
        case partId = "part_id"
        case partName = "part_name"
        case partNarration = "part_narration"
        case strokeIndex = "stroke_index"
        case strokeShape = "shape"
        case partialSvg = "partial_svg"
        case drawingProvider = "provider"
        case f13FallbackReason = "f13_fallback_reason"
        case cleared
        case sourceMode = "source_mode"
        case sourceLabel = "source_label"
        case cloudUsed = "cloud_used"
        case cloudFallback = "cloud_fallback"
        case cloudProvider = "cloud_provider"
        case handoffStatus = "handoff_status"
        case brainMode = "brain_mode"
        case bytesSentCloud = "bytes_sent_cloud"
        case progress
        case progressStage = "progress_stage"
        case stage
        case permissionRequired = "permission_required"
        case searchSources = "search_sources"
        case x
        case y
    }

    private static func decodeOptionalRoundedInt(
        from container: KeyedDecodingContainer<CodingKeys>,
        forKey key: CodingKeys
    ) -> Int? {
        if let intVal = try? container.decodeIfPresent(Int.self, forKey: key) {
            return intVal
        }
        if let doubleVal = try? container.decodeIfPresent(Double.self, forKey: key) {
            return Int(doubleVal.rounded())
        }
        return nil
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        self.eventType = try container.decodeIfPresent(String.self, forKey: .eventType)
        let rawState = try container.decodeIfPresent(String.self, forKey: .state)
        let rawBeam = try container.decodeIfPresent(String.self, forKey: .beam)

        self.state = BuddyActivityState(rawWireValue: rawState)
        self.model = try container.decodeIfPresent(String.self, forKey: .model)
        self.risk = try container.decodeIfPresent(String.self, forKey: .risk)

        var resolvedBeam = BeamMode(rawWireValue: rawBeam)
        if rawBeam == nil, self.state == .working {
            resolvedBeam = .active
        }
        if resolvedBeam == .active, let model = self.model?.lowercased(), model.contains("base") {
            resolvedBeam = .base
        }
        if let risk = self.risk?.lowercased(),
           risk == "high" || risk == "high_2fa" || risk == "critical",
           resolvedBeam == .active {
            resolvedBeam = .alert
        }
        self.beam = resolvedBeam

        self.action = try container.decodeIfPresent(String.self, forKey: .action)
        self.actionId = try container.decodeIfPresent(String.self, forKey: .actionId)
        self.windowRect = try container.decodeIfPresent(TargetRect.self, forKey: .windowRect)
        self.targetLabel = try container.decodeIfPresent(String.self, forKey: .targetLabel)
        self.appName = try container.decodeIfPresent(String.self, forKey: .appName)
        let decodedSpeech = try container.decodeIfPresent(String.self, forKey: .speech)
        let decodedText = try container.decodeIfPresent(String.self, forKey: .text)
        self.text = decodedText
        let lowerAction = self.action?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        let trimmedText = decodedText?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let trimmedSpeech = decodedSpeech?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        if (lowerAction == "answer" || lowerAction == "speak"),
           !trimmedText.isEmpty,
           (trimmedSpeech.isEmpty || trimmedSpeech == "Answering locally from screen context.") {
            self.speech = trimmedText
        } else {
            self.speech = decodedSpeech
        }
        let decodedKeys = try container.decodeIfPresent(String.self, forKey: .keys)
        let decodedHotkey = try container.decodeIfPresent(String.self, forKey: .hotkey)
        self.keys = decodedKeys ?? decodedHotkey
        self.query = try container.decodeIfPresent(String.self, forKey: .query)
        self.delivery = try container.decodeIfPresent(String.self, forKey: .delivery)
        self.executed = try container.decodeIfPresent(Bool.self, forKey: .executed) ?? false
        self.notInstalled = try container.decodeIfPresent(Bool.self, forKey: .notInstalled) ?? false
        self.requiresApproval = try container.decodeIfPresent(Bool.self, forKey: .requiresApproval) ?? false
        self.requiresConfirmation = try container.decodeIfPresent(Bool.self, forKey: .requiresConfirmation) ?? false
        self.safetyReason = try container.decodeIfPresent(String.self, forKey: .safetyReason)
        self.prompt = try container.decodeIfPresent(String.self, forKey: .prompt)
        self.teachSessionId = try container.decodeIfPresent(String.self, forKey: .teachSessionId)
        self.teachGoal = try container.decodeIfPresent(String.self, forKey: .teachGoal)
        self.teachActiveStep = try container.decodeIfPresent(Int.self, forKey: .teachActiveStep)
        self.teachSteps = (try? container.decodeIfPresent([TeachStep].self, forKey: .teachSteps)) ?? []
        self.annotations = (try? container.decodeIfPresent([OverlayAnnotation].self, forKey: .annotations)) ?? []
        self.progressiveReveal = (try? container.decodeIfPresent(Bool.self, forKey: .progressiveReveal)) ?? false
        self.narrationBeat = try container.decodeIfPresent(Int.self, forKey: .narrationBeat)
        self.revealedBeatCount = try container.decodeIfPresent(Int.self, forKey: .revealedBeatCount)
        self.narrationSentence = try container.decodeIfPresent(String.self, forKey: .narrationSentence)
        self.lassoRect = try container.decodeIfPresent(TargetRect.self, forKey: .lassoRect)
        self.lassoMatchedLabel = try container.decodeIfPresent(String.self, forKey: .lassoMatchedLabel)
        self.voiceEnabled = try container.decodeIfPresent(Bool.self, forKey: .voiceEnabled)
        self.voiceMode = try container.decodeIfPresent(String.self, forKey: .voiceMode)
        self.voiceProvider = try container.decodeIfPresent(String.self, forKey: .voiceProvider)
        self.voiceSpeaking = try container.decodeIfPresent(Bool.self, forKey: .voiceSpeaking)
        let decodedSpicyMode = try container.decodeIfPresent(Bool.self, forKey: .spicyMode)
        let decodedSpicyAlt = try container.decodeIfPresent(Bool.self, forKey: .spicy)
        self.spicyMode = decodedSpicyMode ?? decodedSpicyAlt
        self.personaMode = try container.decodeIfPresent(String.self, forKey: .personaMode)
        self.activeTier = try container.decodeIfPresent(String.self, forKey: .activeTier)
        self.routedTier = try container.decodeIfPresent(String.self, forKey: .routedTier)
        self.fillerSpeech = try container.decodeIfPresent(String.self, forKey: .fillerSpeech)
        self.compareMode = try container.decodeIfPresent(Bool.self, forKey: .compareMode)
        self.trainedAvailable = try container.decodeIfPresent(Bool.self, forKey: .trainedAvailable)
        self.trainedFallbackToBase = try container.decodeIfPresent(Bool.self, forKey: .trainedFallbackToBase)
        self.comparison = try? container.decodeIfPresent(CompareResult.self, forKey: .comparison)
        self.compareScoreboard = try? container.decodeIfPresent(CompareScoreboard.self, forKey: .compareScoreboard)
        self.drawingId = try container.decodeIfPresent(String.self, forKey: .drawingId)
        self.drawing = try? container.decodeIfPresent(InteractiveDrawingPayload.self, forKey: .drawing)
        self.partId = try container.decodeIfPresent(String.self, forKey: .partId)
        self.partName = try container.decodeIfPresent(String.self, forKey: .partName)
        self.partNarration = try container.decodeIfPresent(String.self, forKey: .partNarration)
        self.strokeIndex = try container.decodeIfPresent(Int.self, forKey: .strokeIndex)
        self.strokeShape = try? container.decodeIfPresent(DrawingDSLShape.self, forKey: .strokeShape)
        self.partialSvg = try container.decodeIfPresent(String.self, forKey: .partialSvg)
        self.drawingProvider = try container.decodeIfPresent(String.self, forKey: .drawingProvider)
        self.f13FallbackReason = try container.decodeIfPresent(String.self, forKey: .f13FallbackReason)
        self.cleared = try container.decodeIfPresent(Bool.self, forKey: .cleared)
        self.sourceMode = try container.decodeIfPresent(String.self, forKey: .sourceMode)
        self.sourceLabel = try container.decodeIfPresent(String.self, forKey: .sourceLabel)
        self.cloudUsed = try container.decodeIfPresent(Bool.self, forKey: .cloudUsed)
        self.cloudFallback = try container.decodeIfPresent(Bool.self, forKey: .cloudFallback)
        self.cloudProvider = try container.decodeIfPresent(String.self, forKey: .cloudProvider)
        self.handoffStatus = try container.decodeIfPresent(String.self, forKey: .handoffStatus)
        self.brainMode = try container.decodeIfPresent(String.self, forKey: .brainMode)
        self.bytesSentCloud = Self.decodeOptionalRoundedInt(from: container, forKey: .bytesSentCloud)
        if let rawProgress = try container.decodeIfPresent(Double.self, forKey: .progress) {
            self.progress = min(1.0, max(0.0, rawProgress))
        } else {
            self.progress = nil
        }
        let decodedProgressStage = try container.decodeIfPresent(String.self, forKey: .progressStage)
        let decodedStage = try container.decodeIfPresent(String.self, forKey: .stage)
        self.progressStage = decodedProgressStage ?? decodedStage
        self.permissionRequired = try container.decodeIfPresent(String.self, forKey: .permissionRequired)
        self.searchSources = (try? container.decodeIfPresent([BipResearchSource].self, forKey: .searchSources)) ?? []

        self.latencyMs = Self.decodeOptionalRoundedInt(from: container, forKey: .latencyMs)
        self.axMs = Self.decodeOptionalRoundedInt(from: container, forKey: .axMs)
        self.llmMs = Self.decodeOptionalRoundedInt(from: container, forKey: .llmMs)

        if let decodedTarget = try container.decodeIfPresent(TargetRect.self, forKey: .targetRect),
           decodedTarget.isNonEmpty {
            self.targetRect = decodedTarget
        } else if let pointX = try container.decodeIfPresent(Double.self, forKey: .x),
                  let pointY = try container.decodeIfPresent(Double.self, forKey: .y) {
            // Synthesize a crisp 48x48 highlight around bare CGEvent click coordinates.
            self.targetRect = TargetRect(x: pointX - 24, y: pointY - 24, width: 48, height: 48)
        } else {
            self.targetRect = nil
        }
    }
}
