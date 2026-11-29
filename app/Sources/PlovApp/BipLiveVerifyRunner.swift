import AppKit
import AVFoundation
import CoreGraphics
import CoreVideo
import Darwin
import PlovCore
import SwiftUI

/// Live WindowServer verification & 60 fps recording harness, activated only when
/// `BIP_LIVE_VERIFY_DIR` is set in the environment. Drives real AppKit windows
/// (`OverlayWindow` Metal SDF glow, `BibNotchPanel`, `KeyableCommandPanel` `NSVisualEffectView`)
/// composited by macOS WindowServer over Light and Dark desktop scenes, capturing both
/// PNG stills and H.264 MP4 recordings without requiring Screen Recording TCC permission.
/// `BIP_LIVE_VERIFY_MODE` picks `stills`, `videos`, `notch-drag`, `all` (those three),
/// `notch-band` (the top band at hardware-notch height in every presentation), or `compare`
/// (the Base vs BIP pill against every top surface), or `listening` (live meter, "I can't
/// hear you", live transcript, blocked-mic card).
@MainActor
final class BipLiveVerifyRunner {
    enum WallpaperTheme: String, CaseIterable {
        case light
        case dark
    }

    private typealias CGWindowListCreateImageFn = @convention(c) (
        CGRect, UInt32, UInt32, UInt32
    ) -> Unmanaged<CGImage>?

    private static let createImageFn: CGWindowListCreateImageFn? = {
        guard let sym = dlsym(UnsafeMutableRawPointer(bitPattern: -2), "CGWindowListCreateImage") else { return nil }
        return unsafeBitCast(sym, to: CGWindowListCreateImageFn.self)
    }()

    private let state: PlovAppState
    private let notchController: BibNotchController
    private let glassPanelController: BibGlassPanelController
    private let outputDirectory: URL
    private let mode: String
    private var backdropWindow: NSWindow?
    private var pointerWindow: NSWindow?
    private let pointerModel = BipVerifyPointerModel()

    init?(
        state: PlovAppState,
        notchController: BibNotchController,
        glassPanelController: BibGlassPanelController,
        environment: [String: String] = ProcessInfo.processInfo.environment
    ) {
        guard let rawDir = environment["BIP_LIVE_VERIFY_DIR"], !rawDir.isEmpty else {
            return nil
        }
        self.state = state
        self.notchController = notchController
        self.glassPanelController = glassPanelController
        self.outputDirectory = URL(fileURLWithPath: rawDir, isDirectory: true)
        self.mode = environment["BIP_LIVE_VERIFY_MODE"] ?? "all"
    }

    func start() {
        state.persistsPreferences = false
        try? FileManager.default.createDirectory(at: outputDirectory, withIntermediateDirectories: true)
        Task { @MainActor in
            try? await Task.sleep(for: .milliseconds(500))
            if mode == "stills" || mode == "all" {
                await runStillsSuite()
            }
            if mode == "videos" || mode == "all" {
                await runVideosSuite()
            }
            if mode == "notch-drag" || mode == "all" {
                await runNotchDragSuite()
            }
            if mode == "notch-band" {
                await runNotchBandSuite()
            }
            if mode == "drawing-live" {
                await runLiveDrawingClip()
            }
            if mode == "compare" {
                await runCompareSuite()
            }
            if mode == "listening" {
                await runListeningSuite()
            }
            pointerWindow?.orderOut(nil)
            backdropWindow?.orderOut(nil)
            NSApplication.shared.terminate(nil)
        }
    }

    private func installBackdrop(theme: WallpaperTheme, showsHardwareCutout: Bool = false) {
        guard let screen = NSScreen.main ?? NSScreen.screens.first else { return }
        if backdropWindow == nil {
            let win = NSWindow(
                contentRect: screen.frame,
                styleMask: .borderless,
                backing: .buffered,
                defer: false
            )
            win.level = .normal
            win.isOpaque = true
            win.ignoresMouseEvents = true
            win.hasShadow = false
            win.collectionBehavior = [.canJoinAllSpaces, .stationary, .ignoresCycle]
            win.isReleasedWhenClosed = false
            backdropWindow = win
        }
        guard let backdropWindow else { return }
        let hosting = NSHostingView(
            rootView: BipVerifyDesktopBackdrop(
                size: screen.frame.size,
                theme: theme,
                showsHardwareCutout: showsHardwareCutout
            )
        )
        hosting.frame = CGRect(origin: .zero, size: screen.frame.size)
        backdropWindow.contentView = hosting
        backdropWindow.setFrame(screen.frame, display: true)
        backdropWindow.orderFrontRegardless()
    }

    private func ensurePointerOverlay(screen: NSScreen) {
        if pointerWindow == nil {
            let win = NSPanel(
                contentRect: screen.frame,
                styleMask: [.borderless, .nonactivatingPanel],
                backing: .buffered,
                defer: false
            )
            win.level = NSWindow.Level(rawValue: NSWindow.Level.mainMenu.rawValue + 6)
            win.isOpaque = false
            win.backgroundColor = .clear
            win.ignoresMouseEvents = true
            win.hasShadow = false
            win.collectionBehavior = [.canJoinAllSpaces, .stationary, .fullScreenAuxiliary, .ignoresCycle]
            win.isReleasedWhenClosed = false
            let hosting = NSHostingView(rootView: BipVerifyPointerOverlay(model: pointerModel, screenFrame: screen.frame))
            hosting.frame = CGRect(origin: .zero, size: screen.frame.size)
            win.contentView = hosting
            pointerWindow = win
        }
        pointerWindow?.setFrame(screen.frame, display: true)
        pointerWindow?.orderFrontRegardless()
    }

    private func resetScene(simulateNotch: Bool = true, edge: NotchEdge = .top) {
        glassPanelController.dismiss()
        state.clearBeam()
        state.isVoiceListening = false
        state.isVoiceSpeaking = false
        state.isCommandSubmitting = false
        state.isNotchAnswerVisible = false
        state.safetyHold = nil
        state.pendingApproval = nil
        state.panelSession.reset()
        state.simulateNotch = simulateNotch
        state.dockMode = .notch
        state.isBuddyVisible = true
        state.isScreenEdgeGlowEnabled = true
        notchController.move(to: edge)
        notchController.refreshPlacement()
        notchController.refreshBackdropSample()
        state.syncNotchActivity()
    }

