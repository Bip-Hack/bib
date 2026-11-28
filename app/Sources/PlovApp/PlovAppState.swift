import AppKit
import Foundation
import Observation
import PlovCore

public enum EngineConnectionState: String, Sendable, Equatable {
    case disconnected = "Offline"
    case connecting = "Connecting"
    case connected = "Engine Connected"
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

    var isBuddyVisible: Bool = true
    var isDemoPreviewActive: Bool = false
    var demoStepIndex: Int = 0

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

    private var doneFadeTask: Task<Void, Never>?

    var hasHardwareNotch: Bool {
        notchGeometry.hasHardwareNotch
    }

    var notchState: NotchDockState {
        notchStateMachine.state
    }

    var isActivityActive: Bool {
        if isPaused && !beamMode.isVisible {
            return false
        }
        if beamMode.isVisible || buddyState == .working || isVoiceListening {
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

        self.fullHUDURL = URL(string: baseUI) ?? URL(string: "http://127.0.0.1:5173")!
        self.buddyOverlayURL = URL(string: overlayRaw) ?? URL(string: "http://127.0.0.1:5173/?mode=overlay")!
        self.engineWebSocketURL = URL(string: wsRaw) ?? URL(string: "ws://127.0.0.1:8765/ws")!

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
        let rawAction = event.targetLabel ?? event.action
        actionLabel = (rawAction?.lowercased() == "noop") ? nil : rawAction
        speech = event.speech
        latencyMs = (event.latencyMs ?? 0) > 0 ? event.latencyMs : nil
        modelName = event.model

        if event.beam == .done {
            scheduleDoneAutoFade()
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
            speech = "Local Qwen3.5 Distil clicking target (0 bytes cloud)"
            latencyMs = 239
            modelName = "qwen3.5-0.8b-distil"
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
            actionLabel = "Base 0.8B A/B"
            speech = "Comparing untrained Base 0.8B prediction"
            latencyMs = 312
            modelName = "qwen3.5-0.8b-base"
        case 2:
            beamMode = .alert
            buddyState = .working
            targetRect = sampleTarget
            windowRect = nil
            actionLabel = "Vonage 2FA Guard"
            speech = "High-risk action paused — awaiting 2FA confirmation"
            latencyMs = 198
            modelName = "safety-gate"
        default:
            beamMode = .done
            buddyState = .default
            targetRect = sampleTarget
            windowRect = nil
            actionLabel = "Action Complete"
            speech = "Completed cleanly on local Metal GPU"
            latencyMs = 224
            modelName = "qwen3.5-0.8b-distil"
            scheduleDoneAutoFade()
        }

        isPaused = false
        syncNotchActivity()
    }

    private func scheduleDoneAutoFade() {
        doneFadeTask?.cancel()
        doneFadeTask = Task { [weak self] in
            try? await Task.sleep(for: .milliseconds(1600))
            guard !Task.isCancelled, let self else { return }
            if self.beamMode == .done {
                self.beamMode = .idle
                self.targetRect = nil
                self.windowRect = nil
                self.actionLabel = nil
                self.speech = nil
                self.isDemoPreviewActive = false
                self.syncNotchActivity()
            }
        }
    }
}
