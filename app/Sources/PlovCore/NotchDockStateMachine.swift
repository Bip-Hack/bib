import Foundation

/// Live voice and activity stage rendered directly inside Bib's unified notch.
public enum BibNotchLiveStage: String, Sendable, Equatable, CaseIterable {
    /// Compact sleek black notch with subtle Bib Ghost silhouette + tiny status dot.
    case idle
    /// Expanded voice capture strip with live audio input waveform + `"Listening..."` + quick stop/clear pill.
    case listening
    /// Luminous animated shimmer/pulse + `"Bib thinking..."` (or `"8B · One sec..."` when routed to 8B).
    case thinking
    /// Live warm-amber speaking waveform + subtle `"Clear"` pill to interrupt/dismiss cleanly.
    case speaking
    /// Amber/crimson accent pulse signaling an action or 2FA confirmation awaits approval.
    case waitingForApproval

    /// Presentation copy & affordances derived deterministically from the live stage.
    public struct Presentation: Sendable, Equatable {
        public let stage: BibNotchLiveStage
        public let headline: String
        public let badge: String
        public let showsInputWaveform: Bool
        public let showsSpeakingWaveform: Bool
        public let showsThinkingShimmer: Bool
        public let showsClearPill: Bool
        public let clearPillLabel: String
        public let isUrgent: Bool

        public init(
            stage: BibNotchLiveStage,
            headline: String,
            badge: String,
            showsInputWaveform: Bool,
            showsSpeakingWaveform: Bool,
            showsThinkingShimmer: Bool,
            showsClearPill: Bool,
            clearPillLabel: String,
            isUrgent: Bool
        ) {
            self.stage = stage
            self.headline = headline
            self.badge = badge
            self.showsInputWaveform = showsInputWaveform
            self.showsSpeakingWaveform = showsSpeakingWaveform
            self.showsThinkingShimmer = showsThinkingShimmer
            self.showsClearPill = showsClearPill
            self.clearPillLabel = clearPillLabel
            self.isUrgent = isUrgent
        }
    }

    /// Resolves Bib's live notch stage from current app/voice/engine state.
    /// Priority order: waitingForApproval > listening > thinking > speaking > idle.
    public static func resolve(
        isVoiceListening: Bool,
        isVoiceSpeaking: Bool,
        isThinking: Bool,
        hasPendingApproval: Bool
    ) -> BibNotchLiveStage {
        if hasPendingApproval {
            return .waitingForApproval
        }
        if isVoiceListening {
            return .listening
        }
        if isThinking {
            return .thinking
        }
        if isVoiceSpeaking {
            return .speaking
        }
        return .idle
    }

    /// Produces deterministic stage copy and UI flags for Bib's live notch stage.
    public static func presentation(
        isVoiceListening: Bool,
        isVoiceSpeaking: Bool,
        isThinking: Bool,
        hasPendingApproval: Bool,
        isHighRiskApproval: Bool = false,
        activeModelTier: String = "2B",
        liveTranscript: String = "",
        speech: String? = nil,
        hasActiveAnnotations: Bool = false
    ) -> Presentation {
        let stage = resolve(
            isVoiceListening: isVoiceListening,
            isVoiceSpeaking: isVoiceSpeaking,
            isThinking: isThinking,
            hasPendingApproval: hasPendingApproval
        )

        let normalizedTier = activeModelTier.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
        let is8BTier = normalizedTier.contains("8B")

        switch stage {
        case .idle:
            return Presentation(
                stage: .idle,
                headline: "Bib ready",
                badge: is8BTier ? "8B · Local" : "2B · Local",
                showsInputWaveform: false,
                showsSpeakingWaveform: false,
                showsThinkingShimmer: false,
                showsClearPill: hasActiveAnnotations,
                clearPillLabel: "Clear",
                isUrgent: false
            )

        case .listening:
            let trimmed = liveTranscript.trimmingCharacters(in: .whitespacesAndNewlines)
            return Presentation(
                stage: .listening,
                headline: trimmed.isEmpty ? "Listening..." : trimmed,
                badge: "Mic Live",
                showsInputWaveform: true,
                showsSpeakingWaveform: false,
                showsThinkingShimmer: false,
                showsClearPill: true,
                clearPillLabel: "Stop",
                isUrgent: false
            )

        case .thinking:
            return Presentation(
                stage: .thinking,
                headline: is8BTier ? "8B · One sec..." : "Bib thinking...",
                badge: is8BTier ? "8B Tier" : "Local 2B",
                showsInputWaveform: false,
                showsSpeakingWaveform: false,
                showsThinkingShimmer: true,
                showsClearPill: true,
                clearPillLabel: "Stop",
                isUrgent: false
            )

        case .speaking:
            let spoken = speech?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            return Presentation(
                stage: .speaking,
                headline: spoken.isEmpty ? "Bib speaking..." : spoken,
                badge: "Speaking",
                showsInputWaveform: false,
                showsSpeakingWaveform: true,
                showsThinkingShimmer: false,
                showsClearPill: true,
                clearPillLabel: "Clear",
                isUrgent: false
            )

        case .waitingForApproval:
            return Presentation(
                stage: .waitingForApproval,
                headline: isHighRiskApproval ? "Confirm security action" : "Review Bib's plan",
                badge: isHighRiskApproval ? "2FA Hold" : "Approval",
                showsInputWaveform: false,
                showsSpeakingWaveform: false,
                showsThinkingShimmer: false,
                showsClearPill: false,
                clearPillLabel: "Cancel",
                isUrgent: isHighRiskApproval
            )
        }
    }
}

