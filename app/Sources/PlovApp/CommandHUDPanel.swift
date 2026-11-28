import AppKit
import Foundation
import os
import PlovCore
import SwiftUI

/// Non-activating borderless floating panel for the Ask Plovik input bar and native Approval Card.
/// Accepts keyboard focus (Return to submit/approve, Escape to cancel) without activating the full app.
@MainActor
final class KeyableCommandPanel: NSPanel {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }
}

/// Loopback HTTP client for driving the local Plov FastAPI engine (`/api/command`, `/api/teach`, `/api/actions/{id}/approve|cancel`).
enum PlovEngineHTTPClient {
    struct CommandPayload: Encodable {
        let prompt: String
        let dry_run: Bool
        let confirmed: Bool
        let require_approval: Bool
        let teach_mode: Bool?
        let pid: Int32?
        let lasso_rect: TargetRect?
        let compare: Bool?
    }

    struct CompareTogglePayload: Encodable {
        let enabled: Bool?
    }

    struct CompareStatusResponse: Decodable, Sendable {
        let enabled: Bool?
        let compare_mode: Bool?
        let trained_available: Bool?
        let trained_fallback_to_base: Bool?
        let scoreboard: CompareScoreboard?
        let compare_scoreboard: CompareScoreboard?

        var resolvedEnabled: Bool? { enabled ?? compare_mode }
        var resolvedScoreboard: CompareScoreboard? { scoreboard ?? compare_scoreboard }
    }

    struct TeachPayload: Encodable {
        let prompt: String
        let max_steps: Int
        let pid: Int32?
    }

    struct ApprovePayload: Encodable {
        let confirmed: Bool
    }

    struct VoiceTogglePayload: Encodable {
        let enabled: Bool?
    }

    struct SpicyTogglePayload: Encodable {
        let spicy_mode: Bool?
    }

    struct VoiceStreamTurnPayload: Encodable {
        let prompt: String
        let include_screen: Bool
        let pid: Int32?
        let lasso_rect: TargetRect?
        let voice_enabled: Bool?
        let play: Bool
        let stream: Bool
        let speech_end_epoch_ms: Double?
    }

    struct VoiceStreamChunk: Decodable, Sendable {
        let type: String
        let delta: String?
        let text: String?
        let sentence: String?
        let provider: String?
        let first_audio_ms: Double?
        let first_token_ms: Double?
        let total_llm_ms: Double?
        let target_rect: TargetRect?
        let target_label: String?
        let app: String?
        let error: String?
    }

    struct VoiceStatusResponse: Decodable, Sendable {
        let enabled: Bool?
        let voice_enabled: Bool?
        let mode: String?
        let voice_mode: String?
        let active_provider: String?
        let voice_provider: String?
        let speaking: Bool?
        let voice_speaking: Bool?
        let spicy_mode: Bool?
        let spicy: Bool?
        let active_tier: String?
        let compare_mode: Bool?
        let trained_available: Bool?
        let trained_fallback_to_base: Bool?
        let compare_scoreboard: CompareScoreboard?

        var resolvedEnabled: Bool? {
            voice_enabled ?? enabled
        }

        var resolvedMode: String? {
            voice_mode ?? mode
        }

        var resolvedProvider: String? {
            voice_provider ?? active_provider
        }

        var resolvedSpeaking: Bool? {
            voice_speaking ?? speaking
        }

        var resolvedSpicyMode: Bool? {
            spicy_mode ?? spicy
        }
    }

    static func toggleSpicyMode(baseURL: URL, spicyMode: Bool? = nil) async -> VoiceStatusResponse? {
        let url = baseURL.appendingPathComponent("api/persona/spicy")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 4.0
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try? JSONEncoder().encode(SpicyTogglePayload(spicy_mode: spicyMode))
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse,
              (200..<300).contains(http.statusCode) else {
            return nil
        }
        return try? JSONDecoder().decode(VoiceStatusResponse.self, from: data)
    }

    static func toggleCompareMode(baseURL: URL, enabled: Bool? = nil) async -> CompareStatusResponse? {
        let url = baseURL.appendingPathComponent("api/compare/toggle")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 4.0
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try? JSONEncoder().encode(CompareTogglePayload(enabled: enabled))
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse,
              (200..<300).contains(http.statusCode) else {
            return nil
        }
        return try? JSONDecoder().decode(CompareStatusResponse.self, from: data)
    }

    static func resetCompareScoreboard(baseURL: URL) async -> CompareStatusResponse? {
        let url = baseURL.appendingPathComponent("api/compare/reset")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 4.0
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse,
              (200..<300).contains(http.statusCode) else {
            return nil
        }
        return try? JSONDecoder().decode(CompareStatusResponse.self, from: data)
    }

    static func previewCompare(baseURL: URL) async -> PlovEvent? {
        let url = baseURL.appendingPathComponent("api/compare/preview")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 5.0
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = Data("{\"use_live_ax\":true}".utf8)
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse,
              (200..<300).contains(http.statusCode) else {
            return nil
        }
        return try? JSONDecoder().decode(PlovEvent.self, from: data)
    }

