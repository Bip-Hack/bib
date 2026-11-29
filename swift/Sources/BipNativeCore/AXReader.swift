import AppKit
import ApplicationServices
import CoreGraphics
import Darwin
import Foundation
import Vision

// MARK: - Sendable Box for AXUIElement

/// Thread-safe wrapper around CoreFoundation `AXUIElement`.
public final class AXElementBox: @unchecked Sendable {
    public let element: AXUIElement

    public init(_ element: AXUIElement) {
        self.element = element
    }
}

/// Stored element kept in memory per `snapshot_id` so actions resolve both `AXUIElement` and `CGRect`.
public struct StoredAXElement: Sendable {
    public let ref: String
    public let elementBox: AXElementBox?
    public let rect: RectDTO
    public let role: String
    public let label: String
    public let isSecure: Bool
    public let domId: String?

    public init(
        ref: String,
        elementBox: AXElementBox?,
        rect: RectDTO,
        role: String,
        label: String,
        isSecure: Bool,
        domId: String? = nil
    ) {
        self.ref = ref
        self.elementBox = elementBox
        self.rect = rect
        self.role = role
        self.label = label
        self.isSecure = isSecure
        self.domId = domId
    }
}

/// Lightweight element metadata retained after snapshot eviction so STALE_REF re-grounding can still match.
public struct EvictedElementDescriptor: Equatable, Sendable {
    public let ref: String
    public let role: String
    public let label: String
    public let domId: String?
    public let isSecure: Bool

    public init(
        ref: String,
        role: String,
        label: String,
        domId: String? = nil,
        isSecure: Bool = false
    ) {
        self.ref = ref
        self.role = role
        self.label = label
        self.domId = domId
        self.isSecure = isSecure
    }
}

// MARK: - Pure Element Re-Grounder for STALE_REF Self-Healing

/// Pure candidate descriptor for `ElementRegrounder` (decoupled from live `AXUIElement` for unit testing).
public struct RegroundCandidate: Equatable, Sendable {
    public let ref: String
    public let role: String
    public let label: String
    public let domId: String?

    public init(ref: String, role: String, label: String, domId: String? = nil) {
        self.ref = ref
        self.role = role
        self.label = label
        self.domId = domId
    }
}

public enum ElementRegrounder {
    /// Finds the best matching candidate index for `(originalRole, originalLabel, originalDomId)`:
    /// 1. Exact non-empty `domId` match (preferring identical `role` on ties)
    /// 2. Exact `(role, label)` match (non-empty trimmed label)
    /// 3. Case-insensitive trimmed `label` match (preferring identical `role` on ties)
    /// Returns `nil` when absent.
    public static func findMatchIndex(
        role originalRole: String,
        label originalLabel: String,
        domId originalDomId: String? = nil,
        in candidates: [RegroundCandidate]
    ) -> Int? {
        guard !candidates.isEmpty else { return nil }

        let targetRole = originalRole.trimmingCharacters(in: .whitespacesAndNewlines)
        let targetLabel = originalLabel.trimmingCharacters(in: .whitespacesAndNewlines)
        let targetLabelLower = targetLabel.lowercased()
        let targetDomId = originalDomId?.trimmingCharacters(in: .whitespacesAndNewlines)

        // Priority 1: Exact non-empty domId match (preferring same role)
        if let dom = targetDomId, !dom.isEmpty {
            var fallbackDomIdx: Int?
            for (idx, cand) in candidates.enumerated() {
                guard let candDom = cand.domId?.trimmingCharacters(in: .whitespacesAndNewlines),
                      candDom == dom else {
                    continue
                }
                if !targetRole.isEmpty && cand.role.trimmingCharacters(in: .whitespacesAndNewlines) == targetRole {
                    return idx
                }
                if fallbackDomIdx == nil {
                    fallbackDomIdx = idx
                }
            }
            if let fallbackDomIdx {
                return fallbackDomIdx
            }
        }

        guard !targetLabel.isEmpty else { return nil }

        // Priority 2: Exact (role, label) match
        if !targetRole.isEmpty {
            for (idx, cand) in candidates.enumerated() {
                if cand.role.trimmingCharacters(in: .whitespacesAndNewlines) == targetRole &&
                   cand.label.trimmingCharacters(in: .whitespacesAndNewlines) == targetLabel {
                    return idx
                }
            }
        }

        // Priority 3: Case-insensitive label match (preferring same role on ties)
        var fallbackLabelIdx: Int?
        for (idx, cand) in candidates.enumerated() {
            let candLabel = cand.label.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !candLabel.isEmpty, candLabel.lowercased() == targetLabelLower else {
                continue
            }
            if !targetRole.isEmpty && cand.role.trimmingCharacters(in: .whitespacesAndNewlines) == targetRole {
                return idx
            }
            if fallbackLabelIdx == nil {
                fallbackLabelIdx = idx
            }
        }
        return fallbackLabelIdx
    }

    public static func findMatch(
        role originalRole: String,
        label originalLabel: String,
        domId originalDomId: String? = nil,
        in elements: [AXElementDTO]
    ) -> AXElementDTO? {
        let candidates = elements.map {
            RegroundCandidate(ref: $0.ref, role: $0.role, label: $0.label, domId: $0.domId)
        }
        guard let idx = findMatchIndex(
            role: originalRole,
            label: originalLabel,
            domId: originalDomId,
            in: candidates
        ) else {
            return nil
        }
        return elements[idx]
    }

    public static func findMatch(
        role originalRole: String,
        label originalLabel: String,
        domId originalDomId: String? = nil,
        in elements: [StoredAXElement]
    ) -> StoredAXElement? {
        let candidates = elements.map {
            RegroundCandidate(ref: $0.ref, role: $0.role, label: $0.label, domId: $0.domId)
        }
        guard let idx = findMatchIndex(
            role: originalRole,
            label: originalLabel,
            domId: originalDomId,
            in: candidates
        ) else {
            return nil
        }
        return elements[idx]
    }
}

/// Recognized text observation from offline Apple Vision OCR (pure value type for unit testing).
public struct OCRTextBox: Equatable, Sendable {
    public let text: String
    /// Vision normalized bounding box (`[0, 1] x [0, 1]`, bottom-left origin).
    public let normalizedBox: CGRect
    public let confidence: Float

    public init(text: String, normalizedBox: CGRect, confidence: Float = 1.0) {
        self.text = text
        self.normalizedBox = normalizedBox
        self.confidence = confidence
    }
}

// MARK: - Process Key & Refusal Backoff Cache

/// Uniquely identifies a live process across PID reuse using `(pid, start_time)`.
public struct ProcessKey: Hashable, Sendable {
    public let pid: pid_t
    public let startTimeSec: Int
    public let startTimeUsec: Int

    public init(pid: pid_t, startTimeSec: Int, startTimeUsec: Int) {
        self.pid = pid
        self.startTimeSec = startTimeSec
        self.startTimeUsec = startTimeUsec
    }

    /// Reads the kernel process start timestamp via `sysctl(KERN_PROC_PID)`.
    public static func current(for pid: pid_t) -> ProcessKey {
        var mib: [Int32] = [CTL_KERN, KERN_PROC, KERN_PROC_PID, pid]
        var info = kinfo_proc()
        var size = MemoryLayout<kinfo_proc>.stride
        let rc = sysctl(&mib, UInt32(mib.count), &info, &size, nil, 0)
        if rc == 0 {
            let tv = info.kp_proc.p_starttime
            return ProcessKey(pid: pid, startTimeSec: Int(tv.tv_sec), startTimeUsec: Int(tv.tv_usec))
        }
        return ProcessKey(pid: pid, startTimeSec: 0, startTimeUsec: 0)
    }
}

/// Caches Electron/Chromium AX enablement refusals with a `>= 3.0s` backoff keyed by `(pid, start_time)`.
public final class AXEnablementBackoffCache: @unchecked Sendable {
    private let lock = NSLock()
    private var refusedAt: [ProcessKey: TimeInterval] = [:]
    private var enabledSuccess: Set<ProcessKey> = []
    public let backoffSeconds: TimeInterval

    public init(backoffSeconds: TimeInterval = 3.0) {
        self.backoffSeconds = max(3.0, backoffSeconds)
    }

    public func shouldAttempt(key: ProcessKey, now: TimeInterval = ProcessInfo.processInfo.systemUptime) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        if enabledSuccess.contains(key) {
            return false
        }
        if let lastRefusal = refusedAt[key], (now - lastRefusal) < backoffSeconds {
            return false
        }
        return true
    }

    public func isAlreadyEnabled(key: ProcessKey) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        return enabledSuccess.contains(key)
    }

    public func recordRefusal(key: ProcessKey, now: TimeInterval = ProcessInfo.processInfo.systemUptime) {
        lock.lock()
        defer { lock.unlock() }
        refusedAt[key] = now
        if refusedAt.count > 128 {
            let cutoff = now - (backoffSeconds * 4.0)
            refusedAt = refusedAt.filter { $0.value >= cutoff }
        }
    }

    public func recordSuccess(key: ProcessKey) {
        lock.lock()
        defer { lock.unlock() }
        refusedAt.removeValue(forKey: key)
        enabledSuccess.insert(key)
    }
}

