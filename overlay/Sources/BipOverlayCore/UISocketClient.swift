import Darwin
import Foundation
import os

public enum UISocketStreamItem: Sendable, Equatable {
    case connected
    case disconnected(String)
    case event(IPCEvent)
}

/// Unix Domain Socket (`AF_UNIX`, `SOCK_STREAM`) NDJSON client with automatic exponential backoff reconnect.
/// Strictly Unix domain sockets only — zero TCP ports, zero `0.0.0.0`.
public final class UISocketClient: Sendable {
    public let socketPath: String
    public let initialBackoffSeconds: Double
    public let maxBackoffSeconds: Double

    /// UI -> core command that arms utterance capture (push-to-talk), as one NDJSON line without the newline.
    public static let triggerListenLine = #"{"type":"trigger_listen"}"#

    /// UI -> core: Opt+B went down. The core listens until `releaseListenLine` (hold-to-talk).
    public static let holdListenLine = #"{"type":"trigger_listen","hold":true}"#

    /// UI -> core: Opt+B came up. The core ends the held capture and runs the turn.
    public static let releaseListenLine = #"{"type":"release_listen"}"#

    /// UI -> core command asking the core to shut down. Cores that do not know it ignore the line.
    public static let quitLine = #"{"type":"quit"}"#

    /// File descriptor of the open connection (`-1` while disconnected), shared by `events()` and `send`.
    private let connection = OSAllocatedUnfairLock<Int32>(initialState: -1)

    public static var defaultSocketPath: String {
        FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Caches/Bip/ui.sock")
            .path
    }

    public init(
        socketPath: String = UISocketClient.defaultSocketPath,
        initialBackoffSeconds: Double = 0.5,
        maxBackoffSeconds: Double = 2.0
    ) {
        self.socketPath = Self.expandTilde(socketPath)
        self.initialBackoffSeconds = max(0.05, initialBackoffSeconds)
        self.maxBackoffSeconds = max(initialBackoffSeconds, maxBackoffSeconds)
    }

    /// Streams NDJSON IPC events with automatic reconnect (`0.5s -> 2.0s` backoff) until cancelled.
    public func events() -> AsyncStream<UISocketStreamItem> {
        let path = socketPath
        let initialBackoff = initialBackoffSeconds
        let maxBackoff = maxBackoffSeconds
        let connection = self.connection

        return AsyncStream { continuation in
            let worker = Task.detached(priority: .userInitiated) {
                var backoff = initialBackoff

                while !Task.isCancelled {
                    switch Self.connectUnixSocket(path: path) {
                    case let .failure(error):
                        continuation.yield(.disconnected(error.message))
                        let sleepNs = UInt64(backoff * 1_000_000_000)
                        try? await Task.sleep(nanoseconds: sleepNs)
                        backoff = min(maxBackoff, backoff * 2.0)

                    case let .success(fd):
                        backoff = initialBackoff
                        connection.withLock { $0 = fd }
                        continuation.yield(.connected)
                        let disconnectReason = Self.readLoop(fd: fd, continuation: continuation)
                        // Closed under the lock, so `send` never writes to a closed or reused descriptor.
                        connection.withLock { current in
                            if current == fd { current = -1 }
                            Darwin.close(fd)
                        }
                        if Task.isCancelled { break }
                        continuation.yield(.disconnected(disconnectReason))
                        let sleepNs = UInt64(backoff * 1_000_000_000)
                        try? await Task.sleep(nanoseconds: sleepNs)
                        backoff = min(maxBackoff, backoff * 2.0)
                    }
                }
                continuation.finish()
            }

            continuation.onTermination = { _ in
                worker.cancel()
            }
        }
    }

    // MARK: - UI -> Core Commands

    private struct TextCommandPayload: Encodable, Sendable {
        let type = "text_command"
        let text: String
    }

    private struct ConfirmReplyPayload: Encodable, Sendable {
        let type = "confirm_reply"
        let actionId: String
        let approved: Bool

        private enum CodingKeys: String, CodingKey {
            case type
            case actionId = "action_id"
            case approved
        }
    }