    static func fetchHealthVoiceState(baseURL: URL) async -> VoiceStatusResponse? {
        let url = baseURL.appendingPathComponent("api/health")
        var request = URLRequest(url: url)
        request.httpMethod = "GET"
        request.timeoutInterval = 3.0
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse,
              (200..<300).contains(http.statusCode) else {
            return nil
        }
        return try? JSONDecoder().decode(VoiceStatusResponse.self, from: data)
    }

    static func toggleVoice(baseURL: URL, enabled: Bool? = nil) async -> VoiceStatusResponse? {
        let url = baseURL.appendingPathComponent("api/voice/toggle")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 4.0
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try? JSONEncoder().encode(VoiceTogglePayload(enabled: enabled))
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse,
              (200..<300).contains(http.statusCode) else {
            return nil
        }
        return try? JSONDecoder().decode(VoiceStatusResponse.self, from: data)
    }

    static func stopVoicePlayback(baseURL: URL) async {
        let url = baseURL.appendingPathComponent("api/voice/stop")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 3.0
        _ = try? await URLSession.shared.data(for: request)
    }

    static func streamVoiceTurn(
        baseURL: URL,
        prompt: String,
        voiceEnabled: Bool?,
        speechEndEpochMs: Double?,
        includeScreen: Bool = false,
        pid: Int32? = nil,
        lassoRect: TargetRect? = nil,
        onEvent: @escaping @MainActor (VoiceStreamChunk) -> Void
    ) async throws {
        let url = baseURL.appendingPathComponent("api/voice/stream-turn")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 45.0
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("text/event-stream", forHTTPHeaderField: "Accept")
        request.httpBody = try JSONEncoder().encode(
            VoiceStreamTurnPayload(
                prompt: prompt,
                include_screen: includeScreen || lassoRect != nil,
                pid: pid,
                lasso_rect: lassoRect,
                voice_enabled: voiceEnabled,
                play: true,
                stream: true,
                speech_end_epoch_ms: speechEndEpochMs
            )
        )

        let (bytes, response) = try await URLSession.shared.bytes(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw URLError(.badServerResponse)
        }
        guard (200..<300).contains(http.statusCode) else {
            throw NSError(
                domain: "PlovEngineHTTP",
                code: http.statusCode,
                userInfo: [NSLocalizedDescriptionKey: "Voice stream returned HTTP \(http.statusCode)"]
            )
        }

        let decoder = JSONDecoder()
        for try await line in bytes.lines {
            try Task.checkCancellation()
            let trimmed = line.trimmingCharacters(in: .whitespacesAndNewlines)
            guard trimmed.hasPrefix("data:") else { continue }
            let jsonText = trimmed.dropFirst(5).trimmingCharacters(in: .whitespaces)
            guard !jsonText.isEmpty, jsonText != "[DONE]" else { continue }
            if let chunk = try? decoder.decode(VoiceStreamChunk.self, from: Data(jsonText.utf8)) {
                await onEvent(chunk)
            }
        }
    }

    static func submitCommand(
        baseURL: URL,
        prompt: String,
        pid: Int32?,
        requireApproval: Bool = true,
        teachMode: Bool? = nil,
        lassoRect: TargetRect? = nil,
        compare: Bool? = nil
    ) async throws -> PlovEvent {
        let url = baseURL.appendingPathComponent("api/command")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 30.0
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(
            CommandPayload(
                prompt: prompt,
                dry_run: false,
                confirmed: false,
                require_approval: requireApproval,
                teach_mode: teachMode,
                pid: pid,
                lasso_rect: lassoRect,
                compare: compare
            )
        )

        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw URLError(.badServerResponse)
        }
        guard (200..<300).contains(http.statusCode) else {
            let bodyText = String(data: data, encoding: .utf8) ?? "HTTP \(http.statusCode)"
            throw NSError(
                domain: "PlovEngineHTTP",
                code: http.statusCode,
                userInfo: [NSLocalizedDescriptionKey: bodyText]
            )
        }
        return try JSONDecoder().decode(PlovEvent.self, from: data)
    }

    static func submitTeach(
        baseURL: URL,
        prompt: String,
        pid: Int32?,
        maxSteps: Int = 4
    ) async throws -> PlovEvent {
        let url = baseURL.appendingPathComponent("api/teach")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 30.0
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(
            TeachPayload(prompt: prompt, max_steps: maxSteps, pid: pid)
        )

        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw URLError(.badServerResponse)
        }
        guard (200..<300).contains(http.statusCode) else {
            let bodyText = String(data: data, encoding: .utf8) ?? "HTTP \(http.statusCode)"
            throw NSError(
                domain: "PlovEngineHTTP",
                code: http.statusCode,
                userInfo: [NSLocalizedDescriptionKey: bodyText]
            )
        }
        return try JSONDecoder().decode(PlovEvent.self, from: data)
    }

    static func advanceTeach(baseURL: URL, sessionId: String) async {
        let url = baseURL.appendingPathComponent("api/teach/\(sessionId)/advance")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 5.0
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = Data("{}".utf8)
        _ = try? await URLSession.shared.data(for: request)
    }

    static func clearTeach(baseURL: URL, sessionId: String? = nil) async {
        let path = if let sessionId, !sessionId.isEmpty {
            "api/teach/\(sessionId)/clear"
        } else {
            "api/teach/clear"
        }
        let url = baseURL.appendingPathComponent(path)
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 5.0
        _ = try? await URLSession.shared.data(for: request)
    }

    static func approveAction(baseURL: URL, actionId: String, confirmed: Bool = true) async throws -> PlovEvent {
        let url = baseURL.appendingPathComponent("api/actions/\(actionId)/approve")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 15.0
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(ApprovePayload(confirmed: confirmed))

        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse, (200..<300).contains(http.statusCode) else {
            let bodyText = String(data: data, encoding: .utf8) ?? "Approve failed"
            throw NSError(
                domain: "PlovEngineHTTP",
                code: (response as? HTTPURLResponse)?.statusCode ?? 500,
                userInfo: [NSLocalizedDescriptionKey: bodyText]
            )
        }
        return try JSONDecoder().decode(PlovEvent.self, from: data)
    }

    static func cancelAction(baseURL: URL, actionId: String) async {
        let url = baseURL.appendingPathComponent("api/actions/\(actionId)/cancel")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 5.0
        _ = try? await URLSession.shared.data(for: request)
    }
}

