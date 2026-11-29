import CryptoKit
import Foundation
import Observation
import os
import PlovCore

/// Central observable store for Bib Settings, Keychain-backed cloud credentials,
/// live Wi-Fi offline/online handoff state, local model inventory, and action history.
@MainActor
@Observable
final class BibSettingsStore {
    private let logger = Logger(subsystem: "dev.plov.app", category: "SettingsStore")
    private let defaults: UserDefaults

    var settings: BibSettings {
        didSet {
            guard settings != oldValue else { return }
            BibSettingsStorage.save(settings, to: defaults)
            recomputeHandoffStatus()
            NotificationCenter.default.post(name: .bibSettingsDidChange, object: settings)
            if settings.placement != oldValue.placement {
                onPlacementChanged?(settings.placement)
            }
            if settings.speakReplies != oldValue.speakReplies {
                onSpeakRepliesChanged?(settings.speakReplies)
            }
            if settings.spicyMode != oldValue.spicyMode {
                onSpicyModeChanged?(settings.spicyMode)
            }
            if settings.screenEdgeGlowEnabled != oldValue.screenEdgeGlowEnabled {
                onScreenEdgeGlowChanged?(settings.screenEdgeGlowEnabled)
            }
            if settings.effectiveBrainMode != oldValue.effectiveBrainMode {
                onBrainModeChanged?(settings.effectiveBrainMode)
                syncEngineImmediately()
            } else {
                scheduleEngineSync()
            }
        }
    }

    let networkMonitor = BibNetworkMonitor()
    let audioDevices = BibAudioDeviceManager()

    private(set) var hasAnthropicKey: Bool = false
    private(set) var hasGeminiKey: Bool = false
    private(set) var handoffStatus: BibCloudHandoffStatus = .disabled
    private(set) var lastHandoffTimestamp: Date?
    private(set) var cloudFallbackCount: Int = 0
    private(set) var cloudAnswersCount: Int = 0

    private(set) var localModels: [BibLocalModelInfo] = []
    private(set) var historyItems: [BibHistoryItem] = []
    private(set) var memoryTotalActions: Int = 0
    private(set) var memoryEngineLabel: String = "chDB"
    private(set) var isRefreshingModels: Bool = false
    private(set) var isRefreshingHistory: Bool = false
    private(set) var isTestingCloud: Bool = false
    private(set) var isClearingMemory: Bool = false

    var cloudTestMessage: String?
    var cloudTestSucceeded: Bool?
    var launchAtLoginNotice: String?
    var memoryActionNotice: String?

    var onPlacementChanged: (@MainActor (BibPlacement) -> Void)?
    var onSpeakRepliesChanged: (@MainActor (Bool) -> Void)?
    var onSpicyModeChanged: (@MainActor (Bool) -> Void)?
    var onScreenEdgeGlowChanged: (@MainActor (Bool) -> Void)?
    var onBrainModeChanged: (@MainActor (BibBrainMode) -> Void)?
    var onHandoffStatusChanged: (@MainActor (BibCloudHandoffStatus, Bool) -> Void)?

    private var engineBaseURL: URL
    private var syncTask: Task<Void, Never>?

    init(
        engineBaseURL: URL,
        defaults: UserDefaults = .standard
    ) {
        self.engineBaseURL = engineBaseURL
        self.defaults = defaults
        self.settings = BibSettingsStorage.load(from: defaults)
        self.hasAnthropicKey = BibKeychainStore.hasKey(for: .anthropic)
        self.hasGeminiKey = BibKeychainStore.hasKey(for: .gemini)
        self.localModels = Self.inspectLocalCacheFallback(activeTier: settings.localModelTier)
        self.recomputeHandoffStatus()

        self.networkMonitor.onConnectivityChanged = { [weak self] isOnline, interfaceLabel in
            self?.handleNetworkChange(isOnline: isOnline, interfaceLabel: interfaceLabel)
        }
    }

