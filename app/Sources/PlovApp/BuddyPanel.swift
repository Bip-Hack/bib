import AppKit
import os
import PlovCore
import QuartzCore
import SwiftUI
import WebKit

/// Non-activating floating borderless panel inspired by Clicky's `KeyablePanel` (MIT).
/// Allows interactive controls inside the hosted `buddy-ui` WebView to receive focus when clicked,
/// without activating the entire app or obscuring active work.
@MainActor
final class KeyableBuddyPanel: NSPanel {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }
}

/// Manages the floating transparent `BuddyPanel` hosting `http://127.0.0.1:5173/?mode=overlay`.
@MainActor
final class BuddyPanelController {
    private let state: PlovAppState
    private let panel: KeyableBuddyPanel
    private let webViewBridge: BuddyWebViewBridge

    private let panelSize = NSSize(width: 380, height: 420)

    init(
        state: PlovAppState,
        webViewBridge: BuddyWebViewBridge? = nil,
        onToggleVoiceOutput: @escaping @MainActor () -> Void,
        onToggleSpicyMode: @escaping @MainActor () -> Void = {},
        onToggleCompareMode: @escaping @MainActor () -> Void = {},
        onTalkMicTapped: @escaping @MainActor () -> Void,
        onToggleDemo: @escaping @MainActor () -> Void,
        onAdvanceTeachStep: @escaping @MainActor () -> Void,
        onClearAnnotations: @escaping @MainActor () -> Void,
        onOpenFullHUD: @escaping @MainActor () -> Void
    ) {
        self.state = state
        self.webViewBridge = webViewBridge ?? BuddyWebViewBridge(url: state.buddyOverlayURL)

        let initialFrame = Self.defaultFrame(size: panelSize)
        self.panel = KeyableBuddyPanel(
            contentRect: initialFrame,
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )

        panel.level = .floating
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = false
        panel.isMovableByWindowBackground = true
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        panel.hidesOnDeactivate = false
        panel.isReleasedWhenClosed = false

        let rootView = BuddyPanelRootView(
            state: state,
            bridge: self.webViewBridge,
            onToggleVoiceOutput: onToggleVoiceOutput,
            onToggleSpicyMode: onToggleSpicyMode,
            onToggleCompareMode: onToggleCompareMode,
            onTalkMicTapped: onTalkMicTapped,
            onToggleDemo: onToggleDemo,
            onAdvanceTeachStep: onAdvanceTeachStep,
            onClearAnnotations: onClearAnnotations,
            onOpenFullHUD: onOpenFullHUD
        )
        let hostingView = NSHostingView(rootView: rootView)
        hostingView.frame = CGRect(origin: .zero, size: panelSize)
        hostingView.autoresizingMask = [.width, .height]
        panel.contentView = hostingView
    }

    func show() {
        state.isBuddyVisible = true
        panel.alphaValue = 0
        panel.orderFrontRegardless()
        let duration: TimeInterval = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion ? 0.14 : 0.24
        NSAnimationContext.runAnimationGroup { context in
            context.duration = duration
            context.timingFunction = CAMediaTimingFunction(controlPoints: 0.23, 1.0, 0.32, 1.0)
            panel.animator().alphaValue = 1
        }
    }

    func hide() {
        state.isBuddyVisible = false
        panel.orderOut(nil)
    }

    func toggle() {
        if panel.isVisible {
            hide()
        } else {
            show()
        }
    }

    func reloadWebView() {
        webViewBridge.reload()
    }

    /// Mirrors local demo preview events into `buddy-ui`'s `window.plovOverlay.pushEvent` hook
    /// so the embedded `bot-avatars` character animates in lockstep with the native BorderBeam.
    func pushDemoEventToWebView(
        state: BuddyActivityState,
        beam: BeamMode,
        action: String?,
        speech: String?,
        latencyMs: Int?,
        model: String?,
        isDemo: Bool = true
    ) {
        webViewBridge.pushOverlayEvent(
            state: state,
            beam: beam,
            action: action,
            speech: speech,
            latencyMs: latencyMs,
            model: model,
            isDemo: isDemo
        )
    }

    func resetPosition() {
        panel.setFrame(Self.defaultFrame(size: panelSize), display: true, animate: true)
    }

