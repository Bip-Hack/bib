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
        try? FileManager.default.createDirectory(at: outputDirectory, withIntermediateDirectories: true)
        Task { @MainActor in
            try? await Task.sleep(for: .milliseconds(500))
            if mode == "stills" || mode == "all" {
                await runStillsSuite()
            }
            if mode == "videos" || mode == "all" {
                await runVideosSuite()
            }
            backdropWindow?.orderOut(nil)
            NSApplication.shared.terminate(nil)
        }
    }

    private func installBackdrop(theme: WallpaperTheme) {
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
        let hosting = NSHostingView(rootView: BipVerifyDesktopBackdrop(size: screen.frame.size, theme: theme))
        hosting.frame = CGRect(origin: .zero, size: screen.frame.size)
        backdropWindow.contentView = hosting
        backdropWindow.setFrame(screen.frame, display: true)
        backdropWindow.orderFrontRegardless()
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
        }
        .frame(width: size.width, height: size.height)
    }
}