    func start() {
        networkMonitor.start()
        audioDevices.refresh()
        recomputeHandoffStatus()
        Task { @MainActor [weak self] in
            await self?.syncEverythingToEngine()
            await self?.ensureTunedAdaptersOnFreshInstall()
        }
    }

    func stop() {
        syncTask?.cancel()
        syncTask = nil
        networkMonitor.stop()
    }

    var hasActiveProviderKey: Bool {
        hasKey(for: settings.cloudProvider)
    }

    func hasKey(for provider: BibCloudProvider) -> Bool {
        switch provider {
        case .anthropic: hasAnthropicKey
        case .gemini: hasGeminiKey
        }
    }

    var sidebarModelLabel: String {
        switch settings.effectiveBrainMode {
        case .offline:
            return settings.localModelTier.shortBadge
        case .gemini:
            if handoffStatus == .offlineFallback {
                return "\(settings.localModelTier.shortBadge) · Fallback"
            }
            return settings.effectiveCloudModelLabel
        case .auto:
            if handoffStatus == .offlineFallback || !networkMonitor.isOnline {
                return "Auto · \(settings.localModelTier.shortBadge)"
            }
            return "Auto · Gemini"
        }
    }

    var brainStatusSummary: String {
        if settings.offlineOnly {
            return "Offline-Only (Local 2B/4B)"
        }
        switch settings.brainMode {
        case .offline:
            return "Offline (Local 2B/4B)"
        case .gemini:
            if !networkMonitor.isOnline || handoffStatus == .offlineFallback {
                return "Gemini (Offline fallback)"
            }
            if !hasGeminiKey {
                return "Gemini (Add API key)"
            }
            return "Gemini (\(settings.effectiveCloudModelLabel))"
        case .auto:
            if !networkMonitor.isOnline || handoffStatus == .offlineFallback {
                return "Auto (Local · Offline)"
            }
            if !hasGeminiKey {
                return "Auto (Local · Add key)"
            }
            return "Auto (Local + Gemini)"
        }
    }

    /// Instantly switch the top-level Brain mode without restart.
    func selectBrainMode(_ mode: BibBrainMode) {
        var next = settings
        next.brainMode = mode
        next.cloudBrainEnabled = (mode != .offline)
        if mode != .offline {
            if next.cloudProvider != .gemini {
                next.cloudProvider = .gemini
            }
            let validGemini = BibCloudProvider.gemini.availableModels.contains { $0.id == next.cloudModel }
            if !validGemini {
                next.cloudModel = BibCloudProvider.gemini.defaultModel
            }
        }
        cloudTestMessage = nil
        cloudTestSucceeded = nil
        settings = next
    }

    // MARK: - Keychain API Key Actions (Never in UserDefaults)

    func saveAPIKey(_ key: String, for provider: BibCloudProvider) {
        let trimmed = key.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        if BibKeychainStore.saveKey(trimmed, for: provider) {
            refreshKeychainFlags()
            recomputeHandoffStatus()
            cloudTestMessage = "Saved securely in macOS Keychain."
            cloudTestSucceeded = true
            let baseURL = engineBaseURL
            Task { @MainActor [weak self] in
                if let resp = await PlovEngineHTTPClient.pushCloudAPIKey(
                    baseURL: baseURL,
                    provider: provider,
                    apiKey: trimmed
                ) {
                    self?.applyCloudStatus(resp.cloud_brain)
                }
            }
        } else {
            cloudTestMessage = "Could not save key to macOS Keychain."
            cloudTestSucceeded = false
        }
    }

    func deleteAPIKey(for provider: BibCloudProvider) {
        _ = BibKeychainStore.deleteKey(for: provider)
        refreshKeychainFlags()
        recomputeHandoffStatus()
        cloudTestMessage = "Removed \(provider.displayName) key from macOS Keychain."
        cloudTestSucceeded = nil
        let baseURL = engineBaseURL
        Task { @MainActor [weak self] in
            if let resp = await PlovEngineHTTPClient.clearCloudAPIKey(
                baseURL: baseURL,
                provider: provider
            ) {
                self?.applyCloudStatus(resp.cloud_brain)
            }
        }
    }

