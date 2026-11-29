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

// MARK: - Row / Cell Label Fallback

/// System Settings sidebar `AXCell`s (and some Finder rows) expose empty title, description and value;
/// their visible text lives in an `AXStaticText` / `AXTextField` descendant. This picks that text
/// (breadth-first, bounded) so the snapshot labels the row itself instead of leaving it anonymous.
public enum AXRowLabelFallback {
    public static let rowRoles: Set<String> = ["AXRow", "AXCell"]
    public static let textRoles: Set<String> = ["AXStaticText", "AXTextField"]
    /// Children of the row are depth 1; text deeper than this is ignored.
    public static let maxDepth = 3
    /// Descendants probed per row (each probe is one batched AX IPC in the live reader).
    public static let maxVisitedPerRow = 12

    /// Attributes of one probed descendant plus its children (read together in the live reader).
    public struct Probe<Node> {
        public var role: String
        public var subrole: String?
        public var value: String?
        public var title: String?
        public var children: [Node]

        public init(role: String, subrole: String? = nil, value: String? = nil, title: String? = nil, children: [Node] = []) {
            self.role = role
            self.subrole = subrole
            self.value = value
            self.title = title
            self.children = children
        }
    }

    private static func nonEmpty(_ text: String?) -> String? {
        guard let cleaned = text?.trimmingCharacters(in: .whitespacesAndNewlines), !cleaned.isEmpty else {
            return nil
        }
        return cleaned
    }

    /// `true` for an `AXRow` / `AXCell` whose own label (title, description, title element...) and value are empty.
    public static func needsFallback(role: String, label: String, value: String?) -> Bool {
        guard rowRoles.contains(role) else { return false }
        return nonEmpty(label) == nil && nonEmpty(value) == nil
    }

    /// Breadth-first search over `children` (depth 1) for the first non-empty `AXStaticText` / `AXTextField`
    /// (its value, else its title). `probe` returns nil when the element cannot be read.
    /// Returns the label (nil if none) and how many descendants were probed.
    public static func findLabel<Node>(
        children: [Node],
        maxDepth: Int = AXRowLabelFallback.maxDepth,
        maxVisited: Int = AXRowLabelFallback.maxVisitedPerRow,
        probe: (Node) -> Probe<Node>?
    ) -> (label: String?, visited: Int) {
        guard maxDepth >= 1, maxVisited > 0 else { return (nil, 0) }
        var queue: [(node: Node, depth: Int)] = children.map { ($0, 1) }
        var cursor = 0
        var visited = 0
        while cursor < queue.count && visited < maxVisited {
            let (node, depth) = queue[cursor]
            cursor += 1
            visited += 1
            guard let info = probe(node) else { continue }
            let isSecure = info.role == "AXSecureTextField" || info.subrole == "AXSecureTextField"
            if textRoles.contains(info.role) && !isSecure {
                if let text = nonEmpty(info.value) ?? nonEmpty(info.title) {
                    return (text, visited)
                }
                continue
            }
            if depth < maxDepth && !isSecure {
                for child in info.children {
                    queue.append((child, depth + 1))
                }
            }
        }
        return (nil, visited)
    }
}

// MARK: - 5-Stage Goal-Aware Pruner

