import Foundation
import os
import PlovCore

/// Resilient WebSocket client listening to `ws://127.0.0.1:8765/ws` with
/// automatic backoff reconnection so offline starts never fail.
@MainActor
final class PlovEngineClient {
    private let url: URL
    private let onEvent: @MainActor (PlovEvent) -> Void
    private let onConnectionChange: @MainActor (EngineConnectionState) -> Void
    private let logger = Logger(subsystem: "dev.plov.app", category: "EngineClient")

    private var connectionTask: Task<Void, Never>?
    private var activeSocket: URLSessionWebSocketTask?

    init(
        url: URL,
        onEvent: @escaping @MainActor (PlovEvent) -> Void,
        onConnectionChange: @escaping @MainActor (EngineConnectionState) -> Void
    ) {
        self.url = url
        self.onEvent = onEvent
        self.onConnectionChange = onConnectionChange
    }

    func start() {
        guard connectionTask == nil else { return }
        connectionTask = Task { [weak self] in
            await self?.runReconnectLoop()
        }
    }

    func stop() {
        connectionTask?.cancel()
        connectionTask = nil
        activeSocket?.cancel(with: .goingAway, reason: nil)
        activeSocket = nil
        onConnectionChange(.disconnected)
    }

    private func runReconnectLoop() async {
        var backoffSeconds: Double = 1.0
        let decoder = JSONDecoder()

        while !Task.isCancelled {
            onConnectionChange(.connecting)
            let socket = URLSession.shared.webSocketTask(with: url)
            activeSocket = socket
            socket.resume()

            var receivedAtLeastOneFrame = false

            do {
                // The engine greets every client with a `connected` frame, so the
                // first frame is the handshake. A WebSocket ping is not used for
                // this: uvicorn + websockets 17 never answer URLSession's ping, which
                // left the app stuck in "connecting" and deaf to every broadcast.
                while !Task.isCancelled {
                    let message = try await socket.receive()
                    if !receivedAtLeastOneFrame {
                        onConnectionChange(.connected)
                        backoffSeconds = 1.0
                        logger.info("Connected to Plov engine WebSocket at \(self.url.absoluteString, privacy: .public)")
                    }
                    receivedAtLeastOneFrame = true
                    let payloadData: Data
                    switch message {
                    case .string(let text):
                        payloadData = Data(text.utf8)
                    case .data(let data):
                        payloadData = data
                    @unknown default:
                        continue
                    }

                    if let event = try? decoder.decode(PlovEvent.self, from: payloadData) {
                        onEvent(event)
                    } else {
                        logger.debug("Ignored non-event WebSocket payload (\(payloadData.count) bytes)")
                    }
                }
            } catch {
                if !Task.isCancelled {
                    logger.debug("Engine WebSocket closed/unavailable: \(error.localizedDescription, privacy: .public)")
                }
            }

            socket.cancel(with: .goingAway, reason: nil)
            if activeSocket === socket {
                activeSocket = nil
            }
            onConnectionChange(.disconnected)

            if receivedAtLeastOneFrame {
                backoffSeconds = 1.0
            }

            try? await Task.sleep(for: .seconds(backoffSeconds))
            backoffSeconds = min(backoffSeconds * 1.5, 3.0)
        }
    }
}