    func stop() {
        webViewBridge.stopRetryLoop()
        panel.orderOut(nil)
        panel.close()
    }

    private static func defaultFrame(size: NSSize) -> NSRect {
        let visibleFrame = NSScreen.main?.visibleFrame
            ?? NSScreen.screens.first?.visibleFrame
            ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
        let margin: CGFloat = 24
        return NSRect(
            x: visibleFrame.maxX - size.width - margin,
            y: visibleFrame.minY + margin,
            width: size.width,
            height: size.height
        )
    }
}

/// Bridges `WKWebView` load state into SwiftUI and retries local dev server loads automatically.
@MainActor
@Observable
final class BuddyWebViewBridge: NSObject, WKNavigationDelegate {
    enum LoadState: Equatable {
        case loading
        case ready
        case unavailable(String)
    }

    let url: URL
    var loadState: LoadState = .loading
    weak var webView: WKWebView?

    private var ownedWebView: WKWebView?
    private var retryTask: Task<Void, Never>?
    private let logger = Logger(subsystem: "dev.plov.app", category: "BuddyWebView")

    init(url: URL) {
        self.url = url
        super.init()
    }

    /// Returns the single persistent transparent `WKWebView` so expanding/collapsing
    /// the notch or switching between Notch and Floating modes preserves all UI state.
    func ensureWebView() -> WKWebView {
        if let ownedWebView {
            return ownedWebView
        }
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .default()
        let created = WKWebView(frame: .zero, configuration: configuration)
        // Standard AppKit KVC flag to remove opaque white WebView backing.
        created.setValue(false, forKey: "drawsBackground")
        created.underPageBackgroundColor = .clear
        created.allowsMagnification = false
        ownedWebView = created
        attach(created)
        return created
    }

    func attach(_ webView: WKWebView) {
        self.webView = webView
        webView.navigationDelegate = self
        reload()
    }

    func reload() {
        stopRetryLoop()
        loadState = .loading
        let request = URLRequest(
            url: url,
            cachePolicy: .reloadIgnoringLocalCacheData,
            timeoutInterval: 4.0
        )
        webView?.load(request)
    }

    func stopRetryLoop() {
        retryTask?.cancel()
        retryTask = nil
    }

    func pushOverlayEvent(
        state: BuddyActivityState,
        beam: BeamMode,
        action: String?,
        speech: String?,
        latencyMs: Int?,
        model: String?,
        isDemo: Bool = false
    ) {
        guard case .ready = loadState, let webView else { return }
        let wireBeam: String = switch beam {
        case .idle: "idle"
        case .active, .base: "active"
        case .alert: "alert"
        case .done: "done"
        }
        var payload: [String: Any] = [
            "state": state.rawValue,
            "beam": wireBeam
        ]
        if isDemo { payload["demo"] = true }
        if let action { payload["action"] = action }
        if let speech { payload["speech"] = speech }
        if let latencyMs { payload["latency_ms"] = latencyMs }
        if let model { payload["model"] = model }
        guard let data = try? JSONSerialization.data(withJSONObject: payload),
              let json = String(data: data, encoding: .utf8) else { return }
        webView.evaluateJavaScript("window.plovOverlay && window.plovOverlay.pushEvent(\(json));")
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        stopRetryLoop()
        loadState = .ready
        logger.info("Loaded buddy-ui overlay from \(self.url.absoluteString, privacy: .public)")
    }

    func webView(
        _ webView: WKWebView,
        didFailProvisionalNavigation navigation: WKNavigation!,
        withError error: Error
    ) {
        handleLoadFailure(error)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        handleLoadFailure(error)
    }

    private func handleLoadFailure(_ error: Error) {
        let nsError = error as NSError
        if nsError.domain == NSURLErrorDomain && nsError.code == NSURLErrorCancelled {
            return
        }
        loadState = .unavailable(error.localizedDescription)
        scheduleAutoRetry()
    }

    private func scheduleAutoRetry() {
        guard retryTask == nil else { return }
        retryTask = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(3))
                guard !Task.isCancelled, let self else { return }
                if case .ready = self.loadState {
                    return
                }
                let request = URLRequest(
                    url: self.url,
                    cachePolicy: .reloadIgnoringLocalCacheData,
                    timeoutInterval: 3.0
                )
                self.webView?.load(request)
            }
        }
    }
}