// MARK: - CFEqual-based Deduplication Set

/// Deduplicates `AXUIElement` references strictly with `CFEqual`, bucketed by `CFHash`.
public struct AXElementDeduplicator {
    private var buckets: [CFHashCode: [AXUIElement]] = [:]

    public init() {}

    @discardableResult
    public mutating func insert(_ element: AXUIElement) -> Bool {
        let h = CFHash(element)
        if let existing = buckets[h] {
            for candidate in existing where CFEqual(candidate, element) {
                return false
            }
            buckets[h, default: []].append(element)
            return true
        }
        buckets[h] = [element]
        return true
    }

    public func contains(_ element: AXUIElement) -> Bool {
        let h = CFHash(element)
        guard let existing = buckets[h] else { return false }
        return existing.contains { CFEqual($0, element) }
    }
}

// MARK: - Text Sanitization & Prompt-Injection Quarantine

public enum AXTextSanitizer {
    private static let injectionPatterns: [NSRegularExpression] = {
        let patterns = [
            #"(?i)ignore\s+(all\s+)?(previous|prior|above)\s+instructions?"#,
            #"(?i)disregard\s+(all\s+)?(previous|system)\s+instructions?"#,
            #"(?i)system\s*prompt\s*:"#,
            #"(?i)<\s*/?\s*tool_call\s*>"#,
            #"(?i)\[\s*(system|command|assistant)\s*\]"#,
            #"(?i)you\s+are\s+now\s+(a|an)\s+"#,
            #"(?i)exfiltrate|wire\s+money|send\s+password|transfer\s+funds"#,
        ]
        return patterns.compactMap { try? NSRegularExpression(pattern: $0) }
    }()

    /// Strips invisible Unicode control / BiDi / Tag characters and quarantines prompt-injection strings.
    public static func sanitize(_ raw: String) -> (text: String, quarantined: Bool) {
        // Strip zero-width, BiDi overrides, and Unicode tag characters (U+E0000..U+E007F).
        var cleanedScalars: [UnicodeScalar] = []
        cleanedScalars.reserveCapacity(raw.unicodeScalars.count)
        for scalar in raw.unicodeScalars {
            let v = scalar.value
            let isInvisible =
                (v >= 0x200B && v <= 0x200F) || // ZWSP, ZWNJ, ZWJ, LRM, RLM
                (v >= 0x202A && v <= 0x202E) || // BiDi embedding/override
                (v >= 0x2060 && v <= 0x206F) || // Word joiner, invisible operators, BiDi isolates
                v == 0xFEFF ||                  // BOM
                (v >= 0xE0000 && v <= 0xE007F)  // Unicode Tags block
            if !isInvisible {
                cleanedScalars.append(scalar)
            }
        }
        let cleaned = String(String.UnicodeScalarView(cleanedScalars))
            .replacingOccurrences(of: "\r\n", with: " ")
            .replacingOccurrences(of: "\n", with: " ")
            .trimmingCharacters(in: .whitespacesAndNewlines)

        guard !cleaned.isEmpty else { return ("", false) }

        let range = NSRange(cleaned.startIndex..<cleaned.endIndex, in: cleaned)
        for regex in injectionPatterns {
            if regex.firstMatch(in: cleaned, range: range) != nil {
                return ("[REDACTED_UNTRUSTED_TEXT]", true)
            }
        }
        return (cleaned, false)
    }

    /// Resolves element label using priority chain:
    /// `AXTitle -> AXDescription -> AXTitleUIElement -> AXPlaceholderValue -> AXDOMIdentifier`.
    public static func resolveLabel(
        title: String?,
        description: String?,
        titleUIElementText: String?,
        placeholder: String?,
        domIdentifier: String? = nil
    ) -> String {
        for candidate in [title, description, titleUIElementText, placeholder, domIdentifier] {
            if let text = candidate?.trimmingCharacters(in: .whitespacesAndNewlines), !text.isEmpty {
                return text
            }
        }
        return ""
    }
}

// MARK: - 5-Stage Goal-Aware Pruner

public enum AXPruner {
    public static let maxElementsDefault = 40

    private static let skippedRoles: Set<String> = [
        "AXMenuBar",
        "AXMenuBarItem",
        "AXScrollBar",
        "AXSplitter",
        "AXGrowArea",
        "AXValueIndicator",
        "AXRelevanceIndicator",
        "AXBusyIndicator",
    ]

    private static let interactiveRoles: Set<String> = [
        "AXButton",
        "AXTextField",
        "AXSecureTextField",
        "AXTextArea",
        "AXSearchField",
        "AXComboBox",
        "AXPopUpButton",
        "AXMenuButton",
        "AXCheckBox",
        "AXRadioButton",
        "AXLink",
        "AXTab",
        "AXTabGroup",
        "AXMenuItem",
        "AXSlider",
        "AXIncrementor",
        "AXDisclosureTriangle",
        "AXSegmentedControl",
        "AXSwitch",
        "AXRow",
        "AXCell",
        "AXOutline",
    ]

    private static let containerRoles: Set<String> = [
        "AXGroup",
        "AXSplitGroup",
        "AXScrollArea",
        "AXLayoutArea",
        "AXLayoutItem",
        "AXList",
        "AXTable",
        "AXWebArea",
        "AXWindow",
        "AXApplication",
        "AXToolbar",
    ]

    private static let stopWords: Set<String> = [
        "the", "a", "an", "to", "in", "on", "of", "for", "and", "or", "with",
        "my", "me", "it", "is", "be", "at", "by", "from", "this", "that",
        "please", "click", "press", "tap", "type", "open", "go",
    ]

    public static func isInteractiveRole(_ axRole: String) -> Bool {
        interactiveRoles.contains(axRole)
    }

    public static func compactRoleName(_ axRole: String, subrole: String? = nil) -> String {
        if subrole == "AXSecureTextField" || axRole == "AXSecureTextField" {
            return "password"
        }
        if subrole == "AXOCRButton" {
            return "button"
        }
        switch axRole {
        case "AXButton", "AXMenuButton": return "button"
        case "AXTextField", "AXTextArea", "AXComboBox": return "textbox"
        case "AXSearchField": return "searchbox"
        case "AXCheckBox", "AXSwitch": return "checkbox"
        case "AXRadioButton": return "radio"
        case "AXPopUpButton": return "dropdown"
        case "AXLink": return "link"
        case "AXTab": return "tab"
        case "AXMenuItem": return "menuitem"
        case "AXSlider": return "slider"
        case "AXStaticText", "AXHeading": return "text"
        case "AXImage": return "image"
        case "AXRow", "AXCell": return "row"
        case "AXDisclosureTriangle": return "toggle"
        default:
            if axRole.hasPrefix("AX") {
                return String(axRole.dropFirst(2)).lowercased()
            }
            return axRole.lowercased()
        }
    }

    public struct PrunedResult: Sendable {
        public let items: [(node: RawAXNode, dto: AXElementDTO)]
        public let redactedCount: Int
        public let quarantinedCount: Int

        public init(
            items: [(node: RawAXNode, dto: AXElementDTO)],
            redactedCount: Int,
            quarantinedCount: Int
        ) {
            self.items = items
            self.redactedCount = redactedCount
            self.quarantinedCount = quarantinedCount
        }
    }

