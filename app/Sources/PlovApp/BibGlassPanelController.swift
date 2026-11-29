import AppKit
import Foundation
import os
import PlovCore
import SwiftUI

/// Borderless floating panel that can take keyboard focus (Return submits, Escape closes)
/// without activating the menu bar app.
@MainActor
final class KeyableCommandPanel: NSPanel {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }

    /// Keep exact top-seam alignment with the notch even when the window's transparent
    /// shadow margin extends above `visibleFrame.maxY`.
    override func constrainFrameRect(_ frameRect: NSRect, to screen: NSScreen?) -> NSRect {
        frameRect
    }
}

/// Hosts `BibGlassPanelView` in a transparent, oversized panel hanging under the menu bar /
/// notch, and runs the typed command, approval and voice flows that feed it.
///
/// The window never resizes: every morph (bar -> conversation, content growth, expand) is a
/// SwiftUI spring inside it, so motion runs at display refresh rate and stays interruptible.
/// Mouse events pass through everywhere except the visible panel.
@MainActor
final class BibGlassPanelController {
    let presentation = BibPanelPresentation()

    private let state: PlovAppState
    private let session: BibPanelSession
    private let metrics = BibGlassPanelMetrics()
    private let panel: KeyableCommandPanel
    private let hostingView: NSHostingView<BibGlassPanelView>
    private let logger = Logger(subsystem: "dev.plov.app", category: "GlassPanel")
    private let onToggleVoiceOutput: @MainActor () -> Void
    private let onToggleCompareMode: @MainActor () -> Void
    private let onTalkMicTapped: @MainActor () -> Void

    /// Panel rect inside the hosting view (top-left origin), reported by SwiftUI layout.
    private var panelRectInWindow: CGRect = .zero
    private var mouseMonitors: [Any] = []
    private var orderOutGeneration = 0
    private var autoDismissTask: Task<Void, Never>?
    private var demoTask: Task<Void, Never>?

    init(
        state: PlovAppState,
        onToggleVoiceOutput: @escaping @MainActor () -> Void,
        onToggleCompareMode: @escaping @MainActor () -> Void = {},
        onTalkMicTapped: @escaping @MainActor () -> Void
    ) {
        self.state = state
        self.session = state.panelSession
        self.onToggleVoiceOutput = onToggleVoiceOutput
        self.onToggleCompareMode = onToggleCompareMode
        self.onTalkMicTapped = onTalkMicTapped

        let visible = Self.activeVisibleFrame()
        let frame = metrics.windowFrame(visibleFrame: visible)
        panel = KeyableCommandPanel(
            contentRect: frame,
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )
        panel.level = .statusBar
        panel.isOpaque = false
        panel.backgroundColor = .clear
        // SwiftUI draws the panel's own soft shadow; a window shadow would outline the
        // transparent margin.
        panel.hasShadow = false
        panel.isMovableByWindowBackground = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        panel.hidesOnDeactivate = false
        panel.isReleasedWhenClosed = false
        panel.animationBehavior = .none

        // Placeholder root; replaced below once `self` can be captured.
        hostingView = NSHostingView(rootView: BibGlassPanelView(
            state: state,
            session: state.panelSession,
            presentation: presentation,
            metrics: metrics,
            visibleScreenHeight: visible.height,
            actions: BibGlassPanelActions(
                close: {}, submit: { _ in }, approve: {}, declineApproval: {},
                toggleMute: {}, toggleCompare: {}, tapMic: {}, panelFrameChanged: { _ in }
            )
        ))
        hostingView.frame = CGRect(origin: .zero, size: frame.size)
        hostingView.autoresizingMask = [.width, .height]
        hostingView.sizingOptions = []
        panel.contentView = hostingView
        hostingView.rootView = makeRootView(visibleScreenHeight: visible.height)
        session.onBibTextChanged = { [weak self] in
            self?.routeAnswer()
        }
    }

    var isShown: Bool { presentation.isVisible }

    /// True while the notch shows the plan card itself, so the panel never presents a second
    /// approval surface for the same action (the conversation still records it).
    var approvalIsDockedInNotch: @MainActor () -> Bool = { false }

    /// The notch's join point (AppKit global), edge, and whether it is welded flush to the top bezel.
    var notchAnchor: @MainActor () -> (frame: CGRect, edge: NotchEdge, isWelded: Bool)? = { nil }
    /// True when the notch can grow short answers itself (top edge, not dragging).
    var notchHostsAnswers: @MainActor () -> Bool = { false }
    /// Clear what BIP is showing (the notch's Clear, inside the panel).
    var onClear: @MainActor () -> Void = {}
    /// True while the native control room is the key window: it shows voice turns and
    /// approvals itself, so the panel never opens on top of it.
    var controlRoomOwnsConversation: @MainActor () -> Bool = { false }
    /// A push-to-talk turn whose answer should grow out of the notch while it stays short.
    private var voiceRoutesToNotch = false

