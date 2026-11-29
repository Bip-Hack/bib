import AppKit
import Observation
import os
import PlovCore
import SwiftUI

/// Titled, minimal dark window for the control room (what used to open in the browser as the
/// "Full HUD"). The window owns no engine state: it reads `PlovAppState`, asks through the glass
/// panel's typed-command path, and flips settings through the same hooks as the notch and menu
/// bar, so every surface stays in sync.
@MainActor
final class BipControlRoomWindowController: NSObject, NSWindowDelegate {
    /// Same paths the notch, glass panel and menu bar already use for each toggle.
    struct Hooks {
        var toggleVoiceOutput: @MainActor () -> Void
        var toggleSpicyMode: @MainActor () -> Void
        var toggleCompareMode: @MainActor () -> Void
        var previewCompare: @MainActor () -> Void
        var resetCompareScoreboard: @MainActor () -> Void
        var tapMic: @MainActor () -> Void
        var openSettings: @MainActor (BibSettingsTab?) -> Void
    }

    static let frameAutosaveName = "BIPControlRoomWindow"
    static let defaultSize = NSSize(width: 1180, height: 760)

    private let state: PlovAppState
    private let settingsStore: BibSettingsStore
    private let glassPanel: BibGlassPanelController
    private let hooks: Hooks
    let model = BipControlRoomModel()
    private let logger = Logger(subsystem: "dev.plov.app", category: "ControlRoom")

    private var window: NSWindow?
    private var keyMonitor: Any?
    private var statsTask: Task<Void, Never>?
    private var copiedResetTask: Task<Void, Never>?
    private var isObservingSession = false

    init(state: PlovAppState, settingsStore: BibSettingsStore, glassPanel: BibGlassPanelController, hooks: Hooks) {
        self.state = state
        self.settingsStore = settingsStore
        self.glassPanel = glassPanel
        self.hooks = hooks
        super.init()
        observeSession()
    }

    var isVisible: Bool { window?.isVisible ?? false }

    /// True while the room is the key window; the glass panel then stays closed.
    var ownsConversation: Bool {
        guard let window else { return false }
        return window.isVisible && window.isKeyWindow
    }

    // MARK: Lifecycle

    func show() {
        captureTargetApp()
        let targetWindow = ensureWindow()
        NSApp.activate(ignoringOtherApps: true)
        targetWindow.makeKeyAndOrderFront(nil)
        installKeyMonitor()
        startStatsPolling()
        refreshEngineCapabilities()
        model.mirror(state.panelSession.turns, latencyMs: state.latencyMs)
        model.focusRequest &+= 1
    }

    func close() {
        window?.performClose(nil)
    }

    func stop() {
        stopRunningWork()
        window?.close()
        window = nil
    }

    func windowWillClose(_ notification: Notification) {
        stopRunningWork()
    }

    func windowDidBecomeKey(_ notification: Notification) {
        state.isControlRoomKey = true
    }

    func windowDidResignKey(_ notification: Notification) {
        state.isControlRoomKey = false
    }

    private func stopRunningWork() {
        statsTask?.cancel()
        statsTask = nil
        copiedResetTask?.cancel()
        if let keyMonitor {
            NSEvent.removeMonitor(keyMonitor)
            self.keyMonitor = nil
        }
        state.isControlRoomKey = false
    }

    private func ensureWindow() -> NSWindow {
        if let window { return window }
        let win = NSWindow(
            contentRect: NSRect(origin: .zero, size: Self.defaultSize),
            styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
            backing: .buffered,
            defer: false
        )
        win.title = "BIP"
        win.titleVisibility = .hidden
        win.titlebarAppearsTransparent = true
        // A unified empty toolbar makes the title bar 52 pt, so the traffic lights sit centered
        // on the room's header band instead of hugging the top edge.
        let toolbar = NSToolbar(identifier: "BIPControlRoomToolbar")
        toolbar.showsBaselineSeparator = false
        win.toolbar = toolbar
        win.toolbarStyle = .unified
        win.appearance = NSAppearance(named: .darkAqua)
        win.backgroundColor = NSColor(red: 5 / 255, green: 5 / 255, blue: 6 / 255, alpha: 1)
        win.isOpaque = true
        win.isReleasedWhenClosed = false
        win.minSize = NSSize(width: 1000, height: 640)
        win.collectionBehavior = [.moveToActiveSpace, .fullScreenPrimary]
        win.tabbingMode = .disallowed
        win.delegate = self

        let hosting = NSHostingView(rootView: rootView())
        hosting.frame = NSRect(origin: .zero, size: Self.defaultSize)
        hosting.autoresizingMask = [.width, .height]
        hosting.sizingOptions = []
        win.contentView = hosting

        // Remember size and position across launches; first launch centers it.
        if !win.setFrameUsingName(Self.frameAutosaveName) {
            win.center()
        }
        win.setFrameAutosaveName(Self.frameAutosaveName)
        window = win
        return win
    }

