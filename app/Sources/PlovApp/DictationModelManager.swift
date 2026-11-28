import Foundation
import Observation
import os
import PlovCore

enum DictationModelError: LocalizedError, Sendable {
    case downloadCancelled
    case downloadFailed(String)
    case invalidDownloadedFile(expectedMinBytes: Int64, actualBytes: Int64)
    case fileOperationFailed(String)

    var errorDescription: String? {
        switch self {
        case .downloadCancelled:
            "Whisper model download was cancelled."
        case .downloadFailed(let detail):
            "Whisper model download failed: \(detail)"
        case .invalidDownloadedFile(let expected, let actual):
            "Downloaded model file appears incomplete (\(actual) bytes, expected at least \(expected) bytes)."
        case .fileOperationFailed(let detail):
            "Could not save Whisper model: \(detail)"
        }
    }
}

/// Nonisolated URLSession download delegate bridging progress + completion safely into Swift 6
/// concurrency without capturing `@MainActor` isolation on URLSession delegate queues.
private final class ModelDownloadSessionDelegate: NSObject, URLSessionDownloadDelegate, @unchecked Sendable {
    private let lock = OSAllocatedUnfairLock(initialState: State())
    private let destinationURL: URL
    private let expectedBytes: Int64
    private let onProgress: @Sendable (Int64, Int64) -> Void

    private struct State {
        var continuation: CheckedContinuation<URL, Error>?
        var finished: Bool = false
    }

    init(
        destinationURL: URL,
        expectedBytes: Int64,
        onProgress: @escaping @Sendable (Int64, Int64) -> Void
    ) {
        self.destinationURL = destinationURL
        self.expectedBytes = expectedBytes
        self.onProgress = onProgress
    }

    func attach(continuation: CheckedContinuation<URL, Error>) {
        lock.withLock { $0.continuation = continuation }
    }

    private func finish(with result: Result<URL, Error>) {
        let cont: CheckedContinuation<URL, Error>? = lock.withLock { state in
            guard !state.finished else { return nil }
            state.finished = true
            let c = state.continuation
            state.continuation = nil
            return c
        }
        cont?.resume(with: result)
    }

    func urlSession(
        _ session: URLSession,
        downloadTask: URLSessionDownloadTask,
        didWriteData bytesWritten: Int64,
        totalBytesWritten: Int64,
        totalBytesExpectedToWrite: Int64
    ) {
        let total = totalBytesExpectedToWrite > 0 ? totalBytesExpectedToWrite : expectedBytes
        onProgress(totalBytesWritten, total)
    }

    func urlSession(
        _ session: URLSession,
        downloadTask: URLSessionDownloadTask,
        didFinishDownloadingTo location: URL
    ) {
        if let http = downloadTask.response as? HTTPURLResponse, !(200...299).contains(http.statusCode) {
            finish(with: .failure(DictationModelError.downloadFailed("HTTP \(http.statusCode)")))
            return
        }

        let fm = FileManager.default
        let partURL = destinationURL.appendingPathExtension("part")
        do {
            let parent = destinationURL.deletingLastPathComponent()
            try fm.createDirectory(at: parent, withIntermediateDirectories: true)
            try? fm.removeItem(at: partURL)
            try fm.moveItem(at: location, to: partURL)

            let attrs = try fm.attributesOfItem(atPath: partURL.path)
            let actualBytes = (attrs[.size] as? NSNumber)?.int64Value ?? 0
            // Sanity check: real ggml-large-v3-turbo weights are hundreds of MB (> 50 MB).
            let minBytes: Int64 = 50 * 1024 * 1024
            guard actualBytes >= minBytes else {
                try? fm.removeItem(at: partURL)
                finish(with: .failure(DictationModelError.invalidDownloadedFile(
                    expectedMinBytes: minBytes,
                    actualBytes: actualBytes
                )))
                return
            }

            try? fm.removeItem(at: destinationURL)
            try fm.moveItem(at: partURL, to: destinationURL)
            onProgress(actualBytes, actualBytes)
            finish(with: .success(destinationURL))
        } catch {
            try? fm.removeItem(at: partURL)
            finish(with: .failure(DictationModelError.fileOperationFailed(error.localizedDescription)))
        }
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        guard let error else { return }
        let nsError = error as NSError
        if nsError.domain == NSURLErrorDomain && nsError.code == NSURLErrorCancelled {
            finish(with: .failure(DictationModelError.downloadCancelled))
        } else {
            finish(with: .failure(DictationModelError.downloadFailed(error.localizedDescription)))
        }
    }
}

/// Manages local discovery, on-first-use downloading with progress, atomic replacement,
/// and deletion of `whisper.cpp` `ggml-large-v3-turbo` weights (ported from Handy's
/// `managers/model.rs` and `managers/model/download.rs`, MIT).
@MainActor
@Observable
final class DictationModelManager {
    private let logger = Logger(subsystem: "dev.plov.app", category: "DictationModel")
    private let modelsDirectory: URL