    /// Where the panel hangs from. `nil` means top center of the active screen; the notch sets
    /// its own body frame (AppKit global coordinates) so the panel opens out of it.
    private var anchorFrame: CGRect?
    /// The screen edge the notch sits on; the panel opens away from it.
    private var anchorEdge: NotchEdge = .top
    /// True only when welded flush to the top notch/bezel (zero gap, flat top bridge).
    private var anchorIsWelded = true

    // MARK: - Notch hook

    /// Opens the panel out of the notch or floating buddy body (AppKit global coordinates).
    func presentChatPanel(anchoredTo notchFrame: CGRect, edge: NotchEdge = .top, isWeldedToNotch: Bool = true) {
        anchorFrame = notchFrame
        anchorEdge = edge
        anchorIsWelded = isWeldedToNotch
        if session.hasTurns || state.pendingApproval != nil {
            present(focusInput: false)
        } else {
            openPrompt(pid: state.capturedTargetPID, appName: state.capturedTargetAppName)
        }
    }

    func dismissChatPanel() {
        dismiss()
        anchorFrame = nil
        anchorIsWelded = true
    }

    // MARK: - Presentation

    /// Opens the type-to-Bib bar (quick tap of ⌥Space, menu "Ask BIP").
    func openPrompt(pid: Int32?, appName: String?) {
        state.capturedTargetPID = pid
        state.capturedTargetAppName = appName
        state.lastErrorMessage = nil
        if state.pendingApproval == nil && !state.isVoiceSpeaking && !session.isAwaitingAnswer {
            session.reset()
            state.commandAnswer = nil
        }
        session.isKeyboardActive = true
        present(focusInput: true)
    }

    /// Opens (or keeps open) the panel for a push-to-talk turn without stealing keyboard focus.
    func presentForVoice() {
        session.beginExchange()
        if !isShown && controlRoomOwnsConversation() {
            session.isKeyboardActive = false
            voiceRoutesToNotch = false
            state.isNotchAnswerVisible = false
            return
        }
        if !isShown && notchHostsAnswers() {
            // The notch listens and, if the answer stays short, answers in place. The panel
            // only opens if the answer outgrows the notch or needs approval.
            session.isKeyboardActive = false
            voiceRoutesToNotch = true
            state.isNotchAnswerVisible = false
            return
        }
        if !isShown {
            session.isKeyboardActive = false
        }
        present(focusInput: false)
    }

    // MARK: - Notch answers

    /// Sends the latest answer to the notch while it fits; grows into the panel once it doesn't.
    private func routeAnswer() {
        guard voiceRoutesToNotch, !isShown else { return }
        guard let last = session.turns.last, last.role == .bib else { return }
        if state.pendingApproval != nil {
            // Approvals use the docked plan card or the panel (showApprovalCardIfNeeded).
            voiceRoutesToNotch = false
            state.isNotchAnswerVisible = false
            return
        }
        if state.drawingOverlay.isVisible {
            voiceRoutesToNotch = false
            state.isNotchAnswerVisible = false
            present(focusInput: false)
            return
        }
        if NotchAnswerLayout.fits(last.text) && notchHostsAnswers() {
            if !state.isNotchAnswerVisible {
                withAnimation(Self.morphAnimation) {
                    state.isNotchAnswerVisible = true
                }
                state.syncNotchActivity()
            }
        } else {
            voiceRoutesToNotch = false
            state.isNotchAnswerVisible = false
            present(focusInput: false)
        }
    }

    private static var morphAnimation: Animation {
        NSWorkspace.shared.accessibilityDisplayShouldReduceMotion ? BibPanelMotion.reduced : BipMotion.morph
    }

    /// Folds a notch answer back into the notch (close, Esc, click outside, idle timeout).
    func foldNotchAnswer() {
        guard state.isNotchAnswerVisible || voiceRoutesToNotch else { return }
        voiceRoutesToNotch = false
        withAnimation(NSWorkspace.shared.accessibilityDisplayShouldReduceMotion ? BibPanelMotion.reduced : BipMotion.exit) {
            state.isNotchAnswerVisible = false
        }
        stopSpeaking()
        state.commandAnswer = nil
        if !isShown {
            session.reset()
        }
        state.syncNotchActivity()
    }

