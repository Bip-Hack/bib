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

    /// Announces `Bib.app`'s current Accessibility trust to the local engine so the engine can
    /// route AX reads/actions directly through this signed GUI process even when started from SSH.
    func announceClientHello(axTrusted: Bool? = nil) {
        guard let socket = activeSocket else { return }
        let trusted = axTrusted ?? BibAppAXExecutor.isAccessibilityTrusted()
        let payload: [String: Any] = [
            "type": "client_hello",
            "client": "Bib.app",
            "ax_trusted": trusted
        ]
        sendJSONDictionary(payload, on: socket)
    }

    private func sendJSONDictionary(_ dict: [String: Any], on socket: URLSessionWebSocketTask) {
        guard let data = try? JSONSerialization.data(withJSONObject: dict),
              let text = String(data: data, encoding: .utf8) else { return }
        socket.send(.string(text)) { _ in }
    }

    private func handleAXProxyIfNeeded(_ data: Data, on socket: URLSessionWebSocketTask) -> Bool {
        guard let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              (json["type"] as? String) == "ax_proxy_request",
              let requestID = json["request_id"] as? String,
              let command = json["command"] as? String else {
            return false
        }
        let paramsData: Data
        if let paramsObj = json["params"],
           JSONSerialization.isValidJSONObject(paramsObj),
           let encoded = try? JSONSerialization.data(withJSONObject: paramsObj) {
            paramsData = encoded
        } else {
            paramsData = Data("{}".utf8)
        }
        Task.detached(priority: .userInitiated) {
            let params = (try? JSONSerialization.jsonObject(with: paramsData) as? [String: Any]) ?? [:]
            let result = BibAppAXExecutor.handleProxyRequest(command: command, params: params)
            let response: [String: Any] = [
                "type": "ax_proxy_response",
                "request_id": requestID,
                "result": result
            ]
            guard let outData = try? JSONSerialization.data(withJSONObject: response),
                  let outText = String(data: outData, encoding: .utf8) else { return }
            await MainActor.run {
                socket.send(.string(outText)) { _ in }
            }
        }
        return true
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
                        announceClientHello()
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

                    if handleAXProxyIfNeeded(payloadData, on: socket) {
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
