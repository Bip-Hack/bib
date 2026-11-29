import Foundation

/// Pure lifecycle state machine for local dictation hotkeys, ported from Handy's
/// `transcription_coordinator.rs` (MIT License, Copyright (c) 2025 CJ Pais).
///
/// Unifies all three activation modes through one deterministic machine:
/// - `pushToTalk`: every release stops recording (after a short auto-repeat release grace).
/// - `toggle`: recording starts locked; releases are ignored; the next press stops it.
/// - `holdOrToggle`: holding past `holdThresholdMs` stops on release; a quick tap locks
///   recording on until the next press.
///
/// Presses arriving while the previous utterance is still transcribing (`processing`) are
/// remembered with toggle parity so rapid back-to-back dictations never lose edges.
public enum DictationCoordinatorStage: Sendable, Equatable {
    case idle
    case recording(locked: Bool)
    case processing
}

public enum DictationCoordinatorEvent: Sendable, Equatable {
    case keyEdge(
        isPressed: Bool,
        atMs: Int64,
        mode: DictationActivationMode,
        holdThresholdMs: Int64,
        external: Bool
    )
    case releaseGraceExpired(atMs: Int64)
    case processingFinished(atMs: Int64)
    case cancel
}

public enum DictationCoordinatorEffect: Sendable, Equatable {
    case startRecording(locked: Bool)
    case lockRecording
    case stopRecording
    case cancelRecording
    case scheduleReleaseGrace(deadlineMs: Int64)
    case clearReleaseGrace
}

public struct DictationCoordinatorStateMachine: Sendable, Equatable {
    public static let debounceMs: Int64 = 30
    public static let releaseGraceMs: Int64 = 50

    private struct HoldState: Sendable, Equatable {
        var pressedAtMs: Int64
        var locked: Bool
    }

    private struct PendingRelease: Sendable, Equatable {
        var deadlineMs: Int64
        var releasedAtMs: Int64
        var holdThresholdMs: Int64
    }

    private struct PendingPress: Sendable, Equatable {
        var pressedAtMs: Int64
        var locked: Bool
    }

    public private(set) var stage: DictationCoordinatorStage = .idle
    private var hold: HoldState?
    private var lastPressMs: Int64?
    private var pendingRelease: PendingRelease?
    private var pendingPress: PendingPress?

    public init() {}

    public var isLocked: Bool {
        (hold?.locked ?? false) || (pendingPress?.locked ?? false)
    }

    public var releaseGraceDeadlineMs: Int64? {
        pendingRelease?.deadlineMs
    }

    @discardableResult
    public mutating func handle(_ event: DictationCoordinatorEvent) -> [DictationCoordinatorEffect] {
        switch event {
        case .keyEdge(let isPressed, let atMs, let mode, let holdThresholdMs, let external):
            return handleKeyEdge(
                isPressed: isPressed,
                atMs: atMs,
                mode: mode,
                holdThresholdMs: max(0, holdThresholdMs),
                external: external
            )

        case .releaseGraceExpired(let atMs):
            return handleReleaseGraceExpired(atMs: atMs)

        case .processingFinished:
            return handleProcessingFinished()

        case .cancel:
            return handleCancel()
        }
    }