/// Manages the native floating Ask Bar + Approval Card panel for the live Mac loop:
/// Hotkey (⌥Space / ⌥⌘P) -> AX capture -> Plovik points -> Approval Card -> AXPress.
@MainActor
final class CommandHUDController {
    private let state: PlovAppState
    private let panel: KeyableCommandPanel
    private let logger = Logger(subsystem: "dev.plov.app", category: "CommandHUD")

    private let panelWidth: CGFloat = 500
    private let panelHeight: CGFloat = 224

    init(
        state: PlovAppState,
        onToggleVoiceOutput: @escaping @MainActor () -> Void,
        onToggleCompareMode: @escaping @MainActor () -> Void = {},
        onTalkMicTapped: @escaping @MainActor () -> Void
    ) {
        self.state = state

        let initialFrame = Self.centeredTopFrame(width: panelWidth, height: panelHeight)
        self.panel = KeyableCommandPanel(
            contentRect: initialFrame,
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )

        panel.level = .statusBar
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = true
        panel.isMovableByWindowBackground = true
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        panel.hidesOnDeactivate = false
        panel.isReleasedWhenClosed = false

        let rootView = CommandHUDRootView(
            state: state,
            onToggleVoiceOutput: onToggleVoiceOutput,
            onToggleCompareMode: onToggleCompareMode,
            onTalkMicTapped: onTalkMicTapped,
            onSubmitPrompt: { [weak self] prompt in
                self?.submitPrompt(prompt)
            },
            onApprove: { [weak self] in
                self?.approvePending()
            },
            onAskAgain: { [weak self] in
                self?.reopenPrompt()
            },
            onCancel: { [weak self] in
                self?.cancelOrDismiss()
            },
            onClearAnnotations: { [weak self] in
                self?.clearAnnotations()
            }
        )
        let hostingView = NSHostingView(rootView: rootView)
        hostingView.frame = CGRect(origin: .zero, size: NSSize(width: panelWidth, height: panelHeight))
        hostingView.autoresizingMask = [.width, .height]
        panel.contentView = hostingView
    }

    func openPrompt(pid: Int32?, appName: String?) {
        state.capturedTargetPID = pid
        state.capturedTargetAppName = appName
        state.lastErrorMessage = nil
        state.pendingApproval = nil
        state.commandAnswer = nil
        state.isCommandHUDOpen = true
        state.isCommandSubmitting = false
        presentPanel()
    }

    func reopenPrompt() {
        state.lastErrorMessage = nil
        state.pendingApproval = nil
        state.commandAnswer = nil
        state.isCommandHUDOpen = true
        state.isCommandSubmitting = false
        presentPanel()
    }

    func showApprovalCardIfNeeded() {
        guard state.pendingApproval != nil else { return }
        presentPanel()
    }

    func dismiss() {
        state.isCommandHUDOpen = false
        state.isCommandSubmitting = false
        state.isApprovalExecuting = false
        state.commandAnswer = nil
        state.lastErrorMessage = nil
        panel.orderOut(nil)
    }

    func stop() {
        dismiss()
        panel.close()
    }

    private func presentPanel() {
        let targetFrame = Self.centeredTopFrame(width: panelWidth, height: panelHeight)
        panel.setFrame(targetFrame, display: true)
        panel.makeKeyAndOrderFront(nil)
    }