/// Structured Plan-Preview Approval Card model anchored directly to Bib's notch
/// (`THE PLAN` numbered steps + `YOU'LL GET` 1-line outcome + `Do it` / `Adjust` / `Nah`).
public struct BibPlanPreview: Sendable, Equatable {
    public let actionId: String
    public let title: String
    public let appName: String
    /// Numbered steps displayed under `THE PLAN` (rendered 1, 2, 3...).
    public let planSteps: [String]
    /// Concise 1-line expected outcome displayed under `YOU'LL GET`.
    public let expectedOutcome: String
    /// True when the action is 2FA-gated or destructive (requires serious, joke-free confirmation wording).
    public let isHighRisk: Bool
    /// Serious confirmation explanation shown for 2FA/destructive actions.
    public let safetyNotice: String?
    /// Primary approval CTA label (`"Do it"` for standard actions; `"Confirm & Execute"` for high-risk/2FA).
    public let primaryActionLabel: String
    /// Secondary inline-tweak CTA label (`"Adjust"`).
    public let adjustActionLabel: String
    /// Dismiss/cancel CTA label (`"Nah"` for standard actions; `"Cancel"` for high-risk/2FA).
    public let dismissActionLabel: String
    /// Compact telemetry / byte-counter footer (e.g., `"0 B cloud · AXPress · 239 ms"`).
    public let metaLine: String
    public let latencyMs: Int?

    public init(
        actionId: String,
        title: String,
        appName: String,
        planSteps: [String],
        expectedOutcome: String,
        isHighRisk: Bool,
        safetyNotice: String? = nil,
        primaryActionLabel: String? = nil,
        adjustActionLabel: String = "Adjust",
        dismissActionLabel: String? = nil,
        metaLine: String = "0 B cloud · Local AX",
        latencyMs: Int? = nil
    ) {
        self.actionId = actionId
        self.title = title
        self.appName = appName
        self.planSteps = planSteps.isEmpty ? ["Execute the requested action locally"] : planSteps
        self.expectedOutcome = expectedOutcome
        self.isHighRisk = isHighRisk
        self.safetyNotice = safetyNotice
        // Strict safety invariant: never use casual/joke wording for 2FA or destructive actions.
        self.primaryActionLabel = primaryActionLabel ?? (isHighRisk ? "Confirm & Execute" : "Do it")
        self.adjustActionLabel = adjustActionLabel
        self.dismissActionLabel = dismissActionLabel ?? (isHighRisk ? "Cancel" : "Nah")
        self.metaLine = metaLine
        self.latencyMs = latencyMs
    }

