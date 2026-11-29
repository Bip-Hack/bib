import Foundation

/// Outcome of routing a cleaned dictation transcript:
/// pure dictation (zero LLM involvement) vs explicit Bib voice command.
public enum DictationCommandRoute: Sendable, Equatable {
    case empty
    case dictate(text: String)
    case bibCommand(command: String, originalTranscript: String)
}

/// Post-processing pipeline for `whisper.cpp` transcripts, ported from Handy's
/// `audio_toolkit/text.rs` (MIT License, Copyright (c) 2025 CJ Pais).
///
/// Handles:
/// - Whisper non-speech bracket/parenthesis artifact removal (`[BLANK_AUDIO]`, `(music)`)
/// - 3+ repeated word stutter collapse
/// - Optional conservative filler word removal (universal + language-gated)
/// - Custom word n-gram fuzzy replacement (Levenshtein + Soundex)
/// - Optional explicit Bib wake-word routing ("Hey Bib, ...")
public enum DictationTextProcessor {
    private static let universalFillerWords: Set<String> = [
        "uh", "uhm", "umm", "uhh", "uhhh", "ehh", "ehm", "ahm", "hmm", "hm", "mmm",
    ]

    private static let languageGatedFillers: [String: Set<String>] = [
        "en": ["um", "ah", "eh"],
        "de": ["äh", "ähm"],
        "fr": ["euh"],
        "tr": ["eee", "ııı"],
    ]

    private static let knownWhisperHallucinations: Set<String> = [
        "blank_audio",
        "no_speech",
        "music",
        "applause",
        "laughter",
        "silence",
        "inaudible",
        "sighs",
        "coughing",
        "thank you for watching",
        "thank you for watching.",
        "thanks for watching",
        "thanks for watching.",
        "subtitles by the amara.org community",
        "vielen dank fürs zuschauen",
        "vielen dank fürs zuschauen.",
        "untertitel der amara.org-community",
        "izlediğiniz için teşekkürler",
        "izlediğiniz için teşekkürler.",
    ]

    /// Cleans raw `whisper.cpp` output into paste-ready prose.
    public static func cleanWhisperTranscript(
        _ raw: String,
        language: DictationLanguage,
        detectedLanguage: String? = nil,
        filterFillers: Bool = false,
        customWords: [String] = []
    ) -> String {
        var text = stripBracketedArtifacts(raw)
        text = collapseWhitespace(text)
        guard !text.isEmpty else { return "" }

        if isKnownHallucinationOnly(text) {
            return ""
        }

        text = collapseStutters(text)

        if filterFillers {
            let effectiveLang = resolveLanguageCode(selected: language, detected: detectedLanguage)
            text = removeFillers(text, languageCode: effectiveLang)
        }

        if !customWords.isEmpty {
            text = applyCustomWords(text, customWords: customWords, threshold: 0.30)
        }

        return collapseWhitespace(text)
    }

    /// Decides whether a cleaned transcript is plain dictation (zero LLM involvement) or
    /// an explicit Bib command starting with a configured wake prefix (e.g. `"Hey Bib, ..."`).
    public static func route(
        transcript: String,
        wakeWordRoutingEnabled: Bool,
        wakePrefixes: [String] = ["hey bip", "bip", "hey bib", "bib"]
    ) -> DictationCommandRoute {
        let cleaned = transcript.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cleaned.isEmpty else { return .empty }
        guard wakeWordRoutingEnabled else { return .dictate(text: cleaned) }

        let normalizedPrefixes = wakePrefixes
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() }
            .filter { !$0.isEmpty }
            .sorted { $0.count > $1.count }

        let lowered = cleaned.lowercased()
        for prefix in normalizedPrefixes {
            guard lowered.hasPrefix(prefix) else { continue }
            let afterPrefixIndex = cleaned.index(cleaned.startIndex, offsetBy: prefix.count)
            guard afterPrefixIndex < cleaned.endIndex else {
                // Saying just "Bib" alone stays literal dictation rather than an empty command.
                continue
            }
            let boundaryChar = cleaned[afterPrefixIndex]
            // Must be separated by punctuation or whitespace, not part of another word like "Bible".
            guard boundaryChar.isWhitespace || ",:;.!?-–—".contains(boundaryChar) else {
                continue
            }
            let remainder = cleaned[afterPrefixIndex...]
                .drop(while: { $0.isWhitespace || ",:;.!?-–—".contains($0) })
            let command = String(remainder).trimmingCharacters(in: .whitespacesAndNewlines)
            if !command.isEmpty {
                return .bibCommand(command: command, originalTranscript: cleaned)
            }
        }

