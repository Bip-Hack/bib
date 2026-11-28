import BipOverlayCore
import Foundation
import Observation

@MainActor
@Observable
final class OverlayViewModel {
    private(set) var engine: ChoreographyEngine
    private(set) var now: Date = Date()

    private let config: LaunchConfig
    private var streamTask: Task<Void, Never>?
    private var tickTask: Task<Void, Never>?

    init(config: LaunchConfig, screen: ScreenGeometry) {
        self.config = config
        self.engine = ChoreographyEngine(
            screen: screen,
            lightsOutEnabled: config.lightsOutOnStart,
            connectionState: config.mockMode ? .mock : .connecting,
            now: Date()
        )
    }

    func start() {
        stop()
        startTicker()

        if config.mockMode {
            startMockPlayback()
        } else {
            startSocketStream()
        }
    }

    func stop() {
        streamTask?.cancel()
        streamTask = nil
        tickTask?.cancel()
        tickTask = nil
    }

    func updateScreen(_ screen: ScreenGeometry) {
        engine.updateScreen(screen)
    }

    func toggleLightsOut() {
        engine.toggleLightsOut()
    }

    // MARK: - Private Loops

    private func startTicker() {
        tickTask = Task { @MainActor [weak self] in
            while !Task.isCancelled {
                guard let self else { break }
                let current = Date()
                self.now = current
                self.engine.tick(now: current)

                // Run at ~30fps during active drag/countdown animations, 4Hz otherwise for low CPU.
                let needsHighRate: Bool
                switch self.engine.activeEffect {
                case .geminiDrag, .crimsonLock:
                    needsHighRate = true
                default:
                    needsHighRate = self.engine.activeTimer?.state == "running"
                }
                let intervalNs: UInt64 = needsHighRate ? 33_000_000 : 250_000_000
                try? await Task.sleep(nanoseconds: intervalNs)
            }
        }
    }

    private func startSocketStream() {
        let client = UISocketClient(socketPath: config.socketPath)
        streamTask = Task { @MainActor [weak self] in
            for await item in client.events() {
                guard let self, !Task.isCancelled else { break }
                let timestamp = Date()
                self.now = timestamp
                switch item {
                case .connected:
                    self.engine.connectionState = .connected
                case let .disconnected(reason):
                    self.engine.connectionState = .disconnected(reason)
                case let .event(ipcEvent):
                    self.engine.apply(ipcEvent, now: timestamp)
                }
            }
        }
    }

    private func startMockPlayback() {
        let choreography = MockChoreography()
        let shouldLoop = config.loopMock

        streamTask = Task { @MainActor [weak self] in
            guard let self else { return }
            self.engine.connectionState = .mock

            repeat {
                let steps = choreography.steps(for: self.engine.screen)
                for step in steps {
                    if Task.isCancelled { return }
                    if step.delayFromPrevious > 0 {
                        let ns = UInt64(step.delayFromPrevious * 1_000_000_000)
                        try? await Task.sleep(nanoseconds: ns)
                    }
                    if Task.isCancelled { return }
                    let timestamp = Date()
                    self.now = timestamp
                    self.engine.apply(step.event, now: timestamp)
                }

                if shouldLoop && !Task.isCancelled {
                    try? await Task.sleep(nanoseconds: 1_500_000_000)
                }
            } while shouldLoop && !Task.isCancelled
        }
    }
}
