import AppKit
import PlovCore
import SwiftUI

/// Renders crisp 2x Retina visual-proof snapshots of Bib's real SwiftUI `NotchBuddyView`
/// hosted inside an offscreen AppKit `NSWindow` + `NSHostingView` (so `NSVisualEffectView`,
/// `TextField`, `CodenotchShape`, waveforms, and beams render natively without placeholders)
/// when launched with `--render-notch-proof <dir>`.
@MainActor
enum NotchProofRenderer {
    static func renderAll(to outputDirectory: String) {
        let dirURL = URL(fileURLWithPath: outputDirectory, isDirectory: true)
        try? FileManager.default.createDirectory(at: dirURL, withIntermediateDirectories: true)

        let bridge = BuddyWebViewBridge(url: URL(string: "http://127.0.0.1:5173/?mode=overlay")!)

        let mbpMetrics = ScreenNotchMetrics(
            screenFrame: CGRect(x: 0, y: 0, width: 1728, height: 1117),
            visibleFrame: CGRect(x: 0, y: 0, width: 1728, height: 1079),
            safeAreaTopInset: 38,
            auxiliaryTopLeftArea: CGRect(x: 0, y: 1079, width: 760, height: 38),
            auxiliaryTopRightArea: CGRect(x: 968, y: 1079, width: 760, height: 38),
            displayID: 1
        )
        let studioMetrics = ScreenNotchMetrics(
            screenFrame: CGRect(x: 0, y: 0, width: 1600, height: 1000),
            visibleFrame: CGRect(x: 0, y: 0, width: 1600, height: 976),
            safeAreaTopInset: 0,
            displayID: 2
        )

        // 1. Collapsed hardware notch (idle).
        renderScenario(
            name: "01_bib_collapsed_hardware.png",
            to: dirURL,
            canvasSize: CGSize(width: 680, height: 156),
            edge: .top,
            titleBadge: "Bib · Collapsed Hardware Notch (Idle)",
            bridge: bridge
        ) { state in
            state.connectionState = .connected
            state.notchEdge = .top
            state.notchGeometry = NotchGeometry.compute(from: mbpMetrics, simulateNotch: false, edge: .top, alongOffset: 0)
            state.notchStateMachine = NotchDockStateMachine(initialState: .collapsed)
        }

        // 2. Right-edge docked + codenotch hover tooltip (directly mirrors codenotch frame-124).
        renderScenario(
            name: "02_bib_hover_tooltip_right.png",
            to: dirURL,
            canvasSize: CGSize(width: 520, height: 420),
            edge: .right,
            titleBadge: "Bib · Right-Edge Codenotch + Hover Tooltip",
            bridge: bridge
        ) { state in
            state.connectionState = .connected
            state.activeModelTier = "2B"
            state.latencyMs = 234
            state.notchEdge = .right
            state.notchGeometry = NotchGeometry.compute(from: studioMetrics, simulateNotch: false, edge: .right, alongOffset: 0)
            state.notchStateMachine = NotchDockStateMachine(initialState: .peek, isHovering: true)
        }

        // 3. Live Voice Stage: Listening (cyan waveform + Stop pill).
        renderScenario(
            name: "03_bib_voice_listening.png",
            to: dirURL,
            canvasSize: CGSize(width: 680, height: 190),
            edge: .top,
            titleBadge: "Bib · Live Voice Stage (Listening)",
            bridge: bridge
        ) { state in
            state.connectionState = .connected
            state.isVoiceListening = true
            state.voiceInputLevel = 0.82
            state.liveTranscript = "Export this document as PDF..."
            state.beamMode = .active
            state.notchEdge = .top
            state.notchGeometry = NotchGeometry.compute(from: mbpMetrics, simulateNotch: false, edge: .top, alongOffset: 0)
            state.notchStateMachine = NotchDockStateMachine(initialState: .peek, isActivityActive: true)
        }

        // 4. Live Voice Stage: Thinking (8B tier -> "8B · One sec...").
        renderScenario(
            name: "04_bib_voice_thinking_8b.png",
            to: dirURL,
            canvasSize: CGSize(width: 680, height: 190),
            edge: .top,
            titleBadge: "Bib · Live Voice Stage (8B Thinking)",
            bridge: bridge
        ) { state in
            state.connectionState = .connected
            state.activeModelTier = "8B"
            state.buddyState = .working
            state.isCommandSubmitting = true
            state.beamMode = .active
            state.notchEdge = .top
            state.notchGeometry = NotchGeometry.compute(from: mbpMetrics, simulateNotch: false, edge: .top, alongOffset: 0)
            state.notchStateMachine = NotchDockStateMachine(initialState: .peek, isActivityActive: true)
        }

        // 5. Live Voice Stage: Speaking (warm amber waveform + Clear pill).
        renderScenario(
            name: "05_bib_voice_speaking.png",
            to: dirURL,
            canvasSize: CGSize(width: 680, height: 190),
            edge: .top,
            titleBadge: "Bib · Live Voice Stage (Speaking + Clear)",
            bridge: bridge
        ) { state in
            state.connectionState = .connected
            state.isVoiceSpeaking = true
            state.speech = "Found Export PDF in File — ready when you are."
            state.beamMode = .done
            state.notchEdge = .top
            state.notchGeometry = NotchGeometry.compute(from: mbpMetrics, simulateNotch: false, edge: .top, alongOffset: 0)
            state.notchStateMachine = NotchDockStateMachine(initialState: .peek, isActivityActive: true)
        }

        // 6. Notch-Docked Plan-Preview Approval Card (THE PLAN / YOU'LL GET / Do it · Adjust · Nah).
        renderScenario(
            name: "06_bib_plan_preview.png",
            to: dirURL,
            canvasSize: CGSize(width: 680, height: 470),
            edge: .top,
            titleBadge: "Bib · Plan-Preview Approval Card",
            bridge: bridge
        ) { state in
            state.connectionState = .connected
            state.notchEdge = .top
            state.notchGeometry = NotchGeometry.compute(from: mbpMetrics, simulateNotch: false, edge: .top, alongOffset: 0)
            state.startDemoPlanPreview(highRisk: false)
        }

        // 7. Notch-Docked High-Risk / 2FA Confirmation Card (serious wording, zero jokes).
        renderScenario(
            name: "07_bib_plan_preview_2fa.png",
            to: dirURL,
            canvasSize: CGSize(width: 680, height: 486),
            edge: .top,
            titleBadge: "Bib · 2FA Safety Confirmation Card",
            bridge: bridge
        ) { state in
            state.connectionState = .connected
            state.notchEdge = .top
            state.notchGeometry = NotchGeometry.compute(from: mbpMetrics, simulateNotch: false, edge: .top, alongOffset: 0)
            state.startDemoPlanPreview(highRisk: true)
        }

        // 8. Expanded Apple-Intelligence Glass Chat Panel + Activation Beam.
        renderScenario(
            name: "08_bib_expanded_chat.png",
            to: dirURL,
            canvasSize: CGSize(width: 680, height: 600),
            edge: .top,
            titleBadge: "Bib · Expanded Glass Chat + Beam",
            bridge: bridge
        ) { state in
            state.connectionState = .connected
            state.beamMode = .active
            state.latencyMs = 228
            state.commandAnswer = CommandAnswer(
                prompt: "Where do I export this as PDF?",
                action: "answer",
                text: "Click File -> Export as PDF, or tap Do it and I will press it locally with 0 bytes uploaded.",
                appName: "Preview",
                latencyMs: 228,
                llmMs: 184,
                modelName: "Qwen3.5-2B-Distil",
                query: nil
            )
            state.notchEdge = .top
            state.notchGeometry = NotchGeometry.compute(from: mbpMetrics, simulateNotch: false, edge: .top, alongOffset: 0)
            state.notchStateMachine = NotchDockStateMachine(initialState: .expanded, isActivityActive: true)
        }
    }