    /// The expand affordance: the same conversation continues in the attached panel.
    func expandNotchAnswer() {
        voiceRoutesToNotch = false
        state.isNotchAnswerVisible = false
        present(focusInput: false)
    }

    func stopSpeaking() {
        guard state.isVoiceSpeaking else { return }
        let baseURL = state.engineBaseURL
        state.applyVoiceStatus(enabled: nil, speaking: false)
        Task { await PlovEngineHTTPClient.stopVoicePlayback(baseURL: baseURL) }
    }

    /// Shows the approval inside the panel when an engine event asks for one.
    func showApprovalCardIfNeeded() {
        guard let approval = state.pendingApproval else { return }
        if session.turns.last?.role != .bib || session.isAwaitingAnswer {
            session.setBibText(Self.approvalSentence(for: approval))
            session.finishBibTurn()
        }
        if approvalIsDockedInNotch() || (!isShown && controlRoomOwnsConversation()) {
            return
        }
        present(focusInput: false)
    }

    /// Opens the attached glass panel when a live F13 or 4B DSL drawing begins streaming.
    func showDrawingPanelIfNeeded(prompt: String?) {
        if !isShown && controlRoomOwnsConversation() {
            return
        }
        if !session.hasTurns, let prompt, !prompt.isEmpty {
            session.beginExchange()
            session.setUserText(prompt, live: false)
            session.beginAwaitingAnswer()
        }
        session.isExpanded = true
        voiceRoutesToNotch = false
        state.isNotchAnswerVisible = false
        present(focusInput: false)
    }

    /// "Nah" / Escape: declines a pending action, otherwise closes the panel.
    func cancelOrDismiss() {
        if state.pendingApproval != nil {
            declinePending()
        } else {
            dismiss()
        }
    }

    /// "Adjust" on the notch plan card: drops the proposed action and refocuses the input so
    /// the request can be steered.
    func adjustPending() {
        if let approval = state.pendingApproval {
            let baseURL = state.engineBaseURL
            let actionId = approval.actionId
            state.pendingApproval = nil
            state.clearBeam()
            session.beginExchange()
            session.setBibText("Sure, tell me what to change.")
            session.finishBibTurn()
            if !actionId.hasPrefix("demo-") {
                Task { await PlovEngineHTTPClient.cancelAction(baseURL: baseURL, actionId: actionId) }
            }
        }
        session.isKeyboardActive = true
        present(focusInput: true)
    }

    func dismiss() {
        autoDismissTask?.cancel()
        stopDemo()
        voiceRoutesToNotch = false
        state.isNotchAnswerVisible = false
        if let approval = state.pendingApproval {
            let baseURL = state.engineBaseURL
            let actionId = approval.actionId
            state.pendingApproval = nil
            state.clearBeam()
            if !actionId.hasPrefix("demo-") {
                Task { await PlovEngineHTTPClient.cancelAction(baseURL: baseURL, actionId: actionId) }
            }
        }
        if state.isVoiceSpeaking {
            let baseURL = state.engineBaseURL
            state.applyVoiceStatus(enabled: nil, speaking: false)
            Task { await PlovEngineHTTPClient.stopVoicePlayback(baseURL: baseURL) }
        }
        state.isGlassPanelOpen = false
        state.isCommandSubmitting = false
        state.isApprovalExecuting = false
        state.commandAnswer = nil
        state.lastErrorMessage = nil
        state.syncNotchActivity()

        orderOutGeneration &+= 1
        let generation = orderOutGeneration
        let animation = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion ? BibPanelMotion.reduced : BibPanelMotion.close
        withAnimation(animation) {
            presentation.isVisible = false
        } completion: { [weak self] in
            guard let self, self.orderOutGeneration == generation, !self.presentation.isVisible else { return }
            self.panel.orderOut(nil)
            if !self.state.isNotchAnswerVisible {
                self.session.reset()
            }
            self.session.isExpanded = false
        }
        panel.ignoresMouseEvents = true
    }

    func stop() {
        removeMouseMonitors()
        autoDismissTask?.cancel()
        panel.orderOut(nil)
        panel.close()
    }