    func testCloudConnection(provider overrideProvider: BibCloudProvider? = nil) {
        guard !isTestingCloud else { return }
        isTestingCloud = true
        cloudTestMessage = nil
        cloudTestSucceeded = nil
        let baseURL = engineBaseURL
        let provider = overrideProvider ?? settings.cloudProvider
        let modelToTest: String = {
            if provider == settings.cloudProvider {
                return settings.cloudModel
            }
            return provider.defaultModel
        }()
        let keyFromKeychain = BibKeychainStore.loadKey(for: provider)

        Task { @MainActor [weak self] in
            guard let self else { return }
            // Ensure engine has latest settings + Keychain key before testing.
            if let keyFromKeychain, !keyFromKeychain.isEmpty {
                _ = await PlovEngineHTTPClient.pushCloudAPIKey(
                    baseURL: baseURL,
                    provider: provider,
                    apiKey: keyFromKeychain
                )
            }
            _ = await PlovEngineHTTPClient.pushSettings(
                baseURL: baseURL,
                payload: self.settings.toEnginePayload(networkOnline: self.networkMonitor.isOnline)
            )
            if let result = await PlovEngineHTTPClient.testCloudConnection(
                baseURL: baseURL,
                provider: provider,
                model: modelToTest
            ) {
                self.cloudTestSucceeded = result.ok
                self.cloudTestMessage = result.message ?? (result.ok ? "Connected." : (result.error ?? "Failed."))
                self.applyCloudStatus(result.status)
            } else {
                self.cloudTestSucceeded = false
                self.cloudTestMessage = self.networkMonitor.isOnline
                    ? "Local BIP engine offline — start engine to test Gemini."
                    : "Mac is offline. Local models remain active."
            }
            self.isTestingCloud = false
        }
    }

    // MARK: - Launch at Login, Provider Switch & Reset

    func setLaunchAtLogin(_ enabled: Bool) {
        settings.launchAtLogin = enabled
        launchAtLoginNotice = BibLaunchAtLoginManager.setEnabled(enabled)
    }

    func selectCloudProvider(_ provider: BibCloudProvider) {
        guard settings.cloudProvider != provider else { return }
        settings.cloudProvider = provider
        settings.cloudModel = provider.defaultModel
        cloudTestMessage = nil
        cloudTestSucceeded = nil
    }

    func resetHotkeysToDefaults() {
        settings.pushToTalkHotkey = .defaultPushToTalk
        settings.commandHUDHotkey = .defaultCommandHUD
        settings.dictationHotkey = .defaultDictation
        settings.cancelHotkey = .defaultCancel
    }

    func resetAllSettings() {
        settings = BibSettingsStorage.reset(in: defaults)
        cloudTestMessage = nil
        cloudTestSucceeded = nil
        launchAtLoginNotice = nil
        memoryActionNotice = nil
    }

    // MARK: - Live Sync with PlovAppState & Engine

    /// Called when the user toggles Voice or Spicy outside Settings (e.g. Menu Bar or Glass Panel)
    /// so Settings stays bidirectionally in sync without causing a feedback loop.
    func absorbExternalVoiceState(enabled: Bool) {
        if settings.speakReplies != enabled {
            settings.speakReplies = enabled
        }
    }

    func absorbExternalSpicyState(enabled: Bool) {
        if settings.spicyMode != enabled {
            settings.spicyMode = enabled
        }
    }

    func absorbExternalScreenEdgeGlowState(enabled: Bool) {
        if settings.screenEdgeGlowEnabled != enabled {
            settings.screenEdgeGlowEnabled = enabled
        }
    }

    func absorbExternalPlacement(dockMode: NotchDockMode, isBuddyVisible: Bool) {
        let mapped: BibPlacement
        if !isBuddyVisible {
            mapped = .menuBarOnly
        } else {
            mapped = dockMode == .notch ? .notch : .screenEdge
        }
        if settings.placement != mapped {
            settings.placement = mapped
        }
    }

