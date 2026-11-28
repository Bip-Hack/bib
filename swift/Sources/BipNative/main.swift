import BipNativeCore
import Darwin
import Foundation

/// Entrypoint for the signed `BipNative` daemon / CLI inside `Bip.app`.
@main
struct BipNativeMain {
    static func main() {
        let args = Array(CommandLine.arguments.dropFirst())

        if args.contains("--version") {
            print("BipNative 1.0.0 (macOS26Available=\(TCCHealthChecker.isMacOS26Available()))")
            return
        }

        let powerGuard = PowerGuard()
        let networkMonitor = NetworkMonitor()
        let axReader = AXReader()

        if args.contains("--health") {
            powerGuard.begin()
            networkMonitor.start()
            usleep(60_000)
            let health = TCCHealthChecker.currentHealth(powerGuard: powerGuard, networkMonitor: networkMonitor)
            if let data = try? JSONEncoder().encode(health), let json = String(data: data, encoding: .utf8) {
                print(json)
            }
            networkMonitor.stop()
            powerGuard.end()
            return
        }

        if args.contains("--snapshot") {
            let snap = axReader.captureSnapshot()
            if let data = try? JSONEncoder().encode(snap), let json = String(data: data, encoding: .utf8) {
                print(json)
            }
            return
        }

        var socketPath = UDSServer.defaultSocketPath
        if let idx = args.firstIndex(of: "--socket"), idx + 1 < args.count {
            socketPath = args[idx + 1]
        }

        powerGuard.begin()

        // Box server reference for timer/network event forwarding
        let serverBox = ServerRefBox()

        let timerManager = TimerManager(playSoundOnComplete: true) { event in
            serverBox.get()?.broadcastEvent(event)
        }
        let macActions = MacActions(axReader: axReader, timerManager: timerManager)
        let server = UDSServer(
            socketPath: socketPath,
            axReader: axReader,
            macActions: macActions,
            powerGuard: powerGuard,
            networkMonitor: networkMonitor
        )
        serverBox.set(server)

        networkMonitor.start { state in
            serverBox.get()?.broadcastEvent(state)
        }

        do {
            try server.start()
            fputs("BipNative listening on \(socketPath) (macOS26=\(TCCHealthChecker.isMacOS26Available()))\n", stderr)
        } catch {
            fputs("BipNative failed to start UDS server: \(error.localizedDescription)\n", stderr)
            networkMonitor.stop()
            powerGuard.end()
            exit(1)
        }

        // Graceful SIGINT / SIGTERM shutdown
        signal(SIGINT, SIG_IGN)
        signal(SIGTERM, SIG_IGN)
        let sigQueue = DispatchQueue(label: "dev.plovhack.bip.signals")
        let stopHandler: @Sendable () -> Void = {
            fputs("BipNative shutting down...\n", stderr)
            timerManager.cancelAll()
            server.stop()
            networkMonitor.stop()
            powerGuard.end()
            exit(0)
        }

        let sigInt = DispatchSource.makeSignalSource(signal: SIGINT, queue: sigQueue)
        sigInt.setEventHandler(handler: stopHandler)
        sigInt.resume()

        let sigTerm = DispatchSource.makeSignalSource(signal: SIGTERM, queue: sigQueue)
        sigTerm.setEventHandler(handler: stopHandler)
        sigTerm.resume()

        // Keep process alive using AppKit-compatible RunLoop for NSWorkspace / NSSound
        RunLoop.main.run()
    }
}

private final class ServerRefBox: @unchecked Sendable {
    private let lock = NSLock()
    private weak var server: UDSServer?
    func set(_ s: UDSServer) {
        lock.lock()
        server = s
        lock.unlock()
    }
    func get() -> UDSServer? {
        lock.lock()
        defer { lock.unlock() }
        return server
    }
}
