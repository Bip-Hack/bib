import Foundation
import PlovCore

/// Loopback HTTP client for driving the local Plov FastAPI engine (`/api/command`, `/api/teach`, `/api/actions/{id}/approve|cancel`).
enum PlovEngineHTTPClient {
    struct CommandPayload: Encodable {
        let prompt: String
        let dry_run: Bool
        let confirmed: Bool
        let require_approval: Bool
        let teach_mode: Bool?
        let pid: Int32?
        let lasso_rect: TargetRect?
        let compare: Bool?
    }

    struct CompareTogglePayload: Encodable {
        let enabled: Bool?
    }

    struct CompareStatusResponse: Decodable, Sendable {
        let enabled: Bool?
        let compare_mode: Bool?
        let trained_available: Bool?
        let trained_fallback_to_base: Bool?
        let scoreboard: CompareScoreboard?
        let compare_scoreboard: CompareScoreboard?

        var resolvedEnabled: Bool? { enabled ?? compare_mode }
        var resolvedScoreboard: CompareScoreboard? { scoreboard ?? compare_scoreboard }
    }

    struct TeachPayload: Encodable {
        let prompt: String
        let max_steps: Int
        let pid: Int32?
    }

    struct ApprovePayload: Encodable {
        let confirmed: Bool
    }

    struct VoiceTogglePayload: Encodable {
        let enabled: Bool?
    }

    struct SpicyTogglePayload: Encodable {
        let spicy_mode: Bool?
    }

    struct VoiceStreamTurnPayload: Encodable {
        let prompt: String
        let include_screen: Bool
        let pid: Int32?
        let lasso_rect: TargetRect?
        let voice_enabled: Bool?
        let play: Bool
        let stream: Bool
        let speech_end_epoch_ms: Double?
    }

    struct VoiceStreamChunk: Decodable, Sendable {
        let type: String
        let delta: String?
        let text: String?
        let sentence: String?
        let model: String?
        let provider: String?
        let first_audio_ms: Double?
        let first_token_ms: Double?
        let total_llm_ms: Double?
        let target_rect: TargetRect?
        let target_label: String?
        let app: String?
        let error: String?
    }

    struct VoiceStatusResponse: Decodable, Sendable {
        let enabled: Bool?
        let voice_enabled: Bool?
        let mode: String?
        let voice_mode: String?
        let active_provider: String?
        let voice_provider: String?
        let speaking: Bool?
        let voice_speaking: Bool?
        let spicy_mode: Bool?
        let spicy: Bool?
        let active_tier: String?
        let compare_mode: Bool?
        let trained_available: Bool?
        let trained_fallback_to_base: Bool?
        let compare_scoreboard: CompareScoreboard?

        var resolvedEnabled: Bool? {
            voice_enabled ?? enabled
        }

        var resolvedMode: String? {
            voice_mode ?? mode
        }

        var resolvedProvider: String? {
            voice_provider ?? active_provider
        }

        var resolvedSpeaking: Bool? {
            voice_speaking ?? speaking
        }

        var resolvedSpicyMode: Bool? {
            spicy_mode ?? spicy
        }
    }

    static func toggleSpicyMode(baseURL: URL, spicyMode: Bool? = nil) async -> VoiceStatusResponse? {
        let url = baseURL.appendingPathComponent("api/persona/spicy")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 4.0
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try? JSONEncoder().encode(SpicyTogglePayload(spicy_mode: spicyMode))
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse,
              (200..<300).contains(http.statusCode) else {
            return nil
        }
        return try? JSONDecoder().decode(VoiceStatusResponse.self, from: data)
    }

    static func toggleCompareMode(baseURL: URL, enabled: Bool? = nil) async -> CompareStatusResponse? {
        let url = baseURL.appendingPathComponent("api/compare/toggle")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 4.0
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try? JSONEncoder().encode(CompareTogglePayload(enabled: enabled))
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse,
              (200..<300).contains(http.statusCode) else {
            return nil
        }
        return try? JSONDecoder().decode(CompareStatusResponse.self, from: data)
    }

    static func resetCompareScoreboard(baseURL: URL) async -> CompareStatusResponse? {
        let url = baseURL.appendingPathComponent("api/compare/reset")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 4.0
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse,
              (200..<300).contains(http.statusCode) else {
            return nil
        }
        return try? JSONDecoder().decode(CompareStatusResponse.self, from: data)
    }

    static func previewCompare(baseURL: URL) async -> PlovEvent? {
        let url = baseURL.appendingPathComponent("api/compare/preview")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 5.0
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = Data("{\"use_live_ax\":true}".utf8)
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse,
              (200..<300).contains(http.statusCode) else {
            return nil
        }
        return try? JSONDecoder().decode(PlovEvent.self, from: data)
    }

    static func fetchHealthVoiceState(baseURL: URL) async -> VoiceStatusResponse? {
        let url = baseURL.appendingPathComponent("api/health")
        var request = URLRequest(url: url)
        request.httpMethod = "GET"
        request.timeoutInterval = 3.0
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse,
              (200..<300).contains(http.statusCode) else {
            return nil
        }
        return try? JSONDecoder().decode(VoiceStatusResponse.self, from: data)
    }

    static func toggleVoice(baseURL: URL, enabled: Bool? = nil) async -> VoiceStatusResponse? {
        let url = baseURL.appendingPathComponent("api/voice/toggle")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 4.0
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try? JSONEncoder().encode(VoiceTogglePayload(enabled: enabled))
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse,
              (200..<300).contains(http.statusCode) else {
            return nil
        }
        return try? JSONDecoder().decode(VoiceStatusResponse.self, from: data)
    }