    func applyHandoffFromEvent(rawStatus: String?) {
        guard let rawStatus, !rawStatus.isEmpty else { return }
        let parsed = BibCloudHandoffStatus(rawWireValue: rawStatus)
        if parsed != handoffStatus {
            handoffStatus = parsed
            lastHandoffTimestamp = Date()
            onHandoffStatusChanged?(parsed, networkMonitor.isOnline)
        }
    }

    func syncEverythingToEngine() async {
        let baseURL = engineBaseURL
        // Push Keychain-stored API keys strictly over loopback 127.0.0.1 into engine process memory.
        for provider in BibCloudProvider.allCases {
            if let key = BibKeychainStore.loadKey(for: provider), !key.isEmpty {
                _ = await PlovEngineHTTPClient.pushCloudAPIKey(
                    baseURL: baseURL,
                    provider: provider,
                    apiKey: key
                )
            }
        }
        let payload = settings.toEnginePayload(networkOnline: networkMonitor.isOnline)
        if let resp = await PlovEngineHTTPClient.pushSettings(baseURL: baseURL, payload: payload) {
            applyCloudStatus(resp.cloud_brain)
        }
        await refreshModelsStatus()
        await refreshHistory()
    }

    /// Ensures a fresh install of `BIP.app` automatically fetches & SHA-256 verifies
    /// the Distil-trained 2B default LoRA adapter (`models-v1`) so fresh installs run tuned BIP.
    func ensureTunedAdaptersOnFreshInstall() async {
        guard !settings.offlineOnly else { return }
        let env = ProcessInfo.processInfo.environment
        if env["XCTestConfigurationFilePath"] != nil || env["BIB_NO_AUTO_DOWNLOAD"] == "1" {
            return
        }
        let cacheDir = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".cache/plov-models")
        let default2BLoRA = cacheDir.appendingPathComponent("bib-distil-2b-lora.gguf")
        let expected2BSHA = "a6ecc2df740dd0bad74d7307a433770a925d8001806a1d8f8be0567a9922b12a"
        if FileManager.default.fileExists(atPath: default2BLoRA.path) {
            return
        }
        if await PlovEngineHTTPClient.downloadTunedAdapters(baseURL: engineBaseURL, tier: "distil_2b") {
            await refreshModelsStatus()
            return
        }
        // Direct fallback when BIP.app starts before the local Python engine is up.
        if await Self.downloadVerifiedReleaseAsset(
            repo: env["BIB_ADAPTER_RELEASE_REPO"] ?? "Bip-Hack/bip",
            tag: env["BIB_ADAPTER_RELEASE_TAG"] ?? "models-v1",
            assetName: "bib-distil-2b-lora.gguf",
            destination: default2BLoRA,
            expectedSHA256: expected2BSHA
        ) {
            await refreshModelsStatus()
        }
    }

    private static func downloadVerifiedReleaseAsset(
        repo: String,
        tag: String,
        assetName: String,
        destination: URL,
        expectedSHA256: String
    ) async -> Bool {
        let fm = FileManager.default
        try? fm.createDirectory(at: destination.deletingLastPathComponent(), withIntermediateDirectories: true)
        let tmpDir = destination.deletingLastPathComponent().appendingPathComponent(".bip-dl-\(UUID().uuidString)")
        try? fm.createDirectory(at: tmpDir, withIntermediateDirectories: true)
        defer { try? fm.removeItem(at: tmpDir) }
        let candidate = tmpDir.appendingPathComponent(assetName)

        // 1. Non-interactive `gh release download` if installed (works on private & public repos)
        let ghPaths = ["/opt/homebrew/bin/gh", "/usr/local/bin/gh"]
        if let ghPath = ghPaths.first(where: { fm.isExecutableFile(atPath: $0) }) {
            let ran = await Task.detached(priority: .utility) { () -> Bool in
                let proc = Process()
                proc.executableURL = URL(fileURLWithPath: ghPath)
                proc.arguments = ["release", "download", tag, "-R", repo, "-p", assetName, "-D", tmpDir.path, "--clobber"]
                proc.standardInput = FileHandle.nullDevice
                proc.standardOutput = FileHandle.nullDevice
                proc.standardError = FileHandle.nullDevice
                do {
                    try proc.run()
                    proc.waitUntilExit()
                    return proc.terminationStatus == 0
                } catch {
                    return false
                }
            }.value
            if ran, Self.sha256Hex(of: candidate) == expectedSHA256 {
                _ = try? fm.replaceItemAt(destination, withItemAt: candidate)
                if !fm.fileExists(atPath: destination.path) {
                    try? fm.moveItem(at: candidate, to: destination)
                }
                return fm.fileExists(atPath: destination.path)
            }
        }

        // 2. Direct HTTPS release URL via URLSession + CryptoKit SHA-256 check
        guard let url = URL(string: "https://github.com/\(repo)/releases/download/\(tag)/\(assetName)"),
              let (downloadedTmp, response) = try? await URLSession.shared.download(from: url),
              let http = response as? HTTPURLResponse,
              (200..<300).contains(http.statusCode) else {
            return false
        }
        try? fm.removeItem(at: candidate)
        guard (try? fm.moveItem(at: downloadedTmp, to: candidate)) != nil,
              Self.sha256Hex(of: candidate) == expectedSHA256 else {
            return false
        }
        _ = try? fm.replaceItemAt(destination, withItemAt: candidate)
        if !fm.fileExists(atPath: destination.path) {
            try? fm.moveItem(at: candidate, to: destination)
        }
        return fm.fileExists(atPath: destination.path)
    }

    private static func sha256Hex(of url: URL) -> String? {
        guard let handle = try? FileHandle(forReadingFrom: url) else { return nil }
        defer { try? handle.close() }
        var hasher = SHA256()
        while let data = try? handle.read(upToCount: 1024 * 1024), !data.isEmpty {
            hasher.update(data: data)
        }
        return hasher.finalize().map { String(format: "%02x", $0) }.joined()
    }

    func refreshModelsStatus() async {
        isRefreshingModels = true
        defer { isRefreshingModels = false }
        if let resp = await PlovEngineHTTPClient.fetchModelsStatus(baseURL: engineBaseURL) {
            localModels = resp.local_models
            applyCloudStatus(resp.cloud_brain)
        } else {
            localModels = Self.inspectLocalCacheFallback(activeTier: settings.localModelTier)
        }
    }

    func refreshHistory() async {
        isRefreshingHistory = true
        defer { isRefreshingHistory = false }
        if let resp = await PlovEngineHTTPClient.fetchHistory(baseURL: engineBaseURL, limit: 50) {
            historyItems = resp.items
            memoryTotalActions = resp.total_actions
            memoryEngineLabel = resp.engine
        }
    }

    func clearClickHouseMemory() {
        guard !isClearingMemory else { return }
        isClearingMemory = true
        memoryActionNotice = nil
        let baseURL = engineBaseURL
        Task { @MainActor [weak self] in
            guard let self else { return }
            if let resp = await PlovEngineHTTPClient.clearClickHouseMemory(baseURL: baseURL),
               resp.cleared == true {
                self.historyItems = []
                self.memoryTotalActions = 0
                self.memoryActionNotice = "ClickHouse memory cleared."
            } else {
                self.memoryActionNotice = "Could not reach local engine to clear memory."
            }
            self.isClearingMemory = false
        }
    }

    // MARK: - Internal Helpers

    private func refreshKeychainFlags() {
        hasAnthropicKey = BibKeychainStore.hasKey(for: .anthropic)
        hasGeminiKey = BibKeychainStore.hasKey(for: .gemini)
    }

    private func handleNetworkChange(isOnline: Bool, interfaceLabel: String) {
        logger.info("Network changed: online=\(isOnline, privacy: .public) (\(interfaceLabel, privacy: .public))")
        recomputeHandoffStatus()
        let baseURL = engineBaseURL
        let reason = isOnline ? "wifi_returned_\(interfaceLabel.lowercased())" : "wifi_dropped_offline"
        Task { @MainActor [weak self] in
            guard let self else { return }
            if let resp = await PlovEngineHTTPClient.notifyCloudNetwork(
                baseURL: baseURL,
                online: isOnline,
                reason: reason
            ) {
                self.applyCloudStatus(resp.cloud_brain)
            }
        }
    }

    private func recomputeHandoffStatus() {
        let next = BibCloudHandoffStateMachine.resolve(
            previous: handoffStatus,
            cloudEnabled: settings.brainMode != .offline || settings.cloudBrainEnabled,
            offlineOnly: settings.offlineOnly,
            hasAPIKey: hasActiveProviderKey,
            isNetworkOnline: networkMonitor.isOnline
        )
        if next != handoffStatus {
            handoffStatus = next
            lastHandoffTimestamp = Date()
            if next == .offlineFallback {
                cloudFallbackCount += 1
            }
            onHandoffStatusChanged?(next, networkMonitor.isOnline)
        }
    }

    private func applyCloudStatus(_ status: BibCloudBrainStatus?) {
        guard let status else { return }
        let parsed = BibCloudHandoffStatus(rawWireValue: status.handoff_status)
        if parsed != handoffStatus {
            handoffStatus = parsed
            lastHandoffTimestamp = Date()
            onHandoffStatusChanged?(parsed, networkMonitor.isOnline)
        }
        cloudFallbackCount = max(cloudFallbackCount, status.fallback_count)
        cloudAnswersCount = max(cloudAnswersCount, status.cloud_answers_count)
    }

    private func syncEngineImmediately() {
        syncTask?.cancel()
        let payload = settings.toEnginePayload(networkOnline: networkMonitor.isOnline)
        let baseURL = engineBaseURL
        let geminiKey = BibKeychainStore.loadKey(for: .gemini)
        syncTask = Task { @MainActor [weak self] in
            guard !Task.isCancelled, let self else { return }
            if let geminiKey, !geminiKey.isEmpty {
                _ = await PlovEngineHTTPClient.pushCloudAPIKey(
                    baseURL: baseURL,
                    provider: .gemini,
                    apiKey: geminiKey
                )
            }
            if let resp = await PlovEngineHTTPClient.pushSettings(baseURL: baseURL, payload: payload) {
                self.applyCloudStatus(resp.cloud_brain)
            }
        }
    }

    private func scheduleEngineSync() {
        syncTask?.cancel()
        let payload = settings.toEnginePayload(networkOnline: networkMonitor.isOnline)
        let baseURL = engineBaseURL
        syncTask = Task { @MainActor [weak self] in
            try? await Task.sleep(for: .milliseconds(120))
            guard !Task.isCancelled, let self else { return }
            if let resp = await PlovEngineHTTPClient.pushSettings(baseURL: baseURL, payload: payload) {
                self.applyCloudStatus(resp.cloud_brain)
            }
        }
    }

    /// Reads local `~/.cache/plov-models`, `~/.cache/plov/models`, and `~/.cache/whisper` directly
    /// so the Models tab shows accurate download state even if the local Python engine is offline.
    private static func inspectLocalCacheFallback(activeTier: BibLocalModelTier) -> [BibLocalModelInfo] {
        let fm = FileManager.default
        let home = fm.homeDirectoryForCurrentUser
        let ggufDirs = [
            home.appendingPathComponent(".cache/plov-models"),
            home.appendingPathComponent(".cache/plov/models")
        ]
        var ggufFiles: [URL] = []
        for dir in ggufDirs {
            if let items = try? fm.contentsOfDirectory(at: dir, includingPropertiesForKeys: [.fileSizeKey]) {
                ggufFiles.append(contentsOf: items.filter { $0.pathExtension.lowercased() == "gguf" })
            }
        }

        func sizeMB(_ url: URL?) -> Double {
            guard let url,
                  let vals = try? url.resourceValues(forKeys: [.fileSizeKey]),
                  let bytes = vals.fileSize else { return 0 }
            return (Double(bytes) / (1024 * 1024) * 10).rounded() / 10
        }

        let f2b = ggufFiles.first { let n = $0.lastPathComponent.lowercased(); return (n.contains("2b") || n.contains("distil")) && !n.contains("4b") && !n.contains("0.8b") }
        let f08b = ggufFiles.first { $0.lastPathComponent.lowercased().contains("0.8b") }
        let f4b = ggufFiles.first { let n = $0.lastPathComponent.lowercased(); return n.contains("4b") && !n.contains("lora") && !n.contains("adapter") }

        let whisperDirs = [
            DictationModelManager.defaultModelsDirectory(),
            home.appendingPathComponent(".cache/whisper.cpp"),
            home.appendingPathComponent(".cache/whisper"),
            home.appendingPathComponent(".cache/plov-models"),
            home.appendingPathComponent(".cache/plov/models")
        ]
        var turboFile: URL?
        var altWhisper: URL?
        for dir in whisperDirs {
            if let items = try? fm.contentsOfDirectory(at: dir, includingPropertiesForKeys: [.fileSizeKey]) {
                for item in items {
                    let low = item.lastPathComponent.lowercased()
                    if low.contains("large-v3-turbo") || low.contains("large_v3_turbo") {
                        turboFile = item
                        break
                    }
                    if altWhisper == nil && (low.hasSuffix(".pt") || low.hasSuffix(".bin")) {
                        altWhisper = item
                    }
                }
            }
        }

        let whisperState = turboFile != nil ? "downloaded" : (altWhisper != nil ? "fallback_cached" : "not_downloaded")
        return [
            BibLocalModelInfo(
                id: "distil_2b",
                name: "Distil 2B",
                subtitle: "Default fast computer-use & chat (Qwen3.5-2B)",
                kind: "llm",
                downloaded: f2b != nil,
                download_state: f2b != nil ? "ready" : "not_downloaded",
                loaded: false,
                active: activeTier == .distil2B,
                file_name: f2b?.lastPathComponent ?? "Qwen3.5-2B-Q4_K_M.gguf",
                size_mb: f2b != nil ? sizeMB(f2b) : 1280,
                offline: true
            ),
            BibLocalModelInfo(
                id: "fast_08b",
                name: "0.8B Ultra-Fast",
                subtitle: "Lightweight low-RAM local tier (Qwen3.5-0.8B)",
                kind: "llm",
                downloaded: f08b != nil,
                download_state: f08b != nil ? "ready" : "not_downloaded",
                loaded: false,
                active: activeTier == .fast08B,
                file_name: f08b?.lastPathComponent ?? "Qwen3.5-0.8B-Q4_K_M.gguf",
                size_mb: f08b != nil ? sizeMB(f08b) : 532,
                offline: true
            ),
            BibLocalModelInfo(
                id: "thinking_4b",
                name: "Distil 4B Deep",
                subtitle: "Lazy deep local reasoning & Teach Mode (Qwen3.5-4B + BIP R3 LoRA)",
                kind: "llm",
                downloaded: f4b != nil,
                download_state: f4b != nil ? "ready" : "not_downloaded",
                loaded: false,
                active: activeTier == .thinking4B,
                file_name: f4b?.lastPathComponent ?? "Qwen3.5-4B-Q4_K_M.gguf + bib-qwen3.5-4b-r3-lora.gguf",
                size_mb: f4b != nil ? sizeMB(f4b) : 3065,
                offline: true
            ),
            BibLocalModelInfo(
                id: "whisper_large_v3_turbo",
                name: "Whisper large-v3-turbo",
                subtitle: "Local multilingual speech-to-text (DE / EN / TR)",
                kind: "stt",
                downloaded: turboFile != nil,
                download_state: whisperState,
                loaded: turboFile != nil || altWhisper != nil,
                active: true,
                file_name: turboFile?.lastPathComponent ?? altWhisper?.lastPathComponent ?? "ggml-large-v3-turbo.bin",
                size_mb: turboFile != nil ? sizeMB(turboFile) : (altWhisper != nil ? sizeMB(altWhisper) : 809),
                offline: true
            )
        ]
    }
}