        return .dictate(text: cleaned)
    }

    // MARK: - Artifact & Stutter Cleanup

    private static func stripBracketedArtifacts(_ input: String) -> String {
        // Strip non-speech annotations emitted by whisper.cpp like [BLANK_AUDIO], (music), ♪...♪
        var result = input
        let patterns = [
            #"\[[^\]]*\]"#,
            #"\((?:music|applause|laughter|silence|inaudible|sighs?|coughing|panting|buzzing|background noise|speaking [a-z ]+|blank audio)[^)]*\)"#,
            #"♪[^♪]*♪"#,
        ]
        for pattern in patterns {
            if let regex = try? NSRegularExpression(pattern: pattern, options: [.caseInsensitive]) {
                let range = NSRange(result.startIndex..<result.endIndex, in: result)
                result = regex.stringByReplacingMatches(in: result, range: range, withTemplate: " ")
            }
        }
        return result
    }

    private static func isKnownHallucinationOnly(_ text: String) -> Bool {
        let normalized = text
            .trimmingCharacters(in: .whitespacesAndNewlines)
            .lowercased()
        return knownWhisperHallucinations.contains(normalized)
    }

    /// Collapses 3+ consecutive repetitions of an alphabetic word to a single word (Handy parity).
    public static func collapseStutters(_ text: String) -> String {
        let words = text.split(whereSeparator: \.isWhitespace).map(String.init)
        guard !words.isEmpty else { return text }

        var result: [String] = []
        result.reserveCapacity(words.count)
        var index = 0
        while index < words.count {
            let word = words[index]
            let lower = word.lowercased()
            let isPureAlpha = !lower.isEmpty && lower.allSatisfy(\.isLetter)
            if isPureAlpha {
                var run = 1
                while index + run < words.count && words[index + run].lowercased() == lower {
                    run += 1
                }
                if run >= 3 {
                    result.append(word)
                    index += run
                    continue
                }
            }
            result.append(word)
            index += 1
        }
        return result.joined(separator: " ")
    }

    private static func resolveLanguageCode(selected: DictationLanguage, detected: String?) -> String? {
        if selected != .auto {
            return selected.whisperCode
        }
        guard let detected, !detected.isEmpty else { return nil }
        let base = detected.lowercased().split(whereSeparator: { $0 == "-" || $0 == "_" }).first
        return base.map(String.init)
    }

    /// Removes universal and language-gated filler words, handing sentence-initial capitalization
    /// to the following word ("Um, so I think" -> "So I think").
    public static func removeFillers(_ text: String, languageCode: String?) -> String {
        var fillers = universalFillerWords
        if let languageCode, let gated = languageGatedFillers[languageCode] {
            fillers.formUnion(gated)
        }

        let tokens = text.split(whereSeparator: \.isWhitespace).map(String.init)
        var result: [String] = []
        result.reserveCapacity(tokens.count)
        var promoteCapital = false

        for token in tokens {
            let (prefix, core, suffix) = splitPunctuation(token)
            let normalized = core.lowercased()
            if !normalized.isEmpty && fillers.contains(normalized) {
                if let firstLetter = core.first, firstLetter.isUppercase {
                    promoteCapital = true
                }
                continue
            }
            if promoteCapital {
                promoteCapital = false
                result.append("\(prefix)\(capitalizeFirstLetter(core))\(suffix)")
            } else {
                result.append(token)
            }
        }
        return result.joined(separator: " ")
    }

    // MARK: - Custom Word Fuzzy Matching (Handy Levenshtein + Soundex port)

    public static func applyCustomWords(
        _ text: String,
        customWords: [String],
        threshold: Double = 0.30
    ) -> String {
        guard !customWords.isEmpty else { return text }

        struct KeyEntry {
            let wordIndex: Int
            let key: String
        }

        var entries: [KeyEntry] = []
        for (idx, word) in customWords.enumerated() {
            let primary = matchKey(word)
            if isAsciiAlphanumeric(primary) {
                entries.append(KeyEntry(wordIndex: idx, key: primary))
            }
            if word.contains("&") {
                let expanded = matchKey(word.replacingOccurrences(of: "&", with: " and "))
                if isAsciiAlphanumeric(expanded) && expanded != primary {
                    entries.append(KeyEntry(wordIndex: idx, key: expanded))
                }
            }
        }
        guard !entries.isEmpty else { return text }

        let words = text.split(whereSeparator: \.isWhitespace).map(String.init)
        var output: [String] = []
        output.reserveCapacity(words.count)
        var i = 0

        while i < words.count {
            var bestMatch: (span: Int, replacement: String, score: Double)?

            for span in stride(from: min(3, words.count - i), through: 1, by: -1) {
                let slice = Array(words[i..<(i + span)])
                // Never cross punctuation boundaries in multi-word n-grams.
                if span > 1 {
                    let hasInternalPunct = slice.dropLast().contains { !splitPunctuation($0).2.isEmpty }
                    if hasInternalPunct { continue }
                }

                let ngram = slice.map(matchKey).joined()
                guard isAsciiAlphanumeric(ngram), ngram.count <= 50 else { continue }

                for entry in entries {
                    let maxLen = Double(max(ngram.count, entry.key.count))
                    let lenDiff = Double(abs(ngram.count - entry.key.count))
                    if lenDiff > max(maxLen * 0.25, 2.0) { continue }

                    let dist = levenshtein(ngram, entry.key)
                    let levScore = maxLen > 0 ? Double(dist) / maxLen : 1.0
                    let phonetic = isAsciiAlphabetic(ngram)
                        && isAsciiAlphabetic(entry.key)
                        && soundex(ngram) == soundex(entry.key)
                    let score = phonetic ? levScore * 0.3 : levScore

                    if score < threshold && (bestMatch == nil || score < bestMatch!.score) {
                        bestMatch = (span, customWords[entry.wordIndex], score)
                    }
                }
            }

            if let match = bestMatch {
                let firstParts = splitPunctuation(words[i])
                let lastParts = splitPunctuation(words[i + match.span - 1])
                let cased = preserveCasePattern(original: firstParts.1, replacement: match.replacement)
                output.append("\(firstParts.0)\(cased)\(lastParts.2)")
                i += match.span
            } else {
                output.append(words[i])
                i += 1
            }
        }

        return output.joined(separator: " ")
    }

    private static func matchKey(_ word: String) -> String {
        String(word.filter { $0.isLetter || $0.isNumber }).lowercased()
    }

    private static func isAsciiAlphanumeric(_ s: String) -> Bool {
        !s.isEmpty && s.unicodeScalars.allSatisfy {
            ($0.value >= 48 && $0.value <= 57) || ($0.value >= 97 && $0.value <= 122)
        }
    }

    private static func isAsciiAlphabetic(_ s: String) -> Bool {
        !s.isEmpty && s.unicodeScalars.allSatisfy { $0.value >= 97 && $0.value <= 122 }
    }

    private static func splitPunctuation(_ word: String) -> (String, String, String) {
        let chars = Array(word)
        guard let firstAlpha = chars.firstIndex(where: { $0.isLetter || $0.isNumber }),
              let lastAlpha = chars.lastIndex(where: { $0.isLetter || $0.isNumber }) else {
            return ("", word, "")
        }
        let prefix = String(chars[..<firstAlpha])
        let core = String(chars[firstAlpha...lastAlpha])
        let suffix = String(chars[(lastAlpha + 1)...])
        return (prefix, core, suffix)
    }

    private static func capitalizeFirstLetter(_ s: String) -> String {
        guard let first = s.first else { return s }
        return String(first).uppercased() + s.dropFirst()
    }

    private static func preserveCasePattern(original: String, replacement: String) -> String {
        guard !original.isEmpty else { return replacement }
        if original.allSatisfy({ !$0.isLetter || $0.isUppercase }) && original.contains(where: \.isLetter) {
            return replacement.uppercased()
        }
        if let first = original.first, first.isUppercase,
           let repFirst = replacement.first, repFirst.isLowercase {
            return capitalizeFirstLetter(replacement)
        }
        return replacement
    }

    private static func levenshtein(_ lhs: String, _ rhs: String) -> Int {
        let a = Array(lhs.utf8)
        let b = Array(rhs.utf8)
        if a.isEmpty { return b.count }
        if b.isEmpty { return a.count }
        var prev = Array(0...b.count)
        var curr = Array(repeating: 0, count: b.count + 1)
        for i in 1...a.count {
            curr[0] = i
            for j in 1...b.count {
                let cost = a[i - 1] == b[j - 1] ? 0 : 1
                curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
            }
            swap(&prev, &curr)
        }
        return prev[b.count]
    }

    private static func soundex(_ word: String) -> String {
        let chars = Array(word.uppercased())
        guard let first = chars.first else { return "" }
        func code(_ c: Character) -> Character? {
            switch c {
            case "B", "F", "P", "V": "1"
            case "C", "G", "J", "K", "Q", "S", "X", "Z": "2"
            case "D", "T": "3"
            case "L": "4"
            case "M", "N": "5"
            case "R": "6"
            default: nil
            }
        }
        var out: [Character] = [first]
        var lastCode = code(first)
        for ch in chars.dropFirst() {
            if out.count == 4 { break }
            let mapped = code(ch)
            if let mapped, mapped != lastCode {
                out.append(mapped)
            }
            if ch != "H" && ch != "W" {
                lastCode = mapped
            }
        }
        while out.count < 4 { out.append("0") }
        return String(out)
    }

    private static func collapseWhitespace(_ input: String) -> String {
        input
            .split(whereSeparator: \.isWhitespace)
            .joined(separator: " ")
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }
}