    private func present(focusInput: Bool) {
        autoDismissTask?.cancel()
        orderOutGeneration &+= 1
        // Always hang from the notch or floating buddy when there is one.
        let liveAnchor = notchAnchor()
        if let liveAnchor {
            anchorFrame = liveAnchor.frame
            anchorEdge = liveAnchor.edge
            anchorIsWelded = liveAnchor.isWelded
        }
        presentation.isAttachedToNotch = anchorFrame != nil && anchorEdge == .top && anchorIsWelded
        // When welded on the top edge, the notch cap yields its eyes so the glass panel
        // carries BIP's single Loaf avatar & iridescent orb without duplicating eyes.
        // When docked on a side/bottom edge or floating freely, BIP keeps its own eyes.
        presentation.notchCarriesEyes = liveAnchor != nil && (!anchorIsWelded || anchorEdge != .top)
        voiceRoutesToNotch = false
        state.isNotchAnswerVisible = false
        let visible = Self.activeVisibleFrame()
        let targetFrame = anchoredWindowFrame(visibleFrame: visible)
        if panel.frame != targetFrame {
            panel.setFrame(targetFrame, display: false)
            hostingView.rootView = makeRootView(visibleScreenHeight: visible.height)
        }

        let wasVisible = presentation.isVisible
        state.isGlassPanelOpen = true
        state.syncNotchActivity()
        installMouseMonitorsIfNeeded()

        if focusInput {
            panel.makeKeyAndOrderFront(nil)
            presentation.focusRequest &+= 1
        } else {
            panel.orderFrontRegardless()
        }
        refreshPanelBackdropSample()

        if !wasVisible {
            session.panelScreenRect = expectedPanelScreenRect()
            session.noteActivation()
            let animation = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion ? BibPanelMotion.reduced : BibPanelMotion.open
            withAnimation(animation) {
                presentation.isVisible = true
            }
        }
        updateMousePassThrough(screenPoint: NSEvent.mouseLocation)
    }

    private func makeRootView(visibleScreenHeight: CGFloat) -> BibGlassPanelView {
        BibGlassPanelView(
            state: state,
            session: session,
            presentation: presentation,
            metrics: metrics,
            visibleScreenHeight: visibleScreenHeight,
            actions: BibGlassPanelActions(
                close: { [weak self] in self?.dismiss() },
                submit: { [weak self] prompt in self?.submitPrompt(prompt) },
                approve: { [weak self] in self?.approvePending() },
                declineApproval: { [weak self] in self?.declinePending() },
                toggleMute: { [weak self] in self?.onToggleVoiceOutput() },
                toggleCompare: { [weak self] in self?.onToggleCompareMode() },
                tapMic: { [weak self] in self?.onTalkMicTapped() },
                panelFrameChanged: { [weak self] frame in self?.panelFrameDidChange(frame) },
                clear: { [weak self] in self?.onClear() }
            )
        )
    }

    // MARK: - Geometry & pass-through

    private func panelFrameDidChange(_ frame: CGRect) {
        panelRectInWindow = frame
        if let rect = screenRect(forWindowRect: frame) {
            session.panelScreenRect = rect
        }
        updateMousePassThrough(screenPoint: NSEvent.mouseLocation)
    }

    /// Converts a top-left window-content rect into global top-left (CG) screen coordinates.
    private func screenRect(forWindowRect rect: CGRect) -> CGRect? {
        guard rect.width > 0, let primaryHeight = NSScreen.screens.first?.frame.height else { return nil }
        let windowFrame = panel.frame
        let appKitRect = CGRect(
            x: windowFrame.minX + rect.minX,
            y: windowFrame.maxY - rect.maxY,
            width: rect.width,
            height: rect.height
        )
        return CGRect(
            x: appKitRect.minX,
            y: primaryHeight - appKitRect.maxY,
            width: appKitRect.width,
            height: appKitRect.height
        )
    }

    /// Where the panel will settle, so the activation glow can fly to it before layout lands.
    private func expectedPanelScreenRect() -> CGRect? {
        let windowWidth = panel.frame.width
        let width = session.hasTurns ? metrics.width(isExpanded: session.isExpanded) : metrics.compactWidth
        let height: CGFloat
        if session.hasTurns || state.isVoiceListening {
            height = max(panelRectInWindow.height, metrics.minConversationHeight)
        } else {
            height = metrics.barHeight
        }
        let rect = CGRect(
            x: (windowWidth - width) / 2,
            y: metrics.windowMargin,
            width: width,
            height: height
        )
        return screenRect(forWindowRect: rect)
    }

    private func installMouseMonitorsIfNeeded() {
        guard mouseMonitors.isEmpty else { return }
        let mask: NSEvent.EventTypeMask = [.mouseMoved, .leftMouseDragged, .leftMouseDown]
        if let global = NSEvent.addGlobalMonitorForEvents(matching: mask, handler: { [weak self] _ in
            let location = NSEvent.mouseLocation
            Task { @MainActor [weak self] in
                self?.updateMousePassThrough(screenPoint: location)
            }
        }) {
            mouseMonitors.append(global)
        }
        if let local = NSEvent.addLocalMonitorForEvents(matching: mask, handler: { [weak self] event in
            let location = NSEvent.mouseLocation
            MainActor.assumeIsolated {
                self?.updateMousePassThrough(screenPoint: location)
            }
            return event
        }) {
            mouseMonitors.append(local)
        }
    }