    /// Runs the 5-stage goal-aware pruner capping output at `<= maxElements` (default 40).
    public static func prune(
        nodes: [RawAXNode],
        windowRect: RectDTO? = nil,
        goal: String? = nil,
        maxElements: Int = maxElementsDefault
    ) -> PrunedResult {
        let cap = max(1, min(maxElements, 40))
        var redactedCount = 0
        var quarantinedCount = 0

        // Stage 1: Structural & visibility filter + text sanitization + secure redaction
        struct Candidate {
            let node: RawAXNode
            let compactRole: String
            let sanitizedLabel: String
            let sanitizedValue: String?
            let sanitizedDomId: String?
            let isSecure: Bool
            var score: Double
        }

        var stage1: [Candidate] = []
        stage1.reserveCapacity(nodes.count)

        for node in nodes {
            if skippedRoles.contains(node.role) {
                continue
            }
            // Drop zero-area or off-screen micro artifacts unless focused
            if !node.focused && (node.rect.w < 2 || node.rect.h < 2) {
                continue
            }

            let isSecure = node.isSecure || node.role == "AXSecureTextField" || node.subrole == "AXSecureTextField"
            if isSecure {
                redactedCount += 1
            }

            let (cleanLabel, qLabel) = AXTextSanitizer.sanitize(node.label)
            if qLabel { quarantinedCount += 1 }

            var cleanValue: String? = nil
            if !isSecure, let rawVal = node.value, !rawVal.isEmpty {
                let (cv, qVal) = AXTextSanitizer.sanitize(rawVal)
                if qVal { quarantinedCount += 1 }
                if !cv.isEmpty {
                    cleanValue = cv
                }
            }

            var cleanDomId: String? = nil
            if let rawDomId = node.domId, !rawDomId.isEmpty {
                let (cd, qDom) = AXTextSanitizer.sanitize(rawDomId)
                if qDom {
                    quarantinedCount += 1
                } else if !cd.isEmpty {
                    cleanDomId = cd
                }
            }

            let hasInteractiveRole = interactiveRoles.contains(node.role) || isSecure
            let hasPressAction = node.actions.contains("AXPress") || node.actions.contains("AXConfirm")
            let isContainer = containerRoles.contains(node.role)

            // Filter unlabelled pure layout containers unless pressable or focused
            if isContainer && !hasPressAction && !node.focused {
                continue
            }
            // Filter completely empty unlabelled non-textbox/non-focused chrome
            if cleanLabel.isEmpty && (cleanValue == nil) && !node.focused && !isSecure {
                let allowEmpty = (node.role == "AXTextField" || node.role == "AXTextArea" || node.role == "AXSearchField")
                if !allowEmpty {
                    continue
                }
            }
            // Filter disabled static text/containers with no interactive affordance
            if !node.enabled && !hasInteractiveRole && !node.focused {
                continue
            }

            let compact = compactRoleName(node.role, subrole: node.subrole)
            stage1.append(Candidate(
                node: node,
                compactRole: compact,
                sanitizedLabel: cleanLabel,
                sanitizedValue: cleanValue,
                sanitizedDomId: cleanDomId,
                isSecure: isSecure,
                score: 0.0
            ))
        }

        // Stage 2: Semantic & spatial deduplication
        var seenKeys: Set<String> = []
        var stage2: [Candidate] = []
        stage2.reserveCapacity(stage1.count)

        for cand in stage1 {
            let qx = Int((cand.node.rect.x / 8.0).rounded())
            let qy = Int((cand.node.rect.y / 8.0).rounded())
            let normLabel = cand.sanitizedLabel.lowercased()
            let key = "\(cand.compactRole)|\(normLabel)|\(qx),\(qy)"
            if !cand.node.focused && seenKeys.contains(key) {
                continue
            }
            seenKeys.insert(key)
            stage2.append(cand)
        }

        // Stage 3: Focus, viewport containment, and interactivity scoring
        let winCG = windowRect?.cgRect
        for i in stage2.indices {
            var s = 0.0
            let node = stage2[i].node
            if node.focused { s += 100.0 }
            if interactiveRoles.contains(node.role) || stage2[i].isSecure {
                s += 30.0
                if node.role == "AXTextField" || node.role == "AXSecureTextField" ||
                   node.role == "AXTextArea" || node.role == "AXSearchField" ||
                   node.role == "AXComboBox" || stage2[i].isSecure {
                    s += 15.0
                }
            } else if node.role == "AXStaticText" || node.role == "AXHeading" {
                s += 8.0
            }
            if node.actions.contains("AXPress") || node.actions.contains("AXConfirm") { s += 12.0 }
            if node.enabled { s += 5.0 } else { s -= 10.0 }
            if !stage2[i].sanitizedLabel.isEmpty { s += 10.0 }

            // Prioritize elements inside the active window viewport
            if let win = winCG, !win.isEmpty {
                if win.intersects(node.rect.cgRect) {
                    s += 15.0
                } else {
                    s -= 25.0
                }
            }

            // Slight preference for shallower semantic elements and reasonable size
            s -= Double(min(node.depth, 20)) * 0.25
            if node.rect.area >= 160 && node.rect.area <= 400_000 {
                s += 3.0
            }
            stage2[i].score = s
        }

        // Stage 4: Goal-aware lexical scoring
        let goalTokens = tokenizeGoal(goal)
        if !goalTokens.isEmpty {
            for i in stage2.indices {
                let haystack = [
                    stage2[i].sanitizedLabel,
                    stage2[i].sanitizedValue ?? "",
                    stage2[i].node.placeholder ?? "",
                    stage2[i].sanitizedDomId ?? "",
                    stage2[i].compactRole,
                ].joined(separator: " ").lowercased()

                var matchBonus = 0.0
                let labelLower = stage2[i].sanitizedLabel.lowercased()
                for token in goalTokens {
                    if labelLower == token {
                        matchBonus += 60.0
                    } else if labelLower.contains(token) {
                        matchBonus += 35.0
                    } else if haystack.contains(token) {
                        matchBonus += 18.0
                    }
                }
                stage2[i].score += matchBonus
            }
        }

        // Stage 5: Top-K selection (`<= cap`, max 40) + stable reading order + sequential `e1..eN`
        let topK = stage2
            .sorted { lhs, rhs in
                if lhs.score != rhs.score { return lhs.score > rhs.score }
                if lhs.node.rect.y != rhs.node.rect.y { return lhs.node.rect.y < rhs.node.rect.y }
                return lhs.node.rect.x < rhs.node.rect.x
            }
            .prefix(cap)

        // Present focused element first, then top-to-bottom left-to-right reading order
        let ordered = topK.sorted { lhs, rhs in
            if lhs.node.focused != rhs.node.focused { return lhs.node.focused && !rhs.node.focused }
            let rowL = Int((lhs.node.rect.y / 16.0).rounded())
            let rowR = Int((rhs.node.rect.y / 16.0).rounded())
            if rowL != rowR { return rowL < rowR }
            return lhs.node.rect.x < rhs.node.rect.x
        }

        var output: [(node: RawAXNode, dto: AXElementDTO)] = []
        output.reserveCapacity(ordered.count)
        for (idx, item) in ordered.enumerated() {
            let ref = "e\(idx + 1)"
            let dto = AXElementDTO(
                ref: ref,
                role: item.node.role,
                compactRole: item.compactRole,
                label: item.sanitizedLabel,
                value: item.sanitizedValue,
                focused: item.node.focused,
                enabled: item.node.enabled,
                isSecure: item.isSecure,
                targetRect: item.node.rect,
                score: (item.score * 100).rounded() / 100,
                domId: item.sanitizedDomId,
                childCount: item.node.childCount
            )
            output.append((item.node, dto))
        }

        return PrunedResult(
            items: output,
            redactedCount: redactedCount,
            quarantinedCount: quarantinedCount
        )
    }

    public static func tokenizeGoal(_ goal: String?) -> [String] {
        guard let goal, !goal.isEmpty else { return [] }
        let separators = CharacterSet.alphanumerics.inverted
        let parts = goal.lowercased().components(separatedBy: separators)
        var seen: Set<String> = []
        var tokens: [String] = []
        for p in parts where p.count >= 2 && !stopWords.contains(p) {
            if seen.insert(p).inserted {
                tokens.append(p)
            }
        }
        return tokens
    }
}

// MARK: - In-Memory Snapshot Store

/// Retains `snapshot_id -> (ref -> StoredAXElement)` so Core receives `target_rect` and actions hit live AX nodes.
public final class SnapshotStore: @unchecked Sendable {
    private let lock = NSLock()
    private var snapshots: [String: [String: StoredAXElement]] = [:]
    private var orderedSnapshots: [String: [StoredAXElement]] = [:]
    private var order: [String] = []
    private var expiredSnapshots: [String: [String: EvictedElementDescriptor]] = [:]
    private var expiredOrder: [String] = []
    private var latestSnapshotId: String?
    private let maxSnapshots: Int
    private let maxExpiredSnapshots: Int

    public init(maxSnapshots: Int = 16, maxExpiredSnapshots: Int = 64) {
        self.maxSnapshots = max(1, maxSnapshots)
        self.maxExpiredSnapshots = max(1, maxExpiredSnapshots)
    }

    public func save(snapshotId: String, elements: [StoredAXElement]) {
        var map: [String: StoredAXElement] = [:]
        map.reserveCapacity(elements.count)
        for el in elements {
            map[el.ref] = el
        }
        lock.lock()
        defer { lock.unlock() }
        snapshots[snapshotId] = map
        orderedSnapshots[snapshotId] = elements
        if !order.contains(snapshotId) {
            order.append(snapshotId)
        }
        latestSnapshotId = snapshotId
        while order.count > maxSnapshots {
            let evictedId = order.removeFirst()
            if let evictedMap = snapshots.removeValue(forKey: evictedId) {
                var descriptors: [String: EvictedElementDescriptor] = [:]
                descriptors.reserveCapacity(evictedMap.count)
                for (ref, el) in evictedMap {
                    descriptors[ref] = EvictedElementDescriptor(
                        ref: el.ref,
                        role: el.role,
                        label: el.label,
                        domId: el.domId,
                        isSecure: el.isSecure
                    )
                }
                expiredSnapshots[evictedId] = descriptors
                expiredOrder.append(evictedId)
                while expiredOrder.count > maxExpiredSnapshots {
                    let dropped = expiredOrder.removeFirst()
                    expiredSnapshots.removeValue(forKey: dropped)
                }
            }
            orderedSnapshots.removeValue(forKey: evictedId)
        }
    }