    /// Encodes `{"type":"text_command","text":"..."}` as one compact NDJSON line (without trailing newline).
    public static func encodeTextCommandLine(_ text: String) -> String? {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return nil }
        return encodeJSONLine(TextCommandPayload(text: trimmed))
    }

    /// Encodes `{"type":"confirm_reply","action_id":"...","approved":true|false}` as one compact NDJSON line.
    public static func encodeConfirmReplyLine(actionId: String, approved: Bool) -> String? {
        encodeJSONLine(ConfirmReplyPayload(actionId: actionId, approved: approved))
    }

    /// Encodes `{"type":"always_listen","enabled":true|false}\n` as a single NDJSON line (no embedded newlines).
    public static func encodeAlwaysListenCommand(enabled: Bool) -> Data {
        let line = "{\"type\":\"always_listen\",\"enabled\":\(enabled ? "true" : "false")}\n"
        return Data(line.utf8)
    }

    private static func encodeJSONLine<T: Encodable>(_ payload: T) -> String? {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
        guard let data = try? encoder.encode(payload),
              let line = String(data: data, encoding: .utf8),
              !line.contains("\n")
        else {
            return nil
        }
        return line
    }

    /// Asks the core to start listening now: writes `{"type":"trigger_listen"}` plus a newline over the
    /// already-open `ui.sock` connection. Returns false when there is no open connection to write to.
    @discardableResult
    public func sendTriggerListen(hold: Bool = false) -> Bool {
        send(line: hold ? Self.holdListenLine : Self.triggerListenLine)
    }

    /// Hold-to-talk key released: writes `{"type":"release_listen"}`. False when there is no open connection.
    @discardableResult
    public func sendReleaseListen() -> Bool {
        send(line: Self.releaseListenLine)
    }

    /// Sends a typed command from the floating Command Bar (`{"type":"text_command","text":"..."}\n`).
    /// Returns false when `text` is empty or there is no open connection to write to.
    @discardableResult
    public func sendTextCommand(_ text: String) -> Bool {
        guard let line = Self.encodeTextCommandLine(text) else { return false }
        return send(line: line)
    }

    /// Sends the user's one-click confirmation decision (`{"type":"confirm_reply","action_id":"...","approved":...}\n`).
    /// Returns false when there is no open connection to write to.
    @discardableResult
    public func sendConfirmReply(actionId: String, approved: Bool) -> Bool {
        guard let line = Self.encodeConfirmReplyLine(actionId: actionId, approved: approved) else { return false }
        return send(line: line)
    }

    /// Toggles Hands-Free Mode (`always_listen`) in the core (`{"type":"always_listen","enabled":true|false}\n`).
    /// Returns false when there is no open connection to write to.
    @discardableResult
    public func sendAlwaysListen(enabled: Bool) -> Bool {
        send(data: Self.encodeAlwaysListenCommand(enabled: enabled))
    }

    /// Process id of the core that accepted the open `ui.sock` connection, or `nil` while disconnected.
    public func corePID() -> pid_t? {
        connection.withLock { fd in
            guard fd >= 0 else { return nil }
            var pid: pid_t = 0
            var length = socklen_t(MemoryLayout<pid_t>.size)
            guard getsockopt(fd, SOL_LOCAL, LOCAL_PEERPID, &pid, &length) == 0, pid > 1 else { return nil }
            return pid
        }
    }

    /// "Quit Bip": stops the core on the other end of the socket so the whole stage stack shuts down.
    /// Sends `{"type":"quit"}` and then SIGINT to the core process, which is what Ctrl+C in its terminal does.
    /// Returns false when there is no open connection.
    @discardableResult
    public func requestCoreShutdown() -> Bool {
        let sent = send(line: Self.quitLine)
        guard let pid = corePID(), pid != getpid() else { return sent }
        return Darwin.kill(pid, SIGINT) == 0 || sent
    }

    private func send(line: String) -> Bool {
        send(data: Data((line + "\n").utf8))
    }

    private func send(data: Data) -> Bool {
        let bytes = Array(data)
        return connection.withLock { fd in
            guard fd >= 0 else { return false }
            var offset = 0
            while offset < bytes.count {
                let written = bytes[offset...].withUnsafeBytes { Darwin.write(fd, $0.baseAddress, $0.count) }
                if written > 0 {
                    offset += written
                } else if written < 0, errno == EINTR {
                    continue
                } else {
                    return false // peer is gone (SO_NOSIGPIPE turns the signal into EPIPE)
                }
            }
            return true
        }
    }

    // MARK: - POSIX AF_UNIX Helpers

    private static func expandTilde(_ path: String) -> String {
        guard path.hasPrefix("~/") else { return path }
        let suffix = String(path.dropFirst(2))
        return FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent(suffix)
            .path
    }

    private struct ConnectError: Error, Sendable {
        let message: String
    }

    private static func connectUnixSocket(path: String) -> Result<Int32, ConnectError> {
        let fd = Darwin.socket(AF_UNIX, SOCK_STREAM, 0)
        guard fd >= 0 else {
            return .failure(ConnectError(message: "socket() failed: errno \(errno)"))
        }

        // Prevent SIGPIPE if peer closes unexpectedly.
        var noSigPipe: Int32 = 1
        _ = Darwin.setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &noSigPipe, socklen_t(MemoryLayout<Int32>.size))

        var addr = sockaddr_un()
        addr.sun_family = sa_family_t(AF_UNIX)
        let maxLen = MemoryLayout.size(ofValue: addr.sun_path)
        let pathBytes = Array(path.utf8)
        guard pathBytes.count < maxLen else {
            Darwin.close(fd)
            return .failure(ConnectError(message: "Unix socket path exceeds \(maxLen - 1) bytes"))
        }

        withUnsafeMutablePointer(to: &addr.sun_path) { ptr in
            ptr.withMemoryRebound(to: UInt8.self, capacity: maxLen) { dest in
                dest.initialize(repeating: 0, count: maxLen)
                for (i, byte) in pathBytes.enumerated() {
                    dest[i] = byte
                }
            }
        }

        let addrLen = socklen_t(MemoryLayout<sockaddr_un>.size)
        let result = withUnsafePointer(to: &addr) { ptr in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sockPtr in
                Darwin.connect(fd, sockPtr, addrLen)
            }
        }

        if result != 0 {
            let err = errno
            Darwin.close(fd)
            return .failure(ConnectError(message: "connect(\(path)) failed: errno \(err)"))
        }

        return .success(fd)
    }

    private static func readLoop(
        fd: Int32,
        continuation: AsyncStream<UISocketStreamItem>.Continuation
    ) -> String {
        var decoder = NDJSONLineDecoder()
        var readBuffer = [UInt8](repeating: 0, count: 4096)

        while !Task.isCancelled {
            var pfd = pollfd(fd: fd, events: Int16(POLLIN), revents: 0)
            let pollStatus = Darwin.poll(&pfd, 1, 200) // 200ms slices for fast Task cancellation
            if pollStatus == 0 {
                continue
            }
            if pollStatus < 0 {
                if errno == EINTR { continue }
                return "poll() failed: errno \(errno)"
            }

            if (pfd.revents & Int16(POLLIN)) != 0 {
                let bytesRead = Darwin.read(fd, &readBuffer, readBuffer.count)
                if bytesRead > 0 {
                    let chunk = Data(bytes: readBuffer, count: bytesRead)
                    for event in decoder.append(chunk) {
                        continuation.yield(.event(event))
                    }
                } else if bytesRead == 0 {
                    for event in decoder.flush() {
                        continuation.yield(.event(event))
                    }
                    return "peer closed socket"
                } else {
                    if errno == EINTR || errno == EAGAIN { continue }
                    return "read() failed: errno \(errno)"
                }
            } else if (pfd.revents & Int16(POLLHUP | POLLERR | POLLNVAL)) != 0 {
                for event in decoder.flush() {
                    continuation.yield(.event(event))
                }
                return "socket hangup"
            }
        }

        return "cancelled"
    }
}
