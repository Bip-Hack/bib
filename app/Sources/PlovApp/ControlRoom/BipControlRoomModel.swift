import Foundation
import Observation
import PlovCore

/// The safety hold's own progress: intro ("Text me a code"), sending, entering the code, checking.
struct BipHoldSession: Equatable {
    enum Stage: Equatable {
        case intro
        case sending
        case entering
        case verifying
    }

    var stage: Stage = .intro
    var code: String = ""
    var challenge: PlovEngineHTTPClient.TwoFAStart?
    var error: String?
    /// Bumped on a wrong code so the slots shake once.
    var wrongCount: Int = 0
    /// Which hold this session belongs to (action id or prompt); a new hold starts fresh.
    var holdKey: String = ""
    /// The approval the hold guards, captured up front: the engine's 2FA broadcast can clear
    /// `pendingApproval` before the verify call returns.
    var heldApproval: PendingApproval?
}

/// Window-local state of the control room. Engine state lives in `PlovAppState`; this holds
/// what only the room needs: the typed draft, its own conversation log, local stats and the
/// safety-hold keypad.
@MainActor
@Observable
final class BipControlRoomModel {
    var draft: String = ""
    /// Bumped to ask the input to take focus (⌘K, window opened).
    var focusRequest: Int = 0
    private(set) var log: [BipRoomTurn] = []
    var stats: BipLocalStats = .empty
    var hold = BipHoldSession()
    /// "Copied" check on the `./start-sample.sh` chip.
    var copiedStartCommand: Bool = false
    /// One-off note under a row (e.g. research on without a Tavily key).
    var researchNotice: String?

    /// Latencies measured in this window while the engine is off (honest offline estimate).
    @ObservationIgnored private(set) var localSamplesMs: [Int] = []
    @ObservationIgnored private(set) var localHoldCount: Int = 0
    @ObservationIgnored private var lastSampledTurnID: UUID?
    /// Turns cleared by hand; the live session may still hold them, so they never come back.
    @ObservationIgnored private var clearedTurnIDs: Set<UUID> = []
    @ObservationIgnored private var lastMirroredTurnIDs: [UUID] = []

    func mirror(_ turns: [BibPanelTurn], latencyMs: Int?) {
        lastMirroredTurnIDs = turns.map(\.id)
        let visible = clearedTurnIDs.isEmpty ? turns : turns.filter { !clearedTurnIDs.contains($0.id) }
        let merged = BipConversationLog.merge(log, with: visible)
        if merged != log {
            log = merged
        }
        if let last = turns.last, last.role == .bib, last.id != lastSampledTurnID,
           let latencyMs, latencyMs > 0 {
            lastSampledTurnID = last.id
            localSamplesMs = Array((localSamplesMs + [latencyMs]).suffix(30))
        }
    }

    func clearLog() {
        clearedTurnIDs.formUnion(lastMirroredTurnIDs)
        clearedTurnIDs.formUnion(log.map(\.id))
        log = []
    }

    func noteHoldRaised() {
        localHoldCount += 1
    }

    /// Starts a fresh keypad when a different hold appears (or the hold went away).
    func syncHold(key: String?, approval: PendingApproval?) {
        let resolvedKey = key ?? ""
        guard hold.holdKey != resolvedKey else { return }
        hold = BipHoldSession()
        hold.holdKey = resolvedKey
        hold.heldApproval = approval
        if key != nil {
            noteHoldRaised()
        }
    }

    var offlineEstimate: BipLocalStats {
        BipLocalStats.estimate(samplesMs: localSamplesMs, blockedHighRisk: localHoldCount)
    }
}

/// Everything the room can ask the app to do. The delegate wires these to the same paths the
/// notch, glass panel and menu bar use, so there is one source of truth for every toggle.
struct BipControlRoomActions {
    var ask: @MainActor (String) -> Void = { _ in }
    var tapMic: @MainActor () -> Void = {}
    var stopSpeaking: @MainActor () -> Void = {}
    var approve: @MainActor () -> Void = {}
    var decline: @MainActor () -> Void = {}

    var sendCode: @MainActor () -> Void = {}
    var pressKey: @MainActor (String) -> Void = { _ in }
    var fillPreviewCode: @MainActor () -> Void = {}
    var cancelHold: @MainActor () -> Void = {}

    var setVoiceReplies: @MainActor (Bool) -> Void = { _ in }
    var setVoiceOnline: @MainActor (Bool) -> Void = { _ in }
    var setSpicy: @MainActor (Bool) -> Void = { _ in }
    var setResearch: @MainActor (Bool) -> Void = { _ in }
    var setCompare: @MainActor (Bool) -> Void = { _ in }
    var setDryRun: @MainActor (Bool) -> Void = { _ in }
    var setTheme: @MainActor (BipEyeTheme) -> Void = { _ in }
    var setNap: @MainActor (Bool) -> Void = { _ in }

    var runCompareDemo: @MainActor () -> Void = {}
    var resetCompare: @MainActor () -> Void = {}
    var flipVerdict: @MainActor (String) -> Void = { _ in }

    var copyStartCommand: @MainActor () -> Void = {}
    var openSettings: @MainActor (BibSettingsTab?) -> Void = { _ in }
    var openURL: @MainActor (URL) -> Void = { _ in }
    var clearLog: @MainActor () -> Void = {}
}