    func rootView() -> BipControlRoomView {
        BipControlRoomView(
            state: state,
            session: state.panelSession,
            settings: { [settingsStore] in settingsStore.settings },
            model: model,
            actions: makeActions()
        )
    }

    /// Remembers which app BIP should act on: the one in front before the room took focus.
    private func captureTargetApp() {
        let myPID = ProcessInfo.processInfo.processIdentifier
        if let front = NSWorkspace.shared.frontmostApplication, front.processIdentifier != myPID {
            state.capturedTargetPID = front.processIdentifier
            state.capturedTargetAppName = front.localizedName
        }
    }

    // MARK: Conversation mirroring

    /// The glass panel's session is the one live thread (typed and voice turns both write it);
    /// the room copies it into its own log so the thread survives the panel resetting.
    private func observeSession() {
        withObservationTracking {
            _ = state.panelSession.turns
        } onChange: { [weak self] in
            Task { @MainActor [weak self] in
                guard let self else { return }
                self.model.mirror(self.state.panelSession.turns, latencyMs: self.state.latencyMs)
                self.observeSession()
            }
        }
    }

    // MARK: Stats & engine capabilities

    private func startStatsPolling() {
        guard statsTask == nil else { return }
        statsTask = Task { @MainActor [weak self] in
            // Lives only while the window is open; cancelled in `windowWillClose`.
            while !Task.isCancelled {
                await self?.refreshStats()
                try? await Task.sleep(for: .seconds(4))
            }
        }
    }

    func refreshStats() async {
        if state.connectionState == .connected,
           let live = await PlovEngineHTTPClient.fetchStats(baseURL: state.engineBaseURL) {
            model.stats = live
        } else {
            model.stats = model.offlineEstimate
        }
    }

    /// Re-reads what the engine can do (online voice, Tavily key, model) after it (re)connects.
    func refreshEngineCapabilities() {
        let baseURL = state.engineBaseURL
        Task { @MainActor [weak self] in
            guard let self, let health = await PlovEngineHTTPClient.fetchHealthVoiceState(baseURL: baseURL) else { return }
            self.state.isVoiceOnlineConfigured = health.voice_online_configured ?? false
            self.state.isTavilyConfigured = health.tavily_configured ?? false
            if let model = health.llama_model, !model.isEmpty, self.state.modelName == nil {
                self.state.modelName = model
            }
            self.state.applyVoiceStatus(enabled: health.resolvedEnabled, mode: health.resolvedMode, provider: health.resolvedProvider)
        }
    }

    // MARK: Keyboard