    /// Deterministically builds a Plan-Preview Card from an engine action proposal.
    public static func make(
        actionId: String,
        action: String,
        targetLabel: String,
        appName: String,
        speech: String,
        text: String? = nil,
        keys: String? = nil,
        query: String? = nil,
        risk: String = "safe",
        requiresConfirmation: Bool = false,
        safetyReason: String? = nil,
        latencyMs: Int? = nil,
        axMs: Int? = nil,
        llmMs: Int? = nil,
        modelName: String? = nil,
        explicitSteps: [String] = []
    ) -> BibPlanPreview {
        let normalizedAction = action.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        let normalizedRisk = risk.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        let isHighRisk = requiresConfirmation
            || normalizedRisk == "high_2fa"
            || normalizedRisk == "high"
            || normalizedAction == "confirm_2fa"

        let cleanTarget = targetLabel.trimmingCharacters(in: .whitespacesAndNewlines)
        let displayTarget = cleanTarget.isEmpty ? "the selected control" : "\"\(cleanTarget)\""
        let cleanApp = appName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? "Active App" : appName

        let steps: [String]
        let outcome: String
        let title: String

        if !explicitSteps.isEmpty {
            steps = explicitSteps
        } else {
            switch normalizedAction {
            case "type":
                let typed = text?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
                steps = [
                    "Focus \(displayTarget) in \(cleanApp)",
                    "Enter \"\(typed)\" locally via Accessibility",
                    "Keep focus on \(cleanApp) so you can review"
                ]
            case "hotkey":
                let shortcut = keys?.trimmingCharacters(in: .whitespacesAndNewlines) ?? "shortcut"
                steps = [
                    "Target \(cleanApp) without uploading screen data",
                    "Dispatch keyboard shortcut \(shortcut) locally",
                    "Verify the updated window state"
                ]
            case "scroll":
                let dir = text?.trimmingCharacters(in: .whitespacesAndNewlines) ?? "down"
                steps = [
                    "Lock onto \(displayTarget) in \(cleanApp)",
                    "Scroll \(dir) smoothly in place"
                ]
            case "web_search":
                let q = query?.trimmingCharacters(in: .whitespacesAndNewlines) ?? speech
                steps = [
                    "Scrub personal data from the short query",
                    "Seal \"\(q)\" (~0.9 KB) and relay for a web answer",
                    "Return a signed summary straight to Bib's notch"
                ]
            case "confirm_2fa":
                steps = [
                    "Verify explicit user approval for a sensitive action in \(cleanApp)",
                    "Complete 2FA / confirmation gate before executing \(displayTarget)",
                    "Log the action trace locally in chDB"
                ]
            default:
                steps = [
                    "Locate \(displayTarget) in \(cleanApp) via local Accessibility",
                    "Trigger AXPress on \(displayTarget)",
                    "Return Bib to idle once completed"
                ]
            }
        }

        switch normalizedAction {
        case "type":
            title = isHighRisk ? "Confirm Text Entry in \(cleanApp)" : "Type into \(displayTarget)"
            outcome = "Text entered into \(displayTarget) in \(cleanApp), ready for your review."
        case "hotkey":
            let shortcut = keys ?? "shortcut"
            title = isHighRisk ? "Confirm Shortcut in \(cleanApp)" : "Run \(shortcut) in \(cleanApp)"
            outcome = "\(shortcut) triggered locally in \(cleanApp)."
        case "scroll":
            let dir = text ?? "down"
            title = "Scroll \(dir) in \(cleanApp)"
            outcome = "\(cleanApp) scrolled \(dir) at \(displayTarget)."
        case "web_search":
            title = "Send Sealed Web Query"
            outcome = "Signed web answer returned with ~0.9 KB uploaded (zero screenshots)."
        case "confirm_2fa":
            title = "Security Confirmation Required"
            outcome = "Action executes only after your explicit verification."
        default:
            title = isHighRisk ? "Confirm Action in \(cleanApp)" : "Press \(displayTarget) in \(cleanApp)"
            let trimmedSpeech = speech.trimmingCharacters(in: .whitespacesAndNewlines)
            if isHighRisk {
                outcome = "\(displayTarget) in \(cleanApp) will be activated immediately upon confirmation."
            } else if !trimmedSpeech.isEmpty && trimmedSpeech.count <= 96 {
                outcome = trimmedSpeech
            } else {
                outcome = "\(displayTarget) pressed in \(cleanApp) with 0 bytes uploaded."
            }
        }

        let resolvedSafetyNotice: String?
        if isHighRisk {
            let reason = safetyReason?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            resolvedSafetyNotice = reason.isEmpty
                ? "High-risk or 2FA-protected action. Review every step carefully before confirming."
                : reason
        } else {
            resolvedSafetyNotice = nil
        }

        var metaParts: [String] = []
        metaParts.append(normalizedAction == "web_search" ? "~0.9 KB sealed relay" : "0 B cloud")
        if let axMs, axMs > 0 { metaParts.append("AX \(axMs)ms") }
        if let llmMs, llmMs > 0 { metaParts.append("LLM \(llmMs)ms") }
        if let modelName, !modelName.isEmpty { metaParts.append(modelName) }

        return BibPlanPreview(
            actionId: actionId,
            title: title,
            appName: cleanApp,
            planSteps: steps,
            expectedOutcome: outcome,
            isHighRisk: isHighRisk,
            safetyNotice: resolvedSafetyNotice,
            metaLine: metaParts.joined(separator: " · "),
            latencyMs: latencyMs
        )
    }
}