    private(set) var status: DictationModelStatus = .notDownloaded(variant: .largeV3TurboQ5_0)
    private var activeSession: URLSession?
    private var activeDownloadTask: URLSessionDownloadTask?
    private var activeDownloadVariant: WhisperModelVariant?

    init(modelsDirectory: URL? = nil) {
        self.modelsDirectory = modelsDirectory ?? Self.defaultModelsDirectory()
    }

    static func defaultModelsDirectory() -> URL {
        DictationSettingsStore.defaultAppSupportDirectory()
            .appendingPathComponent("models/whisper", isDirectory: true)
    }

    /// Search order for pre-installed `ggml-large-v3-turbo` weights so cached models in
    /// `~/.cache/whisper.cpp` or Bib's app-support folder work offline immediately.
    func searchDirectories() -> [URL] {
        let home = FileManager.default.homeDirectoryForCurrentUser
        return [
            modelsDirectory,
            home.appendingPathComponent(".cache/whisper.cpp", isDirectory: true),
            home.appendingPathComponent(".cache/whisper", isDirectory: true),
            home.appendingPathComponent(".cache/plov-models", isDirectory: true),
        ]
    }

    func refreshStatus(for preferredVariant: WhisperModelVariant) {
        if case .downloading(let downloadingVariant, _, _, _) = status,
           downloadingVariant == preferredVariant {
            return
        }
        if let installed = locateInstalledModel(for: preferredVariant) {
            setStatus(.ready(variant: preferredVariant, path: installed.path))
        } else {
            setStatus(.notDownloaded(variant: preferredVariant))
        }
    }

    /// Returns descriptors for all supported `ggml-large-v3-turbo` variants.
    func availableModels() -> [DictationModelDescriptor] {
        WhisperModelVariant.allCases.map { variant in
            if let url = locateInstalledModel(for: variant) {
                let size = (try? FileManager.default.attributesOfItem(atPath: url.path)[.size] as? NSNumber)?.int64Value
                return DictationModelDescriptor(
                    variant: variant,
                    isInstalled: true,
                    installedPath: url.path,
                    fileSizeBytes: size
                )
            }
            return DictationModelDescriptor(variant: variant, isInstalled: false)
        }
    }

    /// Checks whether the exact `variant` is already present locally (or overridden by env var).
    func locateInstalledModel(for variant: WhisperModelVariant) -> URL? {
        let fm = FileManager.default
        let env = ProcessInfo.processInfo.environment
        if let explicit = env["BIB_WHISPER_MODEL"] ?? env["PLOV_WHISPER_MODEL"],
           !explicit.isEmpty,
           fm.fileExists(atPath: explicit) {
            let explicitURL = URL(fileURLWithPath: explicit)
            if explicitURL.lastPathComponent == variant.filename {
                return explicitURL
            }
        }

        for dir in searchDirectories() {
            let candidate = dir.appendingPathComponent(variant.filename)
            if fm.fileExists(atPath: candidate.path),
               let attrs = try? fm.attributesOfItem(atPath: candidate.path),
               let size = (attrs[.size] as? NSNumber)?.int64Value,
               size > 50 * 1024 * 1024 {
                return candidate
            }
        }
        return nil
    }

    /// Finds any already-installed `ggml-large-v3-turbo*` variant (useful for immediate offline
    /// fallback if the user already has F16 or Q8 cached locally while offline).
    func locateAnyInstalledTurboModel() -> (variant: WhisperModelVariant, url: URL)? {
        let fm = FileManager.default
        let env = ProcessInfo.processInfo.environment
        if let explicit = env["BIB_WHISPER_MODEL"] ?? env["PLOV_WHISPER_MODEL"],
           !explicit.isEmpty,
           fm.fileExists(atPath: explicit) {
            let url = URL(fileURLWithPath: explicit)
            let variant = WhisperModelVariant.allCases.first { $0.filename == url.lastPathComponent } ?? .largeV3TurboQ5_0
            return (variant, url)
        }

        for variant in WhisperModelVariant.allCases {
            if let url = locateInstalledModel(for: variant) {
                return (variant, url)
            }
        }
        return nil
    }

