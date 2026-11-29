import Foundation

/// Persisted record of one completed local Whisper dictation utterance.
public struct DictationHistoryEntry: Codable, Sendable, Equatable, Identifiable {
    public var id: UUID
    public var timestamp: Date
    public var text: String
    public var language: String
    public var detectedLanguage: String?
    public var modelId: String
    public var audioDurationMs: Int
    public var transcriptionMs: Int
    public var endToEndMs: Int
    public var targetAppName: String?
    public var routedToBib: Bool
    public var pasteMethod: DictationPasteMethod

    public init(
        id: UUID = UUID(),
        timestamp: Date = Date(),
        text: String,
        language: String,
        detectedLanguage: String? = nil,
        modelId: String,
        audioDurationMs: Int,
        transcriptionMs: Int,
        endToEndMs: Int,
        targetAppName: String? = nil,
        routedToBib: Bool = false,
        pasteMethod: DictationPasteMethod = .clipboardCmdV
    ) {
        self.id = id
        self.timestamp = timestamp
        self.text = text
        self.language = language
        self.detectedLanguage = detectedLanguage
        self.modelId = modelId
        self.audioDurationMs = max(0, audioDurationMs)
        self.transcriptionMs = max(0, transcriptionMs)
        self.endToEndMs = max(0, endToEndMs)
        self.targetAppName = targetAppName
        self.routedToBib = routedToBib
        self.pasteMethod = pasteMethod
    }

    /// Short preview string suitable for macOS menu bar items.
    public func menuPreview(maxLength: Int = 52) -> String {
        let singleLine = text
            .split(whereSeparator: \.isNewline)
            .joined(separator: " ")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        guard singleLine.count > maxLength else { return singleLine }
        let idx = singleLine.index(singleLine.startIndex, offsetBy: max(1, maxLength - 1))
        return "\(singleLine[..<idx])…"
    }
}

/// Pure bounded newest-first buffer for dictation history management.
public struct DictationHistoryBuffer: Sendable, Equatable {
    public private(set) var entries: [DictationHistoryEntry]
    public var maxEntries: Int

    public init(entries: [DictationHistoryEntry] = [], maxEntries: Int = 200) {
        self.maxEntries = max(1, maxEntries)
        self.entries = Array(entries.prefix(self.maxEntries))
    }

    public mutating func append(_ entry: DictationHistoryEntry) {
        entries.insert(entry, at: 0)
        if entries.count > maxEntries {
            entries.removeLast(entries.count - maxEntries)
        }
    }

    public mutating func delete(id: UUID) {
        entries.removeAll { $0.id == id }
    }

    public mutating func clear() {
        entries.removeAll(keepingCapacity: false)
    }

    public func search(query: String) -> [DictationHistoryEntry] {
        let q = query.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !q.isEmpty else { return entries }
        return entries.filter { entry in
            entry.text.lowercased().contains(q)
                || (entry.targetAppName?.lowercased().contains(q) ?? false)
        }
    }
}