public enum AXPruner {
    public static let maxElementsDefault = 40
    public static let maxElementsCeiling = 200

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
        "AXSheet",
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
    /// - Parameters:
    ///   - sheetNodeIds: Node IDs belonging to attached modal `AXSheet`s (prioritized over background window controls).
    ///   - sidebarNodeIds: Node IDs belonging to sidebar navigation outlines (e.g. Finder sidebar) so they aren't starved by main-pane items.
    public static func prune(
        nodes: [RawAXNode],
        windowRect: RectDTO? = nil,
        goal: String? = nil,
        maxElements: Int = maxElementsDefault,
        sheetNodeIds: Set<Int> = [],
        sidebarNodeIds: Set<Int> = []
    ) -> PrunedResult {
        // Default 40; a caller may ask for up to 200 (Gmail's chrome alone fills 40 and starves the message rows).
        let cap = max(1, min(maxElements, AXPruner.maxElementsCeiling))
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

            // AppKit static text, headings, rows/cells, and Finder sidebar text fields often store
            // their visible name in AXValue with an empty AXTitle/AXDescription.
            var effectiveLabel = cleanLabel
            if effectiveLabel.isEmpty,
               !isSecure,
               let cv = cleanValue,
               !cv.isEmpty,
               (node.role == "AXStaticText" || node.role == "AXHeading" ||
                node.role == "AXRow" || node.role == "AXCell" ||
                (node.role == "AXTextField" && cv.count <= 120)) {
                effectiveLabel = cv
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
            let hasPressAction = node.actions.contains("AXPress") || node.actions.contains("AXConfirm") || node.actions.contains("AXOpen")
            let isContainer = containerRoles.contains(node.role)

            // Filter unlabelled pure layout containers unless pressable or focused
            if isContainer && !hasPressAction && !node.focused {
                continue
            }
            // Filter completely empty unlabelled non-textbox/non-focused chrome
            if effectiveLabel.isEmpty && (cleanValue == nil) && !node.focused && !isSecure {
                let allowEmpty = (node.role == "AXTextField" || node.role == "AXTextArea" || node.role == "AXSearchField" || node.role == "AXComboBox")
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
                sanitizedLabel: effectiveLabel,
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
            let normIdentity = !normLabel.isEmpty ? normLabel : (cand.sanitizedValue?.lowercased() ?? "")
            let key = "\(cand.compactRole)|\(normIdentity)|\(qx),\(qy)"
            if !cand.node.focused && seenKeys.contains(key) {
                continue
            }
            seenKeys.insert(key)
            stage2.append(cand)
        }

        // Stage 3: Focus, viewport containment, modal sheet/sidebar priority, and interactivity scoring
        let winCG = windowRect?.cgRect
        for i in stage2.indices {
            var s = 0.0
            let node = stage2[i].node
            let inSheet = sheetNodeIds.contains(node.id)
            let inSidebar = sidebarNodeIds.contains(node.id)

            if node.focused { s += 100.0 }
            if inSheet { s += 50.0 }
            if inSidebar {
                if node.role == "AXStaticText" || node.role == "AXHeading" {
                    s += 42.0
                } else if node.role == "AXTextField" || node.role == "AXRow" || node.role == "AXCell" || node.role == "AXOutline" {
                    s += 20.0
                }
            }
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
            if node.actions.contains("AXPress") || node.actions.contains("AXConfirm") || node.actions.contains("AXOpen") { s += 12.0 }
            if node.enabled { s += 5.0 } else { s -= 10.0 }
            if !stage2[i].sanitizedLabel.isEmpty { s += 10.0 }

            // Prioritize elements inside the active window viewport (modal sheets stay prioritized even if overhanging)
            if let win = winCG, !win.isEmpty {
                if inSheet || win.intersects(node.rect.cgRect) {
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
    private var lastWindowFrame: RectDTO?
    private let maxSnapshots: Int
    private let maxExpiredSnapshots: Int

    public init(maxSnapshots: Int = 16, maxExpiredSnapshots: Int = 64) {
        self.maxSnapshots = max(1, maxSnapshots)
        self.maxExpiredSnapshots = max(1, maxExpiredSnapshots)
    }

    public func save(snapshotId: String, elements: [StoredAXElement], windowFrame: RectDTO? = nil) {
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
        if let windowFrame, windowFrame.w > 0, windowFrame.h > 0 {
            lastWindowFrame = windowFrame
        }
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

    public var latestWindowFrame: RectDTO? {
        lock.lock()
        defer { lock.unlock() }
        return lastWindowFrame
    }
}

// MARK: - Pure Frontmost User App & Window Filter (Unit-Tested)

/// Pure value representation of an on-screen window from `CGWindowListCopyWindowInfo`.
public struct WindowListEntry: Equatable, Sendable {
    public let pid: pid_t
    public let ownerName: String
    public let bundleIdentifier: String?
    public let windowNumber: UInt32
    public let layer: Int
    public let bounds: CGRect
    public let isOnScreen: Bool
    public let alpha: Double

    public init(
        pid: pid_t,
        ownerName: String,
        bundleIdentifier: String? = nil,
        windowNumber: UInt32 = 0,
        layer: Int = 0,
        bounds: CGRect,
        isOnScreen: Bool = true,
        alpha: Double = 1.0
    ) {
        self.pid = pid
        self.ownerName = ownerName
        self.bundleIdentifier = bundleIdentifier
        self.windowNumber = windowNumber
        self.layer = layer
        self.bounds = bounds
        self.isOnScreen = isOnScreen
        self.alpha = alpha
    }
}

/// Topmost real user window resolved from `CGWindowListCopyWindowInfo`.
public struct ResolvedWindowTarget: Equatable, Sendable {
    public let pid: pid_t
    public let ownerName: String
    public let windowNumber: UInt32
    public let bounds: CGRect

    public init(pid: pid_t, ownerName: String, windowNumber: UInt32, bounds: CGRect) {
        self.pid = pid
        self.ownerName = ownerName
        self.windowNumber = windowNumber
        self.bounds = bounds
    }
}

/// Pure filter that skips `BipOverlay`, `BipNative`, and macOS system chrome windows
/// to resolve the topmost real user application window.
public enum FrontmostUserAppFilter {
    public static let minWindowWidth: CGFloat = 100.0
    public static let minWindowHeight: CGFloat = 80.0

    public static let skippedOwnerNames: Set<String> = [
        "bipoverlay",
        "bipnative",
        "window server",
        "windowserver",
        "dock",
        "control center",
        "controlcenter",
        "systemuiserver",
        "notification center",
        "notificationcenter",
    ]

    /// Returns `true` if `localizedName` or `bundleIdentifier` belongs to `BipOverlay` or `BipNative`.
    public static func isOwnOrOverlayApp(localizedName: String?, bundleIdentifier: String?) -> Bool {
        let name = (localizedName ?? "").trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        let bundle = (bundleIdentifier ?? "").trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if name == "bipoverlay" || name == "bipnative" || name.contains("bipoverlay") || name.contains("bipnative") {
            return true
        }
        if bundle.contains("bipoverlay") || bundle.contains("bipnative") {
            return true
        }
        return false
    }

    /// Returns `true` if a CGWindow entry belongs to Bip itself or macOS system chrome.
    public static func isSkippedWindowOwner(ownerName: String, bundleIdentifier: String? = nil) -> Bool {
        if isOwnOrOverlayApp(localizedName: ownerName, bundleIdentifier: bundleIdentifier) {
            return true
        }
        let normalized = ownerName.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if normalized.isEmpty {
            return true
        }
        return skippedOwnerNames.contains(normalized)
    }

    /// Returns `true` if the window entry is a visible layer-0 user window with bounds `>= 100x80`.
    public static func isEligibleUserWindow(_ entry: WindowListEntry) -> Bool {
        guard entry.layer == 0,
              entry.isOnScreen,
              entry.alpha > 0.01,
              entry.pid > 0,
              !entry.bounds.isNull,
              !entry.bounds.isInfinite,
              entry.bounds.width.isFinite,
              entry.bounds.height.isFinite,
              entry.bounds.width >= minWindowWidth,
              entry.bounds.height >= minWindowHeight else {
            return false
        }
        return !isSkippedWindowOwner(ownerName: entry.ownerName, bundleIdentifier: entry.bundleIdentifier)
    }

    /// Walks on-screen windows in z-order (front-to-back) and returns the topmost real user window.
    public static func selectTopmostUserWindow(from entries: [WindowListEntry]) -> ResolvedWindowTarget? {
        for entry in entries where isEligibleUserWindow(entry) {
            return ResolvedWindowTarget(
                pid: entry.pid,
                ownerName: entry.ownerName,
                windowNumber: entry.windowNumber,
                bounds: entry.bounds
            )
        }
        return nil
    }

    /// Front-app truth order (T8). `NSWorkspace.frontmostApplication` lags right after an activation
    /// (`open -a`), so it is the last resort:
    /// 1. the system-wide AX focused application, if it is not Bip's own and is a regular app;
    /// 2. the owner of the topmost on-screen layer-0 user window (`entries` are front-to-back);
    /// 3. the NSWorkspace frontmost app, if it is not Bip's own.
    /// Returns `nil` when none qualifies.
    public static func chooseFrontPid(
        axFocusedPid: pid_t?,
        windowEntries entries: [WindowListEntry],
        workspaceFrontPid: pid_t?,
        isOwn: (pid_t) -> Bool,
        isRegular: (pid_t) -> Bool = { _ in true }
    ) -> pid_t? {
        if let ax = axFocusedPid, ax > 0, !isOwn(ax), isRegular(ax) {
            return ax
        }
        if let top = entries.first(where: { isEligibleUserWindow($0) && !isOwn($0.pid) }) {
            return top.pid
        }
        if let ws = workspaceFrontPid, ws > 0, !isOwn(ws) {
            return ws
        }
        return nil
    }

    /// Finds the topmost visible layer-0 window (`>= 100x80`) owned by `pid`.
    public static func selectTopmostWindow(for pid: pid_t, in entries: [WindowListEntry]) -> ResolvedWindowTarget? {
        guard pid > 0 else { return nil }
        for entry in entries where entry.pid == pid && isEligibleUserWindow(entry) {
            return ResolvedWindowTarget(
                pid: entry.pid,
                ownerName: entry.ownerName,
                windowNumber: entry.windowNumber,
                bounds: entry.bounds
            )
        }
        return nil
    }
}

// MARK: - Pure Primary Window Fallback Selector (Unit-Tested)

/// Pure descriptor of an `AXWindow` candidate for deterministic fallback selection.
public struct AXWindowCandidate: Equatable, Sendable {
    public let role: String
    public let subrole: String?
    public let title: String
    public let rect: RectDTO?
    public let isMinimized: Bool

    public init(
        role: String = "AXWindow",
        subrole: String? = "AXStandardWindow",
        title: String = "",
        rect: RectDTO? = nil,
        isMinimized: Bool = false
    ) {
        self.role = role
        self.subrole = subrole
        self.title = title
        self.rect = rect
        self.isMinimized = isMinimized
    }
}

/// Which AX source won primary window selection.
public enum AXPrimaryWindowSelection: Equatable, Sendable {
    case focused
    case main
    case windowIndex(Int)
}

/// Deterministic window fallback selector:
/// `kAXFocusedWindowAttribute` -> `kAXMainWindowAttribute` -> first visible standard window in `kAXWindowsAttribute`.
public enum AXWindowSelector {
    public static let minStandardWindowWidth: Double = 50.0
    public static let minStandardWindowHeight: Double = 50.0
    public static let minPrimaryWindowWidth: Double = 20.0
    public static let minPrimaryWindowHeight: Double = 20.0

    public static func isUsablePrimaryWindow(_ candidate: AXWindowCandidate) -> Bool {
        guard !candidate.isMinimized else { return false }
        if let r = candidate.rect {
            guard r.w >= minPrimaryWindowWidth, r.h >= minPrimaryWindowHeight else {
                return false
            }
        }
        return true
    }

    public static func isVisibleStandardWindow(_ candidate: AXWindowCandidate) -> Bool {
        guard !candidate.isMinimized else { return false }
        guard candidate.subrole == "AXStandardWindow" else { return false }
        guard let r = candidate.rect,
              r.w >= minStandardWindowWidth,
              r.h >= minStandardWindowHeight else {
            return false
        }
        return true
    }

    public static func isVisibleWindow(_ candidate: AXWindowCandidate) -> Bool {
        guard !candidate.isMinimized else { return false }
        guard candidate.role == "AXWindow" || candidate.role == "AXSheet" else { return false }
        guard let r = candidate.rect,
              r.w >= minStandardWindowWidth,
              r.h >= minStandardWindowHeight else {
            return false
        }
        return true
    }

    /// Indices of window-like children (`AXWindow`) in an app element's `kAXChildrenAttribute`, used when
    /// a background app reports an empty `kAXWindowsAttribute`.
    public static func windowIndices(inChildRoles roles: [String]) -> [Int] {
        roles.indices.filter { roles[$0] == "AXWindow" }
    }

    /// Selects the primary window following:
    /// 1. `focused` (`kAXFocusedWindowAttribute`) if usable
    /// 2. `main` (`kAXMainWindowAttribute`) if usable
    /// 3. First visible `AXStandardWindow` in `windows` (`kAXWindowsAttribute`)
    /// 4. First visible dialog / sheet / regular `AXWindow` (skipping floating utility panels)
    /// 5. Any visible `AXWindow`/`AXSheet`, then non-minimized `AXStandardWindow`, then non-minimized, then index 0.
    public static func selectPrimary(
        focused: AXWindowCandidate?,
        main: AXWindowCandidate?,
        windows: [AXWindowCandidate]
    ) -> AXPrimaryWindowSelection? {
        if let focused, isUsablePrimaryWindow(focused) {
            return .focused
        }
        if let main, isUsablePrimaryWindow(main) {
            return .main
        }
        guard !windows.isEmpty else { return nil }

        if let idx = windows.firstIndex(where: isVisibleStandardWindow) {
            return .windowIndex(idx)
        }

        let floatingSubroles: Set<String> = ["AXFloatingWindow", "AXSystemFloatingWindow", "AXUnknown"]
        if let idx = windows.firstIndex(where: {
            isVisibleWindow($0) && !floatingSubroles.contains($0.subrole ?? "")
        }) {
            return .windowIndex(idx)
        }

        if let idx = windows.firstIndex(where: isVisibleWindow) {
            return .windowIndex(idx)
        }

        if let idx = windows.firstIndex(where: { !$0.isMinimized && $0.subrole == "AXStandardWindow" }) {
            return .windowIndex(idx)
        }

        if let idx = windows.firstIndex(where: { !$0.isMinimized }) {
            return .windowIndex(idx)
        }

        return .windowIndex(0)
    }
}

// MARK: - Pure Exact Menu Path Matcher (Unit-Tested, G34)

/// Strict menu title matcher for `invoke_menu`.
/// Matches ONLY exact normalized titles (case-insensitive, trimmed, stripping trailing `...`/`…` ellipsis only).
/// Never performs prefix, substring, nearest-neighbor, or empty-separator fallback matching.
public enum MenuPathMatcher {
    /// Normalizes a menu title: trims whitespace/newlines, strips trailing ellipsis (`...` / `…`) only,
    /// trims again, and lowercases.
    public static func normalizeTitle(_ text: String) -> String {
        var s = text.trimmingCharacters(in: .whitespacesAndNewlines)
        while true {
            if s.hasSuffix("...") {
                s = String(s.dropLast(3)).trimmingCharacters(in: .whitespacesAndNewlines)
            } else if s.hasSuffix("…") {
                s = String(s.dropLast(1)).trimmingCharacters(in: .whitespacesAndNewlines)
            } else {
                break
            }
        }
        return s.lowercased()
    }

    /// Returns `true` iff `candidateTitle` and `requestedTitle` are both non-empty and identical
    /// after `normalizeTitle`.
    public static func matchTitle(_ candidateTitle: String, against requestedTitle: String) -> Bool {
        let normCandidate = normalizeTitle(candidateTitle)
        let normRequested = normalizeTitle(requestedTitle)
        guard !normCandidate.isEmpty, !normRequested.isEmpty else { return false }
        return normCandidate == normRequested
    }

    /// Returns the index of the first candidate strictly matching `requestedTitle`, or `nil`.
    public static func findMatchIndex(for requestedTitle: String, in candidateTitles: [String]) -> Int? {
        for (idx, title) in candidateTitles.enumerated() {
            if matchTitle(title, against: requestedTitle) {
                return idx
            }
        }
        return nil
    }

    public static func topMenuNotFoundMessage(
        menuName: String,
        appName: String,
        availableMenus: [String]
    ) -> String {
        // Short, user-facing text only; the menu list stays in data["available_menus"] and stderr.
        "Menu '\(menuName)' not found in \(appName)."
    }

    public static func menuItemNotFoundMessage(
        itemName: String,
        parentName: String,
        appName: String
    ) -> String {
        "Menu item '\(itemName)' not found under '\(parentName)' in \(appName)"
    }
}

// MARK: - Batched Accessibility Reader & On-Demand Menu Miner

public final class AXReader: @unchecked Sendable {
    public static let appMessagingTimeout: Float = 0.5
    public static let perElementTimeout: Float = 0.5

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

    /// Known Chromium bundle IDs that support `AXManualAccessibility` & `AXEnhancedUserInterface`.
    public static let chromiumBundleIds: Set<String> = [
        "com.google.Chrome",
        "com.google.Chrome.canary",
        "com.google.Chrome.beta",
        "com.google.Chrome.dev",
        "company.thebrowser.Browser",
        "com.brave.Browser",
        "com.brave.Browser.beta",
        "com.brave.Browser.nightly",
        "com.microsoft.edgemac",
        "com.microsoft.edgemac.Beta",
        "com.microsoft.edgemac.Dev",
        "com.microsoft.edgemac.Canary",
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

    /// Messaging and cross-platform apps (Telegram, WhatsApp, Signal, etc.) that expose chat rows & composers
    /// reliably when `AXManualAccessibility` / `AXEnhancedUserInterface` are enabled.
    public static let messagingAppBundleIds: Set<String> = [
        "ru.keepcoder.Telegram",
        "org.telegram.desktop",
        "ph.telegra.Telegraph",
        "net.whatsapp.WhatsApp",
        "desktop.WhatsApp",
        "net.whatsapp.WhatsApp.beta",
        "org.whispersystems.signal-desktop",
    ]

    /// Both AX enablement attributes applied to Chromium, Electron, Safari, and messaging apps.
    public static let enhancedAXAttributes: [String] = [
        "AXManualAccessibility",
        "AXEnhancedUserInterface",
    ]

    /// Accessibility attribute exposing attached modal sheets on an `AXWindow` or `AXApplication`.
    public static let axSheetsAttribute: String = "AXSheets"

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
        "com.microsoft.VSCodeInsiders",
        "com.vscodium",
        "com.todesktop.230313mzl4w4u92", // Cursor
        "com.tinyspeck.slackmacgap",
        "com.hnc.Discord",
        "com.hnc.DiscordPTB",
        "com.hnc.DiscordCanary",
        "notion.id",
        "com.linear",
        "md.obsidian",
        "com.figma.Desktop",
        "com.spotify.client",
        "com.electron.app",
    ]

    private static let enhancedAXLowerBundleIds: Set<String> = Set(
        chromiumBundleIds
            .union(browserBundleIds)
            .union(electronBundleIds)
            .union(messagingAppBundleIds)
            .map { $0.lowercased() }
    )

    /// Returns `true` when `bundleId` should receive `AXManualAccessibility` and `AXEnhancedUserInterface`.
    public static func shouldEnableEnhancedAccessibility(bundleId: String) -> Bool {
        let lower = bundleId.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !lower.isEmpty else { return false }
        if enhancedAXLowerBundleIds.contains(lower) {
            return true
        }
        return lower.contains("electron")
            || lower.contains("chromium")
            || lower.contains("telegram")
            || lower.contains("whatsapp")
    }

    /// Returns the AX attributes (`AXManualAccessibility`, `AXEnhancedUserInterface`) to enable for `bundleId`.
    public static func enablementAttributes(for bundleId: String) -> [String] {
        shouldEnableEnhancedAccessibility(bundleId: bundleId) ? enhancedAXAttributes : []
    }

    /// Detects sidebar navigation containers (e.g., Finder sidebar `AXOutline`, Mail mailboxes) so their items
    /// remain prioritized over dense main-pane rows.
    public static func isSidebarContainer(
        role: String,
        label: String,
        rect: RectDTO?,
        windowRect: RectDTO?
    ) -> Bool {
        guard role == "AXOutline" || role == "AXList" || role == "AXScrollArea" else {
            return false
        }
        let lower = label.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if lower.contains("sidebar") || lower.contains("source list") || lower.contains("favorites") {
            return true
        }
        if role == "AXOutline",
           let r = rect,
           let wr = windowRect,
           wr.w >= 300,
           r.w >= 60,
           r.w <= wr.w * 0.42,
           abs(r.x - wr.x) <= 40 {
            return true
        }
        return false
    }

    /// Minimum number of pruned interactive AX elements before triggering offline Vision OCR fallback.
    public static let ocrFallbackMinInteractiveThreshold = 3

    /// Redundant wrapper container roles collapsed during tree traversal when empty/unnamed and non-interactive.
    public static let collapsibleWrapperRoles: Set<String> = [
        "AXGroup",
        "AXGenericElement",
        "AXUnknown",
        "AXRow",
        "AXCell",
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
    /// (`AXGroup` / `AXGenericElement` / `AXUnknown` / unlabelled `AXRow` / `AXCell`) that should pass straight through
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
        if actions.contains("AXPress") || actions.contains("AXConfirm") || actions.contains("AXOpen") {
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
        maxNodesVisited: Int = 900,
        maxWalkDepth: Int = 22
    ) {
        self.snapshotStore = snapshotStore
        self.backoffCache = backoffCache
        self.maxNodesVisited = maxNodesVisited
        self.maxWalkDepth = maxWalkDepth
    }

    /// Live resolved frontmost user application with optional on-screen CGWindow bounds & ID.
    public struct ResolvedUserApp {
        public let app: NSRunningApplication
        public let windowBounds: RectDTO?
        public let windowId: UInt32?

        public init(app: NSRunningApplication, windowBounds: RectDTO?, windowId: UInt32?) {
            self.app = app
            self.windowBounds = windowBounds
            self.windowId = windowId
        }
    }

    /// Parses raw dictionaries from `CGWindowListCopyWindowInfo` into pure `WindowListEntry` values.
    public static func parseWindowListEntries(_ rawList: [[String: Any]]) -> [WindowListEntry] {
        var entries: [WindowListEntry] = []
        entries.reserveCapacity(rawList.count)
        for entry in rawList {
            let pid = (entry[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value ?? 0
            let ownerName = (entry[kCGWindowOwnerName as String] as? String) ?? ""
            let windowNumber = (entry[kCGWindowNumber as String] as? NSNumber)?.uint32Value ?? 0
            let layer = (entry[kCGWindowLayer as String] as? NSNumber)?.intValue ?? 0
            let isOnScreen = (entry[kCGWindowIsOnscreen as String] as? NSNumber)?.boolValue ?? true
            let alpha = (entry[kCGWindowAlpha as String] as? NSNumber)?.doubleValue ?? 1.0
            let bounds: CGRect
            if let rawBounds = entry[kCGWindowBounds as String],
               CFGetTypeID(rawBounds as CFTypeRef) == CFDictionaryGetTypeID(),
               let rect = CGRect(dictionaryRepresentation: rawBounds as! CFDictionary) {
                bounds = rect
            } else {
                bounds = .zero
            }
            entries.append(WindowListEntry(
                pid: pid,
                ownerName: ownerName,
                windowNumber: windowNumber,
                layer: layer,
                bounds: bounds,
                isOnScreen: isOnScreen,
                alpha: alpha
            ))
        }
        return entries
    }

    /// Reads current on-screen layer windows via `CGWindowListCopyWindowInfo`.
    public static func copyOnScreenWindowEntries() -> [WindowListEntry] {
        let options: CGWindowListOption = [.optionOnScreenOnly, .excludeDesktopElements]
        guard let list = CGWindowListCopyWindowInfo(options, kCGNullWindowID) as? [[String: Any]] else {
            return []
        }
        return parseWindowListEntries(list)
    }

    /// Pid of the system-wide AX focused application (`kAXFocusedApplicationAttribute`), if any.
    public static func systemWideFocusedAppPid() -> pid_t? {
        let systemWide = AXUIElementCreateSystemWide()
        AXUIElementSetMessagingTimeout(systemWide, perElementTimeout)
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(
            systemWide,
            kAXFocusedApplicationAttribute as CFString,
            &value
        ) == .success,
              let value,
              CFGetTypeID(value) == AXUIElementGetTypeID() else {
            return nil
        }
        var pid: pid_t = 0
        guard AXUIElementGetPid(value as! AXUIElement, &pid) == .success, pid > 0 else {
            return nil
        }
        return pid
    }

    /// Live front pid via `FrontmostUserAppFilter.chooseFrontPid` (AX focus -> topmost window -> NSWorkspace).
    public static func liveFrontPid(entries: [WindowListEntry], workspaceFront: NSRunningApplication?) -> pid_t? {
        liveFrontPid(
            entries: entries,
            workspaceFront: workspaceFront,
            precomputedAXFocusedPid: systemWideFocusedAppPid()
        )
    }

    internal static func liveFrontPid(
        entries: [WindowListEntry],
        workspaceFront: NSRunningApplication?,
        precomputedAXFocusedPid: pid_t?
    ) -> pid_t? {
        var psCache: String?
        return FrontmostUserAppFilter.chooseFrontPid(
            axFocusedPid: precomputedAXFocusedPid,
            windowEntries: entries,
            workspaceFrontPid: workspaceFront?.processIdentifier,
            isOwn: { pid in
                if pid == ProcessInfo.processInfo.processIdentifier { return true }
                guard let app = NSRunningApplication(processIdentifier: pid) else { return false }
                // 29.11 live: a --user-data-dir Chrome (the T3 remote window used to drive the demo Mac) is never
                // the user's app; treating it as front made "make it bigger" maximize Chrome and slowed photos.
                if app.bundleIdentifier == ChromeProfile.bundleId {
                    let ps = psCache ?? ((try? SafeProcessRunner.run(
                        executablePath: "/bin/ps", arguments: ["-axo", "pid=,command="], timeoutSec: 2.0
                    ))?.stdout ?? "")
                    psCache = ps
                    if !ps.isEmpty, ChromeProfile.mainPid(psOutput: ps) != nil,
                       !ChromeProfile.isMainChrome(pid: pid, psOutput: ps) {
                        return true
                    }
                }
                return FrontmostUserAppFilter.isOwnOrOverlayApp(
                    localizedName: app.localizedName,
                    bundleIdentifier: app.bundleIdentifier
                )
            },
            isRegular: { pid in
                NSRunningApplication(processIdentifier: pid)?.activationPolicy == .regular
            }
        )
    }

    /// Live hints for `AppMatcher`'s same-tier tie-break: the front pid and pids that own an on-screen
    /// layer-0 user window.
    public static func liveAppMatchHints() -> (frontmostPid: pid_t?, pidsWithWindows: Set<pid_t>) {
        let entries = copyOnScreenWindowEntries()
        let withWindows = Set(entries.filter(FrontmostUserAppFilter.isEligibleUserWindow).map(\.pid))
        let front = liveFrontPid(entries: entries, workspaceFront: NSWorkspace.shared.frontmostApplication)
        return (front, withWindows)
    }

    /// Live running applications augmenting `NSWorkspace.shared.runningApplications` with PIDs from
    /// AX focus, on-screen CGWindowList entries, and LaunchServices bundle-ID lookups so apps opened
    /// after BipNative started are always found even without an `NSApplication` event loop.
    public static func liveRunningApplications(
        matchingQuery query: String? = nil,
        windowEntries entries: [WindowListEntry]? = nil,
        axFocusedPid: pid_t? = nil
    ) -> [NSRunningApplication] {
        var result: [NSRunningApplication] = []
        var seenPids: Set<pid_t> = []

        func appendIfLive(_ app: NSRunningApplication) {
            let pid = app.processIdentifier
            guard pid > 0, !app.isTerminated, seenPids.insert(pid).inserted else { return }
            result.append(app)
        }

        for app in NSWorkspace.shared.runningApplications {
            appendIfLive(app)
        }

        let focused = axFocusedPid ?? systemWideFocusedAppPid()
        if let focused, focused > 0, !seenPids.contains(focused),
           let app = NSRunningApplication(processIdentifier: focused) {
            appendIfLive(app)
        }

        let winEntries = entries ?? copyOnScreenWindowEntries()
        for entry in winEntries where entry.pid > 0 && !seenPids.contains(entry.pid) {
            if let app = NSRunningApplication(processIdentifier: entry.pid) {
                appendIfLive(app)
            }
        }

        if let rawQuery = query?.trimmingCharacters(in: .whitespacesAndNewlines), !rawQuery.isEmpty {
            let resolved = AppAliasMap.resolve(rawQuery)
            for bid in Set([rawQuery, resolved]) where bid.contains(".") {
                for app in NSRunningApplication.runningApplications(withBundleIdentifier: bid) {
                    appendIfLive(app)
                }
            }
            if let bid = lookupInstalledBundleIdentifier(named: resolved) {
                for app in NSRunningApplication.runningApplications(withBundleIdentifier: bid) {
                    appendIfLive(app)
                }
            }
        }

        return result
    }

    private static func lookupInstalledBundleIdentifier(named name: String) -> String? {
        let fm = FileManager.default
        let searchDirs = [
            "/Applications",
            "/System/Applications",
            "/System/Applications/Utilities",
            "/System/Library/CoreServices",
            (NSHomeDirectory() as NSString).appendingPathComponent("Applications"),
        ]
        let exactName = name.lowercased().hasSuffix(".app") ? name : "\(name).app"
        for dir in searchDirs {
            let direct = (dir as NSString).appendingPathComponent(exactName)
            if fm.fileExists(atPath: direct),
               let bid = Bundle(url: URL(fileURLWithPath: direct))?.bundleIdentifier,
               !bid.isEmpty {
                return bid
            }
        }
        let lowerTarget = exactName.lowercased()
        for dir in searchDirs {
            if let contents = try? fm.contentsOfDirectory(atPath: dir),
               let match = contents.first(where: { $0.lowercased() == lowerTarget }) {
                let path = (dir as NSString).appendingPathComponent(match)
                if let bid = Bundle(url: URL(fileURLWithPath: path))?.bundleIdentifier,
                   !bid.isEmpty {
                    return bid
                }
            }
        }
        return nil
    }

    /// Resolves the frontmost real user application in the order of
    /// `FrontmostUserAppFilter.chooseFrontPid`: AX focused app, then the topmost on-screen user window's
    /// owner, then `NSWorkspace.shared.frontmostApplication` (which lags right after an activation).
    public func resolveFrontmostUserApp() -> ResolvedUserApp? {
        let entries = Self.copyOnScreenWindowEntries()
        let front = NSWorkspace.shared.frontmostApplication

        if let pid = Self.liveFrontPid(entries: entries, workspaceFront: front),
           let app = (pid == front?.processIdentifier ? front : NSRunningApplication(processIdentifier: pid)) {
            let window = FrontmostUserAppFilter.selectTopmostWindow(for: pid, in: entries)
            return ResolvedUserApp(
                app: app,
                windowBounds: window.map { RectDTO(cgRect: $0.bounds) },
                windowId: window?.windowNumber
            )
        }

        if let front {
            return ResolvedUserApp(app: front, windowBounds: nil, windowId: nil)
        }
        return nil
    }

    /// Returns the topmost real user window frame (skipping `BipOverlay`/`BipNative`/system chrome),
    /// falling back to the last captured snapshot's window frame.
    public func resolveFrontmostUserWindowFrame() -> CGRect? {
        if let topmost = FrontmostUserAppFilter.selectTopmostUserWindow(from: Self.copyOnScreenWindowEntries()) {
            return topmost.bounds
        }
        return snapshotStore.latestWindowFrame?.cgRect
    }

    /// Captures a batched, pruned Accessibility snapshot of the frontmost (or named) app.
    public func captureSnapshot(
        appName: String? = nil,
        goal: String? = nil,
        maxElements: Int = AXPruner.maxElementsDefault,
        pid: Int32? = nil
    ) -> AXSnapshotResponse {
        let start = CFAbsoluteTimeGetCurrent()
        let snapshotId = "snap_\(UUID().uuidString.prefix(12).lowercased())"

        let explicitName = appName?.trimmingCharacters(in: .whitespacesAndNewlines)
        let resolved: ResolvedUserApp?
        if let pid, pid > 0, let match = NSRunningApplication(processIdentifier: pid) {
            // An exact process (the main Chrome, never a --user-data-dir twin with the same name).
            let win = FrontmostUserAppFilter.selectTopmostWindow(
                for: match.processIdentifier,
                in: Self.copyOnScreenWindowEntries()
            )
            resolved = ResolvedUserApp(
                app: match,
                windowBounds: win.map { RectDTO(cgRect: $0.bounds) },
                windowId: win?.windowNumber
            )
        } else if let name = explicitName, !name.isEmpty {
            if let match = resolveTargetApp(named: name) {
                let win = FrontmostUserAppFilter.selectTopmostWindow(
                    for: match.processIdentifier,
                    in: Self.copyOnScreenWindowEntries()
                )
                resolved = ResolvedUserApp(
                    app: match,
                    windowBounds: win.map { RectDTO(cgRect: $0.bounds) },
                    windowId: win?.windowNumber
                )
            } else {
                resolved = nil
            }
        } else {
            resolved = resolveFrontmostUserApp()
        }

        guard let target = resolved else {
            let elapsedMs = (CFAbsoluteTimeGetCurrent() - start) * 1000.0
            return AXSnapshotResponse(
                snapshotId: snapshotId,
                frontApp: "",
                bundleId: "",
                pid: 0,
                windowId: nil,
                windowTitle: "",
                windowRect: nil,
                windowFrame: nil,
                elements: [],
                screenLines: [],
                screenBlock: "[screen]\n[/screen]",
                axMs: elapsedMs.rounded(toPlaces: 2),
                electronEnabled: false,
                redactedCount: 0,
                quarantinedCount: 0
            )
        }

        let primary = captureSnapshotForApp(
            target.app,
            fallbackWindowBounds: target.windowBounds,
            fallbackWindowId: target.windowId,
            snapshotId: snapshotId,
            start: start,
            goal: goal,
            maxElements: maxElements
        )

        // If an implicit frontmost app returned 0 elements and no AX window (e.g. stale Terminal/Telegram),
        // retry once against the topmost real visible user window from CGWindowListCopyWindowInfo.
        if (explicitName == nil || explicitName?.isEmpty == true),
           primary.elements.isEmpty,
           primary.windowTitle.isEmpty,
           let topmost = FrontmostUserAppFilter.selectTopmostUserWindow(from: Self.copyOnScreenWindowEntries()),
           topmost.pid != target.app.processIdentifier,
           let fallbackApp = NSRunningApplication(processIdentifier: topmost.pid) {
            return captureSnapshotForApp(
                fallbackApp,
                fallbackWindowBounds: RectDTO(cgRect: topmost.bounds),
                fallbackWindowId: topmost.windowNumber,
                snapshotId: snapshotId,
                start: start,
                goal: goal,
                maxElements: maxElements
            )
        }

        return primary
    }

    private func captureSnapshotForApp(
        _ targetApp: NSRunningApplication,
        fallbackWindowBounds: RectDTO?,
        fallbackWindowId: UInt32?,
        snapshotId: String,
        start: CFAbsoluteTime,
        goal: String?,
        maxElements: Int
    ) -> AXSnapshotResponse {
        let pid = targetApp.processIdentifier
        let bundleId = targetApp.bundleIdentifier ?? ""
        let appDisplayName = targetApp.localizedName ?? bundleId
        let appElement = AXUIElementCreateApplication(pid)
        AXUIElementSetMessagingTimeout(appElement, Self.appMessagingTimeout)

        // Enable AXManualAccessibility & AXEnhancedUserInterface for Chromium/Electron/Safari/Messaging apps
        let enablement = enableAccessibilityIfNeeded(
            appElement: appElement,
            pid: pid,
            bundleId: bundleId
        )
        let electronEnabled = enablement.enabled

        // Locate primary window with smooth fallback:
        // kAXFocusedWindowAttribute -> kAXMainWindowAttribute -> first visible standard window in kAXWindowsAttribute
        let appWindows = copyAppWindows(appElement: appElement, newlyEnabled: enablement.newlyEnabled)
        let (primaryWindow, primaryCandidate, cachedWindowCandidates) = resolvePrimaryWindow(
            appElement: appElement,
            appWindows: appWindows
        )

        let windowTitle: String
        let windowRect: RectDTO?
        let windowId: UInt32?
        var activeUrl: String? = nil
        var addressBarUrl: String? = nil
        let isBrowser = Self.browserBundleIds.contains(bundleId)

        if let win = primaryWindow {
            AXUIElementSetMessagingTimeout(win, Self.perElementTimeout)
            windowTitle = primaryCandidate?.title ?? (copyStringAttribute(win, attribute: kAXTitleAttribute as String) ?? "")
            windowRect = primaryCandidate?.rect ?? readElementRect(win) ?? fallbackWindowBounds
            windowId = lookupCGWindowID(pid: pid, expectedTitle: windowTitle) ?? fallbackWindowId
            if let docRaw = copyURLStringAttribute(win, attribute: kAXDocumentAttribute as String) {
                activeUrl = Self.normalizeExtractedURL(docRaw, allowBareHost: false)
            }
            // Hit-test flush on lazy/hidden Chromium/Electron/Safari/Messaging windows
            if electronEnabled || Self.shouldEnableEnhancedAccessibility(bundleId: bundleId),
               let wr = windowRect, wr.w > 10, wr.h > 10 {
                performHitTestFlush(appElement: appElement, windowRect: wr)
            }
        } else {
            windowTitle = ""
            windowRect = fallbackWindowBounds
            windowId = lookupCGWindowID(pid: pid, expectedTitle: nil) ?? fallbackWindowId
        }
        let resolvedWindowFrame = windowRect ?? fallbackWindowBounds

        func performWalk() -> (
            rawNodes: [RawAXNode],
            elementById: [Int: AXUIElement],
            sheetNodeIds: Set<Int>,
            sidebarNodeIds: Set<Int>
        ) {
            struct TraversalItem {
                let element: AXUIElement
                let depth: Int
                let inSheet: Bool
                let inSidebar: Bool
            }

            var rawNodes: [RawAXNode] = []
            var elementById: [Int: AXUIElement] = [:]
            var sheetNodeIds: Set<Int> = []
            var sidebarNodeIds: Set<Int> = []
            var dedup = AXElementDeduplicator()
            var sheetQueue: [TraversalItem] = []
            var normalQueue: [TraversalItem] = []

            // 1. Enqueue attached modal sheets ("AXSheets", top-level focused AXSheet, and direct AXSheet children)
            //    FIRST so modal dialogs (e.g. Mail "Add Account", Save/Open panels, Finder sheets) are never missed or starved.
            let appSheets = copyElementArrayAttribute(appElement, attribute: Self.axSheetsAttribute)
            for sheet in appSheets {
                if dedup.insert(sheet) {
                    sheetQueue.append(TraversalItem(element: sheet, depth: 0, inSheet: true, inSidebar: false))
                }
            }
            if let focusedUI = copyElementAttribute(appElement, attribute: kAXFocusedUIElementAttribute as String),
               let topLevel = copyElementAttribute(focusedUI, attribute: kAXTopLevelUIElementAttribute as String) {
                AXUIElementSetMessagingTimeout(topLevel, Self.perElementTimeout)
                let topRole = copyStringAttribute(topLevel, attribute: kAXRoleAttribute as String) ?? ""
                if topRole == (kAXSheetRole as String), dedup.insert(topLevel) {
                    sheetQueue.append(TraversalItem(element: topLevel, depth: 0, inSheet: true, inSidebar: false))
                }
            }
            if let win = primaryWindow {
                let winSheets = copyElementArrayAttribute(win, attribute: Self.axSheetsAttribute)
                for sheet in winSheets {
                    if dedup.insert(sheet) {
                        sheetQueue.append(TraversalItem(element: sheet, depth: 0, inSheet: true, inSidebar: false))
                    }
                }
                // AppKit windows also frequently attach modal AXSheets directly under kAXChildrenAttribute.
                let directChildren = copyElementArrayAttribute(win, attribute: kAXChildrenAttribute as String)
                for child in directChildren {
                    AXUIElementSetMessagingTimeout(child, Self.perElementTimeout)
                    let childRole = copyStringAttribute(child, attribute: kAXRoleAttribute as String) ?? ""
                    if childRole == (kAXSheetRole as String), dedup.insert(child) {
                        sheetQueue.append(TraversalItem(element: child, depth: 0, inSheet: true, inSidebar: false))
                    }
                }
            }
            for win in appWindows.prefix(6) {
                let winSheets = copyElementArrayAttribute(win, attribute: Self.axSheetsAttribute)
                for sheet in winSheets {
                    if dedup.insert(sheet) {
                        sheetQueue.append(TraversalItem(element: sheet, depth: 0, inSheet: true, inSidebar: false))
                    }
                }
            }

            // 2. Enqueue primary window, then up to 2 additional visible non-minimized auxiliary windows.
            if let win = primaryWindow {
                if dedup.insert(win) {
                    normalQueue.append(TraversalItem(element: win, depth: 0, inSheet: false, inSidebar: false))
                }
            }
            var extraWindowsAdded = 0
            for (idx, win) in appWindows.prefix(8).enumerated() where extraWindowsAdded < 2 {
                guard !dedup.contains(win) else { continue }
                let cand = idx < cachedWindowCandidates.count ? cachedWindowCandidates[idx] : readWindowCandidate(win)
                guard AXWindowSelector.isUsablePrimaryWindow(cand) else { continue }
                if dedup.insert(win) {
                    normalQueue.append(TraversalItem(element: win, depth: 0, inSheet: cand.role == "AXSheet", inSidebar: false))
                    extraWindowsAdded += 1
                }
            }

            var sheetCursor = 0
            var normalCursor = 0
            var nextId = 1
            var totalVisited = 0
            let maxTotalVisited = maxNodesVisited * 4
            var rowFallbackVisitsLeft = Self.rowFallbackMaxVisits
            var rowFallbackSeconds: Double = 0

            while (sheetCursor < sheetQueue.count || normalCursor < normalQueue.count)
                && rawNodes.count < maxNodesVisited
                && totalVisited < maxTotalVisited
            {
                let item: TraversalItem
                if sheetCursor < sheetQueue.count {
                    item = sheetQueue[sheetCursor]
                    sheetCursor += 1
                } else {
                    item = normalQueue[normalCursor]
                    normalCursor += 1
                }

                totalVisited += 1
                if item.depth > maxWalkDepth { continue }

                let el = item.element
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

                var resolvedLabel = AXTextSanitizer.resolveLabel(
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

                // Union AXSheets ∪ AXChildren ∪ AXWindows deduplicated with CFEqual in 1 batched IPC
                let (childSheets, childElements) = readChildrenAndSheets(el)
                let nodeInSheet = item.inSheet || role == "AXSheet"

                // Empty AXRow / AXCell (System Settings sidebar, Finder rows): label from a text descendant,
                // bounded per row (12 probes, depth 3) and per snapshot (visit and time budgets).
                if rowFallbackVisitsLeft > 0,
                   rowFallbackSeconds < Self.rowFallbackMaxSeconds,
                   AXRowLabelFallback.needsFallback(role: role, label: resolvedLabel, value: safeValue) {
                    let fallbackStart = CFAbsoluteTimeGetCurrent()
                    let found = AXRowLabelFallback.findLabel(
                        children: childElements,
                        maxVisited: min(AXRowLabelFallback.maxVisitedPerRow, rowFallbackVisitsLeft),
                        probe: { probeRowDescendant($0) }
                    )
                    rowFallbackVisitsLeft -= found.visited
                    rowFallbackSeconds += CFAbsoluteTimeGetCurrent() - fallbackStart
                    if let label = found.label {
                        resolvedLabel = label
                    }
                }

                // Enqueue discovered modal sheets into priority sheetQueue immediately
                for sheet in childSheets {
                    if dedup.insert(sheet) {
                        sheetQueue.append(TraversalItem(element: sheet, depth: 0, inSheet: true, inSidebar: false))
                    }
                }

                // Skeleton AX noise reduction: collapse empty unnamed AXGroup/AXGenericElement/AXUnknown/AXRow/AXCell wrappers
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
                            let childItem = TraversalItem(
                                element: child,
                                depth: item.depth,
                                inSheet: nodeInSheet,
                                inSidebar: item.inSidebar
                            )
                            if nodeInSheet {
                                sheetQueue.append(childItem)
                            } else {
                                normalQueue.append(childItem)
                            }
                        }
                    }
                    continue
                }

                let rect = batch.rect ?? readElementRectFallback(el) ?? RectDTO(x: 0, y: 0, w: 0, h: 0)
                let nodeInSidebar = item.inSidebar || Self.isSidebarContainer(
                    role: role,
                    label: resolvedLabel,
                    rect: rect,
                    windowRect: windowRect
                )
                let totalChildCount = childSheets.count + childElements.count
                let childCount: Int? = (Self.meaningfulContainerRoles.contains(role) && totalChildCount > 0)
                    ? totalChildCount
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
                    depth: item.depth,
                    actions: actions,
                    domId: batch.domId,
                    childCount: childCount
                )
                rawNodes.append(rawNode)
                elementById[nodeId] = el
                if nodeInSheet {
                    sheetNodeIds.insert(nodeId)
                }
                if nodeInSidebar {
                    sidebarNodeIds.insert(nodeId)
                }

                for child in childElements {
                    if dedup.insert(child) {
                        let childItem = TraversalItem(
                            element: child,
                            depth: item.depth + 1,
                            inSheet: nodeInSheet,
                            inSidebar: nodeInSidebar
                        )
                        if nodeInSheet {
                            sheetQueue.append(childItem)
                        } else {
                            normalQueue.append(childItem)
                        }
                    }
                }
            }

            // Ensure currently focused UI element (e.g. inside a sheet/popover/deep web DOM) is never missed
            if !rawNodes.contains(where: { $0.focused }),
               let focusedUI = copyElementAttribute(appElement, attribute: kAXFocusedUIElementAttribute as String),
               dedup.insert(focusedUI) {
                AXUIElementSetMessagingTimeout(focusedUI, Self.perElementTimeout)
                let batch = readBatchedAttributes(focusedUI)
                let role = batch.role ?? ""
                if !role.isEmpty && role != "AXMenuBar" && role != "AXMenuBarItem" && role != "AXScrollBar" {
                    let isSecure = (role == "AXSecureTextField" || batch.subrole == "AXSecureTextField")
                    let resolvedLabel = AXTextSanitizer.resolveLabel(
                        title: batch.title,
                        description: batch.description,
                        titleUIElementText: nil,
                        placeholder: batch.placeholder,
                        domIdentifier: batch.domId
                    )
                    let safeValue: String? = isSecure ? nil : batch.value
                    let rect = batch.rect ?? readElementRectFallback(focusedUI) ?? RectDTO(x: 0, y: 0, w: 0, h: 0)
                    let nodeId = nextId
                    nextId += 1
                    rawNodes.append(RawAXNode(
                        id: nodeId,
                        role: role,
                        subrole: batch.subrole,
                        label: resolvedLabel,
                        value: safeValue,
                        placeholder: batch.placeholder,
                        enabled: batch.enabled,
                        focused: true,
                        isSecure: isSecure,
                        rect: rect,
                        depth: 1,
                        actions: copyActionNames(focusedUI),
                        domId: batch.domId
                    ))
                    elementById[nodeId] = focusedUI
                }
            }

            return (rawNodes, elementById, sheetNodeIds, sidebarNodeIds)
        }

        var walk = performWalk()

        // First-time AXManualAccessibility / AXEnhancedUserInterface wake-up retry for lazy Chromium/Electron/Messaging trees
        if enablement.newlyEnabled && walk.rawNodes.count <= 2 {
            if let wr = windowRect, wr.w > 10, wr.h > 10 {
                performHitTestFlush(appElement: appElement, windowRect: wr)
            }
            usleep(80_000)
            walk = performWalk()
        }

        let rawNodes = walk.rawNodes
        let elementById = walk.elementById

        // Run 5-stage goal-aware pruner (<= 40 elements)
        var pruned = AXPruner.prune(
            nodes: rawNodes,
            windowRect: windowRect,
            goal: goal,
            maxElements: maxElements,
            sheetNodeIds: walk.sheetNodeIds,
            sidebarNodeIds: walk.sidebarNodeIds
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

        snapshotStore.save(snapshotId: snapshotId, elements: stored, windowFrame: resolvedWindowFrame)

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
            windowFrame: resolvedWindowFrame,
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

    /// Walks `AXMenuBar` strictly on demand along the exact path `[topMenu, subMenu..., leafItem]`,
    /// matches titles strictly via `MenuPathMatcher.matchTitle`, verifies the leaf `AXMenuItem` is
    /// enabled, and returns `ok: true` ONLY when `AXPress` succeeds.
    public func invokeMenu(app appName: String?, path: [String]) -> ToolExecutionResult {
        let start = CFAbsoluteTimeGetCurrent()
        let trimmedPath = path.map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
        guard trimmedPath.count >= 2, trimmedPath.allSatisfy({ !$0.isEmpty }) else {
            return ToolExecutionResult(
                ok: false,
                tool: "invoke_menu",
                ms: elapsedMs(since: start),
                detail: "Menu path must have at least 2 non-empty segments",
                error: "invalid_menu_path"
            )
        }

        guard let targetApp = resolveTargetApp(named: appName) else {
            let requested = appName?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            let label = requested.isEmpty ? "frontmost" : requested
            return ToolExecutionResult(
                ok: false,
                tool: "invoke_menu",
                ms: elapsedMs(since: start),
                detail: "Target application not running: \(label)",
                error: "app_not_found"
            )
        }

        let appLabel = targetApp.localizedName ?? targetApp.bundleIdentifier ?? (appName ?? "app")
        let appEl = AXUIElementCreateApplication(targetApp.processIdentifier)
        AXUIElementSetMessagingTimeout(appEl, Self.perElementTimeout)

        guard let menuBar = copyElementAttribute(appEl, attribute: kAXMenuBarAttribute as String) else {
            return ToolExecutionResult(
                ok: false,
                tool: "invoke_menu",
                ms: elapsedMs(since: start),
                detail: "AXMenuBar unavailable for \(appLabel)",
                error: "menubar_unavailable"
            )
        }
        AXUIElementSetMessagingTimeout(menuBar, Self.perElementTimeout)

        let topItems = copyElementArrayAttribute(menuBar, attribute: kAXChildrenAttribute as String)
        let availableMenus: [String] = topItems.compactMap { item in
            AXUIElementSetMessagingTimeout(item, Self.perElementTimeout)
            guard let title = copyStringAttribute(item, attribute: kAXTitleAttribute as String) else {
                return nil
            }
            let cleaned = title.trimmingCharacters(in: .whitespacesAndNewlines)
            return cleaned.isEmpty ? nil : cleaned
        }

        guard var currentItem = matchMenuElement(in: topItems, targetName: trimmedPath[0]) else {
            fputs("invoke_menu: '\(trimmedPath[0])' not found in \(appLabel); available menus: \(availableMenus.joined(separator: ", "))\n", stderr)
            return ToolExecutionResult(
                ok: false,
                tool: "invoke_menu",
                ms: elapsedMs(since: start),
                detail: MenuPathMatcher.topMenuNotFoundMessage(
                    menuName: trimmedPath[0],
                    appName: appLabel,
                    availableMenus: availableMenus
                ),
                data: [
                    "available_menus": .array(availableMenus.map { .string($0) }),
                ],
                error: "menu_not_found"
            )
        }

        var parentLabel = trimmedPath[0]
        for segment in trimmedPath.dropFirst() {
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
                    detail: MenuPathMatcher.menuItemNotFoundMessage(
                        itemName: segment,
                        parentName: parentLabel,
                        appName: appLabel
                    ),
                    data: [
                        "available_menus": .array(availableMenus.map { .string($0) }),
                    ],
                    error: "menu_item_not_found"
                )
            }
            if let enabled = copyBoolAttribute(nextItem, attribute: kAXEnabledAttribute as String), !enabled {
                return ToolExecutionResult(
                    ok: false,
                    tool: "invoke_menu",
                    ms: elapsedMs(since: start),
                    detail: "\(MenuPathMatcher.menuItemNotFoundMessage(itemName: segment, parentName: parentLabel, appName: appLabel)) (disabled)",
                    data: [
                        "available_menus": .array(availableMenus.map { .string($0) }),
                        "disabled": .bool(true),
                    ],
                    error: "menu_item_disabled"
                )
            }
            currentItem = nextItem
            parentLabel = segment
        }

        AXUIElementSetMessagingTimeout(currentItem, Self.perElementTimeout)
        let leafRole = copyStringAttribute(currentItem, attribute: kAXRoleAttribute as String) ?? ""
        let leafName = trimmedPath[trimmedPath.count - 1]
        let leafParent = trimmedPath[trimmedPath.count - 2]
        if !leafRole.isEmpty && leafRole != (kAXMenuItemRole as String) {
            return ToolExecutionResult(
                ok: false,
                tool: "invoke_menu",
                ms: elapsedMs(since: start),
                detail: MenuPathMatcher.menuItemNotFoundMessage(
                    itemName: leafName,
                    parentName: leafParent,
                    appName: appLabel
                ),
                data: [
                    "available_menus": .array(availableMenus.map { .string($0) }),
                ],
                error: "menu_item_not_found"
            )
        }

        let rect = readElementRect(currentItem)
        let err = AXUIElementPerformAction(currentItem, kAXPressAction as CFString)
        if err == .success {
            return ToolExecutionResult(
                ok: true,
                tool: "invoke_menu",
                ms: elapsedMs(since: start),
                detail: trimmedPath.joined(separator: " > "),
                targetRect: rect
            )
        } else {
            return ToolExecutionResult(
                ok: false,
                tool: "invoke_menu",
                ms: elapsedMs(since: start),
                detail: "AXPress failed on menu item \(trimmedPath.joined(separator: " > ")) (AXError=\(err.rawValue))",
                targetRect: rect,
                error: "ax_press_failed_\(err.rawValue)"
            )
        }
    }

    /// Normalizes menu titles for strict exact matching (case-insensitive, trimmed, trailing `...`/`…` stripped).
    public static func normalizeMenuLabel(_ text: String) -> String {
        MenuPathMatcher.normalizeTitle(text)
    }

    private func matchMenuElement(in items: [AXUIElement], targetName: String) -> AXUIElement? {
        var disabledExactMatch: AXUIElement?
        for item in items {
            AXUIElementSetMessagingTimeout(item, Self.perElementTimeout)
            guard let title = copyStringAttribute(item, attribute: kAXTitleAttribute as String) else {
                continue
            }
            if MenuPathMatcher.matchTitle(title, against: targetName) {
                if let enabled = copyBoolAttribute(item, attribute: kAXEnabledAttribute as String), !enabled {
                    if disabledExactMatch == nil {
                        disabledExactMatch = item
                    }
                    continue
                }
                return item
            }
        }
        return disabledExactMatch
    }

    // MARK: - Electron / Chromium / Safari / Messaging Runtime Enablement

    @discardableResult
    private func enableAccessibilityIfNeeded(
        appElement: AXUIElement,
        pid: pid_t,
        bundleId: String
    ) -> (enabled: Bool, newlyEnabled: Bool) {
        let attributes = Self.enablementAttributes(for: bundleId)
        guard !attributes.isEmpty else {
            return (false, false)
        }

        let key = ProcessKey.current(for: pid)
        if backoffCache.isAlreadyEnabled(key: key) {
            return (true, false)
        }
        // A browser refuses while it is still launching; never back off from it (29.11 15:21: Chrome relaunched,
        // refused once, then stayed at 0 elements and Bip could not see "Directions").
        guard backoffCache.shouldAttempt(key: key) || Self.browserBundleIds.contains(bundleId) else {
            return (false, false)
        }

        AXUIElementSetMessagingTimeout(appElement, Self.perElementTimeout)
        var anySuccess = false
        for attr in attributes {
            let err = AXUIElementSetAttributeValue(
                appElement,
                attr as CFString,
                kCFBooleanTrue
            )
            if err == .success {
                anySuccess = true
            }
        }

        if anySuccess {
            backoffCache.recordSuccess(key: key)
            return (true, true)
        }

        backoffCache.recordRefusal(key: key)
        return (false, false)
    }

    /// `kAXWindowsAttribute`, re-read once after a first-time AX wake-up of a lazy Chromium/Electron tree,
    /// then the app's `AXWindow` children (background apps sometimes report no `kAXWindows`).
    private func copyAppWindows(appElement: AXUIElement, newlyEnabled: Bool) -> [AXUIElement] {
        var windows = copyElementArrayAttribute(appElement, attribute: kAXWindowsAttribute as String)
        if windows.isEmpty && newlyEnabled {
            usleep(80_000)
            windows = copyElementArrayAttribute(appElement, attribute: kAXWindowsAttribute as String)
        }
        if windows.isEmpty {
            let children = copyElementArrayAttribute(appElement, attribute: kAXChildrenAttribute as String)
            let roles = children.map { child -> String in
                AXUIElementSetMessagingTimeout(child, Self.perElementTimeout)
                return copyStringAttribute(child, attribute: kAXRoleAttribute as String) ?? ""
            }
            windows = AXWindowSelector.windowIndices(inChildRoles: roles).map { children[$0] }
        }
        return windows
    }

    /// Resolves the primary window with fallback:
    /// `kAXFocusedWindowAttribute` -> `kAXMainWindowAttribute` -> first visible standard window in `kAXWindowsAttribute`.
    private func resolvePrimaryWindow(
        appElement: AXUIElement,
        appWindows: [AXUIElement]
    ) -> (window: AXUIElement?, candidate: AXWindowCandidate?, cachedWindows: [AXWindowCandidate]) {
        let focusedEl = copyElementAttribute(appElement, attribute: kAXFocusedWindowAttribute as String)
        let focusedCand = focusedEl.map { readWindowCandidate($0) }
        if let focusedEl, let focusedCand, AXWindowSelector.isUsablePrimaryWindow(focusedCand) {
            return (focusedEl, focusedCand, [])
        }

        let mainEl = copyElementAttribute(appElement, attribute: kAXMainWindowAttribute as String)
        let mainCand = mainEl.map { readWindowCandidate($0) }
        if let mainEl, let mainCand, AXWindowSelector.isUsablePrimaryWindow(mainCand) {
            return (mainEl, mainCand, [])
        }

        let inspected = Array(appWindows.prefix(12))
        let candidates = inspected.map { readWindowCandidate($0) }
        guard let selection = AXWindowSelector.selectPrimary(
            focused: focusedCand,
            main: mainCand,
            windows: candidates
        ) else {
            return (nil, nil, candidates)
        }

        switch selection {
        case .focused:
            return (focusedEl, focusedCand, candidates)
        case .main:
            return (mainEl, mainCand, candidates)
        case .windowIndex(let idx):
            guard idx >= 0, idx < inspected.count else {
                return (nil, nil, candidates)
            }
            return (inspected[idx], candidates[idx], candidates)
        }
    }

    private func readWindowCandidate(_ window: AXUIElement) -> AXWindowCandidate {
        AXUIElementSetMessagingTimeout(window, Self.perElementTimeout)
        let attrs = [
            kAXRoleAttribute as String,
            kAXSubroleAttribute as String,
            kAXTitleAttribute as String,
            "AXFrame",
            kAXMinimizedAttribute as String,
        ] as CFArray
        var cfValues: CFArray?
        let err = AXUIElementCopyMultipleAttributeValues(
            window,
            attrs,
            AXCopyMultipleAttributeOptions(rawValue: 0),
            &cfValues
        )
        guard err == .success, let values = cfValues as? [AnyObject], values.count == 5 else {
            return AXWindowCandidate(
                role: copyStringAttribute(window, attribute: kAXRoleAttribute as String) ?? "AXWindow",
                subrole: copyStringAttribute(window, attribute: kAXSubroleAttribute as String),
                title: copyStringAttribute(window, attribute: kAXTitleAttribute as String) ?? "",
                rect: readElementRect(window),
                isMinimized: false
            )
        }
        let role = asString(values[0]) ?? "AXWindow"
        let subrole = asString(values[1])
        let title = asString(values[2]) ?? ""
        let rect = asCGRect(values[3]).map { RectDTO(cgRect: $0) } ?? readElementRectFallback(window)
        let isMinimized = asBool(values[4]) ?? false
        return AXWindowCandidate(
            role: role,
            subrole: subrole,
            title: title,
            rect: rect,
            isMinimized: isMinimized
        )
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

    /// Per-snapshot budgets for `AXRowLabelFallback` (one batched IPC per probe; the walk spends ~3 per node).
    static let rowFallbackMaxVisits = 160
    static let rowFallbackMaxSeconds: Double = 0.15
    private static let rowProbeAttributes: [String] = [
        kAXRoleAttribute as String,
        kAXSubroleAttribute as String,
        kAXValueAttribute as String,
        kAXTitleAttribute as String,
        kAXChildrenAttribute as String,
    ]

    /// Reads role, subrole, value, title and children of a row descendant in 1 batched Mach IPC.
    private func probeRowDescendant(_ element: AXUIElement) -> AXRowLabelFallback.Probe<AXUIElement>? {
        AXUIElementSetMessagingTimeout(element, Self.perElementTimeout)
        var cfValues: CFArray?
        let err = AXUIElementCopyMultipleAttributeValues(
            element,
            Self.rowProbeAttributes as CFArray,
            AXCopyMultipleAttributeOptions(rawValue: 0),
            &cfValues
        )
        guard err == .success, let values = cfValues as? [AnyObject], values.count == Self.rowProbeAttributes.count,
              let role = asString(values[0]) else {
            return nil
        }
        return AXRowLabelFallback.Probe(
            role: role,
            subrole: asString(values[1]),
            value: asString(values[2]),
            title: asString(values[3]),
            children: (values[4] as? [AXUIElement]) ?? []
        )
    }

    /// Reads `"AXSheets"`, `kAXChildrenAttribute`, and `kAXWindowsAttribute` in 1 batched Mach IPC,
    /// returning attached sheets separately so they can be prioritized ahead of background window children.
    private func readChildrenAndSheets(_ element: AXUIElement) -> (sheets: [AXUIElement], children: [AXUIElement]) {
        let attrs = [
            Self.axSheetsAttribute,
            kAXChildrenAttribute as String,
            kAXWindowsAttribute as String,
        ] as CFArray
        var cfValues: CFArray?
        let err = AXUIElementCopyMultipleAttributeValues(element, attrs, AXCopyMultipleAttributeOptions(rawValue: 0), &cfValues)
        guard err == .success, let values = cfValues as? [AnyObject], values.count == 3 else {
            return ([], [])
        }
        var sheets: [AXUIElement] = []
        var children: [AXUIElement] = []
        var localDedup = AXElementDeduplicator()
        if let sheetArr = values[0] as? [AXUIElement] {
            for sheet in sheetArr {
                if localDedup.insert(sheet) {
                    sheets.append(sheet)
                }
            }
        }
        for idx in 1..<3 {
            if let arr = values[idx] as? [AXUIElement] {
                for child in arr {
                    if localDedup.insert(child) {
                        children.append(child)
                    }
                }
            }
        }
        return (sheets, children)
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

    private func copyBoolAttribute(_ element: AXUIElement, attribute: String) -> Bool? {
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, attribute as CFString, &value) == .success,
              let obj = value else {
            return nil
        }
        return asBool(obj)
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

    /// Resolves a named app among running apps. A nil/blank name means the frontmost user app; a non-empty
    /// name or bundle id that matches nothing returns `nil` (never the front app, T6).
    func resolveTargetApp(named appName: String?) -> NSRunningApplication? {
        let trimmed = appName?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        if trimmed.isEmpty {
            return resolveFrontmostUserApp()?.app ?? NSWorkspace.shared.frontmostApplication
        }
        let entries = Self.copyOnScreenWindowEntries()
        let axFocused = Self.systemWideFocusedAppPid()
        let withWindows = Set(entries.filter(FrontmostUserAppFilter.isEligibleUserWindow).map(\.pid))
        let front = Self.liveFrontPid(
            entries: entries,
            workspaceFront: NSWorkspace.shared.frontmostApplication,
            precomputedAXFocusedPid: axFocused
        )
        let apps = Self.liveRunningApplications(
            matchingQuery: trimmed,
            windowEntries: entries,
            axFocusedPid: axFocused
        )
        switch AppMatcher.chooseTargetApp(
            named: trimmed,
            from: apps.map { RunningAppCandidate(app: $0) },
            frontmostPid: front,
            pidsWithWindows: withWindows
        ) {
        case .candidate(let idx):
            return apps[idx]
        case .notFound:
            return nil
        case .frontmost:
            return resolveFrontmostUserApp()?.app ?? NSWorkspace.shared.frontmostApplication
        }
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