/// Transparent `WKWebView` container (`drawsBackground = false`) for `buddy-ui/?mode=overlay`.
/// Re-parents the bridge's single persistent `WKWebView` instance so Notch <-> Floating mode
/// switches and notch collapse/expand cycles preserve WebView state without reloading.
struct TransparentBuddyWebView: NSViewRepresentable {
    let bridge: BuddyWebViewBridge

    func makeNSView(context: Context) -> WebViewHostContainer {
        let container = WebViewHostContainer()
        mountWebView(into: container)
        return container
    }

    func updateNSView(_ nsView: WebViewHostContainer, context: Context) {
        mountWebView(into: nsView)
    }

    static func dismantleNSView(_ nsView: WebViewHostContainer, coordinator: ()) {
        nsView.detachHostedWebView()
    }

    private func mountWebView(into container: WebViewHostContainer) {
        let webView = bridge.ensureWebView()
        container.mount(webView)
    }

    final class WebViewHostContainer: NSView {
        private weak var hostedWebView: WKWebView?

        func mount(_ webView: WKWebView) {
            if webView.superview !== self {
                webView.removeFromSuperview()
                webView.frame = bounds
                webView.autoresizingMask = [.width, .height]
                addSubview(webView)
            }
            hostedWebView = webView
        }

        func detachHostedWebView() {
            if let hostedWebView, hostedWebView.superview === self {
                hostedWebView.removeFromSuperview()
            }
            hostedWebView = nil
        }

        override func layout() {
            super.layout()
            if let hostedWebView, hostedWebView.superview === self {
                hostedWebView.frame = bounds
            }
        }
    }
}

/// Translucent AppKit drag handle so dragging the floating panel always works reliably,
/// even while `WKWebView` owns pointer events inside the buddy viewport.
private struct WindowDragHandle: NSViewRepresentable {
    func makeNSView(context: Context) -> DragHandleNSView {
        DragHandleNSView()
    }

    func updateNSView(_ nsView: DragHandleNSView, context: Context) {}

    final class DragHandleNSView: NSView {
        override var mouseDownCanMoveWindow: Bool { true }

        override func mouseDown(with event: NSEvent) {
            window?.performDrag(with: event)
        }
    }
}

struct VisualEffectBlurView: NSViewRepresentable {
    let material: NSVisualEffectView.Material

    func makeNSView(context: Context) -> NSVisualEffectView {
        let view = NSVisualEffectView()
        view.material = material
        view.blendingMode = .behindWindow
        view.state = .active
        return view
    }

    func updateNSView(_ nsView: NSVisualEffectView, context: Context) {
        nsView.material = material
    }
}

/// Shared Buddy content surface (transparent `WKWebView` + native Apple Glass fallback card)
/// hosted by the floating `BuddyPanel` (`PLOV_DOCK_MODE=floating`).
struct BuddyContentSurfaceView: View {
    let state: PlovAppState
    let bridge: BuddyWebViewBridge
    let onToggleVoiceOutput: @MainActor () -> Void
    let onTalkMicTapped: @MainActor () -> Void
    let onToggleDemo: @MainActor () -> Void
    let onOpenFullHUD: @MainActor () -> Void

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var fallbackRevealed = false