    private func removeMouseMonitors() {
        for monitor in mouseMonitors {
            NSEvent.removeMonitor(monitor)
        }
        mouseMonitors.removeAll()
    }

    /// Lets clicks fall through the transparent margin to whatever sits underneath.
    private func updateMousePassThrough(screenPoint: CGPoint) {
        guard presentation.isVisible, panelRectInWindow.width > 0 else {
            panel.ignoresMouseEvents = true
            return
        }
        let windowFrame = panel.frame
        let local = CGPoint(x: screenPoint.x - windowFrame.minX, y: windowFrame.maxY - screenPoint.y)
        let inside = panelRectInWindow.insetBy(dx: -4, dy: -4).contains(local)
        if panel.ignoresMouseEvents == inside {
            panel.ignoresMouseEvents = !inside
        }
    }

    /// Default top-center placement, or opening out of the notch body when anchored:
    /// under it on the top edge, beside it on a side edge, above it on the bottom edge.
    private func anchoredWindowFrame(visibleFrame: CGRect) -> CGRect {
        var frame = metrics.windowFrame(visibleFrame: visibleFrame)
        guard let anchor = anchorFrame else { return frame }
        // Hanging from the top notch the panel joins it with no gap (one black shape);
        // hanging from the free-floating buddy keeps a crisp gap and rounded glass top corners.
        let gap = (anchorEdge == .top && anchorIsWelded) ? 0 : metrics.topGap
        let margin = metrics.windowMargin
        let halfPanel = metrics.expandedWidth / 2
        let topLimit = (anchorEdge == .top && anchorIsWelded) ? Self.activeScreenFrame().maxY : (visibleFrame.maxY - gap)
        // The panel grows down from its top edge inside the window; keep room below
        // it for a full compact conversation (the expanded view may run past it).
        let compactHeight = metrics.maxHeight(isExpanded: false, visibleScreenHeight: visibleFrame.height)
        func placeTop(_ panelTop: CGFloat) {
            let lowest = visibleFrame.minY + compactHeight + gap
            let top = max(min(panelTop, topLimit), min(lowest, topLimit))
            frame.origin.y = (top + margin - frame.height).rounded()
        }
        func centerX(on x: CGFloat) {
            let clamped = min(max(x, visibleFrame.minX + halfPanel), visibleFrame.maxX - halfPanel)
            frame.origin.x = (clamped - frame.width / 2).rounded()
        }
        switch anchorEdge {
        case .top:
            placeTop(anchor.minY - gap)
            centerX(on: anchor.midX)
        case .bottom:
            // Room for a full conversation above the notch, so it never grows over it.
            placeTop(anchor.maxY + gap + compactHeight)
            centerX(on: anchor.midX)
        case .left:
            placeTop(anchor.maxY)
            centerX(on: anchor.maxX + gap + halfPanel)
        case .right:
            placeTop(anchor.maxY)
            centerX(on: anchor.minX - gap - halfPanel)
        }
        return frame
    }

    private func refreshPanelBackdropSample() {
        let sampleRect = CGRect(
            x: panel.frame.midX - 180,
            y: max(0, panel.frame.maxY - metrics.windowMargin - 240),
            width: 360,
            height: 220
        )
        guard let sample = BipBackdropSampler.sampleBelow(
            windowNumber: panel.windowNumber,
            globalAppKitRect: sampleRect
        ) else { return }
        state.backdropLuminance = sample.luminance
        state.backdropTint = sample.tint
    }

    private static func activeScreenFrame() -> CGRect {
        let mouse = NSEvent.mouseLocation
        let screen = NSScreen.screens.first(where: { $0.frame.contains(mouse) })
            ?? NSScreen.main
            ?? NSScreen.screens.first
        return screen?.frame ?? CGRect(x: 0, y: 0, width: 1440, height: 900)
    }

    private static func activeVisibleFrame() -> CGRect {
        let mouse = NSEvent.mouseLocation
        let screen = NSScreen.screens.first(where: { $0.frame.contains(mouse) })
            ?? NSScreen.main
            ?? NSScreen.screens.first
        return screen?.visibleFrame ?? CGRect(x: 0, y: 0, width: 1440, height: 900)
    }

    // MARK: - Typed command flow

    /// Asks BIP from another surface (the control room) through the same typed-command path,
    /// without opening the panel. `confirmed` re-sends a prompt after a safety hold cleared.
    func ask(_ prompt: String, confirmed: Bool = false) {
        submitPrompt(prompt, confirmed: confirmed)
    }