    private func submitPrompt(_ rawPrompt: String) {
        let prompt = rawPrompt.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !prompt.isEmpty, !state.isCommandSubmitting else { return }

        state.isCommandSubmitting = true
        state.lastErrorMessage = nil
        let targetPID = state.capturedTargetPID
        let baseURL = state.engineBaseURL
        let teachEnabled = state.isTeachModeEnabled
        let compareEnabled = state.isCompareModeEnabled

        Task { @MainActor [weak self] in
            guard let self else { return }
            do {
                let event: PlovEvent
                if teachEnabled {
                    event = try await PlovEngineHTTPClient.submitTeach(
                        baseURL: baseURL,
                        prompt: prompt,
                        pid: targetPID,
                        maxSteps: 4
                    )
                } else {
                    event = try await PlovEngineHTTPClient.submitCommand(
                        baseURL: baseURL,
                        prompt: prompt,
                        pid: targetPID,
                        requireApproval: true,
                        compare: compareEnabled
                    )
                }
                self.state.isCommandSubmitting = false
                self.state.apply(event: event)
                if self.state.pendingApproval != nil {
                    self.state.isCommandHUDOpen = false
                    self.presentPanel()
                } else if self.state.commandAnswer != nil {
                    if self.state.commandAnswer?.prompt.isEmpty == true {
                        self.state.commandAnswer?.prompt = prompt
                    }
                    self.state.isCommandHUDOpen = false
                    self.presentPanel()
                } else {
                    self.dismiss()
                }
            } catch {
                self.state.isCommandSubmitting = false
                self.state.lastErrorMessage = error.localizedDescription
                self.logger.error("Command failed: \(error.localizedDescription, privacy: .public)")
            }
        }
    }

    private func clearAnnotations() {
        let sessionId = state.teachSession?.sessionId
        let baseURL = state.engineBaseURL
        state.clearBeam()
        if let sessionId, !sessionId.hasPrefix("demo-") {
            Task {
                await PlovEngineHTTPClient.clearTeach(baseURL: baseURL, sessionId: sessionId)
            }
        }
    }

    private func approvePending() {
        guard let approval = state.pendingApproval, !state.isApprovalExecuting else { return }
        state.isApprovalExecuting = true
        state.lastErrorMessage = nil
        let baseURL = state.engineBaseURL

        Task { @MainActor [weak self] in
            guard let self else { return }
            do {
                let event = try await PlovEngineHTTPClient.approveAction(
                    baseURL: baseURL,
                    actionId: approval.actionId,
                    confirmed: true
                )
                self.state.isApprovalExecuting = false
                self.state.pendingApproval = nil
                self.state.apply(event: event)
                self.dismiss()
            } catch {
                self.state.isApprovalExecuting = false
                self.state.lastErrorMessage = error.localizedDescription
                self.logger.error("Approve failed: \(error.localizedDescription, privacy: .public)")
            }
        }
    }

    private func cancelOrDismiss() {
        if let approval = state.pendingApproval {
            let baseURL = state.engineBaseURL
            let actionId = approval.actionId
            state.pendingApproval = nil
            state.clearBeam()
            dismiss()
            Task {
                await PlovEngineHTTPClient.cancelAction(baseURL: baseURL, actionId: actionId)
            }
            return
        }
        dismiss()
    }

    private static func centeredTopFrame(width: CGFloat, height: CGFloat) -> NSRect {
        let visibleFrame = NSScreen.main?.visibleFrame
            ?? NSScreen.screens.first?.visibleFrame
            ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
        let x = visibleFrame.midX - width / 2
        let y = visibleFrame.maxY - height - 56
        return NSRect(x: x, y: y, width: width, height: height)
    }
}

private struct CommandHUDVisualEffect: NSViewRepresentable {
    func makeNSView(context: Context) -> NSVisualEffectView {
        let view = NSVisualEffectView()
        view.material = .hudWindow
        view.blendingMode = .behindWindow
        view.state = .active
        return view
    }

    func updateNSView(_ nsView: NSVisualEffectView, context: Context) {}
}

private struct CommandHUDRootView: View {
    let state: PlovAppState
    let onToggleVoiceOutput: @MainActor () -> Void
    let onToggleCompareMode: @MainActor () -> Void
    let onTalkMicTapped: @MainActor () -> Void
    let onSubmitPrompt: @MainActor (String) -> Void
    let onApprove: @MainActor () -> Void
    let onAskAgain: @MainActor () -> Void
    let onCancel: @MainActor () -> Void
    let onClearAnnotations: @MainActor () -> Void

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var promptText: String = ""
    @State private var shellRevealed: Bool = false
    @State private var detailRevealed: Bool = false
    @State private var actionsRevealed: Bool = false
    @FocusState private var isPromptFocused: Bool

    private var surfaceKey: String {
        if let approval = state.pendingApproval {
            return "approval-\(approval.actionId)"
        }
        if let answer = state.commandAnswer {
            return "answer-\(answer.action)-\(answer.text.prefix(16))"
        }
        return state.isCommandHUDOpen ? "ask-open" : "ask-closed"
    }

