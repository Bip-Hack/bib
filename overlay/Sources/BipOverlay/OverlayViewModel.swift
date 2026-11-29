import BipOverlayCore
import Foundation
import Observation

/// What the panels and the menu bar icon need to know, recomputed after every change and
/// published only when it actually differs (keeps SwiftUI invalidation off the tick loop).
struct CompanionPresentation: Equatable {
    var overlayVisible = true
    var mascotVisible = true
    var bubblesVisible = true
    var answerToastVisible = false
    var runningTimer: ActiveTimerState?
}

@MainActor
@Observable
final class OverlayViewModel {
    private(set) var engine: ChoreographyEngine
    /// Alias for `engine` so views can read `viewModel.state.activeConfirm` directly.
    var state: ChoreographyEngine { engine }
    private(set) var mascot: MascotStateMachine
    private(set) var menu: MenuBarViewModel
    private(set) var presentation = CompanionPresentation()
    /// Plain display data for the native menu under the menu bar item.
    private(set) var menuPresentation: MenuBarPresentation
    /// Active mascot renderer ID (`"dot"` or `"switchback"`), observed live by `MascotDockView`.
    private(set) var mascotRendererID: String
    private(set) var now: Date = Date()

    /// Bottom-center HUD pill of the first overlay build; off unless launched with `--hud-pill`.
    let hudPillEnabled: Bool
    /// Space taken by the menu bar and the Dock on the overlay screen.
    private(set) var safeInsets: MascotSafeInsets = .zero

    /// AppKit side of the menu: called whenever `menuPresentation` changes.
    @ObservationIgnored var onMenuPresentationChange: (@MainActor (MenuBarPresentation) -> Void)?
    /// AppKit side of the interactive confirmation card: called whenever `state.activeConfirm != nil` changes.
    @ObservationIgnored var onActiveConfirmChange: (@MainActor (Bool) -> Void)?

    @ObservationIgnored private var lastConfirmVisible = false
    @ObservationIgnored private let config: LaunchConfig
    @ObservationIgnored private let userDefaults: UserDefaults
    @ObservationIgnored private var socketClient: UISocketClient?
    @ObservationIgnored private var streamTask: Task<Void, Never>?
    @ObservationIgnored private var previewTask: Task<Void, Never>?
    @ObservationIgnored private var tickTask: Task<Void, Never>?

    init(config: LaunchConfig, screen: ScreenGeometry, userDefaults: UserDefaults = .standard) {
        let startedAt = Date()
        self.config = config
        self.userDefaults = userDefaults
        self.hudPillEnabled = config.hudPillEnabled
        let resolvedMascotID = BipMascotCatalog.initialID(
            launchConfigID: config.mascotRendererID,
            defaults: userDefaults
        )
        let engine = ChoreographyEngine(
            screen: screen,
            lightsOutEnabled: config.lightsOutOnStart,
            connectionState: config.mockMode ? .mock : .connecting,
            now: startedAt
        )
        let menu = MenuBarViewModel(
            mascotEnabled: config.mascotEnabled,
            speechBubblesEnabled: config.speechBubblesEnabled,
            mascotRendererID: resolvedMascotID
        )
        self.engine = engine
        self.mascot = MascotStateMachine(now: startedAt)
        self.menu = menu
        self.mascotRendererID = resolvedMascotID
        self.menuPresentation = menu.presentation(engine: engine, mood: .idle)
        refreshPresentation()
    }

    func start() {
        stop()
        startTicker()

        if config.mockMode {
            streamTask = makeMockPlayback(loop: config.loopMock, marksConnectionAsMock: true)
        } else {
            startSocketStream()
        }
    }

    func stop() {
        socketClient = nil
        streamTask?.cancel()
        streamTask = nil
        previewTask?.cancel()
        previewTask = nil
        tickTask?.cancel()
        tickTask = nil
    }

    func updateScreen(_ screen: ScreenGeometry) {
        engine.updateScreen(screen)
    }

    /// Tells the mascot where it sits so its eyes can track the glowing cursor from there.
    func updateMascotDock(eyeOrigin: PointPayload, safeInsets: MascotSafeInsets) {
        mascot.eyeOrigin = eyeOrigin
        self.safeInsets = safeInsets
    }

    // MARK: - Menu Bar & Hotkey Actions