    private static func renderScenario(
        name: String,
        to dirURL: URL,
        canvasSize: CGSize,
        edge: NotchEdge,
        titleBadge: String,
        bridge: BuddyWebViewBridge,
        configure: @MainActor (PlovAppState) -> Void
    ) {
        let state = PlovAppState()
        configure(state)

        let stageSize = state.notchGeometry.panelStageFrame().size
        // Render at full stage height/width so top-anchored notch never shifts off-canvas, then crop to canvasSize.
        let renderWidth = max(canvasSize.width, stageSize.width)
        let renderHeight = max(canvasSize.height, stageSize.height)

        let notchView = NotchBuddyView(
            state: state,
            bridge: bridge,
            onExpand: {},
            onCollapse: {},
            onSelectEdge: { _ in },
            onRecentreEdge: {},
            onStartEdgeDrag: {},
            onToggleVoice: {},
            onTalkMicTapped: {},
            onToggleSpicyMode: {},
            onTogglePauseOrStop: {},
            onAdvanceTeachStep: {},
            onClearAnnotations: {},
            onClearVoiceOrOverlay: {},
            onToggleDemo: {},
            onOpenFullHUD: {},
            onSwitchToFloating: {},
            onSubmitChatPrompt: { _ in },
            onApprovePlan: {},
            onSubmitAdjustedPlan: { _ in },
            onDismissPlan: {}
        )
        .frame(width: stageSize.width, height: stageSize.height)

        let alignment: Alignment = switch edge {
        case .top: .top
        case .bottom: .bottom
        case .right: .trailing
        case .left: .leading
        }

        let scene = LinearGradient(
            colors: [
                Color(red: 0.11, green: 0.24, blue: 0.34),
                Color(red: 0.18, green: 0.42, blue: 0.48),
                Color(red: 0.48, green: 0.34, blue: 0.25)
            ],
            startPoint: .topLeading,
            endPoint: .bottomTrailing
        )
        .frame(width: canvasSize.width, height: canvasSize.height)
        .overlay(alignment: .top) {
            if edge == .top {
                HStack {
                    Text("  Preview   File   Edit   View")
                        .font(.system(size: 11.5, weight: .semibold))
                        .foregroundStyle(.white.opacity(0.88))
                    Spacer()
                    Text("0 B Cloud  ·  Sat 22:10")
                        .font(.system(size: 11, weight: .medium, design: .monospaced))
                        .foregroundStyle(.white.opacity(0.86))
                }
                .padding(.horizontal, 16)
                .frame(height: 36)
                .background(.black.opacity(0.22))
            }
        }
        .overlay(alignment: alignment) {
            notchView
        }
        .overlay(alignment: .bottomLeading) {
            Text(titleBadge)
                .font(.system(size: 10.5, weight: .semibold, design: .rounded))
                .foregroundStyle(.white.opacity(0.90))
                .padding(.horizontal, 10)
                .padding(.vertical, 5)
                .background(.black.opacity(0.55), in: Capsule())
                .padding(12)
        }
        .clipped()

        // Host in a real offscreen NSWindow so NSVisualEffectView, TextField, and SwiftUI layers render cleanly.
        let window = NSWindow(
            contentRect: NSRect(x: -5000, y: -5000, width: renderWidth, height: renderHeight),
            styleMask: [.borderless],
            backing: .buffered,
            defer: false
        )
        window.appearance = NSAppearance(named: .darkAqua)
        window.isOpaque = true
        window.backgroundColor = .black

        let hosting = NSHostingView(rootView: scene)
        hosting.frame = NSRect(origin: .zero, size: canvasSize)
        window.setContentSize(canvasSize)
        window.contentView = hosting
        hosting.layoutSubtreeIfNeeded()
        RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.08))

        let scale: CGFloat = 2.0
        let pixelW = Int(canvasSize.width * scale)
        let pixelH = Int(canvasSize.height * scale)
        guard let bitmap = NSBitmapImageRep(
            bitmapDataPlanes: nil,
            pixelsWide: pixelW,
            pixelsHigh: pixelH,
            bitsPerSample: 8,
            samplesPerPixel: 4,
            hasAlpha: true,
            isPlanar: false,
            colorSpaceName: .deviceRGB,
            bytesPerRow: 0,
            bitsPerPixel: 0
        ) else { return }
        bitmap.size = canvasSize
        hosting.cacheDisplay(in: hosting.bounds, to: bitmap)

        guard let pngData = bitmap.representation(using: .png, properties: [:]) else { return }
        try? pngData.write(to: dirURL.appendingPathComponent(name))
        window.orderOut(nil)
    }
}