    private func runLiveDrawingClip() async {
        guard let screen = NSScreen.main ?? NSScreen.screens.first else { return }
        notchController.suspendsPointerTracking = true
        defer { notchController.suspendsPointerTracking = false }

        let env = ProcessInfo.processInfo.environment
        let prompt = env["BIP_LIVE_DRAW_PROMPT"] ?? "Explain OAuth 2.0 with a diagram"
        let clipName = env["BIP_LIVE_DRAW_CLIP_NAME"] ?? "drawing-live"
        let maxDuration = Double(env["BIP_LIVE_DRAW_MAX_SEC"] ?? "18.0") ?? 18.0

        installBackdrop(theme: .dark, showsHardwareCutout: true)
        resetScene(simulateNotch: true, edge: .top)
        for _ in 0..<25 {
            if state.connectionState == .connected { break }
            try? await Task.sleep(for: .milliseconds(150))
        }
        if let anchor = notchController.panelAnchor {
            glassPanelController.presentChatPanel(anchoredTo: anchor.frame, edge: anchor.edge)
        }
        try? await Task.sleep(for: .milliseconds(250))

        let fullBounds = CGRect(x: 0, y: 0, width: screen.frame.width, height: screen.frame.height)
        let url = outputDirectory.appendingPathComponent("\(clipName).mp4")
        try? FileManager.default.removeItem(at: url)
        let width = Int(fullBounds.width)
        let height = Int(fullBounds.height)
        guard let writer = try? AVAssetWriter(outputURL: url, fileType: .mp4) else { return }

        let settings: [String: Any] = [
            AVVideoCodecKey: AVVideoCodecType.h264,
            AVVideoWidthKey: width,
            AVVideoHeightKey: height,
            AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: 6_000_000]
        ]
        let input = AVAssetWriterInput(mediaType: .video, outputSettings: settings)
        input.expectsMediaDataInRealTime = false
        let attrs: [String: Any] = [
            kCVPixelBufferPixelFormatTypeKey as String: Int(kCVPixelFormatType_32BGRA),
            kCVPixelBufferWidthKey as String: width,
            kCVPixelBufferHeightKey as String: height
        ]
        let adaptor = AVAssetWriterInputPixelBufferAdaptor(
            assetWriterInput: input,
            sourcePixelBufferAttributes: attrs
        )
        guard writer.canAdd(input) else { return }
        writer.add(input)
        writer.startWriting()
        writer.startSession(atSourceTime: .zero)

        let fps: Int32 = 24
        let frameStep = 1.0 / Double(fps)
        let maxFrames = Int((maxDuration * Double(fps)).rounded())
        let startUptime = ProcessInfo.processInfo.systemUptime
        var submitted = false
        var completedAtUptime: TimeInterval?

        for frameIndex in 0..<maxFrames {
            let targetElapsed = Double(frameIndex) * frameStep
            let nowElapsed = ProcessInfo.processInfo.systemUptime - startUptime
            if targetElapsed > nowElapsed {
                try? await Task.sleep(for: .seconds(targetElapsed - nowElapsed))
            }
            let liveElapsed = ProcessInfo.processInfo.systemUptime - startUptime
            if !submitted && liveElapsed >= 0.25 {
                submitted = true
                glassPanelController.ask(prompt)
            }
            if submitted && completedAtUptime == nil && state.drawingOverlay.activeDrawing != nil {
                completedAtUptime = ProcessInfo.processInfo.systemUptime
            }
            if input.isReadyForMoreMediaData,
               let cgImage = Self.captureScreenCGImage(bounds: fullBounds),
               let pb = Self.makePixelBuffer(from: cgImage, width: width, height: height, pool: adaptor.pixelBufferPool) {
                let pts = CMTime(value: CMTimeValue(frameIndex), timescale: fps)
                adaptor.append(pb, withPresentationTime: pts)
            }
            if let doneTime = completedAtUptime, ProcessInfo.processInfo.systemUptime - doneTime >= 1.5 {
                break
            }
        }

