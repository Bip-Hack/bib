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
    var notchStateMachine = NotchDockStateMachine()
    var notchGeometry: NotchGeometry
    var isVoiceListening: Bool = false
    var isPaused: Bool = false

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

    var isActivityActive: Bool {
        if isPaused && !beamMode.isVisible && pendingApproval == nil && commandAnswer == nil && !isCommandHUDOpen {
            return false
        }
        if beamMode.isVisible || buddyState == .working || isVoiceListening || pendingApproval != nil || commandAnswer != nil || isCommandHUDOpen {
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
        self.dockMode = (NSScreen.hasAnyHardwareNotch || simulateFromEnv) ? .notch : .floating
        self.notchGeometry = NotchGeometry.compute(from: metrics, simulateNotch: simulateFromEnv)
    }

    func refreshNotchGeometry(from metrics: ScreenNotchMetrics) {
        notchGeometry = NotchGeometry.compute(from: metrics, simulateNotch: simulateNotch)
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
        if beamMode.isVisible || buddyState == .working {
            isVoiceListening = false
            clearBeam()
            return true
        }
        isPaused.toggle()
        buddyState = isPaused ? .sleeping : .default
        syncNotchActivity()
        return false
    }

    func apply(event: PlovEvent) {
        doneFadeTask?.cancel()
        isDemoPreviewActive = false
        if event.state == .working || event.beam.isVisible {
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

        if event.requiresApproval, let actionId = event.actionId, !actionId.isEmpty {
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
            if event.beam == .done {
                let fadeMs = (lowerAction == "point" || lowerAction == "highlight") ? 3600 : 1800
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
        commandAnswer = nil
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
                self.isDemoPreviewActive = false
                self.syncNotchActivity()
            }
        }
    }
}