    private func submitPrompt(_ prompt: String, confirmed: Bool = false) {
        guard !prompt.isEmpty, !state.isCommandSubmitting else { return }
        autoDismissTask?.cancel()

        withAnimation(BibPanelMotion.morph) {
            session.beginExchange()
            session.setUserText(prompt, live: false)
            session.beginAwaitingAnswer()
        }
        state.isCommandSubmitting = true
        state.lastErrorMessage = nil
        state.commandAnswer = nil
        state.drawingOverlay.clear()
        let targetPID = state.capturedTargetPID
        let baseURL = state.engineBaseURL
        let teachEnabled = state.isTeachModeEnabled
        let compareEnabled = state.isCompareModeEnabled

        Task { @MainActor [weak self] in
            guard let self else { return }
            do {
                let effectiveTeach = BibCommandRouting.effectiveTeachMode(
                    for: prompt,
                    isTeachModeEnabled: teachEnabled
                )
                let event = try await PlovEngineHTTPClient.submitCommand(
                    baseURL: baseURL,
                    prompt: prompt,
                    pid: targetPID,
                    requireApproval: true,
                    teachMode: effectiveTeach,
                    compare: compareEnabled,
                    confirmed: confirmed
                )
                self.state.isCommandSubmitting = false
                self.state.apply(event: event)
                self.presentAnswer(for: event, prompt: prompt)
            } catch {
                self.state.isCommandSubmitting = false
                self.state.lastErrorMessage = error.localizedDescription
                self.session.fail("I couldn't reach my local brain. \(error.localizedDescription)")
                self.logger.error("Command failed: \(error.localizedDescription, privacy: .public)")
            }
        }
    }

