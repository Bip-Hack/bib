import AppKit
import PlovCore

/// Drives the notch through every edge and state and writes a snapshot of each,
/// composited over the desktop picture. Started only when
/// `PLOV_NOTCH_PROOF_DIR` is set, so teammates can regenerate PR screenshots
/// without the Screen Recording permission:
///
///     PLOV_NOTCH_PROOF_DIR=/tmp/bib-notch swift run PlovApp
///
/// `PLOV_NOTCH_LIVE_SNAPSHOTS=1` skips the scripted run: each `SIGUSR1` sent
/// to the running app writes `live-N.png` and `live-N.txt` (edge, state,
/// panel frame) for checking real hover, click and drag by hand.
///
/// `PLOV_NOTCH_PROOF_EXIT=1` quits the app when the run is done, and
/// `PLOV_NOTCH_PROOF_WALLPAPER=/path/to/image` draws that picture behind the
/// notch instead of the desktop picture (a black notch on a black desktop
/// shows nothing).
@MainActor
final class NotchProofRunner {
    private let state: PlovAppState
    private let controller: BibNotchController
    private let directory: URL
    private let quitsWhenDone: Bool
    private var levelTask: Task<Void, Never>?
    private let isLiveMode: Bool
    private var signalSource: DispatchSourceSignal?
    private var liveCount = 0

    private struct Stop {
        let name: String
        let apply: @MainActor (PlovAppState, BibNotchController) -> Void
    }

    init?(state: PlovAppState, controller: BibNotchController, environment: [String: String]) {
        guard let path = environment["PLOV_NOTCH_PROOF_DIR"], !path.isEmpty else { return nil }
        self.state = state
        self.controller = controller
        self.directory = URL(fileURLWithPath: path, isDirectory: true)
        self.quitsWhenDone = environment["PLOV_NOTCH_PROOF_EXIT"] == "1"
        self.isLiveMode = environment["PLOV_NOTCH_LIVE_SNAPSHOTS"] == "1"
        if let wallpaper = environment["PLOV_NOTCH_PROOF_WALLPAPER"], !wallpaper.isEmpty {
            controller.snapshotWallpaperURL = URL(fileURLWithPath: wallpaper)
        }
    }

    func start() {
        try? FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        if isLiveMode {
            signal(SIGUSR1, SIG_IGN)
            let source = DispatchSource.makeSignalSource(signal: SIGUSR1, queue: .main)
            source.setEventHandler { [weak self] in
                MainActor.assumeIsolated { self?.writeLiveSnapshot() }
            }
            source.resume()
            signalSource = source
            return
        }
        Task { @MainActor in
            try? await Task.sleep(for: .seconds(1.5))
            await run()
            if quitsWhenDone {
                NSApplication.shared.terminate(nil)
            }
        }
    }

    private func run() async {
        controller.suspendsPointerTracking = true
        defer { controller.suspendsPointerTracking = false }
        let placements: [(String, NotchEdge, Bool)] = [
            ("top", .top, false),
            ("notch", .top, true),
            ("right", .right, false),
            ("left", .left, false),
            ("bottom", .bottom, false)
        ]
        for (label, edge, simulate) in placements {
            state.simulateNotch = simulate
            controller.move(to: edge)
            controller.refreshPlacement()
            for stop in stops {
                reset()
                stop.apply(state, controller)
                try? await Task.sleep(for: .milliseconds(1300))
                let url = directory.appendingPathComponent("\(label)-\(stop.name).png")
                controller.writeSnapshot(to: url)
            }
        }
        reset()
        state.simulateNotch = false
        controller.move(to: .top)
    }

    private var stops: [Stop] {
        [
            Stop(name: "1-folded") { _, _ in },
            Stop(name: "2-hover") { state, controller in
                state.handleNotchEvent(.hoverEntered)
                controller.model.showsHint = true
            },
            Stop(name: "3-listening") { [weak self] state, _ in
                state.isVoiceListening = true
                state.syncNotchActivity()
                self?.animateMicLevel()
            },
            Stop(name: "4-thinking") { state, _ in
                state.buddyState = .working
                state.syncNotchActivity()
            },
            Stop(name: "5-speaking") { state, _ in
                state.isVoiceSpeaking = true
                state.beamMode = .active
                state.targetRect = TargetRect(x: 400, y: 300, width: 120, height: 32)
                state.syncNotchActivity()
            },
            Stop(name: "6-plan") { state, _ in
                state.pendingApproval = PendingApproval(
                    actionId: "proof",
                    action: "click",
                    targetLabel: "Export as PDF",
                    appName: "Pages",
                    speech: "Found it.",
                    text: nil,
                    keys: nil,
                    query: nil,
                    risk: "safe",
                    requiresConfirmation: false,
                    safetyReason: nil,
                    latencyMs: 412,
                    axMs: 38,
                    llmMs: 374,
                    modelName: "Qwen3.5-2B"
                )
                state.syncNotchActivity()
            },
            Stop(name: "8-mic-permission") { state, _ in
                state.voicePermissionIssue = .microphone
                state.syncNotchActivity()
            }
        ]
    }

    private func writeLiveSnapshot() {
        liveCount += 1
        let base = directory.appendingPathComponent("live-\(liveCount)")
        controller.writeSnapshot(to: base.appendingPathExtension("png"))
        controller.writeWindowCapture(to: directory.appendingPathComponent("live-\(liveCount)-window.png"))
        let presentation = BibNotchScene.presentation(state: state, model: controller.model)
        let body = controller.bodyFrame.map { NSStringFromRect($0) } ?? "none"
        let line = "edge=\(controller.edge.rawValue) dock=\(state.notchState.rawValue) "
            + "presentation=\(presentation.rawValue) dragging=\(controller.model.isDragging) "
            + "hint=\(controller.model.showsHint) joined=\(controller.model.joinedCutout != nil) "
            + "body=\(body) mouse=\(NSStringFromPoint(NSEvent.mouseLocation))\n"
        try? line.write(to: base.appendingPathExtension("txt"), atomically: true, encoding: .utf8)
    }

    private func animateMicLevel() {
        levelTask?.cancel()
        levelTask = Task { @MainActor [weak self] in
            var phase = 0.0
            while !Task.isCancelled, let self, self.state.isVoiceListening {
                phase += 0.35
                // RMS of a normal speaking voice, roughly -36 to -20 dBFS.
                let rms = 0.016 + 0.04 * (0.5 + 0.5 * sin(phase)) + 0.012 * sin(phase * 2.7)
                self.state.voiceInputLevel.update(rms: Float(max(0.001, rms)))
                try? await Task.sleep(for: .milliseconds(40))
            }
        }
    }

    private func reset() {
        levelTask?.cancel()
        levelTask = nil
        state.isVoiceListening = false
        state.voiceInputLevel.reset()
        state.isVoiceSpeaking = false
        state.buddyState = .default
        state.beamMode = .idle
        state.targetRect = nil
        state.pendingApproval = nil
        state.speech = nil
        state.voicePermissionIssue = nil
        controller.model.showsHint = false
        controller.collapse()
        state.handleNotchEvent(.dockModeDeactivated)
        state.syncNotchActivity()
    }
}