    private mutating func handleKeyEdge(
        isPressed: Bool,
        atMs: Int64,
        mode: DictationActivationMode,
        holdThresholdMs: Int64,
        external: Bool
    ) -> [DictationCoordinatorEffect] {
        let effectiveHoldThreshold: Int64 = switch mode {
        case .holdOrToggle: holdThresholdMs
        case .pushToTalk, .toggle: 0
        }

        let holdToTalk = mode != .toggle && !isLocked
        let hasActiveHold = switch stage {
        case .recording: true
        case .processing: pendingPress != nil
        case .idle: false
        }

        if holdToTalk {
            if isPressed && pendingRelease != nil {
                // Auto-repeat bounce: cancel the deferred release and keep holding.
                pendingRelease = nil
                return [.clearReleaseGrace]
            }
            if !isPressed && hasActiveHold && pendingRelease == nil {
                // Defer release briefly to ignore synthetic key auto-repeat bounces.
                let deadline = atMs + Self.releaseGraceMs
                pendingRelease = PendingRelease(
                    deadlineMs: deadline,
                    releasedAtMs: atMs,
                    holdThresholdMs: effectiveHoldThreshold
                )
                return [.scheduleReleaseGrace(deadlineMs: deadline)]
            }
        }

        if isPressed && !external {
            if let lastPressMs, (atMs - lastPressMs) < Self.debounceMs {
                return []
            }
            lastPressMs = atMs
        }

        switch stage {
        case .idle:
            guard isPressed else { return [] }
            let startsLocked = (mode == .toggle)
            stage = .recording(locked: startsLocked)
            hold = HoldState(pressedAtMs: atMs, locked: startsLocked)
            pendingRelease = nil
            pendingPress = nil
            return [.startRecording(locked: startsLocked)]

        case .recording(let locked):
            if !isPressed {
                return []
            }
            if locked || mode == .toggle {
                stage = .processing
                hold = nil
                pendingRelease = nil
                return [.clearReleaseGrace, .stopRecording]
            }
            // Key repeat while already holding in push-to-talk / hold-or-toggle.
            return []

        case .processing:
            switch (mode, isPressed, pendingPress) {
            case (.toggle, true, .some):
                // Toggle parity: two presses during busy window cancel out.
                pendingPress = nil
                return []
            case (.toggle, true, .none):
                pendingPress = PendingPress(pressedAtMs: atMs, locked: true)
                return []
            case (.toggle, false, _):
                return []
            case (.pushToTalk, true, .none), (.holdOrToggle, true, .none):
                pendingPress = PendingPress(pressedAtMs: atMs, locked: false)
                return []
            case (.pushToTalk, true, .some(let pending)) where pending.locked,
                 (.holdOrToggle, true, .some(let pending)) where pending.locked:
                pendingPress = nil
                return []
            case (.pushToTalk, true, .some), (.holdOrToggle, true, .some):
                return []
            case (.pushToTalk, false, _), (.holdOrToggle, false, _):
                return []
            }
        }
    }

    private mutating func handleReleaseGraceExpired(atMs: Int64) -> [DictationCoordinatorEffect] {
        guard let pending = pendingRelease else { return [] }
        guard atMs >= pending.deadlineMs else { return [] }
        pendingRelease = nil

        switch stage {
        case .recording:
            guard let currentHold = hold, !currentHold.locked else { return [] }
            let heldDuration = max(0, pending.releasedAtMs - currentHold.pressedAtMs)
            if heldDuration >= pending.holdThresholdMs {
                stage = .processing
                hold = nil
                return [.stopRecording]
            } else {
                // Short tap in hold-or-toggle mode: lock recording on until next press.
                hold = HoldState(pressedAtMs: currentHold.pressedAtMs, locked: true)
                stage = .recording(locked: true)
                return [.lockRecording]
            }

        case .processing:
            guard let queued = pendingPress, !queued.locked else { return [] }
            let heldDuration = max(0, pending.releasedAtMs - queued.pressedAtMs)
            if heldDuration >= pending.holdThresholdMs {
                // User already released a push-to-talk press before previous job drained.
                pendingPress = nil
            } else {
                // Quick tap queued while busy: start locked when drain finishes.
                pendingPress = PendingPress(pressedAtMs: queued.pressedAtMs, locked: true)
            }
            return []

        case .idle:
            return []
        }
    }

    private mutating func handleProcessingFinished() -> [DictationCoordinatorEffect] {
        guard stage == .processing else { return [] }
        if let queued = pendingPress {
            pendingPress = nil
            stage = .recording(locked: queued.locked)
            hold = HoldState(pressedAtMs: queued.pressedAtMs, locked: queued.locked)
            return [.startRecording(locked: queued.locked)]
        }
        stage = .idle
        hold = nil
        pendingRelease = nil
        return []
    }

    private mutating func handleCancel() -> [DictationCoordinatorEffect] {
        let wasRecording: Bool
        if case .recording = stage {
            wasRecording = true
        } else {
            wasRecording = false
        }
        stage = .idle
        hold = nil
        pendingRelease = nil
        pendingPress = nil
        if wasRecording {
            return [.clearReleaseGrace, .cancelRecording]
        }
        return [.clearReleaseGrace]
    }
}