    var body: some View {
        let activeAccent = accentColor
        Group {
            if let approval = state.pendingApproval {
                approvalCardView(approval)
                    .transition(reduceMotion ? .opacity : .opacity.combined(with: .scale(scale: 0.97, anchor: .top)))
            } else if let answer = state.commandAnswer {
                answerCardView(answer)
                    .transition(reduceMotion ? .opacity : .opacity.combined(with: .scale(scale: 0.97, anchor: .top)))
            } else {
                askPromptView
                    .transition(reduceMotion ? .opacity : .opacity.combined(with: .scale(scale: 0.97, anchor: .top)))
            }
        }
        .padding(14)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(
            ZStack(alignment: .top) {
                CommandHUDVisualEffect()
                PlovGlass.obsidianTint.opacity(0.56)
                LinearGradient(
                    colors: [activeAccent.opacity(0.14), Color.clear],
                    startPoint: .top,
                    endPoint: .center
                )
            }
        )
        .clipShape(RoundedRectangle(cornerRadius: 24, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 24, style: .continuous)
                .strokeBorder(PlovGlass.specularStroke(accent: activeAccent, opacity: 1.0), lineWidth: 1.1)
        )
        .shadow(color: .black.opacity(0.46), radius: 26, y: 12)
        .shadow(color: activeAccent.opacity(0.16), radius: 22, y: 4)
        .opacity(shellRevealed || reduceMotion ? 1 : 0)
        .scaleEffect(shellRevealed || reduceMotion ? 1 : 0.955, anchor: .top)
        .blur(radius: shellRevealed || reduceMotion ? 0 : 7)
        .animation(reduceMotion ? PlovMotion.reducedFade : PlovMotion.glassSettle, value: surfaceKey)
        .onChange(of: state.isCommandHUDOpen) { _, opened in
            if opened {
                promptText = ""
                Task { @MainActor in
                    isPromptFocused = true
                }
                runRevealChoreography()
            } else if state.pendingApproval == nil && state.commandAnswer == nil {
                shellRevealed = false
                detailRevealed = false
                actionsRevealed = false
            }
        }
        .onChange(of: surfaceKey) { _, _ in
            if state.isCommandHUDOpen || state.pendingApproval != nil || state.commandAnswer != nil {
                runRevealChoreography()
            }
        }
        .onAppear {
            if state.isCommandHUDOpen {
                Task { @MainActor in
                    isPromptFocused = true
                }
            }
            runRevealChoreography()
        }
    }

    /// Fluid blur-and-scale materialization + non-blocking staggered clarity reveal (<280ms total).
    /// Keyboard shortcuts (Return/Escape) stay active from frame 0.
    private func runRevealChoreography() {
        if reduceMotion {
            withAnimation(PlovMotion.reducedFade) {
                shellRevealed = true
                detailRevealed = true
                actionsRevealed = true
            }
            return
        }
        shellRevealed = false
        detailRevealed = false
        actionsRevealed = false
        withAnimation(PlovMotion.glassSettle) {
            shellRevealed = true
        }
        withAnimation(PlovMotion.glassSettle.delay(0.04)) {
            detailRevealed = true
        }
        withAnimation(PlovMotion.glassSettle.delay(0.075)) {
            actionsRevealed = true
        }
    }

    private func answerCardView(_ answer: CommandAnswer) -> some View {
        let palette = BeamPalette.forMode(.done)
        let accent = palette.secondary
        return VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                Image(systemName: "bubble.left.and.text.bubble.right.fill")
                    .font(.system(size: 13, weight: .bold))
                    .foregroundStyle(accent)

                Text(answer.action == "web_search" ? "Bib · Web Search Ready" : "Bib · Local Reply")
                    .font(.system(size: 13, weight: .semibold, design: .rounded))
                    .foregroundStyle(.white)

                Spacer()

                voiceTogglePill

                if let latency = answer.latencyMs {
                    Text("\(latency) ms")
                        .font(.system(size: 11, weight: .semibold, design: .monospaced))
                        .monospacedDigit()
                        .foregroundStyle(palette.highlight)
                        .padding(.horizontal, 8)
                        .padding(.vertical, 2.5)
                        .background(.white.opacity(0.10), in: Capsule())
                }
            }

            VStack(alignment: .leading, spacing: 5) {
                if !answer.prompt.isEmpty {
                    Text("You: \(answer.prompt)")
                        .font(.system(size: 11, weight: .medium, design: .rounded))
                        .foregroundStyle(.white.opacity(0.56))
                        .lineLimit(1)
                }

                ScrollView {
                    Text(answer.text)
                        .font(.system(size: 14, weight: .medium, design: .rounded))
                        .foregroundStyle(.white)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .frame(maxHeight: 80)
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 7)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .fill(.white.opacity(0.055))
                    .overlay(
                        RoundedRectangle(cornerRadius: 12, style: .continuous)
                            .strokeBorder(.white.opacity(0.09), lineWidth: 0.75)
                    )
            )
            .opacity(detailRevealed || reduceMotion ? 1 : 0)
            .offset(y: detailRevealed || reduceMotion ? 0 : 4)
            .blur(radius: detailRevealed || reduceMotion ? 0 : 3)