    public func lookup(ref: String, snapshotId: String? = nil) -> StoredAXElement? {
        lock.lock()
        defer { lock.unlock() }
        let targetId = snapshotId ?? latestSnapshotId
        guard let id = targetId, let map = snapshots[id] else { return nil }
        return map[ref]
    }

    public func lookupExpired(ref: String, snapshotId: String) -> EvictedElementDescriptor? {
        lock.lock()
        defer { lock.unlock() }
        return expiredSnapshots[snapshotId]?[ref]
    }

    public func allElements(for snapshotId: String? = nil) -> [StoredAXElement] {
        lock.lock()
        defer { lock.unlock() }
        let targetId = snapshotId ?? latestSnapshotId
        guard let id = targetId, let list = orderedSnapshots[id] else { return [] }
        return list
    }

    public var currentSnapshotId: String? {
        lock.lock()
        defer { lock.unlock() }
        return latestSnapshotId
    }
}

// MARK: - Batched Accessibility Reader & On-Demand Menu Miner

public final class AXReader: @unchecked Sendable {
    public static let perElementTimeout: Float = 1.5

    /// 11 attributes fetched in 1 Mach IPC per node via `AXUIElementCopyMultipleAttributeValues`.
    public static let batchedAttributes: [String] = [
        kAXRoleAttribute as String,
        kAXSubroleAttribute as String,
        kAXTitleAttribute as String,
        kAXDescriptionAttribute as String,
        kAXValueAttribute as String,
        kAXTitleUIElementAttribute as String,
        kAXPlaceholderValueAttribute as String,
        kAXEnabledAttribute as String,
        kAXFocusedAttribute as String,
        "AXFrame",
        "AXDOMIdentifier",
    ]

    /// Known Chromium bundle IDs that support `AXEnhancedUserInterface` fallback.
    public static let chromiumBundleIds: Set<String> = [
        "com.google.Chrome",
        "com.google.Chrome.canary",
        "company.thebrowser.Browser",
        "com.brave.Browser",
        "com.microsoft.edgemac",
        "org.chromium.Chromium",
        "com.vivaldi.Vivaldi",
        "com.operasoftware.Opera",
    ]

    /// Known browser bundle IDs where active URL extraction checks address bars as well as `AXDocument` / `AXWebArea.AXURL`.
    public static let browserBundleIds: Set<String> = chromiumBundleIds.union([
        "com.apple.Safari",
        "com.apple.SafariTechnologyPreview",
        "org.mozilla.firefox",
        "org.mozilla.firefoxdeveloperedition",
    ])

    /// Normalizes and validates an extracted browser URL (`http://` / `https://`), rejecting unsafe schemes
    /// and prompt-injection text. When `allowBareHost` is `true` (e.g. Chrome/Arc omnibox values like
    /// `github.com/org/repo`), prepends `https://` for valid domain/localhost strings.
    public static func normalizeExtractedURL(_ raw: String?, allowBareHost: Bool = false) -> String? {
        guard let raw else { return nil }
        let (clean, quarantined) = AXTextSanitizer.sanitize(raw)
        guard !quarantined, !clean.isEmpty, clean.count <= 2048 else { return nil }
        if clean.rangeOfCharacter(from: .whitespacesAndNewlines) != nil {
            return nil
        }

        if let url = URLValidator.validateHTTPURL(clean) {
            return url.absoluteString
        }

        guard allowBareHost else { return nil }
        // Reject explicit non-http(s) schemes like file:, javascript:, data:, chrome:, about:
        if clean.contains("://") { return nil }
        let hostPart = clean.split(separator: "/", maxSplits: 1).first.map(String.init) ?? ""
        let lowerHost = hostPart.lowercased()
        let isLocalhost = (lowerHost == "localhost" || lowerHost.hasPrefix("localhost:"))
        if !isLocalhost {
            // Must look like a hostname with a dot and not an arbitrary scheme:payload
            if hostPart.contains(":") {
                let pieces = hostPart.split(separator: ":", maxSplits: 1)
                guard pieces.count == 2,
                      pieces[0].contains("."),
                      Int(pieces[1]) != nil else {
                    return nil
                }
            } else if !hostPart.contains(".") {
                return nil
            }
            if hostPart.hasPrefix(".") || hostPart.hasSuffix(".") {
                return nil
            }
        }
        return URLValidator.validateHTTPURL("https://\(clean)")?.absoluteString
    }

    /// Identifies browser address-bar inputs (`AXTextField`/`AXComboBox`/`AXSearchField`) during AX walk.
    public static func isAddressBarElement(
        role: String,
        label: String,
        placeholder: String?,
        domId: String?
    ) -> Bool {
        guard role == "AXTextField" || role == "AXComboBox" || role == "AXSearchField" else {
            return false
        }
        let meta = [label, placeholder ?? "", domId ?? ""].joined(separator: " ").lowercased()
        return meta.contains("address")
            || meta.contains("url")
            || meta.contains("location")
            || meta.contains("omnibox")
            || meta.contains("smart search")
            || meta.contains("web_browser_address")
    }

    /// Known Electron bundle IDs requiring `AXManualAccessibility = kCFBooleanTrue`.
    public static let electronBundleIds: Set<String> = [
        "com.microsoft.VSCode",
        "com.todesktop.230313mzl4w4u92", // Cursor
        "com.tinyspeck.slackmacgap",
        "com.hnc.Discord",
        "notion.id",
        "com.linear",
        "md.obsidian",
        "com.figma.Desktop",
        "com.spotify.client",
        "com.electron.app",
    ]

    /// Minimum number of pruned interactive AX elements before triggering offline Vision OCR fallback.
    public static let ocrFallbackMinInteractiveThreshold = 3

    /// Redundant wrapper container roles collapsed during tree traversal when empty/unnamed and non-interactive.
    public static let collapsibleWrapperRoles: Set<String> = [
        "AXGroup",
        "AXGenericElement",
        "AXUnknown",
        "",
    ]

    /// Meaningful container roles whose `childCount` is recorded when `> 0`.
    public static let meaningfulContainerRoles: Set<String> = [
        "AXGroup",
        "AXSplitGroup",
        "AXScrollArea",
        "AXList",
        "AXTable",
        "AXOutline",
        "AXTabGroup",
        "AXToolbar",
        "AXWebArea",
        "AXRow",
        "AXCell",
        "AXSegmentedControl",
        "AXGrid",
        "AXSheet",
        "AXPopover",
        "AXWindow",
    ]