    var body: some View {
        ZStack(alignment: .top) {
            // Keep WKWebView mounted behind the fallback so auto-retry flips seamlessly to live UI.
            TransparentBuddyWebView(bridge: bridge)
                .opacity(isWebReady ? 1 : 0.001)
                .allowsHitTesting(isWebReady)

            if !isWebReady {
                nativeFallbackCard
                    .opacity(fallbackRevealed || reduceMotion ? 1 : 0)
                    .scaleEffect(fallbackRevealed || reduceMotion ? 1 : 0.955, anchor: .top)
                    .blur(radius: fallbackRevealed || reduceMotion ? 0 : 6)
                    .onAppear {
                        if reduceMotion {
                            fallbackRevealed = true
                        } else {
                            withAnimation(PlovMotion.glassSettle) {
                                fallbackRevealed = true
                            }
                        }
                    }
                    .onDisappear {
                        fallbackRevealed = false
                    }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .overlay(alignment: .bottom) {
            if let issue = state.voicePermissionIssue {
                VoicePermissionBanner(state: state, issue: issue)
                    .padding(10)
                    .transition(
                        reduceMotion
                            ? .opacity
                            : .move(edge: .bottom).combined(with: .opacity)
                    )
            }
        }
        .animation(reduceMotion ? PlovMotion.reducedFade : PlovMotion.glassSettle, value: isWebReady)
        .animation(reduceMotion ? PlovMotion.reducedFade : PlovMotion.glassSettle, value: state.voicePermissionIssue)
        .environment(\.bipEyeTheme, state.eyeTheme)
    }

    private var isWebReady: Bool {
        if case .ready = bridge.loadState {
            return true
        }
        return false
    }

    private var nativeFallbackCard: some View {
        let palette = BeamPalette.forMode(state.beamMode == .idle ? .active : state.beamMode)
        let posture = PlovGhostPosture.resolve(
            buddyState: state.buddyState,
            beamMode: state.beamMode,
            isVoiceListening: state.isVoiceListening,
            isPaused: state.isPaused,
            action: state.actionLabel,
            hasTarget: state.targetRect != nil,
            hasPendingApproval: state.pendingApproval != nil
        )

        return VStack(spacing: 12) {
            PlovGhostBuddyView(
                size: 76,
                posture: posture,
                tracksGlobalCursor: true,
                animateContinuously: true
            )
            .padding(.top, 2)

            VStack(spacing: 4) {
                Text("BIP")
                    .font(.system(size: 14, weight: .semibold, design: .rounded))
                    .foregroundStyle(.white)

                HStack(spacing: 6) {
                    Circle()
                        .fill(statusDotColor)
                        .frame(width: 7, height: 7)
                    Text(state.connectionState.rawValue)
                        .font(.system(size: 11, weight: .medium, design: .rounded))
                        .foregroundStyle(.white.opacity(0.8))

                    if let latency = state.latencyMs {
                        Text("· \(latency) ms")
                            .font(.system(size: 11, weight: .medium, design: .monospaced))
                            .monospacedDigit()
                            .foregroundStyle(palette.highlight)
                    }
                }
            }

            Text(fallbackHintText)
                .font(.system(size: 11, weight: .regular, design: .rounded))
                .foregroundStyle(.white.opacity(0.68))
                .multilineTextAlignment(.center)
                .lineLimit(3)
                .padding(.horizontal, 8)

            HStack(spacing: 8) {
                Button(action: onTalkMicTapped) {
                    HStack(spacing: 4) {
                        MicGlyph(state: state, fontSize: 10.5)
                        Text(state.isVoiceListening ? "Listening" : "Talk")
                    }
                }
                .buttonStyle(
                    CompactGlassButtonStyle(
                        tint: state.isVoiceListening
                            ? Color(red: 0.14, green: 0.72, blue: 1.0)
                            : Color(red: 0.31, green: 0.56, blue: 1.0)
                    )
                )
                .help(state.isVoiceListening ? "Stop listening and send to BIP" : "Talk to BIP (or hold ⌥Space)")

                Button(action: onToggleVoiceOutput) {
                    HStack(spacing: 4) {
                        Image(systemName: state.isVoiceEnabled ? "speaker.wave.2.fill" : "speaker.slash.fill")
                            .font(.system(size: 10.5, weight: .bold))
                        Text(state.voiceStatusPillText)
                    }
                }
                .buttonStyle(
                    CompactGlassButtonStyle(
                        tint: state.isVoiceEnabled
                            ? Color(red: 0.19, green: 0.82, blue: 0.35)
                            : Color(red: 1.0, green: 0.35, blue: 0.32)
                    )
                )
                .help(state.isVoiceEnabled ? "Mute BIP Voice Output (⌥⌘V)" : "Unmute BIP Voice Output (⌥⌘V)")
            }

            HStack(spacing: 8) {
                Button("Retry UI") {
                    bridge.reload()
                }
                .buttonStyle(CompactGlassButtonStyle(tint: palette.primary))

                Button(state.beamMode.isVisible ? "Next Beam" : "Demo Beam") {
                    onToggleDemo()
                }
                .buttonStyle(CompactGlassButtonStyle(tint: palette.secondary))
            }
        }
        .padding(16)
        .frame(maxWidth: .infinity)
        .background(
            ZStack {
                VisualEffectBlurView(material: .hudWindow)
                PlovGlass.obsidianTint.opacity(0.42)
            }
        )
        .clipShape(RoundedRectangle(cornerRadius: 24, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 24, style: .continuous)
                .strokeBorder(PlovGlass.specularStroke(accent: palette.secondary), lineWidth: 1)
        )
        .shadow(color: .black.opacity(0.42), radius: 22, y: 10)
    }

    private var statusDotColor: Color {
        switch state.connectionState {
        case .connected: Color(red: 0.19, green: 0.82, blue: 0.35)
        case .connecting: Color(red: 1.0, green: 0.62, blue: 0.04)
        case .disconnected: Color(red: 1.0, green: 0.45, blue: 0.40)
        }
    }

    private var fallbackHintText: String {
        switch bridge.loadState {
        case .loading:
            return "Connecting to buddy-ui at \(bridge.url.host() ?? "127.0.0.1"):\(bridge.url.port ?? 5173)..."
        case .unavailable:
            return "Waiting for buddy-ui on :5173 (auto-retrying every 3s)."
        case .ready:
            return ""
        }
    }
}

/// Root SwiftUI view inside `KeyableBuddyPanel`:
/// hosts the shared `BuddyContentSurfaceView` when in floating window mode.
private struct BuddyPanelRootView: View {
    let state: PlovAppState
    let bridge: BuddyWebViewBridge
    let onToggleVoiceOutput: @MainActor () -> Void
    let onToggleSpicyMode: @MainActor () -> Void
    let onToggleCompareMode: @MainActor () -> Void
    let onTalkMicTapped: @MainActor () -> Void
    let onToggleDemo: @MainActor () -> Void
    let onAdvanceTeachStep: @MainActor () -> Void
    let onClearAnnotations: @MainActor () -> Void
    let onOpenFullHUD: @MainActor () -> Void

    @State private var isHovering = false

    var body: some View {
        ZStack(alignment: .top) {
            if state.dockMode == .floating {
                BuddyContentSurfaceView(
                    state: state,
                    bridge: bridge,
                    onToggleVoiceOutput: onToggleVoiceOutput,
                    onTalkMicTapped: onTalkMicTapped,
                    onToggleDemo: onToggleDemo,
                    onOpenFullHUD: onOpenFullHUD
                )
                .padding(.top, isWebReady ? 0 : 26)
                .padding(.horizontal, isWebReady ? 0 : 10)
                .padding(.bottom, isWebReady ? 0 : 10)
            }

            topDragBar
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color.clear)
        .onHover { hovering in
            withAnimation(.easeOut(duration: 0.16)) {
                isHovering = hovering
            }
        }
    }

    private var isWebReady: Bool {
        if case .ready = bridge.loadState {
            return true
        }
        return false
    }

    private var topDragBar: some View {
        ZStack {
            WindowDragHandle()
                .frame(height: 24)

            HStack(spacing: 6) {
                Capsule()
                    .fill(.white.opacity(isHovering || !isWebReady ? 0.42 : 0.14))
                    .frame(width: 34, height: 4)

                Spacer()

                Button(action: onToggleCompareMode) {
                    HStack(spacing: 3.5) {
                        Image(systemName: "arrow.left.arrow.right")
                            .font(.system(size: 8.5, weight: .bold))
                        Text(state.isCompareModeEnabled ? "A/B ON" : "A/B")
                            .font(.system(size: 9.5, weight: .bold, design: .rounded))
                    }
                    .foregroundStyle(
                        state.isCompareModeEnabled
                            ? Color(red: 0.77, green: 0.96, blue: 1.0)
                            : Color(white: 0.80)
                    )
                    .padding(.horizontal, 6.5)
                    .padding(.vertical, 3)
                    .background(
                        Capsule(style: .continuous)
                            .fill(
                                state.isCompareModeEnabled
                                    ? Color(red: 0.12, green: 0.48, blue: 0.66).opacity(0.84)
                                    : Color.black.opacity(0.50)
                            )
                            .overlay(
                                Capsule(style: .continuous)
                                    .strokeBorder(
                                        state.isCompareModeEnabled
                                            ? Color(red: 0.22, green: 0.85, blue: 0.96).opacity(0.75)
                                            : Color.white.opacity(0.18),
                                        lineWidth: 0.8
                                    )
                            )
                    )
                }
                .buttonStyle(.plain)
                .help("Toggle Base vs BIP Compare Mode (⌥⌘C)")

                Button(action: onToggleSpicyMode) {
                    HStack(spacing: 3.5) {
                        Image(systemName: state.isSpicyMode ? "flame.fill" : "shield.fill")
                            .font(.system(size: 9.0, weight: .bold))
                        Text(state.spicyStatusPillText)
                            .font(.system(size: 9.5, weight: .bold, design: .rounded))
                    }
                    .foregroundStyle(
                        state.isSpicyMode
                            ? Color(red: 1.0, green: 0.86, blue: 0.72)
                            : Color(red: 0.80, green: 0.93, blue: 1.0)
                    )
                    .padding(.horizontal, 7)
                    .padding(.vertical, 3)
                    .background(
                        Capsule(style: .continuous)
                            .fill(
                                state.isSpicyMode
                                    ? Color(red: 0.72, green: 0.28, blue: 0.08).opacity(0.76)
                                    : Color(red: 0.14, green: 0.42, blue: 0.62).opacity(0.76)
                            )
                            .overlay(
                                Capsule(style: .continuous)
                                    .strokeBorder(
                                        state.isSpicyMode
                                            ? Color(red: 1.0, green: 0.56, blue: 0.28).opacity(0.65)
                                            : Color(red: 0.42, green: 0.82, blue: 1.0).opacity(0.6),
                                        lineWidth: 0.8
                                    )
                            )
                    )
                }
                .buttonStyle(.plain)
                .help(
                    state.isSpicyMode
                        ? "BIP Spicy mode ON — click for Jury-Safe Clean mode (⌥⌘S)"
                        : "BIP Clean mode (Jury-Safe) — click for Spicy mode (⌥⌘S)"
                )

                Button(action: onTalkMicTapped) {
                    HStack(spacing: 4) {
                        MicGlyph(
                            state: state,
                            fontSize: 9.5,
                            color: state.isVoiceListening ? .white : Color(red: 0.78, green: 0.92, blue: 1.0)
                        )
                        Text(state.isVoiceListening ? "Listening" : "Talk")
                            .font(.system(size: 9.5, weight: .bold, design: .rounded))
                    }
                    .foregroundStyle(
                        state.isVoiceListening
                            ? Color.white
                            : Color(red: 0.78, green: 0.92, blue: 1.0)
                    )
                    .padding(.horizontal, 7)
                    .padding(.vertical, 3)
                    .background(
                        Capsule(style: .continuous)
                            .fill(
                                state.isVoiceListening
                                    ? Color(red: 0.08, green: 0.56, blue: 0.94).opacity(0.92)
                                    : Color(red: 0.16, green: 0.34, blue: 0.62).opacity(0.76)
                            )
                            .overlay(
                                Capsule(style: .continuous)
                                    .strokeBorder(
                                        state.isVoiceListening
                                            ? Color(red: 0.54, green: 0.90, blue: 1.0).opacity(0.95)
                                            : Color(red: 0.45, green: 0.75, blue: 1.0).opacity(0.55),
                                        lineWidth: 0.8
                                    )
                            )
                    )
                    .shadow(
                        color: state.isVoiceListening
                            ? Color(red: 0.14, green: 0.72, blue: 1.0).opacity(0.7)
                            : .clear,
                        radius: 6
                    )
                }
                .buttonStyle(.plain)
                .help(
                    state.isVoiceListening
                        ? "Stop listening & send to BIP (or release ⌥Space)"
                        : "Talk to BIP (Click Mic or Hold ⌥Space)"
                )

                Button(action: onToggleVoiceOutput) {
                    HStack(spacing: 4) {
                        Image(systemName: state.isVoiceEnabled ? "speaker.wave.2.fill" : "speaker.slash.fill")
                            .font(.system(size: 9.5, weight: .bold))
                        Text(state.isVoiceEnabled ? (state.isVoiceSpeaking ? "Speaking" : "ON") : "OFF")
                            .font(.system(size: 9.5, weight: .bold, design: .rounded))
                    }
                    .foregroundStyle(
                        state.isVoiceEnabled
                            ? Color(red: 0.82, green: 1.0, blue: 0.87)
                            : Color(red: 1.0, green: 0.68, blue: 0.66)
                    )
                    .padding(.horizontal, 7)
                    .padding(.vertical, 3)
                    .background(
                        Capsule(style: .continuous)
                            .fill(
                                state.isVoiceEnabled
                                    ? Color(red: 0.12, green: 0.56, blue: 0.28).opacity(state.isVoiceSpeaking ? 0.92 : 0.72)
                                    : Color(red: 0.55, green: 0.16, blue: 0.16).opacity(0.74)
                            )
                            .overlay(
                                Capsule(style: .continuous)
                                    .strokeBorder(
                                        state.isVoiceEnabled
                                            ? Color(red: 0.45, green: 0.95, blue: 0.62).opacity(state.isVoiceSpeaking ? 0.9 : 0.55)
                                            : Color(red: 1.0, green: 0.45, blue: 0.42).opacity(0.55),
                                        lineWidth: 0.8
                                    )
                            )
                    )
                    .shadow(
                        color: state.isVoiceEnabled && state.isVoiceSpeaking
                            ? Color(red: 0.19, green: 0.82, blue: 0.35).opacity(0.65)
                            : .clear,
                        radius: 6
                    )
                }
                .buttonStyle(.plain)
                .help(
                    state.isVoiceEnabled
                        ? "Voice ON (\(state.voiceProviderShortLabel)) — click to mute (⌥⌘V)"
                        : "Voice OFF — click to unmute (⌥⌘V)"
                )

                if isHovering || !isWebReady || state.hasActiveAnnotations {
                    if let teach = state.teachSession, !teach.isCompleted {
                        Button(action: onAdvanceTeachStep) {
                            Image(systemName: "forward.frame.fill")
                                .font(.system(size: 10, weight: .semibold))
                                .foregroundStyle(Color(red: 0.55, green: 0.88, blue: 1.0))
                                .frame(width: 20, height: 20)
                                .background(.black.opacity(0.65), in: Circle())
                        }
                        .buttonStyle(.plain)
                        .help("Next Teach Step")
                    }

                    if state.hasActiveAnnotations {
                        Button(action: onClearAnnotations) {
                            Image(systemName: "xmark")
                                .font(.system(size: 10, weight: .bold))
                                .foregroundStyle(Color(red: 1.0, green: 0.55, blue: 0.50))
                                .frame(width: 20, height: 20)
                                .background(.black.opacity(0.65), in: Circle())
                        }
                        .buttonStyle(.plain)
                        .help("Clear Overlay Drawings (Esc)")
                    }

                    Button(action: onToggleDemo) {
                        Image(systemName: state.beamMode.isVisible ? "sparkles.rectangle.stack.fill" : "sparkles")
                            .font(.system(size: 10, weight: .semibold))
                            .foregroundStyle(.white.opacity(0.9))
                            .frame(width: 20, height: 20)
                            .background(.black.opacity(0.55), in: Circle())
                    }
                    .buttonStyle(.plain)
                    .help("Cycle Demo BorderBeam Preview (⌥⌘D)")

                    Button(action: onOpenFullHUD) {
                        Image(systemName: "arrow.up.right.square")
                            .font(.system(size: 10, weight: .semibold))
                            .foregroundStyle(.white.opacity(0.9))
                            .frame(width: 20, height: 20)
                            .background(.black.opacity(0.55), in: Circle())
                    }
                    .buttonStyle(.plain)
                    .help("Open Control Room (⌥⌘H)")
                }
            }
            .padding(.horizontal, 14)
        }
        .frame(height: 24)
    }
}

struct CompactGlassButtonStyle: ButtonStyle {
    let tint: Color
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 11.5, weight: .semibold, design: .rounded))
            .foregroundStyle(.white)
            .padding(.horizontal, 12)
            .padding(.vertical, 6.5)
            .background(
                Capsule(style: .continuous)
                    .fill(tint.opacity(configuration.isPressed ? 0.56 : 0.34))
                    .overlay(
                        Capsule(style: .continuous)
                            .strokeBorder(PlovGlass.specularStroke(accent: tint, opacity: 0.9), lineWidth: 0.9)
                    )
            )
            .scaleEffect(configuration.isPressed && !reduceMotion ? 0.97 : 1.0)
            .animation(reduceMotion ? nil : PlovMotion.press, value: configuration.isPressed)
    }
}