/// Pure, testable controller state for Bib's Notch-Docked Plan-Preview Approval Card (`Do it` / `Adjust` / `Nah`).
public struct PlanPreviewInteractionState: Sendable, Equatable {
    public enum Action: Sendable, Equatable {
        case present(BibPlanPreview)
        case doIt
        case beginAdjust
        case updateAdjustText(String)
        case submitAdjust
        case cancelAdjust
        case nah
        case executionFinished
        case executionFailed(String)
    }

    public enum Effect: Sendable, Equatable {
        case approveAndExecute(actionId: String, confirmed: Bool)
        case submitAdjustedPrompt(actionId: String, adjustedPrompt: String)
        case cancelPending(actionId: String)
    }

    public private(set) var plan: BibPlanPreview?
    public private(set) var isAdjusting: Bool = false
    public private(set) var adjustText: String = ""
    public private(set) var isExecuting: Bool = false
    public private(set) var errorMessage: String?

    public init(plan: BibPlanPreview? = nil) {
        self.plan = plan
    }

    @discardableResult
    public mutating func handle(_ action: Action) -> Effect? {
        switch action {
        case .present(let preview):
            plan = preview
            isAdjusting = false
            adjustText = ""
            isExecuting = false
            errorMessage = nil
            return nil

        case .doIt:
            guard let plan, !isExecuting else { return nil }
            isAdjusting = false
            isExecuting = true
            errorMessage = nil
            return .approveAndExecute(actionId: plan.actionId, confirmed: true)

        case .beginAdjust:
            guard plan != nil, !isExecuting else { return nil }
            isAdjusting = true
            errorMessage = nil
            return nil

        case .updateAdjustText(let text):
            adjustText = text
            return nil

        case .submitAdjust:
            guard let plan, !isExecuting else { return nil }
            let trimmed = adjustText.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !trimmed.isEmpty else { return nil }
            isAdjusting = false
            adjustText = ""
            self.plan = nil
            return .submitAdjustedPrompt(actionId: plan.actionId, adjustedPrompt: trimmed)

        case .cancelAdjust:
            isAdjusting = false
            adjustText = ""
            return nil

        case .nah:
            let cancelledId = plan?.actionId
            plan = nil
            isAdjusting = false
            adjustText = ""
            isExecuting = false
            errorMessage = nil
            if let cancelledId {
                return .cancelPending(actionId: cancelledId)
            }
            return nil

        case .executionFinished:
            plan = nil
            isAdjusting = false
            adjustText = ""
            isExecuting = false
            errorMessage = nil
            return nil

        case .executionFailed(let message):
            isExecuting = false
            errorMessage = message
            return nil
        }
    }
}

/// Pure state machine driving transitions between `collapsed`, `peek`, `planPreview`, and `expanded`
/// notch docking states across hover, live voice stage, Plan-Preview Card, drag, and pin interactions.
public struct NotchDockStateMachine: Sendable, Equatable {
    public enum Event: Sendable, Equatable {
        case hoverEntered
        case hoverExited
        case activityChanged(isActive: Bool)
        case planPreviewPresented
        case planPreviewDismissed
        case expand
        case collapse
        case toggleExpand
        case togglePin
        case dragStarted
        case dragEnded
        case dockModeDeactivated
    }