    /// Ensures the preferred Whisper model is ready on disk, downloading it from HuggingFace
    /// on first use with live progress updates. If a download fails (e.g. Wi-Fi OFF) and another
    /// cached `ggml-large-v3-turbo` variant is already on disk, falls back cleanly to it.
    func ensureModelReady(
        preferredVariant: WhisperModelVariant,
        allowFallbackToCachedTurbo: Bool = true,
        onProgress: (@MainActor (Double, Int64, Int64) -> Void)? = nil
    ) async throws -> (variant: WhisperModelVariant, url: URL) {
        if let exact = locateInstalledModel(for: preferredVariant) {
            setStatus(.ready(variant: preferredVariant, path: exact.path))
            return (preferredVariant, exact)
        }

        if allowFallbackToCachedTurbo, let cached = locateAnyInstalledTurboModel() {
            logger.info("Using cached Whisper model \(cached.variant.filename, privacy: .public) at \(cached.url.path, privacy: .public)")
            setStatus(.ready(variant: cached.variant, path: cached.url.path))
            return cached
        }

        do {
            let downloadedURL = try await downloadModel(variant: preferredVariant, onProgress: onProgress)
            return (preferredVariant, downloadedURL)
        } catch {
            if let cached = locateAnyInstalledTurboModel() {
                logger.notice("Download failed (\(error.localizedDescription, privacy: .public)); falling back to cached \(cached.variant.filename, privacy: .public)")
                setStatus(.ready(variant: cached.variant, path: cached.url.path))
                return cached
            }
            throw error
        }
    }

    /// Explicitly downloads a specific `WhisperModelVariant` with progress reporting.
    func downloadModel(
        variant: WhisperModelVariant,
        onProgress: (@MainActor (Double, Int64, Int64) -> Void)? = nil
    ) async throws -> URL {
        if let existing = locateInstalledModel(for: variant) {
            setStatus(.ready(variant: variant, path: existing.path))
            return existing
        }

        cancelDownload()
        activeDownloadVariant = variant
        setStatus(.downloading(variant: variant, progress: 0, bytesReceived: 0, totalBytes: variant.expectedBytes))
        onProgress?(0, 0, variant.expectedBytes)

        let destinationURL = modelsDirectory.appendingPathComponent(variant.filename)
        logger.info("Downloading \(variant.filename, privacy: .public) from \(variant.downloadURL.absoluteString, privacy: .public)")

        let delegate = ModelDownloadSessionDelegate(
            destinationURL: destinationURL,
            expectedBytes: variant.expectedBytes,
            onProgress: Self.makeProgressForwarder(manager: self, variant: variant, onProgress: onProgress)
        )

        let config = URLSessionConfiguration.default
        config.timeoutIntervalForRequest = 60
        config.timeoutIntervalForResource = 3600
        let session = URLSession(configuration: config, delegate: delegate, delegateQueue: nil)
        let task = session.downloadTask(with: variant.downloadURL)

        self.activeSession = session
        self.activeDownloadTask = task

        defer {
            session.finishTasksAndInvalidate()
            if self.activeDownloadTask === task {
                self.activeDownloadTask = nil
                self.activeSession = nil
                self.activeDownloadVariant = nil
            }
        }

        do {
            let savedURL: URL = try await withCheckedThrowingContinuation { continuation in
                delegate.attach(continuation: continuation)
                task.resume()
            }
            setStatus(.ready(variant: variant, path: savedURL.path))
            logger.info("Downloaded \(variant.filename, privacy: .public) to \(savedURL.path, privacy: .public)")
            return savedURL
        } catch {
            if case DictationModelError.downloadCancelled = error {
                setStatus(.notDownloaded(variant: variant))
            } else {
                setStatus(.error(message: error.localizedDescription))
            }
            throw error
        }
    }

    func cancelDownload() {
        activeDownloadTask?.cancel()
        activeDownloadTask = nil
        activeSession?.invalidateAndCancel()
        activeSession = nil
        if let variant = activeDownloadVariant {
            let partURL = modelsDirectory.appendingPathComponent(variant.filename).appendingPathExtension("part")
            try? FileManager.default.removeItem(at: partURL)
            setStatus(.notDownloaded(variant: variant))
        }
        activeDownloadVariant = nil
    }

    func deleteInstalledModel(_ variant: WhisperModelVariant) throws {
        guard let url = locateInstalledModel(for: variant) else { return }
        try FileManager.default.removeItem(at: url)
        setStatus(.notDownloaded(variant: variant))
        logger.info("Deleted installed Whisper model at \(url.path, privacy: .public)")
    }

    // MARK: - Helpers

    private nonisolated static func makeProgressForwarder(
        manager: DictationModelManager,
        variant: WhisperModelVariant,
        onProgress: (@MainActor (Double, Int64, Int64) -> Void)?
    ) -> @Sendable (Int64, Int64) -> Void {
        { [weak manager] received, total in
            let safeTotal = max(total, 1)
            let fraction = min(1.0, max(0.0, Double(received) / Double(safeTotal)))
            Task { @MainActor [weak manager] in
                guard let manager else { return }
                manager.setStatus(.downloading(
                    variant: variant,
                    progress: fraction,
                    bytesReceived: received,
                    totalBytes: total
                ))
                onProgress?(fraction, received, total)
            }
        }
    }

    private func setStatus(_ newStatus: DictationModelStatus) {
        status = newStatus
        NotificationCenter.default.post(name: .bibDictationModelStatusDidChange, object: self)
    }
}
