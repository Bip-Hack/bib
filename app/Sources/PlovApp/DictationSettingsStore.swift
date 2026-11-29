import Foundation
import Observation
import os
import PlovCore

/// Persistent store for `DictationSettings`, mirrored to both `UserDefaults` and an atomic
/// JSON file under `~/Library/Application Support/dev.plov.app/dictation-settings.json`
/// so external settings surfaces and `bib-settings-cloud` can sync seamlessly.
@MainActor
@Observable
final class DictationSettingsStore {
    private let logger = Logger(subsystem: "dev.plov.app", category: "DictationSettings")
    private let defaults: UserDefaults
    private let fileURL: URL
    private var observers: [UUID: @MainActor (DictationSettings) -> Void] = [:]

    private(set) var settings: DictationSettings

    init(
        defaults: UserDefaults = .standard,
        fileURL: URL? = nil
    ) {
        self.defaults = defaults
        let resolvedURL = fileURL ?? Self.defaultFileURL()
        self.fileURL = resolvedURL
        self.settings = Self.loadInitialSettings(defaults: defaults, fileURL: resolvedURL)
    }

    func update(_ mutate: (inout DictationSettings) -> Void) {
        var copy = settings
        mutate(&copy)
        apply(copy)
    }

    func apply(_ newSettings: DictationSettings) {
        let normalized = newSettings.normalized()
        guard normalized != settings else { return }
        settings = normalized
        persist(normalized)
        notifyObservers(normalized)
    }

    func resetToDefaults() {
        apply(.default)
    }

    func exportJSONData() throws -> Data {
        try settings.encodedJSONData()
    }

    func importJSONData(_ data: Data) throws {
        let decoded = try DictationSettings.decoded(from: data)
        apply(decoded)
    }

    @discardableResult
    func addObserver(_ observer: @escaping @MainActor (DictationSettings) -> Void) -> UUID {
        let token = UUID()
        observers[token] = observer
        return token
    }

    func removeObserver(_ token: UUID) {
        observers.removeValue(forKey: token)
    }

    // MARK: - Persistence

    private func persist(_ value: DictationSettings) {
        do {
            let data = try value.encodedJSONData()
            defaults.set(data, forKey: DictationSettings.userDefaultsKey)
            let parent = fileURL.deletingLastPathComponent()
            try FileManager.default.createDirectory(at: parent, withIntermediateDirectories: true)
            try data.write(to: fileURL, options: .atomic)
        } catch {
            logger.error("Failed to persist dictation settings: \(error.localizedDescription, privacy: .public)")
        }
    }

    private func notifyObservers(_ value: DictationSettings) {
        for observer in observers.values {
            observer(value)
        }
        NotificationCenter.default.post(
            name: .bibDictationSettingsDidChange,
            object: self,
            userInfo: ["settings": value]
        )
    }

    private static func loadInitialSettings(defaults: UserDefaults, fileURL: URL) -> DictationSettings {
        if let fileData = try? Data(contentsOf: fileURL),
           let decoded = try? DictationSettings.decoded(from: fileData) {
            return decoded
        }
        if let defaultsData = defaults.data(forKey: DictationSettings.userDefaultsKey),
           let decoded = try? DictationSettings.decoded(from: defaultsData) {
            return decoded
        }
        return .default
    }

    static func defaultAppSupportDirectory() -> URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support")
        return base.appendingPathComponent("dev.plov.app", isDirectory: true)
    }

    static func defaultFileURL() -> URL {
        defaultAppSupportDirectory().appendingPathComponent("dictation-settings.json")
    }
}