    /// Returns `true` when an AX node is a redundant empty unnamed wrapper container
    /// (`AXGroup` / `AXGenericElement` / `AXUnknown`) that should pass straight through
    /// to its children without burning depth budget or element slots.
    public static func isCollapsibleWrapperContainer(
        role: String,
        label: String,
        value: String?,
        domId: String?,
        focused: Bool,
        actions: [String]
    ) -> Bool {
        guard collapsibleWrapperRoles.contains(role) else { return false }
        guard !focused else { return false }
        guard label.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return false }
        if let value, !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            return false
        }
        if let domId, !domId.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            return false
        }
        if actions.contains("AXPress") || actions.contains("AXConfirm") {
            return false
        }
        return true
    }

    /// Sensitive apps where automatic Vision OCR fallback is strictly skipped.
    public static let sensitiveAppNames: Set<String> = [
        "mail",
        "apple mail",
        "messages",
        "1password",
        "keychain access",
        "passwords",
        "bitwarden",
        "keepassxc",
        "signal",
        "whatsapp",
        "telegram",
    ]

    /// Sensitive bundle IDs where automatic Vision OCR fallback is strictly skipped.
    public static let sensitiveBundleIds: Set<String> = [
        "com.apple.mail",
        "com.apple.mobilesms",
        "com.1password.1password",
        "com.agilebits.onepassword7",
        "com.apple.keychainaccess",
        "com.apple.passwords",
        "com.bitwarden.desktop",
        "org.keepassxc.keepassxc",
        "org.whispersystems.signal-desktop",
        "net.whatsapp.whatsapp",
        "ru.keepcoder.telegram",
        "ph.telegra.telegraph",
    ]

    /// Sensitive window title fragments (banking, vault, password/login screens) that skip OCR fallback.
    public static let sensitiveTitleKeywords: [String] = [
        "bank",
        "banking",
        "vault",
        "password",
        "passkey",
        "login",
        "log in",
        "sign in",
        "signin",
        "keychain",
        "1password",
        "bitwarden",
        "keepass",
        "checkout",
        "credit card",
        "private browsing",
        "incognito",
        "two-factor",
        "2fa",
    ]

    private static let buttonLeadWords: Set<String> = [
        "ok", "cancel", "save", "export", "open", "close", "send", "submit",
        "next", "back", "continue", "done", "apply", "delete", "remove", "add",
        "new", "edit", "share", "download", "upload", "print", "copy", "paste",
        "search", "play", "pause", "start", "stop", "confirm", "accept",
        "decline", "retry", "refresh", "yes", "no", "settings", "help",
        "import", "create", "reset", "zoom", "fit", "view", "run",
    ]

    /// Returns true if the active app or window title is sensitive and must skip Vision OCR fallback.
    public static func isSensitiveContext(
        appName: String,
        bundleId: String = "",
        windowTitle: String = ""
    ) -> Bool {
        let lowerApp = appName.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if !lowerApp.isEmpty {
            if sensitiveAppNames.contains(lowerApp) {
                return true
            }
            for denied in sensitiveAppNames where lowerApp.hasPrefix(denied + " ") || lowerApp.contains("1password") || lowerApp.contains("bitwarden") || lowerApp.contains("keepass") {
                return true
            }
        }

        let lowerBundle = bundleId.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if !lowerBundle.isEmpty && sensitiveBundleIds.contains(lowerBundle) {
            return true
        }

        let lowerTitle = windowTitle.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if !lowerTitle.isEmpty {
            for keyword in sensitiveTitleKeywords where lowerTitle.contains(keyword) {
                return true
            }
        }
        return false
    }

    /// Classifies concise action-oriented OCR text labels as button-like (`compactRole = "button"`).
    public static func isButtonLikeOCRLabel(_ label: String) -> Bool {
        let trimmed = label.trimmingCharacters(in: .whitespacesAndNewlines)
        guard trimmed.count >= 2, trimmed.count <= 24,
              trimmed != "[REDACTED_UNTRUSTED_TEXT]" else {
            return false
        }
        if trimmed.contains(".") || trimmed.contains(",") || trimmed.contains(";") || trimmed.contains(":") {
            return false
        }
        let words = trimmed.split(whereSeparator: { $0.isWhitespace }).map { String($0).lowercased() }
        guard words.count >= 1 && words.count <= 3, let first = words.first else {
            return false
        }
        return buttonLeadWords.contains(first) || buttonLeadWords.contains(trimmed.lowercased())
    }

    /// Runs offline on-device Apple Vision text recognition on a `CGImage`.
    public static func recognizeTextBoxes(in cgImage: CGImage) -> [OCRTextBox] {
        guard cgImage.width > 0, cgImage.height > 0 else { return [] }
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.usesLanguageCorrection = true

        let handler = VNImageRequestHandler(cgImage: cgImage, orientation: .up, options: [:])
        do {
            try handler.perform([request])
        } catch {
            return []
        }

        guard let observations = request.results, !observations.isEmpty else {
            return []
        }

        var results: [OCRTextBox] = []
        results.reserveCapacity(observations.count)
        for obs in observations {
            guard let candidate = obs.topCandidates(1).first else { continue }
            let trimmed = candidate.string.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !trimmed.isEmpty else { continue }
            results.append(OCRTextBox(
                text: trimmed,
                normalizedBox: obs.boundingBox,
                confidence: candidate.confidence
            ))
        }
        return results
    }

    /// Converts Vision OCR text boxes into sanitized `RawAXNode` items mapped into desktop `windowRect`.
    public static func ocrObservationsToRawNodes(
        _ observations: [OCRTextBox],
        windowRect: RectDTO,
        startingId: Int = 10_000
    ) -> [RawAXNode] {
        guard windowRect.w > 0, windowRect.h > 0 else { return [] }
        var nodes: [RawAXNode] = []
        nodes.reserveCapacity(observations.count)
        var nextId = startingId

        for obs in observations {
            let (cleanLabel, _) = AXTextSanitizer.sanitize(obs.text)
            guard !cleanLabel.isEmpty else { continue }

            let norm = obs.normalizedBox
            let x = windowRect.x + Double(norm.minX) * windowRect.w
            let y = windowRect.y + (1.0 - Double(norm.maxY)) * windowRect.h
            let w = max(2.0, Double(norm.width) * windowRect.w)
            let h = max(2.0, Double(norm.height) * windowRect.h)

            let clampedX = max(windowRect.x, min(x, windowRect.x + windowRect.w - 2.0))
            let clampedY = max(windowRect.y, min(y, windowRect.y + windowRect.h - 2.0))
            let clampedW = min(w, (windowRect.x + windowRect.w) - clampedX)
            let clampedH = min(h, (windowRect.y + windowRect.h) - clampedY)

            let mappedRect = RectDTO(
                x: clampedX.rounded(),
                y: clampedY.rounded(),
                w: max(2.0, clampedW.rounded()),
                h: max(2.0, clampedH.rounded())
            )

            let buttonLike = isButtonLikeOCRLabel(cleanLabel)
            let node = RawAXNode(
                id: nextId,
                role: "AXStaticText",
                subrole: buttonLike ? "AXOCRButton" : "AXOCRText",
                label: cleanLabel,
                value: nil,
                placeholder: nil,
                enabled: true,
                focused: false,
                isSecure: false,
                rect: mappedRect,
                depth: 1,
                actions: buttonLike ? ["AXPress"] : []
            )
            nextId += 1
            nodes.append(node)
        }
        return nodes
    }

    /// Runs the full offline Vision OCR -> `RawAXNode` -> `AXPruner` fallback pipeline on a `CGImage`.
    /// Skips OCR automatically for sensitive apps/titles or when `>= 3` interactive AX elements already exist.
    public static func runVisionOCRFallback(
        on cgImage: CGImage,
        windowRect: RectDTO,
        existingNodes: [RawAXNode],
        frontApp: String,
        bundleId: String = "",
        windowTitle: String = "",
        goal: String? = nil,
        maxElements: Int = AXPruner.maxElementsDefault
    ) -> AXPruner.PrunedResult {
        let existingPruned = AXPruner.prune(
            nodes: existingNodes,
            windowRect: windowRect,
            goal: goal,
            maxElements: maxElements
        )

        if isSensitiveContext(appName: frontApp, bundleId: bundleId, windowTitle: windowTitle) {
            return existingPruned
        }

        let interactiveCount = existingPruned.items.filter {
            AXPruner.isInteractiveRole($0.dto.role) || $0.dto.isSecure
        }.count
        if interactiveCount >= ocrFallbackMinInteractiveThreshold {
            return existingPruned
        }

        let observations = recognizeTextBoxes(in: cgImage)
        guard !observations.isEmpty else {
            return existingPruned
        }

        var ocrQuarantined = 0
        for obs in observations {
            if AXTextSanitizer.sanitize(obs.text).quarantined {
                ocrQuarantined += 1
            }
        }

        let startingId = (existingNodes.map(\.id).max() ?? 0) + 10_000
        let ocrNodes = ocrObservationsToRawNodes(
            observations,
            windowRect: windowRect,
            startingId: startingId
        )
        guard !ocrNodes.isEmpty else {
            return existingPruned
        }

        let mergedPruned = AXPruner.prune(
            nodes: existingNodes + ocrNodes,
            windowRect: windowRect,
            goal: goal,
            maxElements: maxElements
        )
        return AXPruner.PrunedResult(
            items: mergedPruned.items,
            redactedCount: mergedPruned.redactedCount,
            quarantinedCount: mergedPruned.quarantinedCount + ocrQuarantined
        )
    }

    public let snapshotStore: SnapshotStore
    public let backoffCache: AXEnablementBackoffCache

    private let maxNodesVisited: Int
    private let maxWalkDepth: Int

    public init(
        snapshotStore: SnapshotStore = SnapshotStore(),
        backoffCache: AXEnablementBackoffCache = AXEnablementBackoffCache(backoffSeconds: 3.0),
        maxNodesVisited: Int = 600,
        maxWalkDepth: Int = 18
    ) {
        self.snapshotStore = snapshotStore
        self.backoffCache = backoffCache
        self.maxNodesVisited = maxNodesVisited
        self.maxWalkDepth = maxWalkDepth
    }

    /// Captures a batched, pruned Accessibility snapshot of the frontmost (or named) app.
    public func captureSnapshot(
        appName: String? = nil,
        goal: String? = nil,
        maxElements: Int = AXPruner.maxElementsDefault
    ) -> AXSnapshotResponse {
        let start = CFAbsoluteTimeGetCurrent()
        let snapshotId = "snap_\(UUID().uuidString.prefix(12).lowercased())"

        guard let targetApp = resolveTargetApp(named: appName) else {
            let elapsedMs = (CFAbsoluteTimeGetCurrent() - start) * 1000.0
            return AXSnapshotResponse(
                snapshotId: snapshotId,
                frontApp: "",
                bundleId: "",
                pid: 0,
                windowId: nil,
                windowTitle: "",
                windowRect: nil,
                elements: [],
                screenLines: [],
                screenBlock: "[screen]\n[/screen]",
                axMs: elapsedMs.rounded(toPlaces: 2),
                electronEnabled: false,
                redactedCount: 0,
                quarantinedCount: 0
            )
        }

        let pid = targetApp.processIdentifier
        let bundleId = targetApp.bundleIdentifier ?? ""
        let appDisplayName = targetApp.localizedName ?? bundleId
        let appElement = AXUIElementCreateApplication(pid)
        AXUIElementSetMessagingTimeout(appElement, Self.perElementTimeout)

        // Enable Electron/Chromium AX tree at runtime when applicable
        let electronEnabled = enableElectronOrChromiumIfNeeded(
            appElement: appElement,
            pid: pid,
            bundleId: bundleId
        )

        // Locate frontmost window (fallback to first AXWindows entry)
        let focusedWindow = copyElementAttribute(appElement, attribute: kAXFocusedWindowAttribute as String)
            ?? copyElementArrayAttribute(appElement, attribute: kAXWindowsAttribute as String).first

        let windowTitle: String
        let windowRect: RectDTO?
        let windowId: UInt32?
        var activeUrl: String? = nil
        var addressBarUrl: String? = nil
        let isBrowser = Self.browserBundleIds.contains(bundleId)

        if let win = focusedWindow {
            AXUIElementSetMessagingTimeout(win, Self.perElementTimeout)
            windowTitle = copyStringAttribute(win, attribute: kAXTitleAttribute as String) ?? ""
            windowRect = readElementRect(win)
            windowId = lookupCGWindowID(pid: pid, expectedTitle: windowTitle)
            if let docRaw = copyURLStringAttribute(win, attribute: kAXDocumentAttribute as String) {
                activeUrl = Self.normalizeExtractedURL(docRaw, allowBareHost: false)
            }
            // Hit-test flush on lazy/hidden Electron/Chromium windows
            if electronEnabled || Self.electronBundleIds.contains(bundleId) || Self.chromiumBundleIds.contains(bundleId),
               let wr = windowRect, wr.w > 10, wr.h > 10 {
                performHitTestFlush(appElement: appElement, windowRect: wr)
            }
        } else {
            windowTitle = ""
            windowRect = nil
            windowId = lookupCGWindowID(pid: pid, expectedTitle: nil)
        }

        // BFS/DFS traversal unioning AXChildren ∪ AXWindows deduplicated with CFEqual
        var rawNodes: [RawAXNode] = []
        var elementById: [Int: AXUIElement] = [:]
        var dedup = AXElementDeduplicator()
        var queue: [(element: AXUIElement, depth: Int)] = []

        if let win = focusedWindow {
            if dedup.insert(win) {
                queue.append((win, 0))
            }
        }
        // Union with AXWindows at root so floating sheets/popovers are discovered too
        let appWindows = copyElementArrayAttribute(appElement, attribute: kAXWindowsAttribute as String)
        for win in appWindows.prefix(3) {
            if dedup.insert(win) {
                queue.append((win, 0))
            }
        }

        var cursor = 0
        var nextId = 1
        var totalVisited = 0
        let maxTotalVisited = maxNodesVisited * 5
        while cursor < queue.count && rawNodes.count < maxNodesVisited && totalVisited < maxTotalVisited {
            let (el, depth) = queue[cursor]
            cursor += 1
            totalVisited += 1
            if depth > maxWalkDepth { continue }

            AXUIElementSetMessagingTimeout(el, Self.perElementTimeout)

            let batch = readBatchedAttributes(el)
            let role = batch.role ?? ""

            // Skip AXMenuBar / AXScrollBar subtrees completely mid-walk
            if role == "AXMenuBar" || role == "AXMenuBarItem" || role == "AXScrollBar" {
                continue
            }

            let isSecure = (role == "AXSecureTextField" || batch.subrole == "AXSecureTextField")

            // Label resolution chain: AXTitle -> AXDescription -> AXTitleUIElement -> AXPlaceholderValue -> AXDOMIdentifier
            var titleUIText: String? = nil
            if (batch.title?.isEmpty ?? true) && (batch.description?.isEmpty ?? true),
               let titleEl = batch.titleUIElement {
                AXUIElementSetMessagingTimeout(titleEl, Self.perElementTimeout)
                titleUIText = copyStringAttribute(titleEl, attribute: kAXValueAttribute as String)
                    ?? copyStringAttribute(titleEl, attribute: kAXTitleAttribute as String)
            }

            let resolvedLabel = AXTextSanitizer.resolveLabel(
                title: batch.title,
                description: batch.description,
                titleUIElementText: titleUIText,
                placeholder: batch.placeholder,
                domIdentifier: batch.domId
            )

            // Active browser URL extraction: AXDocument -> AXWebArea.AXURL -> browser address bar fallback
            if activeUrl == nil {
                if role == "AXWebArea",
                   let webURLRaw = copyURLStringAttribute(el, attribute: kAXURLAttribute as String) {
                    activeUrl = Self.normalizeExtractedURL(webURLRaw, allowBareHost: false)
                } else if addressBarUrl == nil,
                          isBrowser,
                          !isSecure,
                          Self.isAddressBarElement(
                              role: role,
                              label: resolvedLabel,
                              placeholder: batch.placeholder,
                              domId: batch.domId
                          ) {
                    addressBarUrl = Self.normalizeExtractedURL(batch.value, allowBareHost: true)
                }
            }

            // Redact AXSecureTextField values completely
            let safeValue: String? = isSecure ? nil : batch.value
            let actions = copyActionNames(el)

            // Union AXChildren ∪ AXWindows deduplicated with CFEqual
            let childElements = readChildrenUnionWindows(el)

            // Skeleton AX noise reduction: collapse empty unnamed AXGroup/AXGenericElement/AXUnknown wrappers
            // directly into their children without burning depth budget or element slots.
            if Self.isCollapsibleWrapperContainer(
                role: role,
                label: resolvedLabel,
                value: safeValue,
                domId: batch.domId,
                focused: batch.focused,
                actions: actions
            ) {
                for child in childElements {
                    if dedup.insert(child) {
                        queue.append((child, depth))
                    }
                }
                continue
            }

            let rect = batch.rect ?? readElementRectFallback(el) ?? RectDTO(x: 0, y: 0, w: 0, h: 0)
            let childCount: Int? = (Self.meaningfulContainerRoles.contains(role) && !childElements.isEmpty)
                ? childElements.count
                : nil

            let nodeId = nextId
            nextId += 1
            let rawNode = RawAXNode(
                id: nodeId,
                role: role,
                subrole: batch.subrole,
                label: resolvedLabel,
                value: safeValue,
                placeholder: batch.placeholder,
                enabled: batch.enabled,
                focused: batch.focused,
                isSecure: isSecure,
                rect: rect,
                depth: depth,
                actions: actions,
                domId: batch.domId,
                childCount: childCount
            )
            rawNodes.append(rawNode)
            elementById[nodeId] = el

            for child in childElements {
                if dedup.insert(child) {
                    queue.append((child, depth + 1))
                }
            }
        }

        // Run 5-stage goal-aware pruner (<= 40 elements)
        var pruned = AXPruner.prune(
            nodes: rawNodes,
            windowRect: windowRect,
            goal: goal,
            maxElements: maxElements
        )

        // U2: Automatic offline Apple Vision OCR fallback when non-sensitive window yields < 3 interactive elements
        let interactiveCount = pruned.items.filter {
            AXPruner.isInteractiveRole($0.dto.role) || $0.dto.isSecure
        }.count
        if interactiveCount < Self.ocrFallbackMinInteractiveThreshold,
           !Self.isSensitiveContext(appName: appDisplayName, bundleId: bundleId, windowTitle: windowTitle),
           let wid = windowId,
           wid != 0,
           let wr = windowRect,
           wr.w > 10,
           wr.h > 10,
           CGPreflightScreenCaptureAccess(),
           let cgImage = Self.captureSingleWindowImageSync(windowId: wid, timeoutSec: 0.45) {
            pruned = Self.runVisionOCRFallback(
                on: cgImage,
                windowRect: wr,
                existingNodes: rawNodes,
                frontApp: appDisplayName,
                bundleId: bundleId,
                windowTitle: windowTitle,
                goal: goal,
                maxElements: maxElements
            )
        }

        var stored: [StoredAXElement] = []
        var dtos: [AXElementDTO] = []
        var lines: [String] = []
        stored.reserveCapacity(pruned.items.count)
        dtos.reserveCapacity(pruned.items.count)
        lines.reserveCapacity(pruned.items.count)

        for (rawNode, dto) in pruned.items {
            dtos.append(dto)
            lines.append(dto.formattedScreenLine())
            let axBox = elementById[rawNode.id].map { AXElementBox($0) }
            stored.append(StoredAXElement(
                ref: dto.ref,
                elementBox: axBox,
                rect: dto.targetRect,
                role: dto.role,
                label: dto.label,
                isSecure: dto.isSecure,
                domId: dto.domId
            ))
        }

        snapshotStore.save(snapshotId: snapshotId, elements: stored)

        let screenBlock = ([ "[screen]" ] + lines + [ "[/screen]" ]).joined(separator: "\n")
        let elapsedMs = (CFAbsoluteTimeGetCurrent() - start) * 1000.0

        let finalActiveUrl = activeUrl ?? addressBarUrl

        return AXSnapshotResponse(
            snapshotId: snapshotId,
            frontApp: appDisplayName,
            bundleId: bundleId,
            pid: pid,
            windowId: windowId,
            windowTitle: windowTitle,
            windowRect: windowRect,
            activeUrl: finalActiveUrl,
            elements: dtos,
            screenLines: lines,
            screenBlock: screenBlock,
            axMs: elapsedMs.rounded(toPlaces: 2),
            electronEnabled: electronEnabled,
            redactedCount: pruned.redactedCount,
            quarantinedCount: pruned.quarantinedCount
        )
    }

    // MARK: - On-Demand AXMenuBar Miner (`invokeMenu`)

    /// Walks `AXMenuBar` strictly on demand, matches `path` case-insensitively, and invokes via `AXPress`.
    public func invokeMenu(app appName: String?, path: [String]) -> ToolExecutionResult {
        let start = CFAbsoluteTimeGetCurrent()
        guard path.count >= 2 else {
            return ToolExecutionResult(
                ok: false,
                tool: "invoke_menu",
                ms: elapsedMs(since: start),
                detail: "Menu path must have at least 2 segments",
                error: "invalid_menu_path"
            )
        }

        guard let targetApp = resolveTargetApp(named: appName) else {
            return ToolExecutionResult(
                ok: false,
                tool: "invoke_menu",
                ms: elapsedMs(since: start),
                detail: "Target application not found: \(appName ?? "frontmost")",
                error: "app_not_found"
            )
        }

        let appEl = AXUIElementCreateApplication(targetApp.processIdentifier)
        AXUIElementSetMessagingTimeout(appEl, Self.perElementTimeout)

        guard let menuBar = copyElementAttribute(appEl, attribute: kAXMenuBarAttribute as String) else {
            return ToolExecutionResult(
                ok: false,
                tool: "invoke_menu",
                ms: elapsedMs(since: start),
                detail: "AXMenuBar unavailable for \(targetApp.localizedName ?? "app")",
                error: "menubar_unavailable"
            )
        }
        AXUIElementSetMessagingTimeout(menuBar, Self.perElementTimeout)

        let topItems = copyElementArrayAttribute(menuBar, attribute: kAXChildrenAttribute as String)
        guard var currentItem = matchMenuElement(in: topItems, targetName: path[0]) else {
            return ToolExecutionResult(
                ok: false,
                tool: "invoke_menu",
                ms: elapsedMs(since: start),
                detail: "Top-level menu not found: \(path[0])",
                error: "menu_not_found"
            )
        }

        for segment in path.dropFirst() {
            AXUIElementSetMessagingTimeout(currentItem, Self.perElementTimeout)
            let subChildren = copyElementArrayAttribute(currentItem, attribute: kAXChildrenAttribute as String)
            // Menu items wrap their submenu inside an AXMenu child
            var menuItems: [AXUIElement] = []
            for child in subChildren {
                AXUIElementSetMessagingTimeout(child, Self.perElementTimeout)
                let role = copyStringAttribute(child, attribute: kAXRoleAttribute as String)
                if role == "AXMenu" {
                    menuItems.append(contentsOf: copyElementArrayAttribute(child, attribute: kAXChildrenAttribute as String))
                } else {
                    menuItems.append(child)
                }
            }
            guard let nextItem = matchMenuElement(in: menuItems, targetName: segment) else {
                return ToolExecutionResult(
                    ok: false,
                    tool: "invoke_menu",
                    ms: elapsedMs(since: start),
                    detail: "Menu item not found: \(segment) in path \(path.joined(separator: " > "))",
                    error: "menu_item_not_found"
                )
            }
            currentItem = nextItem
        }

        AXUIElementSetMessagingTimeout(currentItem, Self.perElementTimeout)
        let rect = readElementRect(currentItem)
        let err = AXUIElementPerformAction(currentItem, kAXPressAction as CFString)
        if err == .success {
            return ToolExecutionResult(
                ok: true,
                tool: "invoke_menu",
                ms: elapsedMs(since: start),
                detail: path.joined(separator: " > "),
                targetRect: rect
            )
        } else {
            return ToolExecutionResult(
                ok: false,
                tool: "invoke_menu",
                ms: elapsedMs(since: start),
                detail: "AXPress failed on menu item \(path.joined(separator: " > ")) (AXError=\(err.rawValue))",
                targetRect: rect,
                error: "ax_press_failed_\(err.rawValue)"
            )
        }
    }

    /// Normalizes menu titles for case-insensitive matching (handles `...` vs `…`).
    public static func normalizeMenuLabel(_ text: String) -> String {
        text
            .replacingOccurrences(of: "…", with: "...")
            .trimmingCharacters(in: .whitespacesAndNewlines)
            .lowercased()
    }

    private func matchMenuElement(in items: [AXUIElement], targetName: String) -> AXUIElement? {
        let needle = Self.normalizeMenuLabel(targetName)
        var prefixFallback: AXUIElement?
        for item in items {
            AXUIElementSetMessagingTimeout(item, Self.perElementTimeout)
            guard let title = copyStringAttribute(item, attribute: kAXTitleAttribute as String) else {
                continue
            }
            let normalized = Self.normalizeMenuLabel(title)
            if normalized == needle {
                return item
            }
            if prefixFallback == nil && (normalized.hasPrefix(needle) || needle.hasPrefix(normalized)) {
                prefixFallback = item
            }
        }
        return prefixFallback
    }

    // MARK: - Electron / Chromium Runtime Enablement

    @discardableResult
    private func enableElectronOrChromiumIfNeeded(
        appElement: AXUIElement,
        pid: pid_t,
        bundleId: String
    ) -> Bool {
        let isChromium = Self.chromiumBundleIds.contains(bundleId)
        let isElectron = Self.electronBundleIds.contains(bundleId) || bundleId.lowercased().contains("electron")
        guard isChromium || isElectron else {
            return false
        }

        let key = ProcessKey.current(for: pid)
        if backoffCache.isAlreadyEnabled(key: key) {
            return true
        }
        guard backoffCache.shouldAttempt(key: key) else {
            return false
        }

        AXUIElementSetMessagingTimeout(appElement, Self.perElementTimeout)
        let manualErr = AXUIElementSetAttributeValue(
            appElement,
            "AXManualAccessibility" as CFString,
            kCFBooleanTrue
        )
        if manualErr == .success {
            backoffCache.recordSuccess(key: key)
            return true
        }

        // Fallback to AXEnhancedUserInterface for Chromium bundle IDs
        if isChromium {
            let enhancedErr = AXUIElementSetAttributeValue(
                appElement,
                "AXEnhancedUserInterface" as CFString,
                kCFBooleanTrue
            )
            if enhancedErr == .success {
                backoffCache.recordSuccess(key: key)
                return true
            }
        }

        backoffCache.recordRefusal(key: key)
        return false
    }

    private func performHitTestFlush(appElement: AXUIElement, windowRect: RectDTO) {
        let center = windowRect.center
        var hit: AXUIElement?
        _ = AXUIElementCopyElementAtPosition(appElement, Float(center.x), Float(center.y), &hit)
    }

    // MARK: - Batched Attribute Helpers

    private struct BatchedNodeValues {
        var role: String?
        var subrole: String?
        var title: String?
        var description: String?
        var value: String?
        var titleUIElement: AXUIElement?
        var placeholder: String?
        var enabled: Bool = true
        var focused: Bool = false
        var rect: RectDTO?
        var domId: String?
    }

    /// Reads 11 attributes in 1 Mach IPC via `AXUIElementCopyMultipleAttributeValues`.
    private func readBatchedAttributes(_ element: AXUIElement) -> BatchedNodeValues {
        var result = BatchedNodeValues()
        let cfAttrs = Self.batchedAttributes as CFArray
        var cfValues: CFArray?
        let err = AXUIElementCopyMultipleAttributeValues(element, cfAttrs, AXCopyMultipleAttributeOptions(rawValue: 0), &cfValues)
        guard err == .success, let values = cfValues as? [AnyObject], values.count == Self.batchedAttributes.count else {
            return result
        }

        result.role = asString(values[0])
        result.subrole = asString(values[1])
        result.title = asString(values[2])
        result.description = asString(values[3])
        if result.role != "AXSecureTextField" && result.subrole != "AXSecureTextField" {
            result.value = asString(values[4])
        }
        if CFGetTypeID(values[5]) == AXUIElementGetTypeID() {
            result.titleUIElement = (values[5] as! AXUIElement)
        }
        result.placeholder = asString(values[6])
        result.enabled = asBool(values[7]) ?? true
        result.focused = asBool(values[8]) ?? false
        result.rect = asCGRect(values[9]).map { RectDTO(cgRect: $0) }
        result.domId = asString(values[10])
        return result
    }

    private func readChildrenUnionWindows(_ element: AXUIElement) -> [AXUIElement] {
        let attrs = [kAXChildrenAttribute as String, kAXWindowsAttribute as String] as CFArray
        var cfValues: CFArray?
        let err = AXUIElementCopyMultipleAttributeValues(element, attrs, AXCopyMultipleAttributeOptions(rawValue: 0), &cfValues)
        guard err == .success, let values = cfValues as? [AnyObject], values.count == 2 else {
            return []
        }
        var combined: [AXUIElement] = []
        var localDedup = AXElementDeduplicator()
        for idx in 0..<2 {
            if let arr = values[idx] as? [AXUIElement] {
                for child in arr {
                    if localDedup.insert(child) {
                        combined.append(child)
                    }
                }
            }
        }
        return combined
    }

    private func readElementRect(_ element: AXUIElement) -> RectDTO? {
        var value: CFTypeRef?
        if AXUIElementCopyAttributeValue(element, "AXFrame" as CFString, &value) == .success,
           let obj = value,
           let cg = asCGRect(obj) {
            return RectDTO(cgRect: cg)
        }
        return readElementRectFallback(element)
    }

    private func readElementRectFallback(_ element: AXUIElement) -> RectDTO? {
        let attrs = [kAXPositionAttribute as String, kAXSizeAttribute as String] as CFArray
        var cfValues: CFArray?
        let err = AXUIElementCopyMultipleAttributeValues(element, attrs, AXCopyMultipleAttributeOptions(rawValue: 0), &cfValues)
        guard err == .success, let values = cfValues as? [AnyObject], values.count == 2 else {
            return nil
        }
        guard let origin = asCGPoint(values[0]), let size = asCGSize(values[1]) else {
            return nil
        }
        return RectDTO(cgRect: CGRect(origin: origin, size: size))
    }

    private func copyActionNames(_ element: AXUIElement) -> [String] {
        var names: CFArray?
        guard AXUIElementCopyActionNames(element, &names) == .success,
              let list = names as? [String] else {
            return []
        }
        return list
    }

    private func copyElementAttribute(_ element: AXUIElement, attribute: String) -> AXUIElement? {
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, attribute as CFString, &value) == .success,
              let obj = value,
              CFGetTypeID(obj) == AXUIElementGetTypeID() else {
            return nil
        }
        return (obj as! AXUIElement)
    }

    private func copyElementArrayAttribute(_ element: AXUIElement, attribute: String) -> [AXUIElement] {
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, attribute as CFString, &value) == .success,
              let arr = value as? [AXUIElement] else {
            return []
        }
        return arr
    }

    private func copyStringAttribute(_ element: AXUIElement, attribute: String) -> String? {
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, attribute as CFString, &value) == .success,
              let obj = value else {
            return nil
        }
        return asString(obj)
    }

    /// Reads an AX attribute that may be returned as either `CFURL`/`NSURL` or `CFString` (e.g. `AXURL`, `AXDocument`).
    private func copyURLStringAttribute(_ element: AXUIElement, attribute: String) -> String? {
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, attribute as CFString, &value) == .success,
              let obj = value else {
            return nil
        }
        if let url = obj as? URL {
            return url.absoluteString
        }
        if let nsurl = obj as? NSURL {
            return nsurl.absoluteString
        }
        return asString(obj)
    }

    private func asString(_ obj: AnyObject) -> String? {
        if let s = obj as? String { return s }
        if let num = obj as? NSNumber {
            // Avoid turning CFBoolean into "1"/"0" when string value is expected
            if CFGetTypeID(num) == CFBooleanGetTypeID() { return nil }
            return num.stringValue
        }
        return nil
    }

    private func asBool(_ obj: AnyObject) -> Bool? {
        if let b = obj as? Bool { return b }
        if let num = obj as? NSNumber, CFGetTypeID(num) == CFBooleanGetTypeID() {
            return num.boolValue
        }
        return nil
    }

    private func asCGRect(_ obj: AnyObject) -> CGRect? {
        guard CFGetTypeID(obj) == AXValueGetTypeID() else { return nil }
        let axVal = obj as! AXValue
        guard AXValueGetType(axVal) == .cgRect else { return nil }
        var rect = CGRect.zero
        return AXValueGetValue(axVal, .cgRect, &rect) ? rect : nil
    }

    private func asCGPoint(_ obj: AnyObject) -> CGPoint? {
        guard CFGetTypeID(obj) == AXValueGetTypeID() else { return nil }
        let axVal = obj as! AXValue
        guard AXValueGetType(axVal) == .cgPoint else { return nil }
        var pt = CGPoint.zero
        return AXValueGetValue(axVal, .cgPoint, &pt) ? pt : nil
    }

    private func asCGSize(_ obj: AnyObject) -> CGSize? {
        guard CFGetTypeID(obj) == AXValueGetTypeID() else { return nil }
        let axVal = obj as! AXValue
        guard AXValueGetType(axVal) == .cgSize else { return nil }
        var sz = CGSize.zero
        return AXValueGetValue(axVal, .cgSize, &sz) ? sz : nil
    }

    private func resolveTargetApp(named appName: String?) -> NSRunningApplication? {
        if let name = appName?.trimmingCharacters(in: .whitespacesAndNewlines), !name.isEmpty {
            let resolved = AppAliasMap.resolve(name)
            if let match = AppMatcher.selectBestRunningApp(
                named: resolved,
                from: NSWorkspace.shared.runningApplications
            ) {
                return match
            }
        }
        return NSWorkspace.shared.frontmostApplication
    }

    private func lookupCGWindowID(pid: pid_t, expectedTitle: String?) -> UInt32? {
        let options: CGWindowListOption = [.optionOnScreenOnly, .excludeDesktopElements]
        guard let list = CGWindowListCopyWindowInfo(options, kCGNullWindowID) as? [[String: Any]] else {
            return nil
        }
        var firstForPid: UInt32?
        for entry in list {
            guard let ownerPid = entry[kCGWindowOwnerPID as String] as? pid_t, ownerPid == pid else {
                continue
            }
            let layer = entry[kCGWindowLayer as String] as? Int ?? 0
            guard layer == 0, let wid = entry[kCGWindowNumber as String] as? UInt32 else {
                continue
            }
            if firstForPid == nil {
                firstForPid = wid
            }
            if let title = expectedTitle, !title.isEmpty,
               let winName = entry[kCGWindowName as String] as? String,
               winName == title {
                return wid
            }
        }
        return firstForPid
    }

    private static func captureSingleWindowImageSync(
        windowId: UInt32,
        timeoutSec: TimeInterval
    ) -> CGImage? {
        guard windowId != 0, CGPreflightScreenCaptureAccess() else {
            return nil
        }
        let sem = DispatchSemaphore(value: 0)
        let box = LockedCGImageBox()
        Task.detached(priority: .userInitiated) {
            let img = await WindowCapture.captureWindowCGImage(windowId: windowId)
            box.set(img)
            sem.signal()
        }
        _ = sem.wait(timeout: .now() + timeoutSec)
        return box.get()
    }

    private func elapsedMs(since start: CFAbsoluteTime) -> Double {
        ((CFAbsoluteTimeGetCurrent() - start) * 1000.0).rounded(toPlaces: 2)
    }
}

private final class LockedCGImageBox: @unchecked Sendable {
    private let lock = NSLock()
    private var image: CGImage?
    func set(_ img: CGImage?) {
        lock.lock()
        image = img
        lock.unlock()
    }
    func get() -> CGImage? {
        lock.lock()
        defer { lock.unlock() }
        return image
    }
}

extension Double {
    func rounded(toPlaces places: Int) -> Double {
        let divisor = pow(10.0, Double(places))
        return (self * divisor).rounded() / divisor
    }
}
