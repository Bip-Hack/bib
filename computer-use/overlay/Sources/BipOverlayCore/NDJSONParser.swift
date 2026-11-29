import Foundation

public enum NDJSONParseError: Error, Sendable, Equatable {
    case emptyLine
    case invalidUTF8
    case malformedJSON(String)
    case missingTypeField
    case unknownEventType(String)
}

/// Stateless NDJSON line parser for all 9 IPC_CONTRACT.md events + additive visual fields.
public struct NDJSONParser: Sendable {
    private struct TypeEnvelope: Decodable {
        let type: String?
    }

    public init() {}

    public func parseLine(_ line: String) -> Result<IPCEvent, NDJSONParseError> {
        let trimmed = line.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else {
            return .failure(.emptyLine)
        }
        guard let data = trimmed.data(using: .utf8) else {
            return .failure(.invalidUTF8)
        }
        return parseData(data)
    }

    public func parseData(_ data: Data) -> Result<IPCEvent, NDJSONParseError> {
        let decoder = JSONDecoder()
        let envelope: TypeEnvelope
        do {
            envelope = try decoder.decode(TypeEnvelope.self, from: data)
        } catch {
            return .failure(.malformedJSON(error.localizedDescription))
        }

        guard let eventType = envelope.type, !eventType.isEmpty else {
            return .failure(.missingTypeField)
        }

        do {
            switch eventType {
            case "status":
                return .success(.status(try decoder.decode(StatusEvent.self, from: data)))
            case "transcript":
                return .success(.transcript(try decoder.decode(TranscriptEvent.self, from: data)))
            case "tool_event":
                return .success(.toolEvent(try decoder.decode(ToolEvent.self, from: data)))
            case "latency":
                return .success(.latency(try decoder.decode(LatencyEvent.self, from: data)))
            case "confirm_request":
                return .success(.confirmRequest(try decoder.decode(ConfirmRequestEvent.self, from: data)))
            case "security_alert":
                return .success(.securityAlert(try decoder.decode(SecurityAlertEvent.self, from: data)))
            case "timer_update":
                return .success(.timerUpdate(try decoder.decode(TimerUpdateEvent.self, from: data)))
            case "answer_card":
                return .success(.answerCard(try decoder.decode(AnswerCardEvent.self, from: data)))
            case "telemetry_snapshot":
                return .success(.telemetrySnapshot(try decoder.decode(TelemetrySnapshotEvent.self, from: data)))
            case "always_listen_state":
                return .success(.alwaysListenState(try decoder.decode(AlwaysListenStateEvent.self, from: data)))
            case "guardrail":
                return .success(.guardrail(try decoder.decode(GuardrailEvent.self, from: data)))
            default:
                return .failure(.unknownEventType(eventType))
            }
        } catch {
            return .failure(.malformedJSON(error.localizedDescription))
        }
    }
}

/// Incremental NDJSON byte-stream framer resilient to partial socket reads and malformed lines.
public struct NDJSONLineDecoder: Sendable {
    private var buffer = Data()
    private let parser = NDJSONParser()
    private let maxLineBytes: Int

    public init(maxLineBytes: Int = 512 * 1024) {
        self.maxLineBytes = maxLineBytes
    }

    /// Appends raw bytes from a socket read and returns all successfully decoded events in order.
    /// Malformed or unknown lines are skipped without throwing or breaking subsequent frames.
    public mutating func append(_ chunk: Data) -> [IPCEvent] {
        buffer.append(chunk)
        var events: [IPCEvent] = []

        while let newlineIndex = buffer.firstIndex(of: 0x0A) { // '\n'
            let lineData = Data(buffer[buffer.startIndex..<newlineIndex])
            buffer.removeSubrange(buffer.startIndex...newlineIndex)

            let cleaned = stripTrailingCarriageReturn(lineData)
            guard !cleaned.isEmpty else { continue }
            if case let .success(event) = parser.parseData(cleaned) {
                events.append(event)
            }
        }

        // Prevent unbounded memory growth if a peer sends garbage without a newline.
        if buffer.count > maxLineBytes {
            buffer.removeAll(keepingCapacity: false)
        }

        return events
    }

    /// Flushes any trailing unterminated line (e.g., on EOF).
    public mutating func flush() -> [IPCEvent] {
        guard !buffer.isEmpty else { return [] }
        let remaining = stripTrailingCarriageReturn(buffer)
        buffer.removeAll(keepingCapacity: false)
        guard !remaining.isEmpty else { return [] }
        if case let .success(event) = parser.parseData(remaining) {
            return [event]
        }
        return []
    }

    private func stripTrailingCarriageReturn(_ data: Data) -> Data {
        if data.last == 0x0D { // '\r'
            return data.dropLast()
        }
        return data
    }
}