            HStack(spacing: 10) {
                Text(answerMetaLine(for: answer))
                    .font(.system(size: 10.5, weight: .medium, design: .monospaced))
                    .monospacedDigit()
                    .foregroundStyle(.white.opacity(0.56))
                    .lineLimit(1)

                Spacer()

                Button("Done ⎋") {
                    onCancel()
                }
                .keyboardShortcut(.cancelAction)
                .buttonStyle(HUDGlassActionStyle(fill: .white.opacity(0.10), isPrimary: false))

                Button("Ask Again ↵") {
                    onAskAgain()
                }
                .keyboardShortcut(.defaultAction)
                .buttonStyle(HUDGlassActionStyle(fill: palette.primary.opacity(0.88), isPrimary: true))
            }
            .opacity(actionsRevealed || reduceMotion ? 1 : 0)
            .offset(y: actionsRevealed || reduceMotion ? 0 : 3)
        }
    }

    private func answerMetaLine(for answer: CommandAnswer) -> String {
        var parts: [String] = ["0 bytes cloud"]
        if let model = answer.modelName, !model.isEmpty {
            parts.append(model)
        }
        return parts.joined(separator: " · ")
    }

    private var accentColor: Color {
        if let approval = state.pendingApproval {
            return approval.requiresConfirmation
                ? BeamPalette.forMode(.alert).primary
                : BeamPalette.forMode(.done).secondary
        }
        if state.commandAnswer != nil {
            return BeamPalette.forMode(.done).secondary
        }
        return BeamPalette.forMode(.active).secondary
    }

    private var voiceTogglePill: some View {
        Button(action: onToggleVoiceOutput) {
            HStack(spacing: 4) {
                Image(systemName: state.isVoiceEnabled ? "speaker.wave.2.fill" : "speaker.slash.fill")
                    .font(.system(size: 10, weight: .bold))
                Text(state.voiceStatusPillText)
                    .font(.system(size: 10.5, weight: .semibold, design: .rounded))
            }
            .foregroundStyle(
                state.isVoiceEnabled
                    ? Color(red: 0.80, green: 1.0, blue: 0.86)
                    : Color(red: 1.0, green: 0.66, blue: 0.64)
            )
            .padding(.horizontal, 8)
            .padding(.vertical, 3)
            .background(
                Capsule(style: .continuous)
                    .fill(
                        state.isVoiceEnabled
                            ? Color(red: 0.14, green: 0.64, blue: 0.32).opacity(state.isVoiceSpeaking ? 0.56 : 0.34)
                            : Color(red: 0.85, green: 0.24, blue: 0.24).opacity(0.28)
                    )
                    .overlay(
                        Capsule(style: .continuous)
                            .strokeBorder(
                                state.isVoiceEnabled
                                    ? Color(red: 0.42, green: 0.94, blue: 0.60).opacity(state.isVoiceSpeaking ? 0.88 : 0.55)
                                    : Color(red: 1.0, green: 0.45, blue: 0.42).opacity(0.55),
                                lineWidth: 0.8
                            )
                    )
            )
        }
        .buttonStyle(.plain)
        .help(
            state.isVoiceEnabled
                ? "Voice ON (\(state.voiceProviderShortLabel)) — click to mute (⌥⌘V)"
                : "Voice OFF — click to unmute (⌥⌘V)"
        )
    }

    private var askPromptView: some View {
        let aurora = BeamPalette.forMode(.active)
        return VStack(alignment: .leading, spacing: 11) {
            HStack(spacing: 8) {
                PlovGhostBuddyView(
                    size: 20,
                    posture: state.isCommandSubmitting ? .thinking : .listening,
                    tracksGlobalCursor: false,
                    animateContinuously: state.isCommandSubmitting && !reduceMotion
                )

                Text("Ask Bib")
                    .font(.system(size: 13.5, weight: .semibold, design: .rounded))
                    .foregroundStyle(.white)

                if let appName = state.capturedTargetAppName, !appName.isEmpty {
                    Text("· \(appName)")
                        .font(.system(size: 12, weight: .medium, design: .rounded))
                        .foregroundStyle(.white.opacity(0.72))
                        .lineLimit(1)
                }

                Spacer()

                voiceTogglePill

                Button(action: onToggleCompareMode) {
                    HStack(spacing: 4) {
                        Image(systemName: "arrow.left.arrow.right")
                            .font(.system(size: 9.5, weight: .bold))
                        Text(state.isCompareModeEnabled ? "Base vs Bib" : "Compare")
                            .font(.system(size: 10.5, weight: .semibold, design: .rounded))
                    }
                    .foregroundStyle(state.isCompareModeEnabled ? aurora.highlight : .white.opacity(0.76))
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(
                        Capsule(style: .continuous)
                            .fill(state.isCompareModeEnabled ? aurora.secondary.opacity(0.28) : .white.opacity(0.08))
                            .overlay(
                                Capsule(style: .continuous)
                                    .strokeBorder(
                                        state.isCompareModeEnabled ? aurora.secondary.opacity(0.85) : .white.opacity(0.16),
                                        lineWidth: 0.8
                                    )
                            )
                    )
                }
                .buttonStyle(.plain)
                .help("Toggle Base vs Bib Compare Mode (⌥⌘C)")

                Button {
                    state.isTeachModeEnabled.toggle()
                } label: {
                    HStack(spacing: 4) {
                        Image(systemName: state.isTeachModeEnabled ? "pencil.and.outline" : "cursorarrow.rays")
                            .font(.system(size: 10, weight: .bold))
                        Text(state.isTeachModeEnabled ? "Teach Mode" : "Ask Mode")
                            .font(.system(size: 10.5, weight: .semibold, design: .rounded))
                    }
                    .foregroundStyle(state.isTeachModeEnabled ? aurora.highlight : .white.opacity(0.76))
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(
                        Capsule(style: .continuous)
                            .fill(state.isTeachModeEnabled ? aurora.primary.opacity(0.38) : .white.opacity(0.08))
                            .overlay(
                                Capsule(style: .continuous)
                                    .strokeBorder(
                                        state.isTeachModeEnabled ? aurora.secondary.opacity(0.75) : .white.opacity(0.16),
                                        lineWidth: 0.8
                                    )
                            )
                    )
                }
                .buttonStyle(.plain)
                .help("Toggle multi-step visual Teach Mode")

                Text("Qwen3.5-2B · Local")
                    .font(.system(size: 10.5, weight: .semibold, design: .monospaced))
                    .monospacedDigit()
                    .foregroundStyle(aurora.highlight)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(.white.opacity(0.08), in: Capsule())
            }

            HStack(spacing: 10) {
                TextField(
                    state.isTeachModeEnabled
                        ? "Ask Bib how to do something..."
                        : "Ask Bib anything...",
                    text: $promptText
                )
                    .textFieldStyle(.plain)
                    .font(.system(size: 15, weight: .medium, design: .rounded))
                    .foregroundStyle(.white)
                    .focused($isPromptFocused)
                    .disabled(state.isCommandSubmitting)
                    .onSubmit {
                        onSubmitPrompt(promptText)
                    }
                    .padding(.horizontal, 12)
                    .padding(.vertical, 9)
                    .background(
                        RoundedRectangle(cornerRadius: 12, style: .continuous)
                            .fill(.white.opacity(0.09))
                            .overlay(
                                RoundedRectangle(cornerRadius: 12, style: .continuous)
                                    .strokeBorder(.white.opacity(0.12), lineWidth: 0.8)
                            )
                    )

                Button {
                    onTalkMicTapped()
                } label: {
                    HStack(spacing: 4) {
                        Image(systemName: state.isVoiceListening ? "waveform" : "mic.fill")
                            .font(.system(size: 12, weight: .bold))
                        if state.isVoiceListening {
                            Text("Listening")
                                .font(.system(size: 11, weight: .semibold, design: .rounded))
                        }
                    }
                    .foregroundStyle(.white)
                    .padding(.horizontal, state.isVoiceListening ? 10 : 8)
                    .frame(height: 32)
                    .background(
                        Capsule(style: .continuous)
                            .fill(
                                state.isVoiceListening
                                    ? Color(red: 0.10, green: 0.62, blue: 0.96).opacity(0.85)
                                    : Color.white.opacity(0.11)
                            )
                            .overlay(
                                Capsule(style: .continuous)
                                    .strokeBorder(
                                        state.isVoiceListening
                                            ? Color(red: 0.52, green: 0.88, blue: 1.0)
                                            : Color.white.opacity(0.18),
                                        lineWidth: 0.9
                                    )
                            )
                    )
                }
                .buttonStyle(.plain)
                .help(state.isVoiceListening ? "Stop listening and send to Bib" : "Talk to Bib (or hold ⌥Space)")

                Button {
                    onSubmitPrompt(promptText)
                } label: {
                    if state.isCommandSubmitting {
                        ProgressView()
                            .controlSize(.small)
                            .frame(width: 24, height: 24)
                    } else {
                        Image(systemName: state.isTeachModeEnabled ? "pencil.circle.fill" : "arrow.up.circle.fill")
                            .font(.system(size: 25))
                            .foregroundStyle(
                                LinearGradient(
                                    colors: [aurora.secondary, aurora.primary],
                                    startPoint: .topLeading,
                                    endPoint: .bottomTrailing
                                )
                            )
                    }
                }
                .buttonStyle(.plain)
                .disabled(promptText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || state.isCommandSubmitting)
            }
            .opacity(detailRevealed || reduceMotion ? 1 : 0)
            .offset(y: detailRevealed || reduceMotion ? 0 : 4)

            HStack(spacing: 10) {
                if let errorText = state.lastErrorMessage {
                    Text(errorText)
                        .font(.system(size: 11, weight: .medium, design: .rounded))
                        .foregroundStyle(Color(red: 1.0, green: 0.48, blue: 0.48))
                        .lineLimit(1)
                } else {
                    Text(
                        state.isTeachModeEnabled
                            ? "Draws 1-4 animated steps over live AX controls · Click through or press Esc"
                            : "Reads AX tree locally → Points at target → Asks approval before AXPress"
                    )
                        .font(.system(size: 11, weight: .regular, design: .rounded))
                        .foregroundStyle(.white.opacity(0.58))
                        .lineLimit(1)
                }

                Spacer()

                if state.hasActiveAnnotations {
                    Button("Clear Drawings") {
                        onClearAnnotations()
                    }
                    .buttonStyle(.plain)
                    .font(.system(size: 11, weight: .semibold, design: .rounded))
                    .foregroundStyle(Color(red: 1.0, green: 0.72, blue: 0.52))
                }

                Button("Cancel") {
                    onCancel()
                }
                .keyboardShortcut(.cancelAction)
                .buttonStyle(.plain)
                .font(.system(size: 11.5, weight: .medium, design: .rounded))
                .foregroundStyle(.white.opacity(0.72))
            }
            .opacity(actionsRevealed || reduceMotion ? 1 : 0)
        }
    }

    private func approvalCardView(_ approval: PendingApproval) -> some View {
        let palette = approval.requiresConfirmation
            ? BeamPalette.forMode(.alert)
            : BeamPalette.forMode(.done)
        let accent: Color = palette.primary

        return VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                Image(systemName: approval.requiresConfirmation ? "lock.shield.fill" : "hand.point.up.left.fill")
                    .font(.system(size: 13, weight: .bold))
                    .foregroundStyle(palette.secondary)

                Text(approval.requiresConfirmation ? "Safety Hold · Approval Required" : "Bib Pointing · Approve AXPress?")
                    .font(.system(size: 13, weight: .semibold, design: .rounded))
                    .foregroundStyle(.white)

                Spacer()

                if let latency = approval.latencyMs {
                    Text("\(latency) ms")
                        .font(.system(size: 11, weight: .semibold, design: .monospaced))
                        .monospacedDigit()
                        .foregroundStyle(palette.highlight)
                        .padding(.horizontal, 8)
                        .padding(.vertical, 2.5)
                        .background(.white.opacity(0.10), in: Capsule())
                }
            }

            VStack(alignment: .leading, spacing: 3) {
                Text(actionHeadline(for: approval))
                    .font(.system(size: 14.5, weight: .semibold, design: .rounded))
                    .foregroundStyle(.white)
                    .lineLimit(1)

                Text(approval.speech)
                    .font(.system(size: 12, weight: .regular, design: .rounded))
                    .foregroundStyle(.white.opacity(0.76))
                    .lineLimit(2)
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 7)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .fill(.white.opacity(0.055))
                    .overlay(
                        RoundedRectangle(cornerRadius: 12, style: .continuous)
                            .strokeBorder(.white.opacity(0.09), lineWidth: 0.75)
                    )
            )
            .opacity(detailRevealed || reduceMotion ? 1 : 0)
            .offset(y: detailRevealed || reduceMotion ? 0 : 4)
            .blur(radius: detailRevealed || reduceMotion ? 0 : 3)

            HStack(spacing: 10) {
                Text(metaLine(for: approval))
                    .font(.system(size: 10.5, weight: .medium, design: .monospaced))
                    .monospacedDigit()
                    .foregroundStyle(.white.opacity(0.56))
                    .lineLimit(1)

                Spacer()

                Button("Cancel ⎋") {
                    onCancel()
                }
                .keyboardShortcut(.cancelAction)
                .buttonStyle(HUDGlassActionStyle(fill: .white.opacity(0.10), isPrimary: false))

                Button {
                    onApprove()
                } label: {
                    HStack(spacing: 5) {
                        if state.isApprovalExecuting {
                            ProgressView().controlSize(.small)
                        }
                        Text(approval.requiresConfirmation ? "Confirm & Press ↵" : "Approve (AXPress) ↵")
                    }
                }
                .keyboardShortcut(.defaultAction)
                .buttonStyle(HUDGlassActionStyle(fill: accent.opacity(0.88), isPrimary: true))
                .disabled(state.isApprovalExecuting)
            }
            .opacity(actionsRevealed || reduceMotion ? 1 : 0)
            .offset(y: actionsRevealed || reduceMotion ? 0 : 3)
        }
    }

    private func actionHeadline(for approval: PendingApproval) -> String {
        let target = approval.targetLabel.isEmpty ? "target element" : "\"\(approval.targetLabel)\""
        switch approval.action {
        case "type":
            return "Type \"\(approval.text ?? "")\" into \(target)"
        case "hotkey":
            return "Press shortcut \(approval.keys ?? "") in \(approval.appName)"
        case "scroll":
            return "Scroll \(approval.text ?? "down") on \(target)"
        case "point", "highlight":
            return "Pointing at \(target) in \(approval.appName)"
        default:
            return "AXPress \(target) in \(approval.appName)"
        }
    }

    private func metaLine(for approval: PendingApproval) -> String {
        var parts: [String] = []
        if let ax = approval.axMs { parts.append("AX \(ax)ms") }
        if let llm = approval.llmMs { parts.append("2B \(llm)ms") }
        if let model = approval.modelName, !model.isEmpty { parts.append(model) }
        return parts.isEmpty ? "0 bytes cloud" : parts.joined(separator: " · ")
    }
}

/// Tactile glass capsule button style with immediate pointer-down scale(0.97) feedback
/// and full Reduce Motion compliance.
private struct HUDGlassActionStyle: ButtonStyle {
    let fill: Color
    let isPrimary: Bool
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 12, weight: .semibold, design: .rounded))
            .foregroundStyle(isPrimary ? .white : .white.opacity(0.86))
            .padding(.horizontal, isPrimary ? 14 : 12)
            .padding(.vertical, 6.5)
            .background(
                Capsule(style: .continuous)
                    .fill(fill.opacity(configuration.isPressed ? 0.78 : 1.0))
                    .overlay(
                        Capsule(style: .continuous)
                            .strokeBorder(
                                .white.opacity(isPrimary ? 0.24 : 0.14),
                                lineWidth: 0.85
                            )
                    )
            )
            .scaleEffect(configuration.isPressed && !reduceMotion ? 0.97 : 1.0)
            .animation(reduceMotion ? nil : PlovMotion.press, value: configuration.isPressed)
    }
}