        input.markAsFinished()
        await writer.finishWriting()
        captureStills(prefix: clipName)
    }

    // MARK: - Stills Suite (Light & Dark Wallpapers + Notch / Non-Notch / Side Dock / Freeze)

    private func runStillsSuite() async {
        notchController.suspendsPointerTracking = true
        defer { notchController.suspendsPointerTracking = false }

        for theme in WallpaperTheme.allCases {
            installBackdrop(theme: theme)
            try? await Task.sleep(for: .milliseconds(300))

            // 1. Listening: multicolor screen-edge glow bloomed out from notch + breathing
            resetScene(simulateNotch: true, edge: .top)
            state.isVoiceListening = true
            state.voiceInputLevel.update(rms: 0.09)
            BibAudioLevelMeter.shared.push(rms: 0.10)
            state.syncNotchActivity()
            try? await Task.sleep(for: .milliseconds(620))
            captureStills(prefix: "\(theme.rawValue)-01-listening")

            // 2. Thinking: multicolor screen-edge glow flowing continuously
            state.isVoiceListening = false
            state.buddyState = .working
            state.isCommandSubmitting = true
            state.syncNotchActivity()
            try? await Task.sleep(for: .milliseconds(520))
            captureStills(prefix: "\(theme.rawValue)-02-thinking")

            // 3. Short answer growing out of the notch (black notch -> translucent glass + iridescent rim)
            resetScene(simulateNotch: true, edge: .top)
            notchController.refreshBackdropSample()
            state.latencyMs = 248
            state.modelName = "BIP-Qwen3.5-2B-Distil"
            state.panelSession.setUserText("Hey BIP, what's up?", live: false)
            state.panelSession.setBibText(
                "Not much! Hanging out in your notch with zero bytes sent to the cloud. What are we building?",
                revealInstantly: true
            )
            state.panelSession.finishBibTurn()
            state.isNotchAnswerVisible = true
            state.isVoiceSpeaking = true
            state.syncNotchActivity()
            try? await Task.sleep(for: .milliseconds(550))
            captureStills(prefix: "\(theme.rawValue)-03-notch-short-answer")

            // 4. Long answer in attached glass panel (black notch -> frosted glass + Loaf avatar + iridescent rim + prism waveform)
            resetScene(simulateNotch: true, edge: .top)
            notchController.refreshBackdropSample()
            state.latencyMs = 312
            state.modelName = "BIP-Qwen3.5-2B-Distil"
            state.panelSession.setUserText("What does this build error mean?", live: false)
            state.panelSession.setBibText(
                """
                Your build failed because the signing team is missing for the macOS app target.

                Open Signing & Capabilities in Xcode, choose your Personal Team, and press Cmd+B to rebuild locally.
                """,
                revealInstantly: true
            )
            state.panelSession.finishBibTurn()
            if let anchor = notchController.panelAnchor {
                glassPanelController.presentChatPanel(anchoredTo: anchor.frame, edge: anchor.edge)
            }
            state.isVoiceSpeaking = true
            BibAudioLevelMeter.shared.push(rms: 0.08)
            state.syncNotchActivity()
            try? await Task.sleep(for: .milliseconds(650))
            captureStills(prefix: "\(theme.rawValue)-04-attached-glass-panel")

            // 5. Red safety freeze (crimson perimeter lock + crimson hold panel)
            resetScene(simulateNotch: true, edge: .top)
            notchController.refreshBackdropSample()
            state.beamMode = .alert
            state.pendingApproval = PendingApproval(
                actionId: "demo-danger",
                action: "click",
                targetLabel: "Send 2,400 EUR",
                appName: "Banking",
                speech: "This transfers money. Confirm with your verification code first.",
                risk: "high_2fa",
                requiresConfirmation: true
            )
            state.panelSession.setUserText("Pay the Studio North invoice", live: false)
            state.panelSession.setBibText(
                "Hold on — this moves 2,400 EUR. Confirm before BIP touches anything.",
                revealInstantly: true
            )
            state.panelSession.finishBibTurn()
            if let anchor = notchController.panelAnchor {
                glassPanelController.presentChatPanel(anchoredTo: anchor.frame, edge: anchor.edge)
            }
            state.syncNotchActivity()
            try? await Task.sleep(for: .milliseconds(550))
            captureStills(prefix: "\(theme.rawValue)-05-safety-freeze")
        }

        // 6. Non-notch Mac & Left side-edge dock verification
        installBackdrop(theme: .light)
        resetScene(simulateNotch: false, edge: .top)
        try? await Task.sleep(for: .milliseconds(380))
        notchController.refreshBackdropSample()
        state.latencyMs = 219
        state.modelName = "BIP-Qwen3.5-2B-Distil"
        state.panelSession.setUserText("Where am I?", live: false)
        state.panelSession.setBibText(
            "Running on a non-notch display — anchored cleanly at the top menu bar edge.",
            revealInstantly: true
        )
        state.panelSession.finishBibTurn()
        withAnimation(BipMotion.morph) {
            state.isNotchAnswerVisible = true
        }
        state.syncNotchActivity()
        try? await Task.sleep(for: .milliseconds(850))
        captureStills(prefix: "non-notch-06-top-answer")

        resetScene(simulateNotch: false, edge: .left)
        notchController.refreshBackdropSample()
        state.isVoiceListening = true
        state.voiceInputLevel.update(rms: 0.09)
        BibAudioLevelMeter.shared.push(rms: 0.09)
        if let anchor = notchController.panelAnchor {
            glassPanelController.presentChatPanel(anchoredTo: anchor.frame, edge: anchor.edge)
        }
        state.panelSession.setUserText("Summarize the left-docked layout", live: true)
        state.syncNotchActivity()
        try? await Task.sleep(for: .milliseconds(620))
        captureStills(prefix: "side-dock-07-left-edge")
    }

    // MARK: - Notch Top Band Suite (solid black at hardware-notch height, glass only below)

    /// Every presentation that touches the top bezel, over light and dark desktops with a
    /// physical camera housing drawn behind the panel, so a still proves the band at
    /// menu-bar height reads as one piece of black with the hardware notch.
    private func runNotchBandSuite() async {
        notchController.suspendsPointerTracking = true
        defer { notchController.suspendsPointerTracking = false }

        for theme in WallpaperTheme.allCases {
            for simulateNotch in [true, false] {
                installBackdrop(theme: theme, showsHardwareCutout: simulateNotch)
                let placement = simulateNotch ? "notch" : "top"
                let prefix = "band-\(theme.rawValue)-\(placement)"

                resetScene(simulateNotch: simulateNotch, edge: .top)
                notchController.collapse()
                state.syncNotchActivity()
                try? await Task.sleep(for: .milliseconds(700))
                captureNotchCrop(name: "\(prefix)-1-folded")

                state.handleNotchEvent(.hoverEntered)
                state.syncNotchActivity()
                try? await Task.sleep(for: .milliseconds(700))
                captureNotchCrop(name: "\(prefix)-2-peek")
                state.handleNotchEvent(.hoverExited)

                state.isVoiceListening = true
                state.voiceInputLevel.update(rms: 0.06)
                BibAudioLevelMeter.shared.push(rms: 0.06)
                state.syncNotchActivity()
                try? await Task.sleep(for: .milliseconds(700))
                captureNotchCrop(name: "\(prefix)-3-listening")

                resetScene(simulateNotch: simulateNotch, edge: .top)
                state.handleNotchEvent(.expand)
                state.syncNotchActivity()
                try? await Task.sleep(for: .milliseconds(800))
                captureNotchCrop(name: "\(prefix)-4-open")

                resetScene(simulateNotch: simulateNotch, edge: .top)
                notchController.refreshBackdropSample()
                state.panelSession.setUserText("What's on my calendar?", live: false)
                state.panelSession.setBibText("Two meetings after lunch, then you're free.", revealInstantly: true)
                state.panelSession.finishBibTurn()
                state.isNotchAnswerVisible = true
                state.syncNotchActivity()
                try? await Task.sleep(for: .milliseconds(800))
                captureNotchCrop(name: "\(prefix)-5-answer")
            }
        }
        resetScene(simulateNotch: false, edge: .top)
    }

    // MARK: - Listening Feedback Suite

    /// What BIP shows while it listens: the live meter, the "I can't hear you" hint after a
    /// quiet open mic, a live transcript, and the blocked-mic card with its Allow button.
    private func runListeningSuite() async {
        notchController.suspendsPointerTracking = true
        defer { notchController.suspendsPointerTracking = false }
        for theme in WallpaperTheme.allCases {
            installBackdrop(theme: theme, showsHardwareCutout: true)

            resetScene(simulateNotch: true, edge: .top)
            state.isVoiceListening = true
            state.isVoiceInputSilent = false
            state.voiceInputLevel.update(rms: 0.05)
            BibAudioLevelMeter.shared.push(rms: 0.05)
            state.panelSession.setUserText("", live: true)
            if let anchor = notchController.panelAnchor {
                glassPanelController.presentChatPanel(anchoredTo: anchor.frame, edge: anchor.edge)
            }
            state.syncNotchActivity()
            try? await Task.sleep(for: .milliseconds(700))
            captureStills(prefix: "listen-\(theme.rawValue)-1-listening")

            state.voiceInputLevel.update(rms: 0.0001)
            state.voiceInputDeviceName = "MacBook Pro Microphone"
            state.isVoiceInputSilent = true
            try? await Task.sleep(for: .milliseconds(600))
            captureStills(prefix: "listen-\(theme.rawValue)-2-cant-hear")

            state.isVoiceInputSilent = false
            state.voiceInputLevel.update(rms: 0.06)
            state.liveTranscript = "Open Safari and find flights to"
            state.panelSession.setUserText(state.liveTranscript, live: true)
            try? await Task.sleep(for: .milliseconds(600))
            captureStills(prefix: "listen-\(theme.rawValue)-3-transcript")

            resetScene(simulateNotch: true, edge: .top)
            state.voicePermissionIssue = .microphone
            state.syncNotchActivity()
            try? await Task.sleep(for: .milliseconds(800))
            captureStills(prefix: "listen-\(theme.rawValue)-4-mic-blocked")
            state.voicePermissionIssue = .accessibility
            try? await Task.sleep(for: .milliseconds(500))
            captureStills(prefix: "listen-\(theme.rawValue)-5-accessibility-blocked")
            state.voicePermissionIssue = nil
        }
        resetScene(simulateNotch: false, edge: .top)
    }

    // MARK: - Base vs BIP Compare Pill Suite

    /// The compare score with a real round on screen, over the folded notch, an answer grown
    /// out of the notch, and the attached glass panel, so the pill is checked against every
    /// surface it has to stay clear of.
    private func runCompareSuite() async {
        notchController.suspendsPointerTracking = true
        defer { notchController.suspendsPointerTracking = false }
        guard let screen = NSScreen.main ?? NSScreen.screens.first else { return }
        let frame = screen.frame
        let round = CompareResult(
            roundId: "verify",
            prompt: "Export as PNG",
            appName: "Preview",
            base: CompareSideResult(
                side: "base", label: "Base", model: "qwen3.5-2b", action: "click",
                targetLabel: "Cancel",
                targetRect: TargetRect(x: Double(frame.width * 0.30), y: Double(frame.height * 0.55), width: 120, height: 34),
                latencyMs: 342, correct: false
            ),
            bib: CompareSideResult(
                side: "bib", label: "BIP", model: "bip-distil", action: "click",
                targetLabel: "Export PNG",
                targetRect: TargetRect(x: Double(frame.width * 0.58), y: Double(frame.height * 0.55), width: 140, height: 34),
                latencyMs: 184, correct: true
            )
        )
        let board = CompareScoreboard(
            rounds: 3, baseCorrect: 1, baseIncorrect: 2, bibCorrect: 3, bibIncorrect: 0,
            baseAccuracyPct: 33, bibAccuracyPct: 100, baseAvgMs: 351, bibAvgMs: 188, bibWins: 2
        )

        // Default: the engine reports compare on (a `--compare` launch) but Settings > Demo is
        // off, so nothing may show.
        installBackdrop(theme: .light, showsHardwareCutout: true)
        resetScene(simulateNotch: true, edge: .top)
        state.isCompareModeOptedIn = false
        state.applyCompareStatus(enabled: true, trainedAvailable: true, comparison: round, scoreboard: board)
        state.syncNotchActivity()
        try? await Task.sleep(for: .milliseconds(700))
        captureStills(prefix: "compare-light-0-default-off")

        for theme in WallpaperTheme.allCases {
            installBackdrop(theme: theme, showsHardwareCutout: true)

            resetScene(simulateNotch: true, edge: .top)
            state.isCompareModeOptedIn = true
            state.applyCompareStatus(enabled: true, trainedAvailable: true, comparison: round, scoreboard: board)
            state.syncNotchActivity()
            try? await Task.sleep(for: .milliseconds(700))
            captureStills(prefix: "compare-\(theme.rawValue)-1-folded")

            state.panelSession.setUserText("Export this as a PNG", live: false)
            state.panelSession.setBibText("Clicked Export PNG for you.", revealInstantly: true)
            state.panelSession.finishBibTurn()
            state.isNotchAnswerVisible = true
            state.syncNotchActivity()
            try? await Task.sleep(for: .milliseconds(800))
            captureStills(prefix: "compare-\(theme.rawValue)-2-answer")

            resetScene(simulateNotch: true, edge: .top)
            state.applyCompareStatus(enabled: true, trainedAvailable: true, comparison: round, scoreboard: board)
            state.panelSession.setUserText("Why did the base model miss?", live: false)
            state.panelSession.setBibText(
                "It picked Cancel because both buttons sit in the same sheet. BIP was trained on export dialogs, so it went straight for Export PNG.",
                revealInstantly: true
            )
            state.panelSession.finishBibTurn()
            if let anchor = notchController.panelAnchor {
                glassPanelController.presentChatPanel(anchoredTo: anchor.frame, edge: anchor.edge)
            }
            state.syncNotchActivity()
            try? await Task.sleep(for: .milliseconds(800))
            captureStills(prefix: "compare-\(theme.rawValue)-3-panel")
        }
        state.applyCompareStatus(enabled: false, cleared: true)
        state.isCompareModeOptedIn = false
        resetScene(simulateNotch: false, edge: .top)
    }

    /// The top-centre of the screen around the notch, plus a 4x nearest-neighbour zoom of the
    /// band itself so a one-point seam at menu-bar height is visible in review.
    private func captureNotchCrop(name: String) {
        guard let screen = NSScreen.main ?? NSScreen.screens.first else { return }
        let fullBounds = CGRect(x: 0, y: 0, width: screen.frame.width, height: screen.frame.height)
        guard let fullImage = Self.captureScreenCGImage(bounds: fullBounds) else { return }
        let scale = CGFloat(fullImage.width) / max(1, screen.frame.width)
        let cropW = min(CGFloat(fullImage.width), 720 * scale)
        let cropH = min(CGFloat(fullImage.height), 240 * scale)
        let cropRect = CGRect(
            x: ((CGFloat(fullImage.width) - cropW) / 2).rounded(),
            y: 0,
            width: cropW.rounded(),
            height: cropH.rounded()
        )
        if let cropped = fullImage.cropping(to: cropRect) {
            savePNG(cropped, to: outputDirectory.appendingPathComponent("\(name).png"))
        }
        let zoomW = (300 * scale).rounded()
        let zoomH = (56 * scale).rounded()
        let zoomRect = CGRect(x: ((CGFloat(fullImage.width) - zoomW) / 2).rounded(), y: 0, width: zoomW, height: zoomH)
        if let band = fullImage.cropping(to: zoomRect),
           let context = CGContext(
               data: nil,
               width: band.width * 4,
               height: band.height * 4,
               bitsPerComponent: 8,
               bytesPerRow: 0,
               space: CGColorSpace(name: CGColorSpace.sRGB)!,
               bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
           ) {
            context.interpolationQuality = .none
            context.draw(band, in: CGRect(x: 0, y: 0, width: band.width * 4, height: band.height * 4))
            if let zoomed = context.makeImage() {
                savePNG(zoomed, to: outputDirectory.appendingPathComponent("\(name)-zoom.png"))
            }
        }
    }

    // MARK: - 60 fps Live Video Recordings (Listening -> Thinking -> Answer Collapse + Freeze)

    private func runVideosSuite() async {
        notchController.suspendsPointerTracking = true
        defer { notchController.suspendsPointerTracking = false }

        guard let screen = NSScreen.main ?? NSScreen.screens.first else { return }
        let fullBounds = CGRect(x: 0, y: 0, width: screen.frame.width, height: screen.frame.height)

        // Video 1 (Light Desktop): Idle -> Listening bloom from notch + voice breathing -> Thinking flow -> Answer collapse into Notch glass answer!
        installBackdrop(theme: .light)
        resetScene(simulateNotch: true, edge: .top)
        try? await Task.sleep(for: .milliseconds(350))
        await recordClip(
            to: outputDirectory.appendingPathComponent("video-01-notch-flow-light.mp4"),
            bounds: fullBounds,
            durationSeconds: 4.6
        ) { elapsed in
            if elapsed < 0.25 {
                // Idle
            } else if elapsed < 1.65 {
                if !self.state.isVoiceListening {
                    self.state.isVoiceListening = true
                    self.state.syncNotchActivity()
                }
                let wave = Float(0.02 + 0.09 * abs(sin(elapsed * 7.5)))
                self.state.voiceInputLevel.update(rms: wave)
                BibAudioLevelMeter.shared.push(rms: wave)
            } else if elapsed < 2.85 {
                if self.state.isVoiceListening || !self.state.isCommandSubmitting {
                    self.state.isVoiceListening = false
                    self.state.buddyState = .working
                    self.state.isCommandSubmitting = true
                    self.state.syncNotchActivity()
                }
            } else {
                if !self.state.isNotchAnswerVisible {
                    self.state.isCommandSubmitting = false
                    self.state.buddyState = .default
                    self.state.latencyMs = 244
                    self.state.modelName = "BIP-Qwen3.5-2B-Distil"
                    self.state.panelSession.setUserText("Hey BIP, how's my build?", live: false)
                    self.state.panelSession.setBibText(
                        "All 123 tests passed locally in 15 ms — zero cloud bytes.",
                        revealInstantly: false
                    )
                    self.state.panelSession.finishBibTurn()
                    withAnimation(BipMotion.morph) {
                        self.state.isNotchAnswerVisible = true
                    }
                    self.state.isVoiceSpeaking = true
                    self.state.syncNotchActivity()
                }
            }
        }

        // Video 2 (Dark Desktop): Idle -> Listening bloom -> Thinking flow -> Attached Glass Panel answer collapse + Loaf Avatar + Freeze!
        installBackdrop(theme: .dark)
        resetScene(simulateNotch: true, edge: .top)
        try? await Task.sleep(for: .milliseconds(350))
        await recordClip(
            to: outputDirectory.appendingPathComponent("video-02-panel-and-freeze-dark.mp4"),
            bounds: fullBounds,
            durationSeconds: 5.4
        ) { elapsed in
            if elapsed < 0.20 {
                // Idle
            } else if elapsed < 1.45 {
                if !self.state.isVoiceListening {
                    self.state.isVoiceListening = true
                    self.state.syncNotchActivity()
                }
                let wave = Float(0.025 + 0.095 * abs(sin(elapsed * 8.2)))
                self.state.voiceInputLevel.update(rms: wave)
                BibAudioLevelMeter.shared.push(rms: wave)
            } else if elapsed < 2.55 {
                if self.state.isVoiceListening {
                    self.state.isVoiceListening = false
                    self.state.buddyState = .working
                    self.state.isCommandSubmitting = true
                    self.state.syncNotchActivity()
                }
            } else if elapsed < 4.15 {
                if !self.state.isGlassPanelOpen {
                    self.state.isCommandSubmitting = false
                    self.state.buddyState = .default
                    self.state.latencyMs = 296
                    self.state.modelName = "BIP-Qwen3.5-2B-Distil"
                    self.state.panelSession.setUserText("Explain why signing failed", live: false)
                    self.state.panelSession.setBibText(
                        "Your macOS target has no team selected.\n\nPick your Personal Team under Signing & Capabilities and rebuild locally.",
                        revealInstantly: false
                    )
                    self.state.panelSession.finishBibTurn()
                    if let anchor = self.notchController.panelAnchor {
                        self.glassPanelController.presentChatPanel(anchoredTo: anchor.frame, edge: anchor.edge)
                    }
                    self.state.isVoiceSpeaking = true
                    self.state.syncNotchActivity()
                }
            } else {
                if self.state.beamMode != .alert {
                    self.state.isVoiceSpeaking = false
                    self.state.beamMode = .alert
                    self.state.pendingApproval = PendingApproval(
                        actionId: "demo-freeze",
                        action: "click",
                        targetLabel: "Send 2,400 EUR",
                        appName: "Banking",
                        speech: "Safety freeze: confirm before transferring funds.",
                        risk: "high_2fa",
                        requiresConfirmation: true
                    )
                    self.state.syncNotchActivity()
                }
            }
        }
    }

    // MARK: - Live Notch Pull-Out, Free Placement & Magnetic Drag-Back Suite

    private func runNotchDragSuite() async {
        notchController.suspendsPointerTracking = true
        defer {
            pointerModel.isVisible = false
            pointerWindow?.orderOut(nil)
            notchController.suspendsPointerTracking = false
        }

        guard let screen = NSScreen.main ?? NSScreen.screens.first else { return }
        let fullBounds = CGRect(x: 0, y: 0, width: screen.frame.width, height: screen.frame.height)
        ensurePointerOverlay(screen: screen)

        func cubicEaseInOut(_ t: Double) -> CGFloat {
            let c = min(max(t, 0), 1)
            return CGFloat(c < 0.5 ? 4 * c * c * c : 1 - pow(-2 * c + 2, 3) / 2)
        }

        func lerpPoint(_ a: CGPoint, _ b: CGPoint, _ t: Double) -> CGPoint {
            let e = cubicEaseInOut(t)
            return CGPoint(x: a.x + (b.x - a.x) * e, y: a.y + (b.y - a.y) * e)
        }

        // --- Stills of every phase (Hardware Notch + Floating + Magnetic Pull-In + Non-Notch Pseudo-Notch) ---
        installBackdrop(theme: .light, showsHardwareCutout: true)
        resetScene(simulateNotch: true, edge: .top)
        pointerModel.isVisible = false
        try? await Task.sleep(for: .milliseconds(350))
        notchController.refreshBackdropSample()
        captureStills(prefix: "drag-01-docked-in-notch")

        let notchGrab = CGPoint(x: screen.frame.midX - 55, y: screen.frame.maxY - 16)
        pointerModel.isVisible = true
        pointerModel.isPressed = true
        pointerModel.globalPoint = notchGrab
        notchController.beginInteractiveDragSimulation(at: notchGrab)
        let tetherPt = CGPoint(x: notchGrab.x + 8, y: notchGrab.y - 42)
        pointerModel.globalPoint = tetherPt
        notchController.updateInteractiveDragSimulation(to: tetherPt)
        try? await Task.sleep(for: .milliseconds(160))
        captureStills(prefix: "drag-02-pull-out-tether")

        let freeSpot = CGPoint(x: screen.frame.midX + 250, y: screen.frame.maxY - 260)
        pointerModel.globalPoint = freeSpot
        notchController.updateInteractiveDragSimulation(to: freeSpot)
        try? await Task.sleep(for: .milliseconds(260))
        pointerModel.isPressed = false
        notchController.endInteractiveDragSimulation(at: freeSpot)
        pointerModel.isVisible = false
        try? await Task.sleep(for: .milliseconds(560))
        notchController.refreshBackdropSample()
        captureStills(prefix: "drag-03-floating-buddy-settled")

        // Hover peek on floating buddy
        state.handleNotchEvent(.hoverEntered)
        notchController.model.showsHint = true
        try? await Task.sleep(for: .milliseconds(420))
        captureStills(prefix: "drag-04-floating-buddy-peek")
        notchController.model.showsHint = false
        state.handleNotchEvent(.hoverExited)
        try? await Task.sleep(for: .milliseconds(320))

        // Magnetic pull-in capture frame
        if let body = notchController.bodyFrame {
            let grabFloat = CGPoint(x: body.midX, y: body.midY)
            pointerModel.isVisible = true
            pointerModel.isPressed = true
            pointerModel.globalPoint = grabFloat
            notchController.beginInteractiveDragSimulation(at: grabFloat)
            let nearNotch = CGPoint(x: screen.frame.midX + 26, y: screen.frame.maxY - 54)
            pointerModel.globalPoint = nearNotch
            notchController.updateInteractiveDragSimulation(to: nearNotch)
            try? await Task.sleep(for: .milliseconds(240))
            captureStills(prefix: "drag-05-magnetic-pull-in")
            pointerModel.isPressed = false
            notchController.endInteractiveDragSimulation(at: nearNotch)
            pointerModel.isVisible = false
            try? await Task.sleep(for: .milliseconds(540))
        }
        captureStills(prefix: "drag-06-redocked-in-notch")

        // Non-notch Mac top-center pseudo-notch + Dark floating buddy with Metal screen-edge glow
        installBackdrop(theme: .dark, showsHardwareCutout: false)
        resetScene(simulateNotch: false, edge: .top)
        pointerModel.isVisible = false
        try? await Task.sleep(for: .milliseconds(350))
        notchController.refreshBackdropSample()
        captureStills(prefix: "drag-07-non-notch-pseudo-docked")

        notchController.floatOutsideNotch(
            at: CGPoint(x: screen.frame.midX + 240, y: screen.frame.maxY - 250),
            animated: false
        )
        state.isVoiceListening = true
        state.voiceInputLevel.update(rms: 0.09)
        BibAudioLevelMeter.shared.push(rms: 0.09)
        state.syncNotchActivity()
        try? await Task.sleep(for: .milliseconds(860))
        captureStills(prefix: "drag-08-dark-floating-listening-glow")
        state.isVoiceListening = false
        state.syncNotchActivity()

        // --- Video A (60 fps, Notched Mac, Light Desktop):
        //     Docked -> Pull out (surface tension + pop into floating buddy, continuous eyes)
        //     -> Free placement + hover peek -> Grab & drag near notch (magnetic pull-in, mid-drag
        //     reversal demonstrating interruptibility, then smooth magnetic snap-back into notch!)
        installBackdrop(theme: .light, showsHardwareCutout: true)
        resetScene(simulateNotch: true, edge: .top)
        pointerModel.isVisible = false
        pointerModel.isPressed = false
        try? await Task.sleep(for: .milliseconds(350))
        notchController.refreshBackdropSample()

        let v1Grab = CGPoint(x: screen.frame.midX - 56, y: screen.frame.maxY - 16)
        let v1FreeA = CGPoint(x: screen.frame.midX + 240, y: screen.frame.maxY - 255)
        let v1FreeB = CGPoint(x: screen.frame.midX - 230, y: screen.frame.maxY - 295)
        let v1NearNotch = CGPoint(x: screen.frame.midX - 24, y: screen.frame.maxY - 58)
        let v1PullBack = CGPoint(x: screen.frame.midX - 140, y: screen.frame.maxY - 185)
        let v1SnapHome = CGPoint(x: screen.frame.midX + 12, y: screen.frame.maxY - 38)
        var v1Stage = 0

        await recordClip(
            to: outputDirectory.appendingPathComponent("video-03-notch-pullout-float-dragback-light.mp4"),
            bounds: fullBounds,
            durationSeconds: 7.4,
            fps: 60
        ) { elapsed in
            if elapsed < 0.45 {
                // 0.0 - 0.45s: Calm docked in hardware notch, pointer approaches
                self.pointerModel.isVisible = true
                self.pointerModel.isPressed = false
                self.pointerModel.globalPoint = lerpPoint(
                    CGPoint(x: screen.frame.midX - 180, y: screen.frame.maxY - 140),
                    v1Grab,
                    elapsed / 0.45
                )
            } else if elapsed < 1.85 {
                // 0.45 - 1.85s: Press & pull smoothly out of the notch to free desktop spot A
                if v1Stage < 1 {
                    v1Stage = 1
                    self.pointerModel.isPressed = true
                    self.pointerModel.globalPoint = v1Grab
                    self.notchController.beginInteractiveDragSimulation(at: v1Grab)
                }
                let pt = lerpPoint(v1Grab, v1FreeA, (elapsed - 0.45) / 1.40)
                self.pointerModel.globalPoint = pt
                self.notchController.updateInteractiveDragSimulation(to: pt)
            } else if elapsed < 3.05 {
                // 1.85 - 3.05s: Release at free spot A -> spring settle -> hover peek!
                if v1Stage < 2 {
                    v1Stage = 2
                    self.pointerModel.isPressed = false
                    self.notchController.endInteractiveDragSimulation(at: v1FreeA)
                }
                if elapsed > 2.25 && v1Stage < 3 {
                    v1Stage = 3
                    self.pointerModel.globalPoint = CGPoint(x: v1FreeA.x + 42, y: v1FreeA.y - 6)
                    self.state.handleNotchEvent(.hoverEntered)
                }
                if elapsed > 2.85 && v1Stage < 4 {
                    v1Stage = 4
                    self.pointerModel.isVisible = false
                    self.state.handleNotchEvent(.hoverExited)
                }
            } else if elapsed < 4.20 {
                // 3.05 - 4.20s: Reposition freely across screen to spot B and release
                if v1Stage < 5 {
                    v1Stage = 5
                    let cur = self.notchController.bodyFrame.map { CGPoint(x: $0.midX, y: $0.midY) } ?? v1FreeA
                    self.pointerModel.isPressed = true
                    self.pointerModel.globalPoint = cur
                    self.notchController.beginInteractiveDragSimulation(at: cur)
                }
                let pt = lerpPoint(v1FreeA, v1FreeB, (elapsed - 3.05) / 0.90)
                if elapsed < 3.95 {
                    self.pointerModel.globalPoint = pt
                    self.notchController.updateInteractiveDragSimulation(to: pt)
                } else if v1Stage < 6 {
                    v1Stage = 6
                    self.pointerModel.isPressed = false
                    self.notchController.endInteractiveDragSimulation(at: v1FreeB)
                }
            } else if elapsed < 5.35 {
                // 4.20 - 5.35s: Drag toward notch (magnetic pull-in!), then interrupt & pull back out!
                if v1Stage < 7 {
                    v1Stage = 7
                    let cur = self.notchController.bodyFrame.map { CGPoint(x: $0.midX, y: $0.midY) } ?? v1FreeB
                    self.pointerModel.isPressed = true
                    self.pointerModel.globalPoint = cur
                    self.notchController.beginInteractiveDragSimulation(at: cur)
                }
                let pt = elapsed < 4.85
                    ? lerpPoint(v1FreeB, v1NearNotch, (elapsed - 4.20) / 0.65)
                    : lerpPoint(v1NearNotch, v1PullBack, (elapsed - 4.85) / 0.50)
                self.pointerModel.globalPoint = pt
                self.notchController.updateInteractiveDragSimulation(to: pt)
            } else if elapsed < 6.35 {
                // 5.35 - 6.35s: Drag smoothly back into the magnetic notch pocket and release!
                let pt = lerpPoint(v1PullBack, v1SnapHome, min(1.0, (elapsed - 5.35) / 0.72))
                if elapsed < 6.10 {
                    self.pointerModel.globalPoint = pt
                    self.notchController.updateInteractiveDragSimulation(to: pt)
                } else if v1Stage < 8 {
                    v1Stage = 8
                    self.pointerModel.isPressed = false
                    self.notchController.endInteractiveDragSimulation(at: v1SnapHome)
                }
            } else {
                // 6.35 - 7.40s: Settled seamlessly back in the hardware notch
                self.pointerModel.isVisible = false
            }
        }

        // --- Video B (60 fps, Non-Notch Mac Top-Center Pseudo-Notch + Dark Desktop + Edge Glow):
        //     Pseudo-notch pull-out -> Floating voice listening (PR #35 Metal screen-edge glow
        //     blooming from floating buddy!) -> Upward flick/drag back into pseudo-notch!
        installBackdrop(theme: .dark, showsHardwareCutout: false)
        resetScene(simulateNotch: false, edge: .top)
        pointerModel.isVisible = false
        pointerModel.isPressed = false
        try? await Task.sleep(for: .milliseconds(350))
        notchController.refreshBackdropSample()

        let v2Grab = CGPoint(x: screen.frame.midX, y: screen.frame.maxY - 14)
        let v2Free = CGPoint(x: screen.frame.midX + 270, y: screen.frame.maxY - 280)
        let v2FlickRelease = CGPoint(x: screen.frame.midX + 28, y: screen.frame.maxY - 72)
        var v2Stage = 0

        await recordClip(
            to: outputDirectory.appendingPathComponent("video-04-pseudo-notch-glow-and-dragback-dark.mp4"),
            bounds: fullBounds,
            durationSeconds: 5.8,
            fps: 60
        ) { elapsed in
            if elapsed < 0.35 {
                self.pointerModel.isVisible = true
                self.pointerModel.isPressed = false
                self.pointerModel.globalPoint = lerpPoint(
                    CGPoint(x: screen.frame.midX - 120, y: screen.frame.maxY - 110),
                    v2Grab,
                    elapsed / 0.35
                )
            } else if elapsed < 1.55 {
                if v2Stage < 1 {
                    v2Stage = 1
                    self.pointerModel.isPressed = true
                    self.pointerModel.globalPoint = v2Grab
                    self.notchController.beginInteractiveDragSimulation(at: v2Grab)
                }
                let pt = lerpPoint(v2Grab, v2Free, (elapsed - 0.35) / 1.20)
                self.pointerModel.globalPoint = pt
                self.notchController.updateInteractiveDragSimulation(to: pt)
            } else if elapsed < 3.45 {
                if v2Stage < 2 {
                    v2Stage = 2
                    self.pointerModel.isPressed = false
                    self.notchController.endInteractiveDragSimulation(at: v2Free)
                }
                if elapsed > 1.95 && elapsed < 3.15 {
                    self.pointerModel.isVisible = false
                    if !self.state.isVoiceListening {
                        self.state.isVoiceListening = true
                        self.state.syncNotchActivity()
                    }
                    let wave = Float(0.03 + 0.09 * abs(sin(elapsed * 8.0)))
                    self.state.voiceInputLevel.update(rms: wave)
                    BibAudioLevelMeter.shared.push(rms: wave)
                } else if elapsed >= 3.15 && self.state.isVoiceListening {
                    self.state.isVoiceListening = false
                    self.state.syncNotchActivity()
                }
            } else if elapsed < 4.75 {
                if v2Stage < 3 {
                    v2Stage = 3
                    let cur = self.notchController.bodyFrame.map { CGPoint(x: $0.midX, y: $0.midY) } ?? v2Free
                    self.pointerModel.isVisible = true
                    self.pointerModel.isPressed = true
                    self.pointerModel.globalPoint = cur
                    self.notchController.beginInteractiveDragSimulation(at: cur)
                }
                let pt = lerpPoint(v2Free, v2FlickRelease, min(1.0, (elapsed - 3.45) / 1.05))
                if elapsed < 4.55 {
                    self.pointerModel.globalPoint = pt
                    self.notchController.updateInteractiveDragSimulation(to: pt)
                } else if v2Stage < 4 {
                    v2Stage = 4
                    self.pointerModel.isPressed = false
                    self.notchController.endInteractiveDragSimulation(at: v2FlickRelease)
                }
            } else {
                self.pointerModel.isVisible = false
            }
        }
    }

    private func recordClip(
        to url: URL,
        bounds: CGRect,
        durationSeconds: Double,
        fps: Int32 = 30,
        choreography: @MainActor (Double) -> Void
    ) async {
        try? FileManager.default.removeItem(at: url)
        let width = Int(bounds.width)
        let height = Int(bounds.height)
        guard let writer = try? AVAssetWriter(outputURL: url, fileType: .mp4) else { return }

        let settings: [String: Any] = [
            AVVideoCodecKey: AVVideoCodecType.h264,
            AVVideoWidthKey: width,
            AVVideoHeightKey: height,
            AVVideoCompressionPropertiesKey: [
                AVVideoAverageBitRateKey: 8_000_000
            ]
        ]
        let input = AVAssetWriterInput(mediaType: .video, outputSettings: settings)
        input.expectsMediaDataInRealTime = false
        let attrs: [String: Any] = [
            kCVPixelBufferPixelFormatTypeKey as String: Int(kCVPixelFormatType_32BGRA),
            kCVPixelBufferWidthKey as String: width,
            kCVPixelBufferHeightKey as String: height
        ]
        let adaptor = AVAssetWriterInputPixelBufferAdaptor(
            assetWriterInput: input,
            sourcePixelBufferAttributes: attrs
        )
        guard writer.canAdd(input) else { return }
        writer.add(input)
        writer.startWriting()
        writer.startSession(atSourceTime: .zero)

        let totalFrames = Int((durationSeconds * Double(fps)).rounded())
        let frameStep = 1.0 / Double(fps)
        let startUptime = ProcessInfo.processInfo.systemUptime

        for frameIndex in 0..<totalFrames {
            let targetElapsed = Double(frameIndex) * frameStep
            let nowElapsed = ProcessInfo.processInfo.systemUptime - startUptime
            if targetElapsed > nowElapsed {
                try? await Task.sleep(for: .seconds(targetElapsed - nowElapsed))
            }
            let liveElapsed = ProcessInfo.processInfo.systemUptime - startUptime
            choreography(liveElapsed)

            if input.isReadyForMoreMediaData,
               let cgImage = Self.captureScreenCGImage(bounds: bounds),
               let pixelBuffer = Self.makePixelBuffer(from: cgImage, width: width, height: height, pool: adaptor.pixelBufferPool) {
                let pts = CMTime(value: CMTimeValue(frameIndex), timescale: fps)
                adaptor.append(pixelBuffer, withPresentationTime: pts)
            }
        }

        input.markAsFinished()
        await writer.finishWriting()
    }

    private static func makePixelBuffer(
        from image: CGImage,
        width: Int,
        height: Int,
        pool: CVPixelBufferPool?
    ) -> CVPixelBuffer? {
        var buffer: CVPixelBuffer?
        if let pool {
            CVPixelBufferPoolCreatePixelBuffer(nil, pool, &buffer)
        } else {
            CVPixelBufferCreate(nil, width, height, kCVPixelFormatType_32BGRA, nil, &buffer)
        }
        guard let pb = buffer else { return nil }
        CVPixelBufferLockBaseAddress(pb, [])
        defer { CVPixelBufferUnlockBaseAddress(pb, []) }
        guard let base = CVPixelBufferGetBaseAddress(pb),
              let space = CGColorSpace(name: CGColorSpace.sRGB),
              let ctx = CGContext(
                  data: base,
                  width: width,
                  height: height,
                  bitsPerComponent: 8,
                  bytesPerRow: CVPixelBufferGetBytesPerRow(pb),
                  space: space,
                  bitmapInfo: CGBitmapInfo.byteOrder32Little.rawValue | CGImageAlphaInfo.premultipliedFirst.rawValue
              )
        else { return nil }
        ctx.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
        return pb
    }

    // MARK: - Still Capture Helpers

    private func captureStills(prefix: String) {
        guard let screen = NSScreen.main ?? NSScreen.screens.first else { return }
        let fullBounds = CGRect(x: 0, y: 0, width: screen.frame.width, height: screen.frame.height)
        guard let fullImage = Self.captureScreenCGImage(bounds: fullBounds) else { return }
        savePNG(fullImage, to: outputDirectory.appendingPathComponent("\(prefix)-full.png"))

        let scale = CGFloat(fullImage.width) / max(1, screen.frame.width)
        let cropW = min(CGFloat(fullImage.width), 1100 * scale)
        let cropH = min(CGFloat(fullImage.height), 620 * scale)
        let cropRect = CGRect(
            x: ((CGFloat(fullImage.width) - cropW) / 2).rounded(),
            y: 0,
            width: cropW.rounded(),
            height: cropH.rounded()
        )
        if let cropped = fullImage.cropping(to: cropRect) {
            savePNG(cropped, to: outputDirectory.appendingPathComponent("\(prefix)-crop.png"))
        }
    }

    static func captureScreenCGImage(bounds: CGRect) -> CGImage? {
        guard let fn = createImageFn else { return nil }
        // kCGWindowListOptionOnScreenOnly = 1, kCGWindowImageBestResolution = 8
        return fn(bounds, 1, 0, 8)?.takeRetainedValue()
    }

    private func savePNG(_ image: CGImage, to url: URL) {
        let rep = NSBitmapImageRep(cgImage: image)
        guard let data = rep.representation(using: .png, properties: [:]) else { return }
        try? data.write(to: url)
    }
}