    static func stopVoicePlayback(baseURL: URL) async {
        let url = baseURL.appendingPathComponent("api/voice/stop")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 3.0
        _ = try? await URLSession.shared.data(for: request)
    }

    static func streamVoiceTurn(
        baseURL: URL,
        prompt: String,
        voiceEnabled: Bool?,
        speechEndEpochMs: Double?,
        includeScreen: Bool = false,
        pid: Int32? = nil,
        lassoRect: TargetRect? = nil,
        onEvent: @escaping @MainActor (VoiceStreamChunk) -> Void
    ) async throws {
        let url = baseURL.appendingPathComponent("api/voice/stream-turn")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 45.0
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("text/event-stream", forHTTPHeaderField: "Accept")
        request.httpBody = try JSONEncoder().encode(
            VoiceStreamTurnPayload(
                prompt: prompt,
                include_screen: includeScreen || lassoRect != nil,
                pid: pid,
                lasso_rect: lassoRect,
                voice_enabled: voiceEnabled,
                play: true,
                stream: true,
                speech_end_epoch_ms: speechEndEpochMs
            )
        )

        let (bytes, response) = try await URLSession.shared.bytes(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw URLError(.badServerResponse)
        }
        guard (200..<300).contains(http.statusCode) else {
            throw NSError(
                domain: "PlovEngineHTTP",
                code: http.statusCode,
                userInfo: [NSLocalizedDescriptionKey: "Voice stream returned HTTP \(http.statusCode)"]
            )
        }

        let decoder = JSONDecoder()
        for try await line in bytes.lines {
            try Task.checkCancellation()
            let trimmed = line.trimmingCharacters(in: .whitespacesAndNewlines)
            guard trimmed.hasPrefix("data:") else { continue }
            let jsonText = trimmed.dropFirst(5).trimmingCharacters(in: .whitespaces)
            guard !jsonText.isEmpty, jsonText != "[DONE]" else { continue }
            if let chunk = try? decoder.decode(VoiceStreamChunk.self, from: Data(jsonText.utf8)) {
                await onEvent(chunk)
            }
        }
    }

    static func submitCommand(
        baseURL: URL,
        prompt: String,
        pid: Int32?,
        requireApproval: Bool = true,
        teachMode: Bool? = nil,
        lassoRect: TargetRect? = nil,
        compare: Bool? = nil
    ) async throws -> PlovEvent {
        let url = baseURL.appendingPathComponent("api/command")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 30.0
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(
            CommandPayload(
                prompt: prompt,
                dry_run: false,
                confirmed: false,
                require_approval: requireApproval,
                teach_mode: teachMode,
                pid: pid,
                lasso_rect: lassoRect,
                compare: compare
            )
        )

        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw URLError(.badServerResponse)
        }
        guard (200..<300).contains(http.statusCode) else {
            let bodyText = String(data: data, encoding: .utf8) ?? "HTTP \(http.statusCode)"
            throw NSError(
                domain: "PlovEngineHTTP",
                code: http.statusCode,
                userInfo: [NSLocalizedDescriptionKey: bodyText]
            )
        }
        return try JSONDecoder().decode(PlovEvent.self, from: data)
    }

    static func submitTeach(
        baseURL: URL,
        prompt: String,
        pid: Int32?,
        maxSteps: Int = 4
    ) async throws -> PlovEvent {
        let url = baseURL.appendingPathComponent("api/teach")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 30.0
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(
            TeachPayload(prompt: prompt, max_steps: maxSteps, pid: pid)
        )

        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw URLError(.badServerResponse)
        }
        guard (200..<300).contains(http.statusCode) else {
            let bodyText = String(data: data, encoding: .utf8) ?? "HTTP \(http.statusCode)"
            throw NSError(
                domain: "PlovEngineHTTP",
                code: http.statusCode,
                userInfo: [NSLocalizedDescriptionKey: bodyText]
            )
        }
        return try JSONDecoder().decode(PlovEvent.self, from: data)
    }

    static func advanceTeach(baseURL: URL, sessionId: String) async {
        let url = baseURL.appendingPathComponent("api/teach/\(sessionId)/advance")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 5.0
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = Data("{}".utf8)
        _ = try? await URLSession.shared.data(for: request)
    }

    static func clearTeach(baseURL: URL, sessionId: String? = nil) async {
        let path = if let sessionId, !sessionId.isEmpty {
            "api/teach/\(sessionId)/clear"
        } else {
            "api/teach/clear"
        }
        let url = baseURL.appendingPathComponent(path)
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 5.0
        _ = try? await URLSession.shared.data(for: request)
    }

    static func approveAction(baseURL: URL, actionId: String, confirmed: Bool = true) async throws -> PlovEvent {
        let url = baseURL.appendingPathComponent("api/actions/\(actionId)/approve")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 15.0
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(ApprovePayload(confirmed: confirmed))

        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse, (200..<300).contains(http.statusCode) else {
            let bodyText = String(data: data, encoding: .utf8) ?? "Approve failed"
            throw NSError(
                domain: "PlovEngineHTTP",
                code: (response as? HTTPURLResponse)?.statusCode ?? 500,
                userInfo: [NSLocalizedDescriptionKey: bodyText]
            )
        }
        return try JSONDecoder().decode(PlovEvent.self, from: data)
    }

    static func cancelAction(baseURL: URL, actionId: String) async {
        let url = baseURL.appendingPathComponent("api/actions/\(actionId)/cancel")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 5.0
        _ = try? await URLSession.shared.data(for: request)
    }
}
