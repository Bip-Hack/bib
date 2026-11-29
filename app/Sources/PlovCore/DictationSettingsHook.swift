import Foundation

public extension Notification.Name {
    /// Posted on the main actor whenever `DictationSettings` changes locally or via settings sync.
    static let bibDictationSettingsDidChange = Notification.Name("dev.plov.dictation.settingsDidChange")

    /// Posted on the main actor whenever `DictationHistoryEntry` records are added, deleted, or cleared.
    static let bibDictationHistoryDidChange = Notification.Name("dev.plov.dictation.historyDidChange")

    /// Posted on the main actor whenever the selected Whisper model download/ready status changes.
    static let bibDictationModelStatusDidChange = Notification.Name("dev.plov.dictation.modelStatusDidChange")
}

/// Snapshot of local dictation model availability exposed to settings UIs and `bib-settings-cloud`.
public struct DictationModelDescriptor: Codable, Sendable, Equatable, Identifiable {
    public var variant: WhisperModelVariant
    public var isInstalled: Bool
    public var installedPath: String?
    public var fileSizeBytes: Int64?

    public var id: String { variant.id }

    public init(
        variant: WhisperModelVariant,
        isInstalled: Bool,
        installedPath: String? = nil,
        fileSizeBytes: Int64? = nil
    ) {
        self.variant = variant
        self.isInstalled = isInstalled
        self.installedPath = installedPath
        self.fileSizeBytes = fileSizeBytes
    }
}

/// Integration surface exposed by Bib's dictation subsystem so external settings screens
/// and cloud-sync workers (`bib-settings-cloud`) can read, mutate, export, import, and
/// observe dictation configuration without coupling to AppKit internals.
@MainActor
public protocol DictationSettingsHook: AnyObject {
    var settings: DictationSettings { get }
    var modelStatus: DictationModelStatus { get }
    var phase: DictationPhase { get }
    var history: [DictationHistoryEntry] { get }

    func updateSettings(_ mutate: (inout DictationSettings) -> Void)
    func applySettings(_ newSettings: DictationSettings)
    func resetSettingsToDefaults()

    /// Exports normalized JSON suitable for cloud sync or backup.
    func exportSettingsJSON() throws -> Data

    /// Imports JSON settings from cloud sync or backup and applies them immediately.
    func importSettingsJSON(_ data: Data) throws

    /// Registers an observer invoked on every settings update; returns a token to cancel.
    func addSettingsObserver(_ observer: @escaping @MainActor (DictationSettings) -> Void) -> UUID
    func removeSettingsObserver(_ token: UUID)

    /// Model management hooks.
    func availableModels() -> [DictationModelDescriptor]
    func ensureSelectedModelDownloaded() async throws -> URL
    func cancelModelDownload()
    func deleteInstalledModel(_ variant: WhisperModelVariant) throws
    func unloadWhisperEngine() async

    /// History hooks.
    func copyHistoryEntry(_ id: UUID)
    func deleteHistoryEntry(_ id: UUID)
    func clearHistory()
}