/// Rich light and dark macOS desktop scenes with colorful wallpaper gradients and realistic
/// app window cards right below the notch so real behind-window blur & legibility are tested honestly.
struct BipVerifyDesktopBackdrop: View {
    let size: CGSize
    let theme: BipLiveVerifyRunner.WallpaperTheme
    var showsHardwareCutout: Bool = false

    var body: some View {
        ZStack(alignment: .top) {
            if theme == .light {
                LinearGradient(
                    colors: [
                        Color(red: 0.85, green: 0.92, blue: 0.99),
                        Color(red: 0.95, green: 0.89, blue: 0.84),
                        Color(red: 0.78, green: 0.88, blue: 0.98)
                    ],
                    startPoint: .topLeading,
                    endPoint: .bottomTrailing
                )
                Circle()
                    .fill(RadialGradient(colors: [Color(red: 0.36, green: 0.74, blue: 1.0).opacity(0.68), .clear], center: .center, startRadius: 10, endRadius: 340))
                    .frame(width: 680, height: 680)
                    .offset(x: -210, y: -120)
                Circle()
                    .fill(RadialGradient(colors: [Color(red: 1.0, green: 0.64, blue: 0.42).opacity(0.64), .clear], center: .center, startRadius: 10, endRadius: 320))
                    .frame(width: 640, height: 640)
                    .offset(x: 220, y: -60)
            } else {
                LinearGradient(
                    colors: [
                        Color(red: 0.05, green: 0.07, blue: 0.14),
                        Color(red: 0.11, green: 0.08, blue: 0.21),
                        Color(red: 0.05, green: 0.15, blue: 0.22)
                    ],
                    startPoint: .topLeading,
                    endPoint: .bottomTrailing
                )
                Circle()
                    .fill(RadialGradient(colors: [Color(red: 0.14, green: 0.56, blue: 0.86).opacity(0.48), .clear], center: .center, startRadius: 10, endRadius: 340))
                    .frame(width: 680, height: 680)
                    .offset(x: -190, y: -110)
                Circle()
                    .fill(RadialGradient(colors: [Color(red: 0.56, green: 0.24, blue: 0.82).opacity(0.44), .clear], center: .center, startRadius: 10, endRadius: 320))
                    .frame(width: 640, height: 640)
                    .offset(x: 210, y: -70)
            }

            HStack(spacing: 18) {
                Image(systemName: "apple.logo").font(.system(size: 13, weight: .semibold))
                Text("Xcode").font(.system(size: 13, weight: .bold))
                Text("File")
                Text("Edit")
                Text("Product")
                Spacer()
                Image(systemName: "wifi")
                Text("Sun 29 Nov  11:42")
            }
            .font(.system(size: 13))
            .foregroundStyle(theme == .light ? Color.black.opacity(0.82) : Color.white.opacity(0.88))
            .padding(.horizontal, 18)
            .frame(height: 32)
            .background(theme == .light ? Color.white.opacity(0.38) : Color.black.opacity(0.28))

            VStack(alignment: .leading, spacing: 14) {
                HStack(spacing: 8) {
                    Circle().fill(Color(red: 1.0, green: 0.37, blue: 0.34)).frame(width: 11, height: 11)
                    Circle().fill(Color(red: 1.0, green: 0.74, blue: 0.18)).frame(width: 11, height: 11)
                    Circle().fill(Color(red: 0.16, green: 0.78, blue: 0.25)).frame(width: 11, height: 11)
                    Text("PlovWorkspace — Package.swift")
                        .font(.system(size: 12.5, weight: .semibold))
                        .foregroundStyle(theme == .light ? Color.black.opacity(0.65) : Color.white.opacity(0.65))
                        .padding(.leading, 8)
                    Spacer()
                }
                HStack(spacing: 16) {
                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                        .fill(theme == .light ? Color(red: 0.18, green: 0.56, blue: 0.98).opacity(0.32) : Color(red: 0.24, green: 0.68, blue: 0.98).opacity(0.28))
                        .frame(width: 220, height: 160)
                    VStack(alignment: .leading, spacing: 10) {
                        ForEach(0..<5, id: \.self) { row in
                            RoundedRectangle(cornerRadius: 5)
                                .fill(theme == .light ? Color.black.opacity(row == 0 ? 0.24 : 0.13) : Color.white.opacity(row == 0 ? 0.28 : 0.14))
                                .frame(width: CGFloat(380 - row * 36), height: 12)
                        }
                    }
                    Spacer()
                }
            }
            .padding(22)
            .frame(width: 760, height: 320, alignment: .topLeading)
            .background(
                RoundedRectangle(cornerRadius: 18, style: .continuous)
                    .fill(theme == .light ? Color.white.opacity(0.76) : Color(red: 0.11, green: 0.13, blue: 0.19).opacity(0.82))
            )
            .padding(.top, 96)

            if showsHardwareCutout {
                // Represents the physical MacBook camera housing on the simulated display
                // so recordings clearly show BIP detaching from and re-merging into the cutout.
                UnevenRoundedRectangle(bottomLeadingRadius: 9, bottomTrailingRadius: 9, style: .continuous)
                    .fill(Color.black)
                    .frame(width: HardwareCutout.simulated.width, height: HardwareCutout.simulated.height)
            }
        }
        .frame(width: size.width, height: size.height)
    }
}

