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
        var twofa_request_id: String? = nil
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
        // `/api/health` extras read by the control room (all optional, older engines omit them).
        var voice_online_configured: Bool? = nil
        var online_research_enabled: Bool? = nil
        var tavily_configured: Bool? = nil
        var llama_model: String? = nil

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

    static func clearDrawing(baseURL: URL) async {
        let url = baseURL.appendingPathComponent("api/draw/clear")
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
        compare: Bool? = nil,
        confirmed: Bool = false
    ) async throws -> PlovEvent {
        let url = baseURL.appendingPathComponent("api/command")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 45.0
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(
            CommandPayload(
                prompt: prompt,
                dry_run: false,
                confirmed: confirmed,
                require_approval: requireApproval && !confirmed,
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

    static func approveAction(
        baseURL: URL,
        actionId: String,
        confirmed: Bool = true,
        twofaRequestId: String? = nil
    ) async throws -> PlovEvent {
        let url = baseURL.appendingPathComponent("api/actions/\(actionId)/approve")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 15.0
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(ApprovePayload(confirmed: confirmed, twofa_request_id: twofaRequestId))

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

    // MARK: - Settings, Models, Cloud Brain & History APIs

    struct SettingsSyncResponse: Decodable, Sendable {
        let ok: Bool?
        let cloud_brain: BibCloudBrainStatus?
    }

    struct CloudKeyPayload: Encodable {
        let provider: String
        let api_key: String
    }

    struct CloudNetworkPayload: Encodable {
        let online: Bool
        let reason: String
    }

    struct CloudNetworkResponse: Decodable, Sendable {
        let ok: Bool?
        let changed: Bool?
        let cloud_brain: BibCloudBrainStatus?
    }

    struct CloudTestResponse: Decodable, Sendable {
        let ok: Bool
        let online: Bool?
        let message: String?
        let error: String?
        let latency_ms: Double?
        let rate_limited: Bool?
        let status: BibCloudBrainStatus?
    }

    struct MemoryClearResponse: Decodable, Sendable {
        let ok: Bool?
        let cleared: Bool?
        let remaining_actions: Int?
    }

    static func pushSettings(
        baseURL: URL,
        payload: BibSettingsEnginePayload
    ) async -> SettingsSyncResponse? {
        let url = baseURL.appendingPathComponent("api/settings")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 4.0
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try? JSONEncoder().encode(payload)
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse,
              (200..<300).contains(http.statusCode) else {
            return nil
        }
        return try? JSONDecoder().decode(SettingsSyncResponse.self, from: data)
    }

    static func pushCloudAPIKey(
        baseURL: URL,
        provider: BibCloudProvider,
        apiKey: String
    ) async -> SettingsSyncResponse? {
        let url = baseURL.appendingPathComponent("api/cloud/key")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 4.0
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try? JSONEncoder().encode(
            CloudKeyPayload(provider: provider.rawValue, api_key: apiKey)
        )
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse,
              (200..<300).contains(http.statusCode) else {
            return nil
        }
        return try? JSONDecoder().decode(SettingsSyncResponse.self, from: data)
    }

    static func clearCloudAPIKey(
        baseURL: URL,
        provider: BibCloudProvider
    ) async -> SettingsSyncResponse? {
        var comps = URLComponents(url: baseURL.appendingPathComponent("api/cloud/key"), resolvingAgainstBaseURL: false)
        comps?.queryItems = [URLQueryItem(name: "provider", value: provider.rawValue)]
        guard let url = comps?.url else { return nil }
        var request = URLRequest(url: url)
        request.httpMethod = "DELETE"
        request.timeoutInterval = 4.0
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse,
              (200..<300).contains(http.statusCode) else {
            return nil
        }
        return try? JSONDecoder().decode(SettingsSyncResponse.self, from: data)
    }

    static func notifyCloudNetwork(
        baseURL: URL,
        online: Bool,
        reason: String
    ) async -> CloudNetworkResponse? {
        let url = baseURL.appendingPathComponent("api/cloud/network")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 3.0
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try? JSONEncoder().encode(
            CloudNetworkPayload(online: online, reason: reason)
        )
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse,
              (200..<300).contains(http.statusCode) else {
            return nil
        }
        return try? JSONDecoder().decode(CloudNetworkResponse.self, from: data)
    }

    struct CloudTestPayload: Encodable {
        let provider: String?
        let model: String?
    }

    static func testCloudConnection(
        baseURL: URL,
        provider: BibCloudProvider? = nil,
        model: String? = nil
    ) async -> CloudTestResponse? {
        let url = baseURL.appendingPathComponent("api/cloud/test")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 12.0
        if provider != nil || model != nil {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try? JSONEncoder().encode(
                CloudTestPayload(provider: provider?.rawValue, model: model)
            )
        }
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse,
              (200..<300).contains(http.statusCode) else {
            return nil
        }
        return try? JSONDecoder().decode(CloudTestResponse.self, from: data)
    }

    static func fetchModelsStatus(baseURL: URL) async -> BibModelsStatusResponse? {
        let url = baseURL.appendingPathComponent("api/models/status")
        var request = URLRequest(url: url)
        request.httpMethod = "GET"
        request.timeoutInterval = 4.0
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse,
              (200..<300).contains(http.statusCode) else {
            return nil
        }
        return try? JSONDecoder().decode(BibModelsStatusResponse.self, from: data)
    }

    static func fetchHistory(baseURL: URL, limit: Int = 40) async -> BibHistoryResponse? {
        var comps = URLComponents(url: baseURL.appendingPathComponent("api/history"), resolvingAgainstBaseURL: false)
        comps?.queryItems = [URLQueryItem(name: "limit", value: String(limit))]
        guard let url = comps?.url else { return nil }
        var request = URLRequest(url: url)
        request.httpMethod = "GET"
        request.timeoutInterval = 4.0
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse,
              (200..<300).contains(http.statusCode) else {
            return nil
        }
        return try? JSONDecoder().decode(BibHistoryResponse.self, from: data)
    }

    static func clearClickHouseMemory(baseURL: URL) async -> MemoryClearResponse? {
        let url = baseURL.appendingPathComponent("api/memory/clear")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 5.0
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse,
              (200..<300).contains(http.statusCode) else {
            return nil
        }
        return try? JSONDecoder().decode(MemoryClearResponse.self, from: data)
    }

    // MARK: - Control room (stats, safety hold, research, voice engine, compare verdicts)

    /// Sends a small JSON request and returns the decoded JSON object, or nil when the engine
    /// is offline, slow, or answers with an error. Never throws: every caller has a fallback.
    private static func jsonObject(
        baseURL: URL,
        path: String,
        method: String,
        body: [String: Any]? = nil,
        timeout: TimeInterval
    ) async -> (status: Int, object: [String: Any])? {
        var request = URLRequest(url: baseURL.appendingPathComponent(path))
        request.httpMethod = method
        request.timeoutInterval = timeout
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try? JSONSerialization.data(withJSONObject: body)
        }
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse else {
            return nil
        }
        let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
        return (http.statusCode, object)
    }

    /// Local chDB telemetry for "On this Mac" (`GET /api/stats`).
    static func fetchStats(baseURL: URL) async -> BipLocalStats? {
        guard let result = await jsonObject(baseURL: baseURL, path: "api/stats", method: "GET", timeout: 1.6),
              (200..<300).contains(result.status) else {
            return nil
        }
        return BipLocalStats.parse(result.object)
    }

    struct TwoFAStart: Sendable, Equatable {
        let requestId: String
        /// Where the code went ("SMS to +49 ••• 21"), or how to get it in sandbox mode.
        let destination: String
        /// The code itself when the engine runs in sandbox / offline preview mode.
        let sandboxHint: String?
        /// False when the engine is unreachable and the local preview gate is used instead.
        let isLive: Bool
    }

    /// Starts a Vonage Verify challenge for a held action (`POST /api/2fa/start`).
    static func startTwoFA(
        baseURL: URL,
        actionId: String,
        reason: String,
        prompt: String,
        action: String
    ) async -> TwoFAStart? {
        let body: [String: Any] = [
            "action_id": String(actionId.prefix(128)),
            "reason": String((reason.isEmpty ? "High-risk action" : reason).prefix(500)),
            "prompt": prompt,
            "action": action.isEmpty ? "confirm_required" : action,
            "channel": "sms"
        ]
        guard let result = await jsonObject(baseURL: baseURL, path: "api/2fa/start", method: "POST", body: body, timeout: 6),
              (200..<300).contains(result.status) else {
            return nil
        }
        let object = result.object
        let requestId = (object["request_id"] as? String) ?? (object["verification_id"] as? String) ?? ""
        guard !requestId.isEmpty else { return nil }
        let hint = BipSafetyCode.sandboxHint(from: object)
        let sandbox = (object["sandbox_mode"] as? Bool) ?? (hint != nil)
        let masked = (object["masked_phone"] as? String) ?? (object["to"] as? String)
        let destination: String
        if let masked, !masked.isEmpty {
            destination = "Code sent to \(masked)"
        } else if sandbox {
            destination = "Sandbox: Vonage keys aren't set, so the engine made the code"
        } else {
            destination = "Code sent by SMS"
        }
        return TwoFAStart(requestId: requestId, destination: destination, sandboxHint: hint, isLive: true)
    }

    enum TwoFAVerdict: Sendable, Equatable {
        case verified
        case rejected(String)
        /// Engine unreachable: the caller falls back to the offline preview gate.
        case unreachable
    }

    /// Checks a 6-digit code (`POST /api/2fa/verify`).
    static func verifyTwoFA(baseURL: URL, requestId: String, code: String) async -> TwoFAVerdict {
        let body: [String: Any] = ["request_id": requestId, "code": code]
        guard let result = await jsonObject(baseURL: baseURL, path: "api/2fa/verify", method: "POST", body: body, timeout: 6) else {
            return .unreachable
        }
        let object = result.object
        if (200..<300).contains(result.status) {
            let verified = (object["verified"] as? Bool) ?? false
            if verified { return .verified }
            let message = (object["message"] as? String) ?? (object["error"] as? String) ?? "That code doesn't match."
            return .rejected(message)
        }
        if [400, 401, 403, 422].contains(result.status) {
            return .rejected((object["detail"] as? String) ?? "That code doesn't match.")
        }
        return .unreachable
    }

    /// Online research on or off (`POST /api/research/mode`). Returns the engine's view.
    static func setResearchMode(baseURL: URL, enabled: Bool) async -> (enabled: Bool, configured: Bool)? {
        guard let result = await jsonObject(baseURL: baseURL, path: "api/research/mode", method: "POST", body: ["enabled": enabled], timeout: 3),
              (200..<300).contains(result.status) else {
            return nil
        }
        return ((result.object["enabled"] as? Bool) ?? enabled, (result.object["configured"] as? Bool) ?? false)
    }

    /// Voice engine: `offline_phonon` (never leaves the Mac) or `online_gradium` (`POST /api/voice/mode`).
    static func setVoiceMode(baseURL: URL, mode: String) async -> VoiceStatusResponse? {
        var request = URLRequest(url: baseURL.appendingPathComponent("api/voice/mode"))
        request.httpMethod = "POST"
        request.timeoutInterval = 4.0
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try? JSONSerialization.data(withJSONObject: ["mode": mode])
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse,
              (200..<300).contains(http.statusCode) else {
            return nil
        }
        return try? JSONDecoder().decode(VoiceStatusResponse.self, from: data)
    }

    struct CompareVerdictResponse: Decodable, Sendable {
        let comparison: CompareResult?
        let scoreboard: CompareScoreboard?
    }

    /// Flips one side's verdict on stage (`POST /api/compare/verdict`).
    static func overrideCompareVerdict(
        baseURL: URL,
        roundId: String,
        side: String,
        correct: Bool
    ) async -> CompareVerdictResponse? {
        var body: [String: Any] = ["round_id": roundId]
        body[side == "base" ? "base_correct" : "bib_correct"] = correct
        var request = URLRequest(url: baseURL.appendingPathComponent("api/compare/verdict"))
        request.httpMethod = "POST"
        request.timeoutInterval = 4.0
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try? JSONSerialization.data(withJSONObject: body)
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse,
              (200..<300).contains(http.statusCode) else {
            return nil
        }
        return try? JSONDecoder().decode(CompareVerdictResponse.self, from: data)
    }

    /// Triggers SHA-256 verified download of BIP's Distil-trained ≤4B LoRA adapters (`POST /api/models/download-adapters`).
    static func downloadTunedAdapters(baseURL: URL, tier: String = "default") async -> Bool {
        var components = URLComponents(url: baseURL.appendingPathComponent("api/models/download-adapters"), resolvingAgainstBaseURL: false)
        components?.queryItems = [URLQueryItem(name: "tier", value: tier)]
        guard let url = components?.url else { return false }
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 300.0
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse,
              (200..<300).contains(http.statusCode),
              let obj = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else {
            return false
        }
        return (obj["ok"] as? Bool) ?? false
    }
}