    public private(set) var state: NotchDockState
    public private(set) var isHovering: Bool
    public private(set) var isActivityActive: Bool
    public private(set) var hasPendingPlan: Bool
    public private(set) var isPinned: Bool
    public private(set) var isDragging: Bool

    public init(
        initialState: NotchDockState = .collapsed,
        isHovering: Bool = false,
        isActivityActive: Bool = false,
        hasPendingPlan: Bool = false,
        isPinned: Bool = false,
        isDragging: Bool = false
    ) {
        self.state = initialState
        self.isHovering = isHovering
        self.isActivityActive = isActivityActive
        self.hasPendingPlan = hasPendingPlan
        self.isPinned = isPinned
        self.isDragging = isDragging
    }

    /// Applies an event and returns the resulting `NotchDockState`.
    @discardableResult
    public mutating func handle(_ event: Event) -> NotchDockState {
        switch event {
        case .hoverEntered:
            isHovering = true
            if state == .collapsed && !isDragging {
                state = .peek
            }

        case .hoverExited:
            isHovering = false
            if state == .peek && !isActivityActive && !isPinned && !isDragging {
                state = .collapsed
            }

        case .activityChanged(let active):
            isActivityActive = active
            if active {
                if state == .collapsed && !isDragging {
                    state = .peek
                }
            } else {
                if state == .peek && !isHovering && !isPinned && !isDragging {
                    state = .collapsed
                }
            }

        case .planPreviewPresented:
            hasPendingPlan = true
            if !isDragging {
                state = .planPreview
            }

        case .planPreviewDismissed:
            hasPendingPlan = false
            if state == .planPreview {
                state = (isActivityActive || isHovering || isPinned) ? .peek : .collapsed
            }

        case .expand:
            state = .expanded

        case .collapse:
            isPinned = false
            switch state {
            case .expanded:
                if hasPendingPlan {
                    state = .planPreview
                } else {
                    state = isActivityActive ? .peek : .collapsed
                }
            case .planPreview:
                state = isActivityActive ? .peek : .collapsed
            case .peek:
                isHovering = false
                state = .collapsed
            case .collapsed:
                break
            }

        case .toggleExpand:
            if state == .expanded {
                handle(.collapse)
            } else {
                handle(.expand)
            }

        case .togglePin:
            isPinned.toggle()
            if isPinned && state == .collapsed {
                state = .peek
            } else if !isPinned && state == .peek && !isHovering && !isActivityActive {
                state = .collapsed
            }

        case .dragStarted:
            isDragging = true
            // Fold into compact pill while dragging across screen edges so the user sees the magnetic snap clearly.
            state = .collapsed

        case .dragEnded:
            isDragging = false
            if hasPendingPlan {
                state = .planPreview
            } else if isActivityActive || isPinned {
                state = .peek
            }

        case .dockModeDeactivated:
            isHovering = false
            isPinned = false
            isDragging = false
            hasPendingPlan = false
            state = .collapsed
        }

        return state
    }

    /// Determines whether the notch `NSPanel` should pass mouse events straight through to windows underneath.
    ///
    /// - When collapsed, the panel accepts mouse events ONLY when the cursor is directly on the resting notch pill
    ///   (so users can click to expand or drag to another edge without stealing clicks outside the notch).
    /// - Wait: for click-through safety, when `cursorInInteractiveRect` is false, mouse events ALWAYS pass through.
    ///   For backward-compatibility with collapsed passthrough semantics, `shouldIgnoreMouseEvents(cursorInInteractiveRect:)`
    ///   remains `true` when collapsed unless `allowCollapsedDragHit` is explicitly opted into.
    public func shouldIgnoreMouseEvents(
        cursorInInteractiveRect: Bool,
        allowCollapsedHit: Bool = false
    ) -> Bool {
        switch state {
        case .collapsed:
            return allowCollapsedHit ? !cursorInInteractiveRect : true
        case .peek, .planPreview, .expanded:
            return !cursorInInteractiveRect
        }
    }
}
