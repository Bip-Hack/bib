import Foundation
import os
import PlovCore

struct WhisperTranscriptionOutput: Sendable, Equatable {
    var text: String
    var detectedLanguage: String?
    var inferenceMs: Int
    var backend: String
}

enum DictationWhisperError: LocalizedError, Sendable {
    case binaryMissing
    case modelMissing(String)
    case serverStartFailed(String)
    case inferenceFailed(String)

    var errorDescription: String? {
        switch self {
        case .binaryMissing:
            "Neither whisper-server nor whisper-cli was found. Install with `brew install whisper-cpp`."
        case .modelMissing(let path):
            "Whisper model not found at \(path)."
        case .serverStartFailed(let reason):
            "Local whisper-server failed to start: \(reason)"
        case .inferenceFailed(let reason):
            "Local Whisper transcription failed: \(reason)"
        }
    }
}

/// Supervised local `whisper.cpp` inference worker modeled after Handy's `EngineSupervisor`
/// (MIT License, Copyright (c) 2025 CJ Pais).
///
/// Design:
/// - Runs `whisper-server` as an isolated child process bound strictly to `127.0.0.1` so the
///   Whisper model stays warm on Apple Silicon Metal GPU between dictations (~300-700 ms per
///   utterance instead of paying ~1.3 s model-load overhead every time).
/// - Automatically unloads (terminates) the worker after `idleUnloadSeconds` of inactivity so
///   100% of GPU and unified memory returns to macOS (critical on 16 GB Apple Silicon Macs).
/// - Automatically retries in CPU-only mode (`--no-gpu`) if the Metal worker crashes.
/// - Falls back to one-shot `whisper-cli` if `whisper-server` is not installed.
actor DictationWhisperEngine {
    private let logger = Logger(subsystem: "dev.plov.app", category: "DictationWhisper")

    private var serverProcess: Process?
    private var loadedModelPath: String?
    private var loadedPort: Int = 8178
    private var loadedUseGPU: Bool = true
    private var idleUnloadTask: Task<Void, Never>?
    private var currentIdleUnloadSeconds: Int = 300

    private struct ServerJSONResponse: Decodable {
        let text: String?
        let language: String?
        let detected_language: String?
    }

    // MARK: - Lifecycle

    /// Pre-warms `whisper-server` in the background (called right when recording starts so the
    /// model finishes loading while the user is still speaking).
    func warmUp(
        modelURL: URL,
        port: Int,
        useGPU: Bool,
        idleUnloadSeconds: Int
    ) async {
        currentIdleUnloadSeconds = max(0, idleUnloadSeconds)
        guard Self.discoverBinary(named: "whisper-server", envKey: "BIB_WHISPER_SERVER_BIN") != nil else {
            return
        }
        do {
            try await ensureServerRunning(modelURL: modelURL, port: port, useGPU: useGPU)
            scheduleIdleUnload()
        } catch {
            logger.debug("Whisper warmup deferred: \(error.localizedDescription, privacy: .public)")
        }
    }

    func transcribe(
        wavData: Data,
        modelURL: URL,
        language: DictationLanguage,
        port: Int,
        useGPU: Bool,
        idleUnloadSeconds: Int,
        initialPrompt: String? = nil
    ) async throws -> WhisperTranscriptionOutput {
        guard FileManager.default.fileExists(atPath: modelURL.path) else {
            throw DictationWhisperError.modelMissing(modelURL.path)
        }
        currentIdleUnloadSeconds = max(0, idleUnloadSeconds)

        if Self.discoverBinary(named: "whisper-server", envKey: "BIB_WHISPER_SERVER_BIN") != nil {
            do {
                let output = try await transcribeViaServer(
                    wavData: wavData,
                    modelURL: modelURL,
                    language: language,
                    port: port,
                    useGPU: useGPU,
                    initialPrompt: initialPrompt
                )
                scheduleIdleUnload()
                return output
            } catch {
                logger.notice("whisper-server failed (\(error.localizedDescription, privacy: .public)); attempting recovery")
                terminateServer()

                // Retry once in CPU-only mode if GPU mode failed, matching Handy's supervisor fallback.
                if useGPU {
                    if let cpuOutput = try? await transcribeViaServer(
                        wavData: wavData,
                        modelURL: modelURL,
                        language: language,
                        port: port,
                        useGPU: false,
                        initialPrompt: initialPrompt
                    ) {
                        scheduleIdleUnload()
                        return cpuOutput
                    }
                    terminateServer()
                }
            }
        }

        // Fallback to one-shot `whisper-cli`.
        return try await transcribeViaCLI(
            wavData: wavData,
            modelURL: modelURL,
            language: language,
            useGPU: useGPU,
            initialPrompt: initialPrompt
        )
    }

    func unload() {
        idleUnloadTask?.cancel()
        idleUnloadTask = nil
        terminateServer()
    }

    // MARK: - Persistent whisper-server Path

    private func transcribeViaServer(
        wavData: Data,
        modelURL: URL,
        language: DictationLanguage,
        port: Int,
        useGPU: Bool,
        initialPrompt: String?
    ) async throws -> WhisperTranscriptionOutput {
        try await ensureServerRunning(modelURL: modelURL, port: port, useGPU: useGPU)

        let startNs = DispatchTime.now().uptimeNanoseconds
        let url = URL(string: "http://127.0.0.1:\(loadedPort)/inference")!
        let boundary = "BibWhisperBoundary-\(UUID().uuidString)"

        var body = Data()
        func appendField(_ name: String, _ value: String) {
            body.append("--\(boundary)\r\n".data(using: .utf8)!)
            body.append("Content-Disposition: form-data; name=\"\(name)\"\r\n\r\n".data(using: .utf8)!)
            body.append("\(value)\r\n".data(using: .utf8)!)
        }

        body.append("--\(boundary)\r\n".data(using: .utf8)!)
        body.append("Content-Disposition: form-data; name=\"file\"; filename=\"dictation.wav\"\r\n".data(using: .utf8)!)
        body.append("Content-Type: audio/wav\r\n\r\n".data(using: .utf8)!)
        body.append(wavData)
        body.append("\r\n".data(using: .utf8)!)

        appendField("language", language.whisperCode)
        appendField("response_format", "json")
        appendField("temperature", "0.0")
        appendField("temperature_inc", "0.2")
        if let initialPrompt, !initialPrompt.isEmpty {
            appendField("prompt", initialPrompt)
        }
        body.append("--\(boundary)--\r\n".data(using: .utf8)!)

        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
        request.timeoutInterval = 45
        request.httpBody = body

        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse, (200...299).contains(http.statusCode) else {
            let code = (response as? HTTPURLResponse)?.statusCode ?? -1
            let snippet = String(data: data.prefix(240), encoding: .utf8) ?? ""
            throw DictationWhisperError.inferenceFailed("HTTP \(code) \(snippet)")
        }

        let elapsedMs = Int((DispatchTime.now().uptimeNanoseconds - startNs) / 1_000_000)
        if let parsed = try? JSONDecoder().decode(ServerJSONResponse.self, from: data) {
            return WhisperTranscriptionOutput(
                text: (parsed.text ?? "").trimmingCharacters(in: .whitespacesAndNewlines),
                detectedLanguage: parsed.detected_language ?? parsed.language,
                inferenceMs: elapsedMs,
                backend: loadedUseGPU ? "whisper-server (Metal)" : "whisper-server (CPU)"
            )
        }

        let rawText = (String(data: data, encoding: .utf8) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        return WhisperTranscriptionOutput(
            text: rawText,
            detectedLanguage: nil,
            inferenceMs: elapsedMs,
            backend: loadedUseGPU ? "whisper-server (Metal)" : "whisper-server (CPU)"
        )
    }

    private func ensureServerRunning(modelURL: URL, port: Int, useGPU: Bool) async throws {
        if let proc = serverProcess,
           proc.isRunning,
           loadedModelPath == modelURL.path,
           loadedPort == port,
           loadedUseGPU == useGPU,
           await isServerResponsive(port: port) {
            return
        }

        terminateServer()

        guard let binary = Self.discoverBinary(named: "whisper-server", envKey: "BIB_WHISPER_SERVER_BIN") else {
            throw DictationWhisperError.binaryMissing
        }

        let threads = max(4, min(8, ProcessInfo.processInfo.activeProcessorCount - 2))
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: binary)
        var args: [String] = [
            "--host", "127.0.0.1",
            "--port", String(port),
            "--model", modelURL.path,
            "--threads", String(threads),
            "--beam-size", "1",
            "--best-of", "1",
            "--no-timestamps",
            "--suppress-nst",
            "--flash-attn",
        ]
        if !useGPU {
            args.append("--no-gpu")
        }
        proc.arguments = args
        proc.standardOutput = FileHandle.nullDevice
        proc.standardError = FileHandle.nullDevice

        do {
            try proc.run()
        } catch {
            throw DictationWhisperError.serverStartFailed(error.localizedDescription)
        }

        serverProcess = proc
        loadedModelPath = modelURL.path
        loadedPort = port
        loadedUseGPU = useGPU

        // Wait up to 15 seconds for Metal shader/model init to accept HTTP requests.
        let deadline = Date().addingTimeInterval(15.0)
        while Date() < deadline {
            if !proc.isRunning {
                let code = proc.terminationStatus
                terminateServer()
                throw DictationWhisperError.serverStartFailed("exited early with status \(code)")
            }
            if await isServerResponsive(port: port) {
                logger.info(
                    "whisper-server ready on 127.0.0.1:\(port, privacy: .public) (model=\(modelURL.lastPathComponent, privacy: .public), gpu=\(useGPU, privacy: .public))"
                )
                return
            }
            try? await Task.sleep(for: .milliseconds(120))
        }

        terminateServer()
        throw DictationWhisperError.serverStartFailed("timed out waiting for local HTTP readiness")
    }

    private func isServerResponsive(port: Int) async -> Bool {
        let healthURL = URL(string: "http://127.0.0.1:\(port)/health")!
        var req = URLRequest(url: healthURL)
        req.timeoutInterval = 0.6
        if let (_, resp) = try? await URLSession.shared.data(for: req),
           let http = resp as? HTTPURLResponse,
           (200...499).contains(http.statusCode) {
            return true
        }
        return false
    }

    private func scheduleIdleUnload() {
        idleUnloadTask?.cancel()
        idleUnloadTask = nil
        let seconds = currentIdleUnloadSeconds
        guard seconds > 0 else { return }
        idleUnloadTask = Task { [weak self] in
            try? await Task.sleep(for: .seconds(seconds))
            guard !Task.isCancelled, let self else { return }
            await self.unloadIfIdle()
        }
    }

    private func unloadIfIdle() {
        logger.info("Unloading idle whisper-server after \(self.currentIdleUnloadSeconds, privacy: .public)s to return GPU/RAM")
        terminateServer()
    }

    private func terminateServer() {
        if let proc = serverProcess {
            if proc.isRunning {
                proc.terminate()
            }
        }
        serverProcess = nil
        loadedModelPath = nil
    }

    // MARK: - One-Shot whisper-cli Fallback

    private func transcribeViaCLI(
        wavData: Data,
        modelURL: URL,
        language: DictationLanguage,
        useGPU: Bool,
        initialPrompt: String?
    ) async throws -> WhisperTranscriptionOutput {
        guard let binary = Self.discoverBinary(named: "whisper-cli", envKey: "BIB_WHISPER_BIN")
            ?? Self.discoverBinary(named: "whisper-cli", envKey: "PLOV_WHISPER_BIN") else {
            throw DictationWhisperError.binaryMissing
        }

        let tmpURL = FileManager.default.temporaryDirectory
            .appendingPathComponent("bib-dictation-\(UUID().uuidString).wav")
        try wavData.write(to: tmpURL)
        defer { try? FileManager.default.removeItem(at: tmpURL) }

        let threads = max(4, min(8, ProcessInfo.processInfo.activeProcessorCount - 2))
        var args: [String] = [
            "-m", modelURL.path,
            "-f", tmpURL.path,
            "-t", String(threads),
            "-bs", "1",
            "-bo", "1",
            "--no-timestamps",
            "-nt",
            "-sns",
            "-l", language.whisperCode,
        ]
        if !useGPU {
            args.append("-ng")
        }
        if let initialPrompt, !initialPrompt.isEmpty {
            args.append(contentsOf: ["--prompt", initialPrompt])
        }

        let cliArgs = args
        let startNs = DispatchTime.now().uptimeNanoseconds
        let text: String = try await withCheckedThrowingContinuation { continuation in
            DispatchQueue.global(qos: .userInitiated).async {
                let proc = Process()
                proc.executableURL = URL(fileURLWithPath: binary)
                proc.arguments = cliArgs
                let stdoutPipe = Pipe()
                proc.standardOutput = stdoutPipe
                proc.standardError = FileHandle.nullDevice
                do {
                    try proc.run()
                    proc.waitUntilExit()
                    let raw = stdoutPipe.fileHandleForReading.readDataToEndOfFile()
                    let output = String(data: raw, encoding: .utf8) ?? ""
                    let cleaned = output
                        .split(whereSeparator: \.isNewline)
                        .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
                        .filter { !$0.isEmpty }
                        .joined(separator: " ")
                    continuation.resume(returning: cleaned)
                } catch {
                    continuation.resume(throwing: DictationWhisperError.inferenceFailed(error.localizedDescription))
                }
            }
        }
        let elapsedMs = Int((DispatchTime.now().uptimeNanoseconds - startNs) / 1_000_000)
        return WhisperTranscriptionOutput(
            text: text,
            detectedLanguage: nil,
            inferenceMs: elapsedMs,
            backend: "whisper-cli"
        )
    }

    // MARK: - Binary Discovery

    nonisolated static func discoverBinary(named name: String, envKey: String) -> String? {
        let env = ProcessInfo.processInfo.environment
        let bundleBin = Bundle.main.resourceURL?.appendingPathComponent("bin/\(name)").path
        let candidates = [
            env[envKey],
            bundleBin,
            "/opt/homebrew/bin/\(name)",
            "/usr/local/bin/\(name)",
        ].compactMap { $0 }

        let fm = FileManager.default
        return candidates.first { fm.isExecutableFile(atPath: $0) }
    }
}