    private func presentAnswer(for event: PlovEvent, prompt: String) {
        if let approval = state.pendingApproval {
            session.setBibText(Self.approvalSentence(for: approval))
        } else if let answer = state.commandAnswer {
            if answer.prompt.isEmpty {
                state.commandAnswer?.prompt = prompt
            }
            session.setBibText(answer.text)
        } else {
            let reply = (event.speech ?? event.text ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            session.setBibText(reply.isEmpty ? "Done." : reply)
        }
        session.finishBibTurn()
        if event.action?.lowercased() == "open_app", event.executed {
            scheduleAutoDismiss(afterSeconds: 1.6)
        }
    }

    static func approvalSentence(for approval: PendingApproval) -> String {
        let speech = approval.speech.trimmingCharacters(in: .whitespacesAndNewlines)
        let target = approval.targetLabel.isEmpty ? "that" : "“\(approval.targetLabel)”"
        let plan: String
        switch approval.action {
        case "open_app":
            let appTarget = approval.targetLabel.isEmpty ? (approval.text ?? approval.appName) : approval.targetLabel
            plan = "I'll open \(appTarget)."
        case "type":
            plan = "I'll type “\(approval.text ?? "")” into \(target)."
        case "hotkey":
            plan = "I'll press \(approval.keys ?? "the shortcut") in \(approval.appName)."
        case "scroll":
            plan = "I'll scroll \(approval.text ?? "down") on \(target)."
        case "point", "highlight":
            plan = "That's \(target) in \(approval.appName)."
        case "fill", "submit":
            // Browser mode already words these fully ("Ready to fill Customer name. ... I won't submit.").
            return speech.isEmpty ? "I'll \(approval.action) \(target) in \(approval.appName)." : speech
        default:
            plan = "I'll click \(target) in \(approval.appName)."
        }
        if speech.isEmpty || speech == "Ready to act." {
            return plan
        }
        return "\(speech) \(plan)"
    }

    func approvePending() {
        guard let approval = state.pendingApproval, !state.isApprovalExecuting else { return }
        approve(approval)
    }

    /// Runs an approved action. Takes the approval explicitly so a safety hold can release it
    /// after its code checked out, even if the engine's 2FA broadcast already cleared the card.
    func approve(_ approval: PendingApproval, twofaRequestId: String? = nil) {
        guard !state.isApprovalExecuting else { return }
        if approval.actionId.hasPrefix("demo-") {
            state.pendingApproval = nil
            session.beginExchange()
            session.setBibText("Done. Downloads is open.")
            session.finishBibTurn()
            scheduleAutoDismiss(afterSeconds: 2.2)
            return
        }
        state.isApprovalExecuting = true
        state.lastErrorMessage = nil
        let baseURL = state.engineBaseURL

        Task { @MainActor [weak self] in
            guard let self else { return }
            do {
                let event = try await PlovEngineHTTPClient.approveAction(
                    baseURL: baseURL,
                    actionId: approval.actionId,
                    confirmed: true,
                    twofaRequestId: twofaRequestId
                )
                self.state.isApprovalExecuting = false
                self.state.pendingApproval = nil
                self.state.apply(event: event)
                let reply = (event.speech ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
                self.session.beginExchange()
                self.session.setBibText(reply.isEmpty ? "Done." : reply)
                self.session.finishBibTurn()
                self.scheduleAutoDismiss(afterSeconds: 1.6)
            } catch {
                self.state.isApprovalExecuting = false
                self.state.lastErrorMessage = error.localizedDescription
                self.session.beginExchange()
                self.session.fail("That didn't work: \(error.localizedDescription)")
                self.logger.error("Approve failed: \(error.localizedDescription, privacy: .public)")
            }
        }
    }

    func declinePending() {
        guard let approval = state.pendingApproval else { return }
        let baseURL = state.engineBaseURL
        let actionId = approval.actionId
        state.pendingApproval = nil
        state.clearBeam()
        session.beginExchange()
        session.setBibText("Okay, leaving it alone.")
        session.finishBibTurn()
        guard !actionId.hasPrefix("demo-") else { return }
        Task { await PlovEngineHTTPClient.cancelAction(baseURL: baseURL, actionId: actionId) }
    }

    /// Gets out of the way after an action completed, unless the user starts something new.
    private func scheduleAutoDismiss(afterSeconds seconds: Double) {
        autoDismissTask?.cancel()
        // The control room keeps the finished exchange on screen; nothing to fold away.
        guard isShown || !controlRoomOwnsConversation() else { return }
        let turnCount = session.turns.count
        autoDismissTask = Task { @MainActor [weak self] in
            try? await Task.sleep(for: .seconds(seconds))
            guard !Task.isCancelled, let self else { return }
            guard self.session.turns.count == turnCount,
                  !self.state.isVoiceListening,
                  !self.state.isVoiceSpeaking,
                  self.state.pendingApproval == nil else { return }
            self.dismiss()
        }
    }

    // MARK: - Offline preview

    /// Plays a scripted voice turn (listen -> think -> stream answer while speaking) with no
    /// engine, microphone or network, for design review and recordings.
    enum DemoKind: String {
        case voice
        case typed
        case approval
    }

    func playDemo(_ kind: DemoKind = .voice) {
        let wasShown = isShown
        if wasShown {
            dismiss()
        }
        stopDemo()
        demoTask = Task { @MainActor [weak self] in
            try? await Task.sleep(for: .milliseconds(wasShown ? 450 : 50))
            guard !Task.isCancelled, let self else { return }
            switch kind {
            case .voice: await self.runDemoScript()
            case .typed: await self.runTypedDemo(question: Self.demoQuestion, answer: Self.demoAnswer)
            case .approval: await self.runApprovalDemo()
            }
        }
    }

    /// Types `prompt` into the bar like a person would and submits it to the real local
    /// engine (same path as pressing Return). Used for scripted end-to-end runs.
    func typeAndAsk(_ prompt: String) {
        let wasShown = isShown
        stopDemo()
        demoTask = Task { @MainActor [weak self] in
            guard let self else { return }
            if !wasShown {
                self.openPrompt(pid: nil, appName: nil)
                try? await Task.sleep(for: .milliseconds(700))
            }
            for character in prompt {
                guard !Task.isCancelled else { return }
                self.presentation.draft.append(character)
                try? await Task.sleep(for: .milliseconds(Int.random(in: 38...72)))
            }
            try? await Task.sleep(for: .milliseconds(350))
            guard !Task.isCancelled else { return }
            self.presentation.draft = ""
            self.submitPrompt(prompt)
            self.demoTask = nil
        }
    }

    private static let demoQuestion = "How far are all the planets from the sun?"
    private static let demoAnswer = """
        The planets orbit the Sun at very different average distances, measured in astronomical units (AU), where 1 AU is the Earth–Sun distance of about 150 million km.

        Mercury 0.39 AU · Venus 0.72 AU · Earth 1.00 AU · Mars 1.52 AU · Jupiter 5.20 AU · Saturn 9.54 AU · Uranus 19.2 AU · Neptune 30.1 AU.

        Orbits are ellipses, so each distance drifts over the year. Worked that out with zero bytes of internet, by the way.
        """

    /// Type-to-Bib: the bar opens, the question is typed, and the bar morphs into the panel.
    private func runTypedDemo(question: String, answer: String) async {
        state.modelName = "Qwen3.5-2B"
        state.latencyMs = 388
        openPrompt(pid: nil, appName: nil)
        try? await Task.sleep(for: .milliseconds(900))
        for character in question {
            guard !Task.isCancelled else { return }
            presentation.draft.append(character)
            try? await Task.sleep(for: .milliseconds(Int.random(in: 38...75)))
        }
        try? await Task.sleep(for: .milliseconds(450))
        guard !Task.isCancelled else { return }
        presentation.draft = ""
        withAnimation(BibPanelMotion.morph) {
            session.beginExchange()
            session.setUserText(question, live: false)
            session.beginAwaitingAnswer()
        }
        try? await Task.sleep(for: .milliseconds(1100))
        guard !Task.isCancelled else { return }
        session.setBibText(answer)
        session.finishBibTurn()
        demoTask = nil
    }

    /// Bib proposes an action and waits for "Do it" / "Nah" inside the panel.
    private func runApprovalDemo() async {
        state.modelName = "Qwen3.5-2B"
        state.latencyMs = 296
        openPrompt(pid: nil, appName: "Finder")
        try? await Task.sleep(for: .milliseconds(700))
        let question = "Open my Downloads folder"
        for character in question {
            guard !Task.isCancelled else { return }
            presentation.draft.append(character)
            try? await Task.sleep(for: .milliseconds(Int.random(in: 38...70)))
        }
        try? await Task.sleep(for: .milliseconds(400))
        guard !Task.isCancelled else { return }
        presentation.draft = ""
        withAnimation(BibPanelMotion.morph) {
            session.beginExchange()
            session.setUserText(question, live: false)
            session.beginAwaitingAnswer()
        }
        try? await Task.sleep(for: .milliseconds(900))
        guard !Task.isCancelled else { return }
        let approval = PendingApproval(
            actionId: "demo-approval",
            action: "click",
            targetLabel: "Downloads",
            appName: "Finder",
            speech: "Easy one.",
            risk: "safe",
            requiresConfirmation: false
        )
        state.pendingApproval = approval
        session.setBibText(Self.approvalSentence(for: approval))
        session.finishBibTurn()
        demoTask = nil
    }

    private func stopDemo() {
        guard let task = demoTask else { return }
        task.cancel()
        demoTask = nil
        state.isVoiceListening = false
        state.isVoiceSpeaking = false
    }

    private func runDemoScript() async {
        let question = Self.demoQuestion
        let answer = Self.demoAnswer
        state.modelName = "Qwen3.5-2B"
        state.latencyMs = 412

        // Listen: live transcript with a synthetic voice level.
        BibAudioLevelMeter.shared.reset()
        state.isVoiceListening = true
        presentForVoice()
        session.setUserText("", live: true)
        let words = BibTextReveal.tokens(of: question)
        let listenStart = ProcessInfo.processInfo.systemUptime
        var shown = 0
        while !Task.isCancelled {
            let elapsed = ProcessInfo.processInfo.systemUptime - listenStart
            if elapsed > 2.9 { break }
            let syllable = abs(sin(elapsed * 2 * .pi * 2.4)) * (0.6 + 0.4 * sin(elapsed * 5.1))
            let speaking = elapsed > 0.45 && elapsed < 2.55
            BibAudioLevelMeter.shared.push(rms: Float(speaking ? 0.02 + 0.11 * syllable : 0.004))
            let due = speaking ? min(words.count, Int((elapsed - 0.45) / 0.2) + 1) : (elapsed >= 2.55 ? words.count : 0)
            if due != shown {
                shown = due
                session.setUserText(words.prefix(due).joined(), live: true)
            }
            try? await Task.sleep(for: .milliseconds(16))
        }
        guard !Task.isCancelled else { return }

        // Think.
        state.isVoiceListening = false
        withAnimation(BibPanelMotion.morph) {
            session.setUserText(question, live: false)
            session.beginAwaitingAnswer()
        }
        try? await Task.sleep(for: .milliseconds(1300))
        guard !Task.isCancelled else { return }

        // Stream the answer in token bursts while speaking.
        state.isVoiceSpeaking = true
        let tokens = BibTextReveal.tokens(of: answer)
        var index = 0
        while index < tokens.count, !Task.isCancelled {
            index = min(tokens.count, index + Int.random(in: 2...4))
            session.setBibText(tokens.prefix(index).joined())
            try? await Task.sleep(for: .milliseconds(Int.random(in: 70...120)))
        }
        session.finishBibTurn()
        try? await Task.sleep(for: .seconds(4.5))
        guard !Task.isCancelled else { return }
        state.isVoiceSpeaking = false
        demoTask = nil
    }
}

extension BibGlassPanelController: BibChatPanelPresenting {
    var isChatPanelShown: Bool { isShown }
}