    /// `⌥⌘L`: drops or lifts the blackout curtain. The glowing cursor keeps working on top of it;
    /// the corner mascot goes dark with the curtain and comes back when it lifts.
    func toggleLightsOut() {
        engine.toggleLightsOut()
        refreshPresentation()
    }

    func setActive(_ active: Bool) {
        guard menu.isActive != active else { return }
        menu.isActive = active
        refreshPresentation()
    }

    func setMascotEnabled(_ enabled: Bool) {
        guard menu.mascotEnabled != enabled else { return }
        menu.mascotEnabled = enabled
        refreshPresentation()
    }

    func setSpeechBubblesEnabled(_ enabled: Bool) {
        guard menu.speechBubblesEnabled != enabled else { return }
        menu.speechBubblesEnabled = enabled
        refreshPresentation()
    }

    func setMascotRendererID(_ id: String) {
        let resolved = BipMascotCatalog.resolve(id).id
        guard mascotRendererID != resolved || menu.mascotRendererID != resolved else { return }
        mascotRendererID = resolved
        menu.mascotRendererID = resolved
        userDefaults.set(resolved, forKey: BipMascotCatalog.userDefaultsKey)
        refreshPresentation()
    }

    /// Cycles through the switchable mascots (`Blue Dot` <-> `Switchback`), updates the live dock,
    /// and persists the selection to `UserDefaults`.
    @discardableResult
    func cycleMascotStyle() -> String {
        let next = menu.cycleMascotStyle()
        mascotRendererID = next
        userDefaults.set(next, forKey: BipMascotCatalog.userDefaultsKey)
        refreshPresentation()
        return next
    }

    /// `⌥B` / "Listen Now": asks the core over `ui.sock` to start listening and shows the listening
    /// pose on the corner mascot at once. Returns false when no core is connected to hear the request.
    @discardableResult
    func triggerListen() -> Bool {
        let delivered = config.mockMode || (socketClient?.sendTriggerListen() ?? false)
        guard delivered else { return false }

        let timestamp = Date()
        now = timestamp
        var nextMascot = mascot
        nextMascot.beginLocalListening(engine: engine, now: timestamp)
        if nextMascot != mascot {
            mascot = nextMascot
        }
        refreshPresentation()
        return true
    }

    /// `⌥⌘B` / "Ask Bip…": submits a typed text command over `ui.sock` (`text_command`).
    /// Returns false when `text` is empty or no core is connected (outside `--mock` mode).
    @discardableResult
    func submitTextCommand(_ text: String) -> Bool {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return false }

        let delivered = config.mockMode || (socketClient?.sendTextCommand(trimmed) ?? false)
        guard delivered else { return false }