    /// ⌘K focuses the input, ⌥⌘C toggles compare, Esc backs out of whatever BIP waits on,
    /// Return approves, and digits type into the safety hold.
    private func installKeyMonitor() {
        guard keyMonitor == nil else { return }
        keyMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            // Copy what's needed out of the (non-Sendable) event before hopping to the main actor.
            let press = KeyPress(
                keyCode: event.keyCode,
                flags: event.modifierFlags.intersection(.deviceIndependentFlagsMask),
                characters: event.characters ?? "",
                charactersIgnoringModifiers: event.charactersIgnoringModifiers?.lowercased() ?? "",
                windowNumber: event.windowNumber
            )
            let handled = MainActor.assumeIsolated { () -> Bool in
                guard let self, let window = self.window, press.windowNumber == window.windowNumber else { return false }
                return self.handleKey(press)
            }
            return handled ? nil : event
        }
    }

    private struct KeyPress: Sendable {
        let keyCode: UInt16
        let flags: NSEvent.ModifierFlags
        let characters: String
        let charactersIgnoringModifiers: String
        let windowNumber: Int
    }

    private func handleKey(_ event: KeyPress) -> Bool {
        let flags = event.flags
        let characters = event.charactersIgnoringModifiers
        let hold = state.activeSafetyHold

        if flags == .command && characters == "k" {
            model.focusRequest &+= 1
            return true
        }
        if flags == [.command, .option] && event.keyCode == 8 { // C
            hooks.toggleCompareMode()
            return true
        }
        if event.keyCode == 53 { // Escape
            if hold != nil {
                cancelHold()
                return true
            }
            if state.pendingApproval != nil {
                glassPanel.declinePending()
                return true
            }
            return false
        }
        if hold != nil {
            if flags == .command && characters == "v" {
                let pasted = NSPasteboard.general.string(forType: .string) ?? ""
                for digit in BipSafetyCode.sanitize(pasted) { pressKey(String(digit)) }
                return true
            }
            guard flags.subtracting([.numericPad, .function]).isEmpty else { return false }
            if event.keyCode == 51 || event.keyCode == 117 { // Delete, forward delete
                pressKey("del")
                return true
            }
            let digit = event.characters
            if digit.count == 1, digit.first?.isNumber == true {
                pressKey(digit)
                return true
            }
            if event.keyCode == 36 || event.keyCode == 76, model.hold.stage == .intro {
                sendCode()
                return true
            }
            return false
        }
        if (event.keyCode == 36 || event.keyCode == 76) && flags.subtracting([.numericPad, .function]).isEmpty,
           state.pendingApproval != nil,
           model.draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            glassPanel.approvePending()
            return true
        }
        return false
    }

    // MARK: Asking

    private func ask(_ prompt: String) {
        let trimmed = prompt.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, !state.isCommandSubmitting, state.activeSafetyHold == nil else { return }
        if state.isPaused { state.setPaused(false) }
        if state.connectionState == .connected {
            glassPanel.ask(trimmed)
        } else {
            askOffline(trimmed)
        }
    }

    /// No engine: say so plainly, except for risky asks, which show the real safety hold so the
    /// 2FA gate can be tried with the preview code. Nothing is executed offline.
    private func askOffline(_ prompt: String) {
        let session = state.panelSession
        withAnimation(BipMotion.morph) {
            session.beginExchange()
            session.setUserText(prompt, live: false)
            session.beginAwaitingAnswer()
        }
        Task { @MainActor [weak self] in
            try? await Task.sleep(for: .milliseconds(420))
            guard let self else { return }
            if BipOfflinePreview.isRisky(prompt) {
                self.state.safetyHold = BipSafetyHold(
                    prompt: prompt,
                    reason: BipOfflinePreview.holdReason(for: prompt),
                    action: "confirm_required",
                    actionId: nil,
                    isPreview: true
                )
                session.setBibText("Hold on. That one needs your code first.")
            } else {
                session.setBibText(BipOfflinePreview.engineOffReply)
            }
            session.finishBibTurn()
        }
    }

    // MARK: Safety hold

    private func sendCode() {
        guard let hold = state.activeSafetyHold, model.hold.stage == .intro else { return }
        model.hold.error = nil
        // Only the offline preview's own hold may use the local preview code. A hold the engine
        // raised stays blocked until the engine itself checks a code.
        if !hold.isPreview && state.connectionState != .connected {
            model.hold.error = "Engine off: can't check a code. Still blocked."
            return
        }
        if hold.isPreview {
            model.hold.challenge = PlovEngineHTTPClient.TwoFAStart(
                requestId: "local-preview",
                destination: "Engine offline: use the preview code",
                sandboxHint: BipSafetyCode.previewCode,
                isLive: false
            )
            withAnimation(BipMotion.morph) { model.hold.stage = .entering }
            return
        }
        model.hold.stage = .sending
        let baseURL = state.engineBaseURL
        let actionId = hold.actionId ?? "control-room-\(UUID().uuidString.prefix(8))"
        Task { @MainActor [weak self] in
            guard let self else { return }
            let started = await PlovEngineHTTPClient.startTwoFA(
                baseURL: baseURL,
                actionId: actionId,
                reason: hold.reason,
                prompt: hold.prompt,
                action: hold.action
            )
            guard self.state.activeSafetyHold != nil else { return }
            if let started {
                self.model.hold.challenge = started
                withAnimation(BipMotion.morph) { self.model.hold.stage = .entering }
            } else {
                self.model.hold.stage = .intro
                self.model.hold.error = "Couldn't send a code. Try again, or cancel."
            }
        }
    }

    private func pressKey(_ key: String) {
        // Keys only count once a code was sent; typing never sends an SMS by itself.
        guard state.activeSafetyHold != nil, model.hold.stage == .entering else { return }
        model.hold.code = BipSafetyCode.press(key, on: model.hold.code)
        model.hold.error = nil
        if BipSafetyCode.isComplete(model.hold.code) {
            verifyCode()
        }
    }

    private func fillPreviewCode() {
        guard let hint = model.hold.challenge?.sandboxHint, model.hold.stage == .entering else { return }
        model.hold.code = BipSafetyCode.sanitize(hint)
        verifyCode()
    }

    private func verifyCode() {
        guard let hold = state.activeSafetyHold, let challenge = model.hold.challenge else { return }
        let code = model.hold.code
        model.hold.stage = .verifying
        if hold.isPreview {
            Task { @MainActor [weak self] in
                try? await Task.sleep(for: .milliseconds(380))
                guard let self else { return }
                if BipSafetyCode.matchesPreview(code, hint: challenge.sandboxHint) {
                    self.releaseHold(hold, twofaRequestId: nil)
                } else {
                    self.rejectCode("That code doesn't match. In preview it's \(BipSafetyCode.grouped(BipSafetyCode.previewCode)).")
                }
            }
            return
        }
        guard challenge.isLive else {
            rejectCode("Only the engine can check this code. Start it and try again.")
            return
        }
        let baseURL = state.engineBaseURL
        Task { @MainActor [weak self] in
            guard let self else { return }
            switch await PlovEngineHTTPClient.verifyTwoFA(baseURL: baseURL, requestId: challenge.requestId, code: code) {
            case .verified:
                self.releaseHold(hold, twofaRequestId: challenge.requestId)
            case .rejected(let message):
                self.rejectCode(message)
            case .unreachable:
                self.rejectCode("Lost the engine while checking. This stays blocked until it's back.")
            }
        }
    }

    private func rejectCode(_ message: String) {
        model.hold.stage = .entering
        model.hold.code = ""
        model.hold.error = message
        model.hold.wrongCount += 1
    }

    /// The code checked out: run the held action, or re-send the held prompt as confirmed.
    private func releaseHold(_ hold: BipSafetyHold, twofaRequestId: String?) {
        let session = state.panelSession
        if hold.isPreview {
            state.safetyHold = nil
            session.beginExchange()
            session.setBibText("Verified. This is the preview, so nothing ran. With the engine on, BIP would do it now.")
            session.finishBibTurn()
            return
        }
        // A real hold is released only by a code the engine verified.
        guard let twofaRequestId, !twofaRequestId.isEmpty else {
            logger.error("Refused to release a real safety hold without an engine-verified code")
            rejectCode("Only the engine can check this code. Start it and try again.")
            return
        }
        if let actionId = hold.actionId {
            let approval = model.hold.heldApproval?.actionId == actionId
                ? model.hold.heldApproval
                : (state.pendingApproval?.actionId == actionId ? state.pendingApproval : nil)
            guard let approval else {
                logger.error("Safety hold released but its pending action is gone")
                session.beginExchange()
                session.fail("Verified, but that action expired. Ask again.")
                return
            }
            glassPanel.approve(approval, twofaRequestId: twofaRequestId)
            return
        }
        state.safetyHold = nil
        glassPanel.ask(hold.prompt, confirmed: true)
    }

    private func cancelHold() {
        if state.pendingApproval?.requiresConfirmation == true {
            glassPanel.declinePending()
        } else {
            state.safetyHold = nil
            state.clearBeam()
            let session = state.panelSession
            session.beginExchange()
            session.setBibText("Left it alone. Nothing changed.")
            session.finishBibTurn()
        }
        model.hold = BipHoldSession()
    }

    // MARK: Settings

    private func setResearch(_ enabled: Bool) {
        settingsStore.settings.tavilyEnabled = enabled
        model.researchNotice = nil
        guard state.connectionState == .connected else { return }
        let baseURL = state.engineBaseURL
        Task { @MainActor [weak self] in
            guard let self, let result = await PlovEngineHTTPClient.setResearchMode(baseURL: baseURL, enabled: enabled) else { return }
            self.state.isTavilyConfigured = result.configured
        }
    }

    private func setVoiceOnline(_ online: Bool) {
        let baseURL = state.engineBaseURL
        let mode = online ? "online_gradium" : "offline_phonon"
        state.applyVoiceStatus(enabled: nil, provider: mode)
        Task { @MainActor [weak self] in
            guard let self, let status = await PlovEngineHTTPClient.setVoiceMode(baseURL: baseURL, mode: mode) else { return }
            self.state.applyVoiceStatus(
                enabled: status.resolvedEnabled,
                mode: status.resolvedMode,
                provider: status.resolvedProvider,
                speaking: status.resolvedSpeaking
            )
        }
    }

    private func flipVerdict(_ side: String) {
        guard let comparison = state.activeComparison else { return }
        let next = !(side == "base" ? comparison.base.correct : comparison.bib.correct)
        let (local, board) = BipCompareMath.overriding(comparison, scoreboard: state.compareScoreboard, side: side, correct: next)
        state.applyCompareStatus(comparison: local, scoreboard: board)
        guard state.connectionState == .connected, !comparison.roundId.hasPrefix("demo") else { return }
        let baseURL = state.engineBaseURL
        Task { @MainActor [weak self] in
            guard let self,
                  let response = await PlovEngineHTTPClient.overrideCompareVerdict(baseURL: baseURL, roundId: comparison.roundId, side: side, correct: next) else { return }
            self.state.applyCompareStatus(comparison: response.comparison, scoreboard: response.scoreboard)
        }
    }

    private func copyStartCommand() {
        let pasteboard = NSPasteboard.general
        pasteboard.clearContents()
        pasteboard.setString(BipEngineRow.startCommand, forType: .string)
        withAnimation(BipMotion.micro) { model.copiedStartCommand = true }
        copiedResetTask?.cancel()
        copiedResetTask = Task { @MainActor [weak self] in
            try? await Task.sleep(for: .seconds(1.6))
            guard !Task.isCancelled else { return }
            withAnimation(BipMotion.micro) { self?.model.copiedStartCommand = false }
        }
    }

    private func makeActions() -> BipControlRoomActions {
        var actions = BipControlRoomActions()
        actions.ask = { [weak self] prompt in self?.ask(prompt) }
        actions.tapMic = { [weak self] in self?.hooks.tapMic() }
        actions.stopSpeaking = { [weak self] in self?.glassPanel.stopSpeaking() }
        actions.approve = { [weak self] in self?.glassPanel.approvePending() }
        actions.decline = { [weak self] in self?.glassPanel.declinePending() }

        actions.sendCode = { [weak self] in self?.sendCode() }
        actions.pressKey = { [weak self] key in self?.pressKey(key) }
        actions.fillPreviewCode = { [weak self] in self?.fillPreviewCode() }
        actions.cancelHold = { [weak self] in self?.cancelHold() }

        actions.setVoiceReplies = { [weak self] enabled in
            guard let self, enabled != self.state.isVoiceEnabled else { return }
            self.hooks.toggleVoiceOutput()
        }
        actions.setVoiceOnline = { [weak self] online in self?.setVoiceOnline(online) }
        actions.setSpicy = { [weak self] spicy in
            guard let self, spicy != self.state.isSpicyMode else { return }
            self.hooks.toggleSpicyMode()
        }
        actions.setResearch = { [weak self] enabled in self?.setResearch(enabled) }
        actions.setCompare = { [weak self] enabled in
            guard let self, enabled != self.state.isCompareModeEnabled else { return }
            self.hooks.toggleCompareMode()
        }
        actions.setDryRun = { [weak self] dryRun in self?.settingsStore.settings.dryRun = dryRun }
        actions.setTheme = { [weak self] theme in
            withAnimation(BipMotion.morph) { self?.state.eyeTheme = theme }
        }
        actions.setNap = { [weak self] paused in self?.state.setPaused(paused) }

        actions.runCompareDemo = { [weak self] in self?.hooks.previewCompare() }
        actions.resetCompare = { [weak self] in self?.hooks.resetCompareScoreboard() }
        actions.flipVerdict = { [weak self] side in self?.flipVerdict(side) }

        actions.copyStartCommand = { [weak self] in self?.copyStartCommand() }
        actions.openSettings = { [weak self] tab in self?.hooks.openSettings(tab) }
        actions.openURL = { url in NSWorkspace.shared.open(url) }
        actions.clearLog = { [weak self] in
            withAnimation(BipMotion.morph) { self?.model.clearLog() }
        }
        return actions
    }
}
