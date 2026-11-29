import AppKit
import PlovCore
import SwiftUI

/// Non-activating floating pill panel showing live local Whisper dictation status
/// (Recording + waveform, Model download progress, Transcribing, Pasted toast) without
/// stealing focus from the user's active document (Notes, Mail, Safari, Slack, etc.).
@MainActor
final class DictationHUDPanelController {
    private let state: PlovAppState
    private let onCancelDictation: @MainActor () -> Void
    private let onCancelDownload: @MainActor () -> Void

    private var panel: NSPanel?
    private var hostingView: NSHostingView<DictationHUDView>?

    init(
        state: PlovAppState,
        onCancelDictation: @escaping @MainActor () -> Void,
        onCancelDownload: @escaping @MainActor () -> Void
    ) {
        self.state = state
        self.onCancelDictation = onCancelDictation
        self.onCancelDownload = onCancelDownload
    }

    func syncVisibility() {
        switch state.dictationPhase {
        case .idle:
            hide()
        case .downloadingModel, .recording, .transcribing, .pasting, .completed, .error:
            show()
        }
    }

    func show() {
        let panel = ensurePanel()
        positionBottomCenter(panel)
        panel.ignoresMouseEvents = !needsPointerInteraction
        panel.orderFrontRegardless()
    }

    func hide() {
        panel?.orderOut(nil)
    }

    func stop() {
        panel?.orderOut(nil)
        panel?.close()
        panel = nil
        hostingView = nil
    }

    private var needsPointerInteraction: Bool {
        switch state.dictationPhase {
        case .downloadingModel, .recording(locked: true), .error:
            true
        default:
            false
        }
    }

    private func ensurePanel() -> NSPanel {
        if let existing = panel {
            return existing
        }

        let contentView = DictationHUDView(
            state: state,
            onCancelDictation: onCancelDictation,
            onCancelDownload: onCancelDownload
        )
        let hosting = NSHostingView(rootView: contentView)
        hosting.frame = NSRect(x: 0, y: 0, width: 340, height: 64)

        let p = NSPanel(
            contentRect: hosting.frame,
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )
        p.isOpaque = false
        p.backgroundColor = .clear
        p.hasShadow = false
        p.level = .statusBar
        p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]
        p.hidesOnDeactivate = false
        p.isFloatingPanel = true
        p.isMovableByWindowBackground = false
        p.contentView = hosting

        self.hostingView = hosting
        self.panel = p
        return p
    }

    private func positionBottomCenter(_ panel: NSPanel) {
        let mouseLocation = NSEvent.mouseLocation
        let targetScreen = NSScreen.screens.first(where: { NSMouseInRect(mouseLocation, $0.frame, false) })
            ?? NSScreen.main
            ?? NSScreen.screens.first
        guard let visible = targetScreen?.visibleFrame else { return }

        let size = NSSize(width: 348, height: 68)
        let origin = NSPoint(
            x: visible.midX - size.width * 0.5,
            y: visible.minY + 26
        )
        panel.setFrame(NSRect(origin: origin, size: size), display: true)
    }
}

private struct DictationHUDView: View {
    let state: PlovAppState
    let onCancelDictation: @MainActor () -> Void
    let onCancelDownload: @MainActor () -> Void