@MainActor
@Observable
final class BipVerifyPointerModel {
    var isVisible: Bool = false
    var isPressed: Bool = false
    var globalPoint: CGPoint = .zero
}

private struct BipVerifyPointerOverlay: View {
    let model: BipVerifyPointerModel
    let screenFrame: CGRect

    var body: some View {
        ZStack(alignment: .topLeading) {
            Color.clear
            if model.isVisible {
                let localX = model.globalPoint.x - screenFrame.minX
                let localY = screenFrame.maxY - model.globalPoint.y
                ZStack {
                    if model.isPressed {
                        Circle()
                            .strokeBorder(Color.white.opacity(0.75), lineWidth: 1.6)
                            .background(Circle().fill(Color.white.opacity(0.18)))
                            .frame(width: 28, height: 28)
                    }
                    Circle()
                        .fill(model.isPressed ? Color.white : Color.white.opacity(0.92))
                        .frame(width: model.isPressed ? 10 : 12, height: model.isPressed ? 10 : 12)
                        .overlay(
                            Circle()
                                .strokeBorder(Color.black.opacity(0.55), lineWidth: 1.2)
                        )
                        .shadow(color: .black.opacity(0.38), radius: 4, y: 2)
                }
                .position(x: localX, y: localY)
            }
        }
        .frame(width: screenFrame.width, height: screenFrame.height)
        .allowsHitTesting(false)
    }
}