        if config.mockMode {
            let timestamp = Date()
            ingest(
                .transcript(TranscriptEvent(turnId: "t_cmd_bar", text: trimmed, isFinal: true, sttMs: 0)),
                at: timestamp
            )
            ingest(.status(StatusEvent(state: .thinking)), at: timestamp)
        }
        return true
    }

    /// One-click confirmation card reply: sends `confirm_reply` over `ui.sock` and clears the active confirm.
    @discardableResult
    func replyToConfirm(approved: Bool) -> Bool {
        guard let confirm = engine.activeConfirm else { return false }
        let delivered = config.mockMode || (socketClient?.sendConfirmReply(actionId: confirm.actionId, approved: approved) ?? false)

        let timestamp = Date()
        now = timestamp
        engine.clearActiveConfirm(now: timestamp)
        var nextMascot = mascot
        nextMascot.tick(engine: engine, now: timestamp)
        if nextMascot != mascot {
            mascot = nextMascot
        }
        refreshPresentation()
        return delivered
    }

    /// "Quit Bip": asks the connected core to shut down too. Returns false when no core is connected.
    @discardableResult
    func requestCoreShutdown() -> Bool {
        socketClient?.requestCoreShutdown() ?? false
    }

    /// Replays the 7-beat self-test once on top of whatever is live (restarts the loop in `--mock` mode).
    func runDemoPreview() {
        setActive(true)
        if config.mockMode {
            streamTask?.cancel()
            streamTask = makeMockPlayback(loop: config.loopMock, marksConnectionAsMock: true)
        } else {
            previewTask?.cancel()
            previewTask = makeMockPlayback(loop: false, marksConnectionAsMock: false)
        }
    }

    // MARK: - Event Intake

    /// Folds one `ui.sock` (or mock) event into the engine, the mascot and the menu bar model.
    func ingest(_ event: IPCEvent, at timestamp: Date) {
        now = timestamp
        engine.apply(event, now: timestamp)

        var nextMascot = mascot
        nextMascot.apply(event, engine: engine, now: timestamp)
        if nextMascot != mascot {
            mascot = nextMascot
        }

        var nextMenu = menu
        nextMenu.apply(event, now: timestamp)
        if nextMenu != menu {
            menu = nextMenu
        }

        refreshPresentation()
    }

    /// Advances countdowns, drag interpolation, mascot dwell timers and bubble expiry to `current`.
    func tick(at current: Date) {
        now = current
        engine.tick(now: current)

        var nextMascot = mascot
        nextMascot.tick(engine: engine, now: current)
        if nextMascot != mascot {
            mascot = nextMascot
        }
        refreshPresentation()
    }

    private func refreshPresentation() {
        let timer = engine.activeTimer.flatMap { $0.state == "running" ? $0 : nil }
        let next = CompanionPresentation(
            overlayVisible: menu.isOverlayVisible,
            mascotVisible: menu.isMascotVisible(engine: engine),
            bubblesVisible: menu.areBubblesVisible(engine: engine),
            answerToastVisible: menu.isAnswerToastVisible(engine: engine),
            runningTimer: menu.isMascotVisible(engine: engine) ? timer : nil
        )
        if next != presentation {
            presentation = next
        }

        let nextMenu = menu.presentation(engine: engine, mood: mascot.mood)
        if nextMenu != menuPresentation {
            menuPresentation = nextMenu
            onMenuPresentationChange?(nextMenu)
        }

        let confirmVisible = engine.activeConfirm != nil
        if confirmVisible != lastConfirmVisible {
            lastConfirmVisible = confirmVisible
            onActiveConfirmChange?(confirmVisible)
        }
    }

    // MARK: - Private Loops

    private func startTicker() {
        tickTask = Task { @MainActor [weak self] in
            while !Task.isCancelled {
                guard let self else { break }
                self.tick(at: Date())

                // ~30fps during drag/countdown animations (and for the legacy pill's ticking timer),
                // ~12fps while a queued mascot mood waits out its dwell, 4Hz otherwise for low CPU.
                let needsHighRate: Bool
                switch self.engine.activeEffect {
                case .geminiDrag, .crimsonLock:
                    needsHighRate = true
                default:
                    needsHighRate = self.engine.activeConfirm != nil
                        || (self.hudPillEnabled && self.engine.activeTimer?.state == "running")
                }
                let intervalNs: UInt64
                if needsHighRate {
                    intervalNs = 33_000_000
                } else if self.mascot.hasPendingTransitions {
                    intervalNs = 80_000_000
                } else {
                    intervalNs = 250_000_000
                }
                try? await Task.sleep(nanoseconds: intervalNs)
            }
        }
    }

    private func startSocketStream() {
        let client = UISocketClient(socketPath: config.socketPath)
        socketClient = client
        streamTask = Task { @MainActor [weak self] in
            for await item in client.events() {
                guard let self, !Task.isCancelled else { break }
                let timestamp = Date()
                switch item {
                case .connected:
                    self.now = timestamp
                    self.engine.connectionState = .connected
                    self.refreshPresentation()
                case let .disconnected(reason):
                    self.now = timestamp
                    self.engine.connectionState = .disconnected(reason)
                    self.refreshPresentation()
                case let .event(ipcEvent):
                    self.ingest(ipcEvent, at: timestamp)
                }
            }
        }
    }

    private func makeMockPlayback(loop shouldLoop: Bool, marksConnectionAsMock: Bool) -> Task<Void, Never> {
        let choreography = MockChoreography()

        return Task { @MainActor [weak self] in
            guard let self else { return }
            if marksConnectionAsMock {
                self.engine.connectionState = .mock
                self.refreshPresentation()
            }

            repeat {
                let steps = choreography.steps(for: self.engine.screen)
                for step in steps {
                    if Task.isCancelled { return }
                    if step.delayFromPrevious > 0 {
                        let ns = UInt64(step.delayFromPrevious * 1_000_000_000)
                        try? await Task.sleep(nanoseconds: ns)
                    }
                    if Task.isCancelled { return }
                    self.ingest(step.event, at: Date())
                }

                if shouldLoop && !Task.isCancelled {
                    try? await Task.sleep(nanoseconds: 1_500_000_000)
                }
            } while shouldLoop && !Task.isCancelled
        }
    }
}
