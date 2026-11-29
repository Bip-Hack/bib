import AppKit
import Foundation
import Observation
import os
import PlovCore

/// Local persistent history of completed Whisper dictations (Handy-inspired history manager).
@MainActor
@Observable
final class DictationHistoryStore {
    private let logger = Logger(subsystem: "dev.plov.app", category: "DictationHistory")
    private let fileURL: URL
    private var buffer: DictationHistoryBuffer

    var entries: [DictationHistoryEntry] {
        buffer.entries
    }

    init(fileURL: URL? = nil, maxEntries: Int = 200) {
        let resolvedURL = fileURL ?? Self.defaultFileURL()
        self.fileURL = resolvedURL
        let loaded = Self.loadEntries(from: resolvedURL)
        self.buffer = DictationHistoryBuffer(entries: loaded, maxEntries: maxEntries)
    }

    func updateLimit(_ limit: Int) {
        let clamped = max(10, min(2_000, limit))
        guard clamped != buffer.maxEntries else { return }
        buffer = DictationHistoryBuffer(entries: buffer.entries, maxEntries: clamped)
        persist()
    }

    func record(_ entry: DictationHistoryEntry) {
        buffer.append(entry)
        persist()
        NotificationCenter.default.post(name: .bibDictationHistoryDidChange, object: self)
    }

    func delete(id: UUID) {
        buffer.delete(id: id)
        persist()
        NotificationCenter.default.post(name: .bibDictationHistoryDidChange, object: self)
    }

    func clear() {
        buffer.clear()
        persist()
        NotificationCenter.default.post(name: .bibDictationHistoryDidChange, object: self)
    }

    func copyToClipboard(id: UUID) {
        guard let entry = buffer.entries.first(where: { $0.id == id }) else { return }
        let pasteboard = NSPasteboard.general
        pasteboard.clearContents()
        pasteboard.setString(entry.text, forType: .string)
    }

    private func persist() {
        do {
            let encoder = JSONEncoder()
            encoder.outputFormatting = [.prettyPrinted]
            encoder.dateEncodingStrategy = .iso8601
            let data = try encoder.encode(buffer.entries)
            let parent = fileURL.deletingLastPathComponent()
            try FileManager.default.createDirectory(at: parent, withIntermediateDirectories: true)
            try data.write(to: fileURL, options: .atomic)
        } catch {
            logger.error("Failed to save dictation history: \(error.localizedDescription, privacy: .public)")
        }
    }

    private static func loadEntries(from url: URL) -> [DictationHistoryEntry] {
        guard let data = try? Data(contentsOf: url) else { return [] }
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return (try? decoder.decode([DictationHistoryEntry].self, from: data)) ?? []
    }

    static func defaultFileURL() -> URL {
        DictationSettingsStore.defaultAppSupportDirectory()
            .appendingPathComponent("dictation-history.json")
    }
}
