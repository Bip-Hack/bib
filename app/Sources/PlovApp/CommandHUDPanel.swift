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

    struct VoiceStatusResponse: Decodable, Sendable {
        let enabled: Bool?
        let voice_enabled: Bool?
        let mode: String?
        let voice_mode: String?
        let active_provider: String?
        let voice_provider: String?
        let speaking: Bool?
        let voice_speaking: Bool?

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

    static func submitCommand(
        baseURL: URL,
        prompt: String,
        pid: Int32?,
        requireApproval: Bool = true,
        teachMode: Bool? = nil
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
                pid: pid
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
        onToggleVoiceOutput: @escaping @MainActor () -> Void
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
                        requireApproval: true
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
    let onSubmitPrompt: @MainActor (String) -> Void
    let onApprove: @MainActor () -> Void
    let onAskAgain: @MainActor () -> Void
    let onCancel: @MainActor () -> Void
    let onClearAnnotations: @MainActor () -> Void

    @State private var promptText: String = ""
    @FocusState private var isPromptFocused: Bool

    var body: some View {
        Group {
            if let approval = state.pendingApproval {
                approvalCardView(approval)
            } else if let answer = state.commandAnswer {
                answerCardView(answer)
            } else {
                askPromptView
            }
        }
        .padding(16)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(
            ZStack {
                CommandHUDVisualEffect()
                Color.black.opacity(0.45)
            }
        )
        .clipShape(RoundedRectangle(cornerRadius: 20, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 20, style: .continuous)
                .strokeBorder(borderStrokeColor, lineWidth: 1.2)
        )
        .onChange(of: state.isCommandHUDOpen) { _, opened in
            if opened {
                promptText = ""
                Task { @MainActor in
                    isPromptFocused = true
                }
            }
        }
        .onAppear {
            if state.isCommandHUDOpen {
                Task { @MainActor in
                    isPromptFocused = true
                }
            }
        }
    }

    private func answerCardView(_ answer: CommandAnswer) -> some View {
        let accent = Color(red: 0.35, green: 0.80, blue: 0.62)
        return VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                Image(systemName: "bubble.left.and.text.bubble.right.fill")
                    .font(.system(size: 13, weight: .bold))
                    .foregroundStyle(accent)

                Text(answer.action == "web_search" ? "Plovik · Web Search Ready" : "Plovik · Local Reply")
                    .font(.system(size: 13, weight: .semibold, design: .rounded))
                    .foregroundStyle(.white)

                Spacer()

                voiceTogglePill

                if let latency = answer.latencyMs {
                    Text("\(latency) ms")
                        .font(.system(size: 11, weight: .semibold, design: .monospaced))
                        .monospacedDigit()
                        .foregroundStyle(.white.opacity(0.85))
                        .padding(.horizontal, 7)
                        .padding(.vertical, 2)
                        .background(.white.opacity(0.10), in: Capsule())
                }
            }

            if !answer.prompt.isEmpty {
                Text("You: \(answer.prompt)")
                    .font(.system(size: 11, weight: .medium, design: .rounded))
                    .foregroundStyle(.white.opacity(0.55))
                    .lineLimit(1)
            }

            ScrollView {
                Text(answer.text)
                    .font(.system(size: 14, weight: .medium, design: .rounded))
                    .foregroundStyle(.white)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxHeight: 82)

            HStack(spacing: 10) {
                Text(answerMetaLine(for: answer))
                    .font(.system(size: 10.5, weight: .medium, design: .monospaced))
                    .foregroundStyle(.white.opacity(0.55))
                    .lineLimit(1)

                Spacer()

                Button("Done ⎋") {
                    onCancel()
                }
                .keyboardShortcut(.cancelAction)
                .buttonStyle(.plain)
                .font(.system(size: 12, weight: .semibold, design: .rounded))
                .foregroundStyle(.white.opacity(0.8))
                .padding(.horizontal, 12)
                .padding(.vertical, 6)
                .background(.white.opacity(0.10), in: Capsule())

                Button("Ask Again ↵") {
                    onAskAgain()
                }
                .keyboardShortcut(.defaultAction)
                .buttonStyle(.plain)
                .font(.system(size: 12, weight: .semibold, design: .rounded))
                .foregroundStyle(.white)
                .padding(.horizontal, 14)
                .padding(.vertical, 6)
                .background(accent.opacity(0.88), in: Capsule())
            }
        }
    }

    private func answerMetaLine(for answer: CommandAnswer) -> String {
        var parts: [String] = ["0 bytes cloud"]
        if let model = answer.modelName, !model.isEmpty {
            parts.append(model)
        }
        return parts.joined(separator: " · ")
    }

    private var borderStrokeColor: Color {
        if let approval = state.pendingApproval, approval.requiresConfirmation {
            return Color(red: 1.0, green: 0.28, blue: 0.34).opacity(0.8)
        }
        return Color(red: 0.38, green: 0.68, blue: 1.0).opacity(0.55)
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
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 8) {
                PlovGhostBuddyView(
                    size: 20,
                    posture: state.isCommandSubmitting ? .thinking : .listening,
                    tracksGlobalCursor: false,
                    animateContinuously: state.isCommandSubmitting
                )

                Text("Ask Plovik")
                    .font(.system(size: 13, weight: .semibold, design: .rounded))
                    .foregroundStyle(.white)

                if let appName = state.capturedTargetAppName, !appName.isEmpty {
                    Text("· \(appName)")
                        .font(.system(size: 12, weight: .medium, design: .rounded))
                        .foregroundStyle(.white.opacity(0.72))
                        .lineLimit(1)
                }

                Spacer()

                voiceTogglePill

                Button {
                    state.isTeachModeEnabled.toggle()
                } label: {
                    HStack(spacing: 4) {
                        Image(systemName: state.isTeachModeEnabled ? "pencil.and.outline" : "cursorarrow.rays")
                            .font(.system(size: 10, weight: .bold))
                        Text(state.isTeachModeEnabled ? "Teach Mode" : "Ask Mode")
                            .font(.system(size: 10.5, weight: .semibold, design: .rounded))
                    }
                    .foregroundStyle(state.isTeachModeEnabled ? Color(red: 0.72, green: 0.94, blue: 1.0) : .white.opacity(0.75))
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(
                        Capsule(style: .continuous)
                            .fill(state.isTeachModeEnabled ? Color(red: 0.24, green: 0.56, blue: 1.0).opacity(0.38) : .white.opacity(0.08))
                            .overlay(
                                Capsule(style: .continuous)
                                    .strokeBorder(state.isTeachModeEnabled ? Color(red: 0.45, green: 0.80, blue: 1.0).opacity(0.75) : .white.opacity(0.16), lineWidth: 0.8)
                            )
                    )
                }
                .buttonStyle(.plain)
                .help("Toggle multi-step visual Teach Mode")

                Text("Qwen3.5-2B · Local")
                    .font(.system(size: 10.5, weight: .semibold, design: .monospaced))
                    .foregroundStyle(Color(red: 0.62, green: 0.88, blue: 1.0))
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(.white.opacity(0.08), in: Capsule())
            }

            HStack(spacing: 10) {
                TextField(
                    state.isTeachModeEnabled
                        ? "e.g. \"How do I export this as PDF?\""
                        : "e.g. \"Click Downloads\" or \"How do I export?\"",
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
                    .background(.white.opacity(0.10), in: RoundedRectangle(cornerRadius: 12, style: .continuous))

                Button {
                    onSubmitPrompt(promptText)
                } label: {
                    if state.isCommandSubmitting {
                        ProgressView()
                            .controlSize(.small)
                            .frame(width: 22, height: 22)
                    } else {
                        Image(systemName: state.isTeachModeEnabled ? "pencil.circle.fill" : "arrow.up.circle.fill")
                            .font(.system(size: 24))
                            .foregroundStyle(Color(red: 0.32, green: 0.72, blue: 1.0))
                    }
                }
                .buttonStyle(.plain)
                .disabled(promptText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || state.isCommandSubmitting)
            }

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
                .foregroundStyle(.white.opacity(0.7))
            }
        }
    }

    private func approvalCardView(_ approval: PendingApproval) -> some View {
        let accent: Color = approval.requiresConfirmation
            ? Color(red: 1.0, green: 0.28, blue: 0.34)
            : Color(red: 0.25, green: 0.76, blue: 0.56)

        return VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                Image(systemName: approval.requiresConfirmation ? "lock.shield.fill" : "hand.point.up.left.fill")
                    .font(.system(size: 13, weight: .bold))
                    .foregroundStyle(accent)

                Text(approval.requiresConfirmation ? "Safety Hold · Approval Required" : "Plovik Pointing · Approve AXPress?")
                    .font(.system(size: 13, weight: .semibold, design: .rounded))
                    .foregroundStyle(.white)

                Spacer()

                if let latency = approval.latencyMs {
                    Text("\(latency) ms")
                        .font(.system(size: 11, weight: .semibold, design: .monospaced))
                        .monospacedDigit()
                        .foregroundStyle(.white.opacity(0.85))
                        .padding(.horizontal, 7)
                        .padding(.vertical, 2)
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
                    .foregroundStyle(.white.opacity(0.74))
                    .lineLimit(2)
            }

            HStack(spacing: 10) {
                Text(metaLine(for: approval))
                    .font(.system(size: 10.5, weight: .medium, design: .monospaced))
                    .foregroundStyle(.white.opacity(0.55))
                    .lineLimit(1)

                Spacer()

                Button("Cancel ⎋") {
                    onCancel()
                }
                .keyboardShortcut(.cancelAction)
                .buttonStyle(.plain)
                .font(.system(size: 12, weight: .semibold, design: .rounded))
                .foregroundStyle(.white.opacity(0.8))
                .padding(.horizontal, 12)
                .padding(.vertical, 6)
                .background(.white.opacity(0.10), in: Capsule())

                Button {
                    onApprove()
                } label: {
                    HStack(spacing: 5) {
                        if state.isApprovalExecuting {
                            ProgressView().controlSize(.small)
                        }
                        Text(approval.requiresConfirmation ? "Confirm & Press ↵" : "Approve (AXPress) ↵")
                    }
                    .font(.system(size: 12, weight: .semibold, design: .rounded))
                    .foregroundStyle(.white)
                    .padding(.horizontal, 14)
                    .padding(.vertical, 6)
                    .background(accent.opacity(0.88), in: Capsule())
                }
                .keyboardShortcut(.defaultAction)
                .buttonStyle(.plain)
                .disabled(state.isApprovalExecuting)
            }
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