    var body: some View {
        Group {
            switch state.dictationPhase {
            case .idle:
                EmptyView()

            case .downloadingModel(let variant, let progress, let received, let total):
                pillContainer(accent: Color(red: 0.28, green: 0.68, blue: 1.0)) {
                    VStack(alignment: .leading, spacing: 5) {
                        HStack(spacing: 8) {
                            ProgressView()
                                .controlSize(.small)
                                .tint(.white)
                            Text("Downloading \(variant.shortLabel)")
                                .font(.system(size: 11.5, weight: .semibold, design: .rounded))
                                .foregroundStyle(.white)
                            Spacer(minLength: 4)
                            Text("\(formatMB(received)) / \(formatMB(total)) MB")
                                .font(.system(size: 10.5, weight: .medium, design: .monospaced))
                                .foregroundStyle(.white.opacity(0.76))
                            Button(action: onCancelDownload) {
                                Image(systemName: "xmark")
                                    .font(.system(size: 9, weight: .bold))
                                    .foregroundStyle(.white.opacity(0.8))
                                    .frame(width: 18, height: 18)
                                    .background(Circle().fill(.white.opacity(0.12)))
                            }
                            .buttonStyle(.plain)
                        }
                        ProgressView(value: progress)
                            .progressViewStyle(.linear)
                            .tint(Color(red: 0.34, green: 0.74, blue: 1.0))
                    }
                }

            case .recording(let locked):
                pillContainer(accent: Color(red: 1.0, green: 0.28, blue: 0.32)) {
                    HStack(spacing: 10) {
                        Circle()
                            .fill(Color(red: 1.0, green: 0.28, blue: 0.32))
                            .frame(width: 8, height: 8)

                        ListeningLevelBars(
                            level: state.dictationInputLevel,
                            barCount: 5,
                            barWidth: 2.4,
                            spacing: 2.0,
                            height: 15,
                            color: .white
                        )

                        VStack(alignment: .leading, spacing: 1) {
                            Text(locked ? "Dictating (Locked)" : "Dictating")
                                .font(.system(size: 12, weight: .semibold, design: .rounded))
                                .foregroundStyle(.white)
                            Text(recordingHint(locked: locked))
                                .font(.system(size: 10, weight: .medium, design: .rounded))
                                .foregroundStyle(.white.opacity(0.68))
                        }

                        Spacer(minLength: 6)

                        languageBadge

                        if locked {
                            Button(action: onCancelDictation) {
                                Image(systemName: "xmark")
                                    .font(.system(size: 9, weight: .bold))
                                    .foregroundStyle(.white.opacity(0.8))
                                    .frame(width: 19, height: 19)
                                    .background(Circle().fill(.white.opacity(0.14)))
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }

            case .transcribing:
                pillContainer(accent: Color(red: 0.32, green: 0.72, blue: 1.0)) {
                    HStack(spacing: 10) {
                        ProgressView()
                            .controlSize(.small)
                            .tint(.white)
                        Text("Transcribing locally · \(state.dictationSettings.modelVariant.shortLabel)")
                            .font(.system(size: 11.5, weight: .semibold, design: .rounded))
                            .foregroundStyle(.white)
                        Spacer(minLength: 4)
                        languageBadge
                    }
                }

            case .pasting:
                pillContainer(accent: Color(red: 0.22, green: 0.85, blue: 0.56)) {
                    HStack(spacing: 8) {
                        Image(systemName: "doc.on.clipboard")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(Color(red: 0.30, green: 0.90, blue: 0.60))
                        Text("Inserting text...")
                            .font(.system(size: 11.5, weight: .semibold, design: .rounded))
                            .foregroundStyle(.white)
                    }
                }

            case .completed(let summary, let latencyMs):
                pillContainer(accent: Color(red: 0.22, green: 0.85, blue: 0.56)) {
                    HStack(spacing: 8) {
                        Image(systemName: "checkmark.circle.fill")
                            .font(.system(size: 12.5, weight: .semibold))
                            .foregroundStyle(Color(red: 0.30, green: 0.90, blue: 0.60))
                        Text(summary)
                            .font(.system(size: 11.5, weight: .semibold, design: .rounded))
                            .foregroundStyle(.white)
                            .lineLimit(1)
                        Spacer(minLength: 4)
                        Text("\(latencyMs) ms")
                            .font(.system(size: 10.5, weight: .semibold, design: .monospaced))
                            .foregroundStyle(.white.opacity(0.75))
                    }
                }

            case .error(let message):
                pillContainer(accent: Color(red: 1.0, green: 0.66, blue: 0.18)) {
                    HStack(spacing: 8) {
                        Image(systemName: "exclamationmark.triangle.fill")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(Color(red: 1.0, green: 0.68, blue: 0.20))
                        Text(message)
                            .font(.system(size: 11, weight: .medium, design: .rounded))
                            .foregroundStyle(.white)
                            .lineLimit(2)
                        Spacer(minLength: 4)
                        Button(action: onCancelDictation) {
                            Image(systemName: "xmark")
                                .font(.system(size: 9, weight: .bold))
                                .foregroundStyle(.white.opacity(0.75))
                                .frame(width: 18, height: 18)
                                .background(Circle().fill(.white.opacity(0.12)))
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .center)
        .padding(.horizontal, 8)
    }

    private var languageBadge: some View {
        Text(state.dictationSettings.language.shortBadge)
            .font(.system(size: 9.5, weight: .bold, design: .monospaced))
            .foregroundStyle(.white.opacity(0.88))
            .padding(.horizontal, 6)
            .padding(.vertical, 2.5)
            .background(Capsule().fill(.white.opacity(0.14)))
    }

    private func recordingHint(locked: Bool) -> String {
        let badge = state.dictationSettings.hotkey.shortBadge
        if locked {
            return "Press \(badge) to finish · Esc to cancel"
        }
        return "Release \(badge) to insert · Esc to cancel"
    }

    private func formatMB(_ bytes: Int64) -> String {
        let mb = Double(max(0, bytes)) / (1024.0 * 1024.0)
        return String(format: "%.0f", mb)
    }

    private func pillContainer<Content: View>(
        accent: Color,
        @ViewBuilder content: () -> Content
    ) -> some View {
        content()
            .padding(.horizontal, 14)
            .padding(.vertical, 10)
            .frame(minWidth: 230, maxWidth: 332)
            .background(
                ZStack {
                    VisualEffectBlurView(material: .hudWindow)
                    PlovGlass.obsidianTint.opacity(0.68)
                }
            )
            .clipShape(Capsule(style: .continuous))
            .overlay(
                Capsule(style: .continuous)
                    .strokeBorder(PlovGlass.specularStroke(accent: accent), lineWidth: 1)
            )
            .shadow(color: .black.opacity(0.42), radius: 14, y: 6)
    }
}
