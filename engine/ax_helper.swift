import AppKit
import ApplicationServices
import CoreGraphics
import Foundation

// MARK: - Models

struct AppInfo: Codable {
    let name: String
    let bundle_id: String
    let pid: Int32
}

struct WindowInfo: Codable {
    let title: String
    let x: Int
    let y: Int
    let w: Int
    let h: Int
}

struct UIElementNode: Codable {
    let id: Int
    let role: String
    let title: String
    let x: Int
    let y: Int
    let w: Int
    let h: Int
    let enabled: Bool
}

struct DumpOutput: Codable {
    let ok: Bool
    let trusted: Bool
    let capture_ms: Double
    let nodes_visited: Int
    let app: AppInfo?
    let window: WindowInfo?
    let elements: [UIElementNode]
    let error: String?
}

struct ActionOutput: Codable {
    let ok: Bool
    let action: String
    let blocked: Bool
    let reason: String?
    let matched_label: String?
    let x: Double?
    let y: Double?
    let detail: String?
    let duration_ms: Double
    let delivery: String?
    /// Label read back from the element that actually received the press/focus (for mis-hit checks).
    let pressed_label: String?
    let trusted: Bool?
    let permission_required: String?

    init(
        ok: Bool,
        action: String,
        blocked: Bool,
        reason: String?,
        matched_label: String?,
        x: Double?,
        y: Double?,
        detail: String?,
        duration_ms: Double,
        delivery: String? = nil,
        pressed_label: String? = nil,
        trusted: Bool? = nil,
        permission_required: String? = nil
    ) {
        self.ok = ok
        self.action = action
        self.blocked = blocked
        self.reason = reason
        self.matched_label = matched_label
        self.x = x
        self.y = y
        self.detail = detail
        self.duration_ms = duration_ms
        self.delivery = delivery
        self.pressed_label = pressed_label
        self.trusted = trusted
        self.permission_required = permission_required
    }
}

private func accessibilityDeniedAction(_ action: String, startTime: CFAbsoluteTime, x: Double? = nil, y: Double? = nil) -> ActionOutput {
    let ms = ((CFAbsoluteTimeGetCurrent() - startTime) * 1000.0 * 100).rounded() / 100
    return ActionOutput(
        ok: false,
        action: action,
        blocked: false,
        reason: "accessibility_permission_required",
        matched_label: nil,
        x: x,
        y: y,
        detail: "BIP needs Accessibility permission in System Settings (AXIsProcessTrusted() == false).",
        duration_ms: ms,
        delivery: nil,
        pressed_label: nil,
        trusted: false,
        permission_required: "accessibility"
    )
}

struct StatusOutput: Codable {
    let ok: Bool
    let trusted: Bool
    let app: AppInfo?
}

struct AppOpenOutput: Codable {
    let ok: Bool
    let action: String
    let app: AppInfo?
    let path: String?
    let already_running: Bool
    let duration_ms: Double
    let delivery: String?
    let error: String?
}

// MARK: - Safety Guardrails

let destructiveKeywords: [String] = [
    "delete", "remove", "erase", "trash", "empty trash", "format",
    "reset", "destroy", "wipe", "uninstall", "revoke", "purge",
    "send", "pay", "buy", "purchase", "checkout", "transfer",
    "wire", "confirm payment", "place order", "submit order",
    "publish", "merge", "force push", "shut down", "shutdown",
    "restart", "log out", "sign out", "quit", "kill", "terminate",
    "drop table", "rm -rf", "löschen", "entfernen", "bezahlen", "kaufen", "senden"
]

let destructiveHotkeys: Set<String> = [
    "cmd+q", "command+q",
    "cmd+backspace", "command+backspace",
    "cmd+shift+backspace", "command+shift+backspace",
    "cmd+option+esc", "command+option+esc"
]

func findDestructiveMatch(in text: String) -> String? {
    let normalized = text.lowercased().trimmingCharacters(in: .whitespacesAndNewlines)
    guard !normalized.isEmpty else { return nil }
    for keyword in destructiveKeywords {
        // Match whole word or phrase boundary so benign words like "render" don't match "send"
        let pattern = "(^|[^a-z0-9])" + NSRegularExpression.escapedPattern(for: keyword) + "($|[^a-z0-9])"
        if normalized.range(of: pattern, options: .regularExpression) != nil {
            return keyword
        }
    }
    return nil
}

// MARK: - AX Helpers (Batched Attribute Capture)

private let batchAttributes: [CFString] = [
    kAXRoleAttribute as CFString,
    kAXSubroleAttribute as CFString,
    kAXTitleAttribute as CFString,
    kAXDescriptionAttribute as CFString,
    kAXValueAttribute as CFString,
    kAXPositionAttribute as CFString,
    kAXSizeAttribute as CFString,
    kAXEnabledAttribute as CFString,
    kAXChildrenAttribute as CFString,
    kAXIdentifierAttribute as CFString,
    kAXHelpAttribute as CFString
]

private struct AXElementKey: Hashable {
    let element: AXUIElement
    func hash(into hasher: inout Hasher) {
        hasher.combine(CFHash(element))
    }
    static func == (lhs: AXElementKey, rhs: AXElementKey) -> Bool {
        CFEqual(lhs.element, rhs.element)
    }
}

private let interactiveRoles: Set<String> = [
    "AXButton", "AXLink", "AXTextField", "AXTextArea", "AXSearchField",
    "AXCheckBox", "AXRadioButton", "AXPopUpButton", "AXMenuButton",
    "AXMenuItem", "AXMenuBarItem", "AXTab", "AXComboBox", "AXSlider",
    "AXDisclosureTriangle", "AXIncrementor", "AXSegmentedControl",
    "AXColorWell", "AXRow", "AXCell", "AXRadioGroup", "AXToolbarButton",
    "AXDockItem"
]

private let contextualRoles: Set<String> = [
    "AXStaticText", "AXHeading", "AXImage", "AXTabGroup"
]

private func cfArrayItem(_ array: CFArray, at index: Int) -> AnyObject? {
    guard index >= 0, index < CFArrayGetCount(array) else { return nil }
    guard let ptr = CFArrayGetValueAtIndex(array, index) else { return nil }
    return Unmanaged<AnyObject>.fromOpaque(ptr).takeUnretainedValue()
}

private func extractString(_ obj: AnyObject?) -> String? {
    guard let obj else { return nil }
    if let str = obj as? String {
        let trimmed = str.trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? nil : trimmed
    }
    return nil
}

private func extractBool(_ obj: AnyObject?, defaultValue: Bool = true) -> Bool {
    guard let obj else { return defaultValue }
    if CFGetTypeID(obj) == CFBooleanGetTypeID() {
        return CFBooleanGetValue((obj as! CFBoolean))
    }
    if let num = obj as? NSNumber {
        return num.boolValue
    }
    return defaultValue
}

private func extractPoint(_ obj: AnyObject?) -> CGPoint? {
    guard let obj, CFGetTypeID(obj) == AXValueGetTypeID() else { return nil }
    let axVal = obj as! AXValue
    guard AXValueGetType(axVal) == .cgPoint else { return nil }
    var point = CGPoint.zero
    return AXValueGetValue(axVal, .cgPoint, &point) ? point : nil
}

private func extractSize(_ obj: AnyObject?) -> CGSize? {
    guard let obj, CFGetTypeID(obj) == AXValueGetTypeID() else { return nil }
    let axVal = obj as! AXValue
    guard AXValueGetType(axVal) == .cgSize else { return nil }
    var size = CGSize.zero
    return AXValueGetValue(axVal, .cgSize, &size) ? size : nil
}

private func extractElements(_ obj: AnyObject?) -> [AXUIElement] {
    guard let obj, CFGetTypeID(obj) == CFArrayGetTypeID() else { return [] }
    let cfArr = obj as! CFArray
    let count = CFArrayGetCount(cfArr)
    var elements: [AXUIElement] = []
    elements.reserveCapacity(count)
    for idx in 0..<count {
        if let item = cfArrayItem(cfArr, at: idx),
           CFGetTypeID(item) == AXUIElementGetTypeID() {
            elements.append(item as! AXUIElement)
        }
    }
    return elements
}

private func copySingleAttribute(_ element: AXUIElement, _ attr: CFString) -> AnyObject? {
    var value: CFTypeRef?
    let err = AXUIElementCopyAttributeValue(element, attr, &value)
    guard err == .success, let value else { return nil }
    return value as AnyObject
}

private func copyBatch(_ element: AXUIElement) -> [AnyObject?]? {
    var valuesRef: CFArray?
    let attrs = batchAttributes as CFArray
    let err = AXUIElementCopyMultipleAttributeValues(
        element,
        attrs,
        AXCopyMultipleAttributeOptions(rawValue: 0),
        &valuesRef
    )
    guard err == .success, let cfArr = valuesRef else { return nil }
    var out: [AnyObject?] = []
    out.reserveCapacity(batchAttributes.count)
    for idx in 0..<batchAttributes.count {
        out.append(cfArrayItem(cfArr, at: idx))
    }
    return out
}

private func cleanLabel(_ raw: String, maxLen: Int = 120) -> String {
    let singleLine = raw
        .replacingOccurrences(of: "\n", with: " ")
        .replacingOccurrences(of: "\t", with: " ")
        .replacingOccurrences(of: "\\s+", with: " ", options: .regularExpression)
        .trimmingCharacters(in: .whitespacesAndNewlines)
    if singleLine.count <= maxLen {
        return singleLine
    }
    return String(singleLine.prefix(maxLen - 1)) + "…"
}

/// Rows and cells (Finder sidebar, file lists, Settings panes, Notes lists) usually carry no
/// title of their own: their visible name lives in a descendant AXStaticText/AXTextField value.
/// Without this, the model only sees dozens of identical "AXOutlineRow" entries and cannot
/// pick "Downloads". Bounded DFS (depth <= 4, <= 24 nodes) keeps capture cost to a few ms.
private func deriveDescendantLabel(
    _ element: AXUIElement,
    consumed: inout Set<AXElementKey>,
    maxTexts: Int
) -> String? {
    var texts: [String] = []
    var stack: [(AXUIElement, Int)] = extractElements(copySingleAttribute(element, kAXChildrenAttribute as CFString)).map { ($0, 1) }
    var budget = 24
    while !stack.isEmpty && budget > 0 && texts.count < maxTexts {
        let (node, depth) = stack.removeFirst()
        budget -= 1
        guard let values = copyBatch(node) else { continue }
        let role = extractString(values[0]) ?? ""
        consumed.insert(AXElementKey(element: node))
        if role == "AXSecureTextField" { continue }
        if role == "AXStaticText" || role == "AXTextField" || role == "AXCell" || role == "AXButton" || role == "AXImage" {
            let candidate = extractString(values[4]) ?? extractString(values[2]) ?? (role == "AXImage" ? nil : extractString(values[3]))
            if let text = candidate, !text.hasPrefix("AX"), !texts.contains(text) {
                texts.append(text)
            }
        }
        if depth < 4 {
            let children = extractElements(values[8])
            stack.insert(contentsOf: children.map { ($0, depth + 1) }, at: 0)
        }
    }
    guard !texts.isEmpty else { return nil }
    return texts.joined(separator: " · ")
}

private func resolveFrontmostApp(explicitPID: Int32?) -> NSRunningApplication? {
    if let pid = explicitPID {
        return NSRunningApplication(processIdentifier: pid)
    }
    return NSWorkspace.shared.frontmostApplication
}

private func dumpAccessibilityTree(maxNodes: Int, maxElements: Int, explicitPID: Int32?) -> DumpOutput {
    let startTime = CFAbsoluteTimeGetCurrent()
    let trusted = AXIsProcessTrusted()

    guard trusted else {
        let elapsed = (CFAbsoluteTimeGetCurrent() - startTime) * 1000.0
        return DumpOutput(
            ok: false,
            trusted: false,
            capture_ms: (elapsed * 100).rounded() / 100,
            nodes_visited: 0,
            app: nil,
            window: nil,
            elements: [],
            error: "Accessibility permission not granted (AXIsProcessTrusted() == false)."
        )
    }

    guard let runningApp = resolveFrontmostApp(explicitPID: explicitPID) else {
        let elapsed = (CFAbsoluteTimeGetCurrent() - startTime) * 1000.0
        return DumpOutput(
            ok: false,
            trusted: true,
            capture_ms: (elapsed * 100).rounded() / 100,
            nodes_visited: 0,
            app: nil,
            window: nil,
            elements: [],
            error: "No frontmost application found."
        )
    }

    let appInfo = AppInfo(
        name: runningApp.localizedName ?? "Unknown",
        bundle_id: runningApp.bundleIdentifier ?? "",
        pid: runningApp.processIdentifier
    )

    let appElement = AXUIElementCreateApplication(runningApp.processIdentifier)

    // Enable enhanced AX tree on Chromium/Electron apps so web DOM buttons/links are exposed.
    AXUIElementSetAttributeValue(appElement, "AXEnhancedUserInterface" as CFString, kCFBooleanTrue)
    AXUIElementSetAttributeValue(appElement, "AXManualAccessibility" as CFString, kCFBooleanTrue)

    // Resolve focused or main window as BFS root so node budget focuses on active UI.
    var rootElement: AXUIElement = appElement
    var windowInfo: WindowInfo? = nil

    let candidateWindow: AXUIElement? = {
        func isUsableWindow(_ elem: AXUIElement) -> Bool {
            guard let batch = copyBatch(elem),
                  let sz = extractSize(batch[6]) else { return false }
            return sz.width >= 80 && sz.height >= 80
        }
        if let focused = copySingleAttribute(appElement, kAXFocusedWindowAttribute as CFString),
           CFGetTypeID(focused) == AXUIElementGetTypeID() {
            let win = focused as! AXUIElement
            if isUsableWindow(win) { return win }
        }
        if let main = copySingleAttribute(appElement, kAXMainWindowAttribute as CFString),
           CFGetTypeID(main) == AXUIElementGetTypeID() {
            let win = main as! AXUIElement
            if isUsableWindow(win) { return win }
        }
        if let windowsObj = copySingleAttribute(appElement, kAXWindowsAttribute as CFString) {
            let wins = extractElements(windowsObj)
            var bestWin: AXUIElement? = nil
            var bestArea: CGFloat = 0
            for win in wins {
                if let batch = copyBatch(win), let sz = extractSize(batch[6]) {
                    let area = sz.width * sz.height
                    if sz.width >= 80 && sz.height >= 80 && area > bestArea {
                        bestArea = area
                        bestWin = win
                    }
                }
            }
            if let bestWin { return bestWin }
            return wins.first
        }
        return nil
    }()

    if let win = candidateWindow {
        rootElement = win
        if let winBatch = copyBatch(win) {
            let title = extractString(winBatch[2]) ?? appInfo.name
            let pos = extractPoint(winBatch[5]) ?? .zero
            let size = extractSize(winBatch[6]) ?? .zero
            windowInfo = WindowInfo(
                title: cleanLabel(title, maxLen: 100),
                x: Int(pos.x.rounded()),
                y: Int(pos.y.rounded()),
                w: Int(size.width.rounded()),
                h: Int(size.height.rounded())
            )
        }
    }

    // Bounded BFS using batched AXUIElementCopyMultipleAttributeValues with cycle protection
    var queue: [AXUIElement] = [rootElement]
    var visitedSet: Set<AXElementKey> = [AXElementKey(element: rootElement)]
    var head = 0
    var visited = 0
    var collected: [UIElementNode] = []
    var seenKeys: Set<String> = []
    // Descendants already folded into a row/cell label are not emitted again as separate elements.
    var consumedKeys: Set<AXElementKey> = []

    while head < queue.count && visited < maxNodes && collected.count < maxElements {
        let current = queue[head]
        head += 1
        visited += 1

        guard let values = copyBatch(current) else { continue }

        let role = extractString(values[0]) ?? ""
        let subrole = extractString(values[1]) ?? ""
        let title = extractString(values[2])
        let desc = extractString(values[3])
        // Never leak secrets from password fields.
        let valueStr = (role == "AXSecureTextField") ? nil : extractString(values[4])
        let pos = extractPoint(values[5])
        let size = extractSize(values[6])
        let enabled = extractBool(values[7], defaultValue: true)
        let children = extractElements(values[8])
        let identifier = humanIdentifier(extractString(values[9]))
        let helpText = extractString(values[10])

        // Enqueue unseen children within a safe cap so queue does not balloon or cycle
        if !children.isEmpty && queue.count < maxNodes * 3 {
            for child in children {
                let key = AXElementKey(element: child)
                if visitedSet.insert(key).inserted {
                    queue.append(child)
                    if queue.count >= maxNodes * 3 { break }
                }
            }
        }

        // Skip root window itself and invisible/zero-area nodes
        if visited == 1 && role == "AXWindow" { continue }
        guard let pos, let size, size.width >= 4, size.height >= 4 else { continue }
        // Skip absurdly tiny or offscreen negative-size items
        if size.width > 5000 || size.height > 5000 { continue }

        let isInteractive = interactiveRoles.contains(role)
        let isContextual = contextualRoles.contains(role)
        guard isInteractive || isContextual else { continue }
        if consumedKeys.contains(AXElementKey(element: current)) { continue }

        var rawLabel = (role == "AXSecureTextField")
            ? (title ?? desc ?? "Password")
            : (title ?? desc ?? helpText ?? valueStr ?? identifier ?? subrole)
        if (role == "AXRow" || role == "AXCell") && (title == nil && desc == nil && valueStr == nil) {
            let maxTexts = subrole == "AXOutlineRow" ? 1 : 2
            if let derived = deriveDescendantLabel(current, consumed: &consumedKeys, maxTexts: maxTexts) {
                rawLabel = derived
            }
        }
        let label = cleanLabel(rawLabel, maxLen: 120)

        // Drop unnamed disabled nodes and empty contextual nodes
        if !enabled && label.isEmpty { continue }
        if !isInteractive && label.isEmpty { continue }
        // Keep interactive nodes even with empty label if they are text inputs/sliders, otherwise require label or subrole
        if isInteractive && label.isEmpty &&
            role != "AXTextField" && role != "AXTextArea" && role != "AXSearchField" && role != "AXSlider" && role != "AXSecureTextField" {
            continue
        }

        let rx = Int(pos.x.rounded())
        let ry = Int(pos.y.rounded())
        let rw = Int(size.width.rounded())
        let rh = Int(size.height.rounded())

        let dedupKey = "\(role)|\(label)|\(rx)|\(ry)|\(rw)|\(rh)"
        if seenKeys.contains(dedupKey) { continue }
        seenKeys.insert(dedupKey)

        let nextId = collected.count + 1
        collected.append(
            UIElementNode(
                id: nextId,
                role: role,
                title: label.isEmpty ? role : label,
                x: rx,
                y: ry,
                w: rw,
                h: rh,
                enabled: enabled
            )
        )
    }

    let elapsed = (CFAbsoluteTimeGetCurrent() - startTime) * 1000.0
    return DumpOutput(
        ok: true,
        trusted: true,
        capture_ms: (elapsed * 100).rounded() / 100,
        nodes_visited: visited,
        app: appInfo,
        window: windowInfo,
        elements: collected,
        error: nil
    )
}

// MARK: - AX Hit-Test Safety Check

private func hitTestLabel(at point: CGPoint) -> String? {
    guard AXIsProcessTrusted() else { return nil }
    let systemWide = AXUIElementCreateSystemWide()
    var hitElement: AXUIElement?
    let err = AXUIElementCopyElementAtPosition(systemWide, Float(point.x), Float(point.y), &hitElement)
    guard err == .success, let elem = hitElement else { return nil }

    var labels: [String] = []
    if let batch = copyBatch(elem) {
        for idx in [2, 3, 4, 9] {
            if let s = extractString(batch[idx]) { labels.append(s) }
        }
    }
    if let parentObj = copySingleAttribute(elem, kAXParentAttribute as CFString),
       CFGetTypeID(parentObj) == AXUIElementGetTypeID() {
        let parentElem = parentObj as! AXUIElement
        if let pBatch = copyBatch(parentElem) {
            for idx in [2, 3, 9] {
                if let s = extractString(pBatch[idx]) { labels.append(s) }
            }
        }
    }
    let joined = labels.joined(separator: " ")
    return joined.isEmpty ? nil : joined
}

// MARK: - AXPress & CGEvent Execution (AXPress -> CGEvent Click, Type, Hotkey, Scroll)

private func copyActionNames(_ element: AXUIElement) -> [String] {
    var namesRef: CFArray?
    let err = AXUIElementCopyActionNames(element, &namesRef)
    guard err == .success, let cfArr = namesRef else { return [] }
    let count = CFArrayGetCount(cfArr)
    var out: [String] = []
    out.reserveCapacity(count)
    for idx in 0..<count {
        if let str = cfArrayItem(cfArr, at: idx) as? String {
            out.append(str)
        }
    }
    return out
}

private func elementBestLabel(_ element: AXUIElement) -> String? {
    guard let batch = copyBatch(element) else { return nil }
    let role = extractString(batch[0]) ?? ""
    if role == "AXSecureTextField" {
        return extractString(batch[2]) ?? extractString(batch[3]) ?? "Password"
    }
    if let direct = extractString(batch[2]) ?? extractString(batch[3]) ?? extractString(batch[4]) {
        return direct
    }
    var scratch: Set<AXElementKey> = []
    return deriveDescendantLabel(element, consumed: &scratch, maxTexts: 1)
        ?? extractString(batch[10]) ?? humanIdentifier(extractString(batch[9]))
}

/// AppKit auto-generates identifiers like "_NS:122"; they are not names a user (or TTS) should hear.
private func humanIdentifier(_ raw: String?) -> String? {
    guard let raw, !raw.hasPrefix("_NS:"), !raw.hasPrefix("NS:") else { return nil }
    return raw
}

/// Label of whatever element sits under `point` inside the target app (falls back to system-wide).
private func labelAtPoint(_ point: CGPoint, explicitPID: Int32?) -> String? {
    var roots: [AXUIElement] = []
    if let pid = explicitPID { roots.append(AXUIElementCreateApplication(pid)) }
    roots.append(AXUIElementCreateSystemWide())
    for root in roots {
        var hit: AXUIElement?
        guard AXUIElementCopyElementAtPosition(root, Float(point.x), Float(point.y), &hit) == .success, let elem = hit else { continue }
        var candidate: AXUIElement? = elem
        for _ in 0..<3 {
            guard let current = candidate else { break }
            if let label = elementBestLabel(current) { return cleanLabel(label, maxLen: 80) }
            if let parentObj = copySingleAttribute(current, kAXParentAttribute as CFString),
               CFGetTypeID(parentObj) == AXUIElementGetTypeID() {
                candidate = (parentObj as! AXUIElement)
            } else {
                candidate = nil
            }
        }
    }
    return nil
}

/// Put keyboard focus on the text input at `point` before typing, so keystrokes land in the
/// field Bib announced instead of wherever focus happened to be.
private func focusElement(at point: CGPoint, explicitPID: Int32?) -> (Bool, String?) {
    var roots: [AXUIElement] = []
    if let pid = explicitPID { roots.append(AXUIElementCreateApplication(pid)) }
    roots.append(AXUIElementCreateSystemWide())
    for root in roots {
        var hit: AXUIElement?
        guard AXUIElementCopyElementAtPosition(root, Float(point.x), Float(point.y), &hit) == .success, let elem = hit else { continue }
        let label = elementBestLabel(elem)
        if AXUIElementSetAttributeValue(elem, kAXFocusedAttribute as CFString, kCFBooleanTrue) == .success {
            return (true, label)
        }
    }
    return (false, nil)
}

/// Which native path `tryAXPress` used (reported in the click result's `detail`).
private var lastPressPath = "ax_press"

/// Attempts native macOS `AXPress` on the element at `point` (or its immediate pressable ancestor)
/// after verifying `kAXPressAction` is declared in `AXActionNames`.
private func tryAXPress(at point: CGPoint, explicitPID: Int32?) -> (Bool, String?) {
    guard AXIsProcessTrusted() else { return (false, nil) }

    var roots: [AXUIElement] = []
    if let pid = explicitPID {
        roots.append(AXUIElementCreateApplication(pid))
    }
    roots.append(AXUIElementCreateSystemWide())

    for root in roots {
        var hitElement: AXUIElement?
        let err = AXUIElementCopyElementAtPosition(root, Float(point.x), Float(point.y), &hitElement)
        guard err == .success, let startElem = hitElement else { continue }

        var candidate: AXUIElement? = startElem
        for _ in 0..<3 {
            guard let elem = candidate else { break }
            let actions = copyActionNames(elem)
            if actions.contains(kAXPressAction as String) {
                let pressErr = AXUIElementPerformAction(elem, kAXPressAction as CFString)
                if pressErr == .success {
                    return (true, elementBestLabel(elem))
                }
            }
            if let parentObj = copySingleAttribute(elem, kAXParentAttribute as CFString),
               CFGetTypeID(parentObj) == AXUIElementGetTypeID() {
                candidate = (parentObj as! AXUIElement)
            } else {
                break
            }
        }

        // Sidebar/list rows (System Settings, Notes) rarely expose AXPress themselves: press the
        // button inside the row. Selecting the row via AXSelected is NOT used: Finder accepts it
        // without navigating, so a real click (CGEvent fallback below) is the honest next step.
        candidate = startElem
        for _ in 0..<4 {
            guard let elem = candidate else { break }
            let role = (copyBatch(elem).flatMap { extractString($0[0]) }) ?? ""
            if role == "AXRow" || role == "AXCell" {
                if let inner = findPressableDescendant(elem, depth: 0),
                   AXUIElementPerformAction(inner, kAXPressAction as CFString) == .success {
                    lastPressPath = "row_inner_press"
                    return (true, elementBestLabel(inner) ?? elementBestLabel(elem))
                }
            }
            if let parentObj = copySingleAttribute(elem, kAXParentAttribute as CFString),
               CFGetTypeID(parentObj) == AXUIElementGetTypeID() {
                candidate = (parentObj as! AXUIElement)
            } else {
                break
            }
        }
    }
    return (false, nil)
}

private func findPressableDescendant(_ element: AXUIElement, depth: Int) -> AXUIElement? {
    guard depth < 3 else { return nil }
    for child in extractElements(copySingleAttribute(element, kAXChildrenAttribute as CFString)) {
        if copyActionNames(child).contains(kAXPressAction as String) {
            return child
        }
        if let nested = findPressableDescendant(child, depth: depth + 1) {
            return nested
        }
    }
    return nil
}

private func performClick(
    x: Double,
    y: Double,
    doubleClick: Bool,
    rightClick: Bool,
    confirmed: Bool,
    labelHint: String?,
    explicitPID: Int32? = nil,
    preferAXPress: Bool = true
) -> ActionOutput {
    let startTime = CFAbsoluteTimeGetCurrent()
    let point = CGPoint(x: x, y: y)

    if !confirmed {
        if let hint = labelHint, let matched = findDestructiveMatch(in: hint) {
            let ms = ((CFAbsoluteTimeGetCurrent() - startTime) * 1000.0 * 100).rounded() / 100
            return ActionOutput(
                ok: false,
                action: rightClick ? "right_click" : (doubleClick ? "double_click" : "click"),
                blocked: true,
                reason: "destructive_action_requires_confirmation",
                matched_label: "\(matched) (hint: \(hint))",
                x: x,
                y: y,
                detail: "Pass --confirmed to execute destructive click.",
                duration_ms: ms
            )
        }
        if let liveLabel = hitTestLabel(at: point), let matched = findDestructiveMatch(in: liveLabel) {
            let ms = ((CFAbsoluteTimeGetCurrent() - startTime) * 1000.0 * 100).rounded() / 100
            return ActionOutput(
                ok: false,
                action: rightClick ? "right_click" : (doubleClick ? "double_click" : "click"),
                blocked: true,
                reason: "destructive_action_requires_confirmation",
                matched_label: "\(matched) (ax: \(cleanLabel(liveLabel, maxLen: 60)))",
                x: x,
                y: y,
                detail: "Hit-test detected destructive UI element. Pass --confirmed to proceed.",
                duration_ms: ms
            )
        }
    }

    guard AXIsProcessTrusted() else {
        return accessibilityDeniedAction(
            rightClick ? "right_click" : (doubleClick ? "double_click" : "click"),
            startTime: startTime,
            x: x,
            y: y
        )
    }

    // Try native AXPress first for single left clicks (checks AXActionNames before performing).
    if !doubleClick && !rightClick && preferAXPress {
        let (pressed, pressedLabel) = tryAXPress(at: point, explicitPID: explicitPID)
        if pressed {
            let ms = ((CFAbsoluteTimeGetCurrent() - startTime) * 1000.0 * 100).rounded() / 100
            return ActionOutput(
                ok: true,
                action: "click",
                blocked: false,
                reason: nil,
                matched_label: pressedLabel ?? labelHint,
                x: x,
                y: y,
                detail: "Performed native \(lastPressPath) at (\(Int(x)), \(Int(y)))",
                duration_ms: ms,
                delivery: "ax_press",
                pressed_label: pressedLabel ?? labelAtPoint(point, explicitPID: explicitPID)
            )
        }
    }

    guard let source = CGEventSource(stateID: .hidSystemState) else {
        let ms = ((CFAbsoluteTimeGetCurrent() - startTime) * 1000.0 * 100).rounded() / 100
        return ActionOutput(
            ok: false, action: "click", blocked: false,
            reason: "failed_to_create_event_source", matched_label: nil,
            x: x, y: y, detail: nil, duration_ms: ms
        )
    }

    // Read the label under the cursor before the click changes the UI (mis-hit verification).
    let labelUnderPoint = labelAtPoint(point, explicitPID: explicitPID)

    let move = CGEvent(mouseEventSource: source, mouseType: .mouseMoved, mouseCursorPosition: point, mouseButton: .left)
    move?.post(tap: .cghidEventTap)
    usleep(15_000)

    let downType: CGEventType = rightClick ? .rightMouseDown : .leftMouseDown
    let upType: CGEventType = rightClick ? .rightMouseUp : .leftMouseUp
    let button: CGMouseButton = rightClick ? .right : .left

    let clicks = doubleClick ? 2 : 1
    for clickNum in 1...clicks {
        let down = CGEvent(mouseEventSource: source, mouseType: downType, mouseCursorPosition: point, mouseButton: button)
        let up = CGEvent(mouseEventSource: source, mouseType: upType, mouseCursorPosition: point, mouseButton: button)
        down?.setIntegerValueField(.mouseEventClickState, value: Int64(clickNum))
        up?.setIntegerValueField(.mouseEventClickState, value: Int64(clickNum))
        down?.post(tap: .cghidEventTap)
        usleep(12_000)
        up?.post(tap: .cghidEventTap)
        if clickNum < clicks { usleep(30_000) }
    }

    let ms = ((CFAbsoluteTimeGetCurrent() - startTime) * 1000.0 * 100).rounded() / 100
    let delivery = (!doubleClick && !rightClick && preferAXPress) ? "cgevent_fallback" : "cgevent"
    return ActionOutput(
        ok: true,
        action: rightClick ? "right_click" : (doubleClick ? "double_click" : "click"),
        blocked: false,
        reason: nil,
        matched_label: labelHint,
        x: x,
        y: y,
        detail: "Posted CGEvent click at (\(Int(x)), \(Int(y)))",
        duration_ms: ms,
        delivery: delivery,
        pressed_label: labelUnderPoint
    )
}

private func performType(text: String, confirmed: Bool, focusPoint: CGPoint? = nil, explicitPID: Int32? = nil, replace: Bool = false) -> ActionOutput {
    let startTime = CFAbsoluteTimeGetCurrent()
    var focusedLabel: String? = nil

    if !confirmed {
        let lower = text.lowercased()
        let dangerousTyped = ["rm -rf", "sudo ", "mkfs", "dd if=", "shutdown", "drop table", "delete from"]
        if let hit = dangerousTyped.first(where: { lower.contains($0) }) {
            let ms = ((CFAbsoluteTimeGetCurrent() - startTime) * 1000.0 * 100).rounded() / 100
            return ActionOutput(
                ok: false, action: "type", blocked: true,
                reason: "destructive_text_requires_confirmation",
                matched_label: hit, x: nil, y: nil,
                detail: "Pass --confirmed to type potentially destructive command.",
                duration_ms: ms
            )
        }
    }

    guard AXIsProcessTrusted() else {
        return accessibilityDeniedAction(
            "type",
            startTime: startTime,
            x: focusPoint.map { Double($0.x) },
            y: focusPoint.map { Double($0.y) }
        )
    }

    guard let source = CGEventSource(stateID: .hidSystemState) else {
        let ms = ((CFAbsoluteTimeGetCurrent() - startTime) * 1000.0 * 100).rounded() / 100
        return ActionOutput(
            ok: false, action: "type", blocked: false,
            reason: "failed_to_create_event_source", matched_label: nil,
            x: nil, y: nil, detail: nil, duration_ms: ms
        )
    }

    if let focusPoint {
        let (focused, label) = focusElement(at: focusPoint, explicitPID: explicitPID)
        focusedLabel = label
        if !focused {
            // Some fields refuse AXFocused; a real click puts the caret there instead.
            let move = CGEvent(mouseEventSource: source, mouseType: .mouseMoved, mouseCursorPosition: focusPoint, mouseButton: .left)
            move?.post(tap: .cghidEventTap)
            usleep(10_000)
            let down = CGEvent(mouseEventSource: source, mouseType: .leftMouseDown, mouseCursorPosition: focusPoint, mouseButton: .left)
            let up = CGEvent(mouseEventSource: source, mouseType: .leftMouseUp, mouseCursorPosition: focusPoint, mouseButton: .left)
            down?.post(tap: .cghidEventTap)
            usleep(12_000)
            up?.post(tap: .cghidEventTap)
        }
        usleep(60_000)
        if replace {
            // Single-line fields (address bar, search) keep their old text when focused via AX;
            // select it so the new text replaces it, exactly like clicking into the field would.
            let selectDown = CGEvent(keyboardEventSource: source, virtualKey: 0, keyDown: true)
            let selectUp = CGEvent(keyboardEventSource: source, virtualKey: 0, keyDown: false)
            selectDown?.flags = .maskCommand
            selectUp?.flags = .maskCommand
            selectDown?.post(tap: .cghidEventTap)
            usleep(12_000)
            selectUp?.post(tap: .cghidEventTap)
            usleep(40_000)
        }
    }

    for scalar in text.unicodeScalars {
        if scalar == "\n" {
            let down = CGEvent(keyboardEventSource: source, virtualKey: 36, keyDown: true)
            let up = CGEvent(keyboardEventSource: source, virtualKey: 36, keyDown: false)
            down?.flags = []
            up?.flags = []
            down?.post(tap: .cghidEventTap)
            usleep(12_000)
            up?.post(tap: .cghidEventTap)
            usleep(8_000)
            continue
        }
        var utf16 = Array(String(scalar).utf16)
        let down = CGEvent(keyboardEventSource: source, virtualKey: 0, keyDown: true)
        let up = CGEvent(keyboardEventSource: source, virtualKey: 0, keyDown: false)
        down?.keyboardSetUnicodeString(stringLength: utf16.count, unicodeString: &utf16)
        up?.keyboardSetUnicodeString(stringLength: utf16.count, unicodeString: &utf16)
        // Explicitly clear modifiers and give each key a real press duration: without both, the
        // window server drops back-to-back unicode events (Safari/Notes/Finder receive nothing).
        down?.flags = []
        up?.flags = []
        down?.post(tap: .cghidEventTap)
        usleep(6_000)
        up?.post(tap: .cghidEventTap)
        usleep(6_000)
    }

    let ms = ((CFAbsoluteTimeGetCurrent() - startTime) * 1000.0 * 100).rounded() / 100
    return ActionOutput(
        ok: true, action: "type", blocked: false, reason: nil, matched_label: nil,
        x: focusPoint.map { Double($0.x) }, y: focusPoint.map { Double($0.y) },
        detail: "Typed \(text.count) characters", duration_ms: ms,
        delivery: focusPoint == nil ? "keystrokes" : "focus_then_keystrokes",
        pressed_label: focusedLabel
    )
}

private let keyCodeMap: [String: CGKeyCode] = [
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9,
    "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19,
    "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26, "-": 27, "8": 28,
    "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35, "return": 36,
    "enter": 36, "l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43,
    "/": 44, "n": 45, "m": 46, ".": 47, "tab": 48, "space": 49, "`": 50,
    "backspace": 51, "delete": 51, "esc": 53, "escape": 53,
    "left": 123, "right": 124, "down": 125, "up": 126,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97,
    "f7": 98, "f8": 100, "f9": 101, "f10": 109, "f11": 103, "f12": 111
]

private func performHotkey(combo: String, confirmed: Bool) -> ActionOutput {
    let startTime = CFAbsoluteTimeGetCurrent()
    let normalized = combo.lowercased().replacingOccurrences(of: " ", with: "")

    if !confirmed && destructiveHotkeys.contains(normalized) {
        let ms = ((CFAbsoluteTimeGetCurrent() - startTime) * 1000.0 * 100).rounded() / 100
        return ActionOutput(
            ok: false, action: "hotkey", blocked: true,
            reason: "destructive_hotkey_requires_confirmation",
            matched_label: normalized, x: nil, y: nil,
            detail: "Pass --confirmed to send destructive hotkey \(normalized).",
            duration_ms: ms
        )
    }

    guard AXIsProcessTrusted() else {
        return accessibilityDeniedAction("hotkey", startTime: startTime)
    }

    let parts = normalized.split(separator: "+").map(String.init)
    var flags: CGEventFlags = []
    var keyName: String? = nil

    for part in parts {
        switch part {
        case "cmd", "command", "meta", "super":
            flags.insert(.maskCommand)
        case "shift":
            flags.insert(.maskShift)
        case "alt", "opt", "option":
            flags.insert(.maskAlternate)
        case "ctrl", "control":
            flags.insert(.maskControl)
        default:
            keyName = part
        }
    }

    guard let key = keyName, let keyCode = keyCodeMap[key],
          let source = CGEventSource(stateID: .hidSystemState) else {
        let ms = ((CFAbsoluteTimeGetCurrent() - startTime) * 1000.0 * 100).rounded() / 100
        return ActionOutput(
            ok: false, action: "hotkey", blocked: false,
            reason: "unknown_key_\(combo)", matched_label: nil,
            x: nil, y: nil, detail: nil, duration_ms: ms
        )
    }

    let down = CGEvent(keyboardEventSource: source, virtualKey: keyCode, keyDown: true)
    let up = CGEvent(keyboardEventSource: source, virtualKey: keyCode, keyDown: false)
    down?.flags = flags
    up?.flags = flags
    down?.post(tap: .cghidEventTap)
    usleep(12_000)
    up?.post(tap: .cghidEventTap)

    let ms = ((CFAbsoluteTimeGetCurrent() - startTime) * 1000.0 * 100).rounded() / 100
    return ActionOutput(
        ok: true, action: "hotkey", blocked: false, reason: nil, matched_label: nil,
        x: nil, y: nil, detail: "Sent hotkey \(normalized)", duration_ms: ms
    )
}

private func performScroll(x: Double, y: Double, dy: Int32, dx: Int32) -> ActionOutput {
    let startTime = CFAbsoluteTimeGetCurrent()
    guard AXIsProcessTrusted() else {
        return accessibilityDeniedAction("scroll", startTime: startTime, x: x, y: y)
    }
    guard let source = CGEventSource(stateID: .hidSystemState) else {
        let ms = ((CFAbsoluteTimeGetCurrent() - startTime) * 1000.0 * 100).rounded() / 100
        return ActionOutput(
            ok: false, action: "scroll", blocked: false,
            reason: "failed_to_create_event_source", matched_label: nil,
            x: x, y: y, detail: nil, duration_ms: ms
        )
    }

    let move = CGEvent(mouseEventSource: source, mouseType: .mouseMoved, mouseCursorPosition: CGPoint(x: x, y: y), mouseButton: .left)
    move?.post(tap: .cghidEventTap)
    usleep(10_000)

    let scroll = CGEvent(scrollWheelEvent2Source: source, units: .line, wheelCount: 2, wheel1: dy, wheel2: dx, wheel3: 0)
    scroll?.post(tap: .cghidEventTap)

    let ms = ((CFAbsoluteTimeGetCurrent() - startTime) * 1000.0 * 100).rounded() / 100
    return ActionOutput(
        ok: true, action: "scroll", blocked: false, reason: nil, matched_label: nil,
        x: x, y: y, detail: "Scrolled dy=\(dy) dx=\(dx)", duration_ms: ms
    )
}

// MARK: - Browser Web Content (AXWebArea) Capture & Actions
//
// Browser mode reads and acts on page content through the browser's own accessibility
// tree instead of JavaScript, because Chrome and Safari ship with "Allow JavaScript from
// Apple Events" turned off. Every element carries a child-index `path` from the
// AXWebArea root so a later `web-act` process can re-resolve the same node without
// coordinates, and re-search by role + label when the DOM shifted in between.

struct WebAreaInfo: Codable {
    let title: String
    let url: String
    let x: Int
    let y: Int
    let w: Int
    let h: Int
}

struct WebElementNode: Codable {
    let id: Int
    let path: String
    let role: String
    let subrole: String
    let title: String
    let value: String?
    let placeholder: String?
    let url: String?
    let dom_id: String?
    let x: Int
    let y: Int
    let w: Int
    let h: Int
    let enabled: Bool
    let focused: Bool
    let secure: Bool
    let visible: Bool
}

struct WebTextBlock: Codable {
    let text: String
    let role: String
    let x: Int
    let y: Int
    let w: Int
    let h: Int
}

struct WebDumpOutput: Codable {
    let ok: Bool
    let trusted: Bool
    let capture_ms: Double
    let nodes_visited: Int
    let truncated: Bool
    let app: AppInfo?
    let window: WindowInfo?
    let web_area: WebAreaInfo?
    let elements: [WebElementNode]
    let text_blocks: [WebTextBlock]
    let text: String
    let error: String?
}

struct WebActOutput: Codable {
    let ok: Bool
    let action: String
    let blocked: Bool
    let reason: String?
    let matched_label: String?
    let matched_role: String?
    let resolved_by: String?
    let x: Double?
    let y: Double?
    let w: Double?
    let h: Double?
    let value_after: String?
    let delivery: String?
    let detail: String?
    let duration_ms: Double
}

private let webBatchAttributes: [CFString] = [
    kAXRoleAttribute as CFString,
    kAXSubroleAttribute as CFString,
    kAXTitleAttribute as CFString,
    kAXDescriptionAttribute as CFString,
    kAXValueAttribute as CFString,
    kAXPositionAttribute as CFString,
    kAXSizeAttribute as CFString,
    kAXEnabledAttribute as CFString,
    kAXChildrenAttribute as CFString,
    "AXDOMIdentifier" as CFString,
    kAXHelpAttribute as CFString,
    "AXPlaceholderValue" as CFString,
    "AXURL" as CFString,
    kAXFocusedAttribute as CFString
]

private enum WebAttr {
    static let role = 0, subrole = 1, title = 2, desc = 3, value = 4, position = 5, size = 6
    static let enabled = 7, children = 8, domId = 9, help = 10, placeholder = 11, url = 12, focused = 13
}

private let webInteractiveRoles: Set<String> = [
    "AXButton", "AXLink", "AXTextField", "AXTextArea", "AXSearchField", "AXSecureTextField",
    "AXCheckBox", "AXRadioButton", "AXPopUpButton", "AXMenuButton", "AXComboBox",
    "AXTab", "AXMenuItem", "AXSlider", "AXDisclosureTriangle", "AXIncrementor"
]

private let webTextRoles: Set<String> = ["AXStaticText", "AXHeading"]

private let webFillableRoles: Set<String> = ["AXTextField", "AXTextArea", "AXSearchField", "AXComboBox"]

/// Label keywords that mark a credential or payment field even when the page forgot
/// `type=password`. Bib never types into these, confirmed or not.
private let sensitiveFieldKeywords: [String] = [
    "password", "passwort", "kennwort", "passcode", "pin", "cvv", "cvc", "csc",
    "security code", "card number", "credit card", "kartennummer", "iban",
    "one-time code", "verification code", "2fa", "otp"
]

private func isSensitiveFieldLabel(_ label: String) -> Bool {
    let lower = label.lowercased()
    for keyword in sensitiveFieldKeywords {
        let pattern = "(^|[^a-z0-9])" + NSRegularExpression.escapedPattern(for: keyword) + "($|[^a-z0-9])"
        if lower.range(of: pattern, options: .regularExpression) != nil {
            return true
        }
    }
    return false
}

private func copyWebBatch(_ element: AXUIElement) -> [AnyObject?]? {
    var valuesRef: CFArray?
    let err = AXUIElementCopyMultipleAttributeValues(
        element,
        webBatchAttributes as CFArray,
        AXCopyMultipleAttributeOptions(rawValue: 0),
        &valuesRef
    )
    guard err == .success, let cfArr = valuesRef else { return nil }
    var out: [AnyObject?] = []
    out.reserveCapacity(webBatchAttributes.count)
    for idx in 0..<webBatchAttributes.count {
        let item = cfArrayItem(cfArr, at: idx)
        // Missing attributes come back as AXValue error wrappers; normalise them to nil.
        if let item, CFGetTypeID(item) == AXValueGetTypeID(), AXValueGetType(item as! AXValue) == .axError {
            out.append(nil)
        } else {
            out.append(item)
        }
    }
    return out
}

private func extractURLString(_ obj: AnyObject?) -> String? {
    guard let obj else { return nil }
    if let url = obj as? URL { return url.absoluteString }
    if let url = obj as? NSURL { return url.absoluteString }
    return extractString(obj)
}

private func isSecureNode(role: String, subrole: String) -> Bool {
    role == "AXSecureTextField" || subrole == "AXSecureTextField"
}

private func rectsIntersect(_ a: CGRect, _ b: CGRect) -> Bool {
    a.intersects(b) && !a.intersection(b).isEmpty
}

private struct BrowserWindowContext {
    let runningApp: NSRunningApplication
    let appElement: AXUIElement
    let window: AXUIElement?
    let webArea: AXUIElement?
    let windowInfo: WindowInfo?
}

/// Where to look for the page Bib should act on.
private struct BrowserTargetHint {
    var pid: Int32? = nil
    /// Every running instance with this bundle id is searched (Chrome may run several profiles).
    var bundleID: String? = nil
    /// The active tab URL reported by AppleScript; the window showing it wins.
    var preferURL: String? = nil
    /// The active tab title reported by AppleScript, used when the URL is unavailable.
    var preferTitle: String? = nil
}

private func normalizedPageURL(_ raw: String) -> String {
    var url = raw.lowercased()
    if let hash = url.firstIndex(of: "#") { url = String(url[..<hash]) }
    while url.hasSuffix("/") { url.removeLast() }
    return url
}

private func webAreaURL(_ webArea: AXUIElement) -> String? {
    extractURLString(copySingleAttribute(webArea, "AXURL" as CFString))
}

/// `attempts` > 1 waits for Chromium to build its page tree; window-chrome commands (raise, address
/// bar, tabs, toolbar buttons) pass 1 because they work even on pages without an AXWebArea.
private func resolveBrowserWindow(_ hint: BrowserTargetHint, attempts: Int = 4) -> BrowserWindowContext? {
    var apps: [NSRunningApplication] = []
    if let pid = hint.pid, let app = NSRunningApplication(processIdentifier: pid) {
        apps = [app]
    } else if let bundleID = hint.bundleID {
        let frontPID = NSWorkspace.shared.frontmostApplication?.processIdentifier
        apps = NSRunningApplication.runningApplications(withBundleIdentifier: bundleID)
            .sorted { lhs, _ in lhs.processIdentifier == frontPID }
    } else if let front = NSWorkspace.shared.frontmostApplication {
        apps = [front]
    }
    guard !apps.isEmpty else { return nil }

    let wantedURL = hint.preferURL.map(normalizedPageURL)
    let wantedTitle = hint.preferTitle?.lowercased()
    var best: (score: Int, app: NSRunningApplication, appElement: AXUIElement, window: AXUIElement, webArea: AXUIElement)? = nil
    var fallbackWindow: (NSRunningApplication, AXUIElement, AXUIElement)? = nil

    for attempt in 0..<max(1, attempts) where best == nil {
        if attempt > 0 { usleep(120_000) }
        for runningApp in apps {
            let appElement = AXUIElementCreateApplication(runningApp.processIdentifier)
            // Chromium only builds its web accessibility tree once an assistive client asks for it.
            AXUIElementSetAttributeValue(appElement, "AXEnhancedUserInterface" as CFString, kCFBooleanTrue)
            AXUIElementSetAttributeValue(appElement, "AXManualAccessibility" as CFString, kCFBooleanTrue)

            // Candidate order: focused, main, then every window. Permission prompts and other
            // dialogs can hold focus, so only windows that actually host a web page count.
            var candidates: [AXUIElement] = []
            for attr in [kAXFocusedWindowAttribute, kAXMainWindowAttribute] {
                if let obj = copySingleAttribute(appElement, attr as CFString),
                   CFGetTypeID(obj) == AXUIElementGetTypeID() {
                    candidates.append(obj as! AXUIElement)
                }
            }
            if let windowsObj = copySingleAttribute(appElement, kAXWindowsAttribute as CFString) {
                candidates.append(contentsOf: extractElements(windowsObj))
            }
            if fallbackWindow == nil {
                // Prefer a real browser window over sheets and permission dialogs.
                let standard = candidates.first { extractString(copySingleAttribute($0, kAXSubroleAttribute as CFString)) == "AXStandardWindow" }
                if let window = standard ?? candidates.first {
                    fallbackWindow = (runningApp, appElement, window)
                }
            }
            var seenWindows: Set<AXElementKey> = []
            for (order, candidate) in candidates.enumerated() where seenWindows.insert(AXElementKey(element: candidate)).inserted {
                guard let area = findPrimaryWebArea(in: candidate) else { continue }
                var score = 1
                if let wantedURL, let url = webAreaURL(area) {
                    let have = normalizedPageURL(url)
                    if have == wantedURL { score = 100 } else if have.hasPrefix(wantedURL) || wantedURL.hasPrefix(have) { score = 60 }
                }
                if score < 60, let wantedTitle,
                   let title = extractString(copySingleAttribute(candidate, kAXTitleAttribute as CFString))?.lowercased(),
                   title.hasPrefix(wantedTitle) {
                    score = 40
                }
                score -= order
                if best == nil || score > best!.score {
                    best = (score, runningApp, appElement, candidate, area)
                }
                // Without hints the first page-hosting window (focused first) is the answer.
                if wantedURL == nil && wantedTitle == nil { break }
            }
            if best != nil && wantedURL == nil && wantedTitle == nil { break }
        }
    }

    let runningApp = best?.app ?? fallbackWindow?.0 ?? apps[0]
    let appElement = best?.appElement ?? fallbackWindow?.1 ?? AXUIElementCreateApplication(apps[0].processIdentifier)
    let window = best?.window ?? fallbackWindow?.2
    var windowInfo: WindowInfo? = nil
    if let window, let batch = copyBatch(window) {
        let pos = extractPoint(batch[5]) ?? .zero
        let size = extractSize(batch[6]) ?? .zero
        windowInfo = WindowInfo(
            title: cleanLabel(extractString(batch[2]) ?? (runningApp.localizedName ?? ""), maxLen: 100),
            x: Int(pos.x.rounded()),
            y: Int(pos.y.rounded()),
            w: Int(size.width.rounded()),
            h: Int(size.height.rounded())
        )
    }
    return BrowserWindowContext(
        runningApp: runningApp, appElement: appElement, window: window, webArea: best?.webArea, windowInfo: windowInfo
    )
}

/// Finds the largest top-level AXWebArea under the window with a bounded batched BFS.
/// Nested AXWebAreas (iframes) are skipped because their parent area already covers them.
private func findPrimaryWebArea(in window: AXUIElement, nodeBudget: Int = 900) -> AXUIElement? {
    var queue: [AXUIElement] = [window]
    var visited: Set<AXElementKey> = [AXElementKey(element: window)]
    var head = 0
    var best: AXUIElement? = nil
    var bestArea: CGFloat = 0
    while head < queue.count && head < nodeBudget {
        let current = queue[head]
        head += 1
        guard let values = copyBatch(current) else { continue }
        let role = extractString(values[0]) ?? ""
        if role == "AXWebArea" {
            let size = extractSize(values[6]) ?? .zero
            let area = size.width * size.height
            if area > bestArea {
                bestArea = area
                best = current
            }
            continue
        }
        for child in extractElements(values[8]) {
            if visited.insert(AXElementKey(element: child)).inserted {
                queue.append(child)
            }
        }
    }
    return best
}

private struct WebNodeRecord {
    let element: AXUIElement
    let path: String
    let parentIndex: Int?
}

private func webElementLabel(values: [AnyObject?], role: String) -> String {
    let title = extractString(values[WebAttr.title])
    let desc = extractString(values[WebAttr.desc])
    let help = extractString(values[WebAttr.help])
    let placeholder = extractString(values[WebAttr.placeholder])
    if isSecureNode(role: role, subrole: extractString(values[WebAttr.subrole]) ?? "") {
        return cleanLabel(title ?? desc ?? placeholder ?? "Password", maxLen: 120)
    }
    let raw = title ?? desc ?? placeholder ?? help ?? ""
    return cleanLabel(raw, maxLen: 120)
}

private func webDump(
    hint: BrowserTargetHint,
    maxNodes: Int,
    maxElements: Int,
    maxTextChars: Int,
    includeOffscreen: Bool,
    deadlineMs: Double
) -> WebDumpOutput {
    let startTime = CFAbsoluteTimeGetCurrent()
    func elapsedMs() -> Double { ((CFAbsoluteTimeGetCurrent() - startTime) * 1000.0 * 100).rounded() / 100 }
    func failure(_ message: String, trusted: Bool = true, app: AppInfo? = nil, window: WindowInfo? = nil) -> WebDumpOutput {
        WebDumpOutput(
            ok: false, trusted: trusted, capture_ms: elapsedMs(), nodes_visited: 0, truncated: false,
            app: app, window: window, web_area: nil, elements: [], text_blocks: [], text: "", error: message
        )
    }

    guard AXIsProcessTrusted() else {
        return failure("Accessibility permission not granted (AXIsProcessTrusted() == false).", trusted: false)
    }
    guard let context = resolveBrowserWindow(hint) else {
        return failure("No frontmost application found.")
    }
    let appInfo = AppInfo(
        name: context.runningApp.localizedName ?? "Unknown",
        bundle_id: context.runningApp.bundleIdentifier ?? "",
        pid: context.runningApp.processIdentifier
    )
    guard context.window != nil else {
        return failure("Browser has no open window.", app: appInfo)
    }
    guard let webArea = context.webArea, let areaValues = copyWebBatch(webArea) else {
        return failure("No web page content (AXWebArea) found in the front window.", app: appInfo, window: context.windowInfo)
    }

    let areaPos = extractPoint(areaValues[WebAttr.position]) ?? .zero
    let areaSize = extractSize(areaValues[WebAttr.size]) ?? .zero
    var viewport = CGRect(origin: areaPos, size: areaSize)
    if let win = context.windowInfo {
        let windowRect = CGRect(x: win.x, y: win.y, width: win.w, height: win.h)
        let clipped = viewport.intersection(windowRect)
        if !clipped.isNull && !clipped.isEmpty { viewport = clipped }
    }
    let webAreaInfo = WebAreaInfo(
        title: cleanLabel(
            extractString(areaValues[WebAttr.title]) ?? extractString(areaValues[WebAttr.desc]) ?? context.windowInfo?.title ?? "",
            maxLen: 200
        ),
        url: extractURLString(areaValues[WebAttr.url]) ?? "",
        x: Int(viewport.origin.x.rounded()),
        y: Int(viewport.origin.y.rounded()),
        w: Int(viewport.width.rounded()),
        h: Int(viewport.height.rounded())
    )

    var records: [WebNodeRecord] = [WebNodeRecord(element: webArea, path: "", parentIndex: nil)]
    var visitedSet: Set<AXElementKey> = [AXElementKey(element: webArea)]
    var interactiveIndexByRecord: [Int: Int] = [:]
    var childTextByElement: [Int: [String]] = [:]
    var collected: [WebElementNode] = []
    var textBlocks: [WebTextBlock] = []
    var head = 0
    var truncated = false

    while head < records.count {
        if head >= maxNodes || ((CFAbsoluteTimeGetCurrent() - startTime) * 1000.0) > deadlineMs {
            truncated = true
            break
        }
        let recordIndex = head
        let record = records[head]
        head += 1
        guard let values = copyWebBatch(record.element) else { continue }

        let role = extractString(values[WebAttr.role]) ?? ""
        let subrole = extractString(values[WebAttr.subrole]) ?? ""
        let pos = extractPoint(values[WebAttr.position])
        let size = extractSize(values[WebAttr.size])
        var frame: CGRect? = nil
        if let pos, let size, size.width >= 1, size.height >= 1 {
            frame = CGRect(origin: pos, size: size)
        }
        let isVisible = frame.map { rectsIntersect($0, viewport) } ?? false

        // Prune subtrees that are entirely outside the viewport unless the caller wants the whole page.
        let prune = !includeOffscreen && recordIndex != 0 && frame != nil && !isVisible
        if !prune && role != "AXWebArea" || recordIndex == 0 {
            let children = extractElements(values[WebAttr.children])
            for (childIndex, child) in children.enumerated() {
                if records.count >= maxNodes * 2 { truncated = true; break }
                if visitedSet.insert(AXElementKey(element: child)).inserted {
                    let childPath = record.path.isEmpty ? "\(childIndex)" : "\(record.path).\(childIndex)"
                    records.append(WebNodeRecord(element: child, path: childPath, parentIndex: recordIndex))
                }
            }
        }
        if recordIndex == 0 || prune { continue }

        if webTextRoles.contains(role) {
            let rawText = extractString(values[WebAttr.value]) ?? extractString(values[WebAttr.title]) ?? extractString(values[WebAttr.desc])
            if let rawText, let frame, (includeOffscreen || isVisible) {
                let text = cleanLabel(rawText, maxLen: 600)
                if !text.isEmpty {
                    textBlocks.append(
                        WebTextBlock(
                            text: text, role: role,
                            x: Int(frame.origin.x.rounded()), y: Int(frame.origin.y.rounded()),
                            w: Int(frame.width.rounded()), h: Int(frame.height.rounded())
                        )
                    )
                    // Attribute the text to the nearest interactive ancestor (link/button text lives in children).
                    var ancestor = record.parentIndex
                    var hops = 0
                    while let idx = ancestor, hops < 6 {
                        if let elementIdx = interactiveIndexByRecord[idx] {
                            childTextByElement[elementIdx, default: []].append(text)
                            break
                        }
                        ancestor = records[idx].parentIndex
                        hops += 1
                    }
                }
            }
            continue
        }

        guard webInteractiveRoles.contains(role), collected.count < maxElements, let frame else { continue }
        let enabled = extractBool(values[WebAttr.enabled], defaultValue: true)
        let secure = isSecureNode(role: role, subrole: subrole)
        let label = webElementLabel(values: values, role: role)
        let rawValue = secure ? nil : extractString(values[WebAttr.value])
        let placeholder = extractString(values[WebAttr.placeholder]).map { cleanLabel($0, maxLen: 80) }
        let domId = extractString(values[WebAttr.domId]).map { cleanLabel($0, maxLen: 80) }
        interactiveIndexByRecord[recordIndex] = collected.count
        collected.append(
            WebElementNode(
                id: collected.count + 1,
                path: record.path,
                role: role,
                subrole: subrole,
                title: label,
                value: rawValue.map { cleanLabel($0, maxLen: 200) },
                placeholder: placeholder,
                url: role == "AXLink" ? extractURLString(values[WebAttr.url]) : nil,
                dom_id: domId,
                x: Int(frame.origin.x.rounded()),
                y: Int(frame.origin.y.rounded()),
                w: Int(frame.width.rounded()),
                h: Int(frame.height.rounded()),
                enabled: enabled,
                focused: extractBool(values[WebAttr.focused], defaultValue: false),
                secure: secure,
                visible: isVisible
            )
        )
    }

    // Fill empty link/button labels from their descendant text so "Sign in" links stay addressable.
    let labelled: [WebElementNode] = collected.enumerated().map { index, node in
        guard node.title.isEmpty, let parts = childTextByElement[index], !parts.isEmpty else { return node }
        return WebElementNode(
            id: node.id, path: node.path, role: node.role, subrole: node.subrole,
            title: cleanLabel(parts.joined(separator: " "), maxLen: 120),
            value: node.value, placeholder: node.placeholder, url: node.url, dom_id: node.dom_id,
            x: node.x, y: node.y, w: node.w, h: node.h, enabled: node.enabled,
            focused: node.focused, secure: node.secure, visible: node.visible
        )
    }

    // Reading order: top-to-bottom rows, then left-to-right inside a row.
    let ordered = textBlocks.sorted { lhs, rhs in
        let rowL = lhs.y / 6, rowR = rhs.y / 6
        return rowL == rowR ? lhs.x < rhs.x : rowL < rowR
    }
    var joined = ""
    var lastRowBottom = Int.min
    var seenTextRows: [String: [Int]] = [:]
    for block in ordered {
        // Chromium exposes both a heading and its inner static text a few px apart; drop near repeats.
        if let rows = seenTextRows[block.text], rows.contains(where: { abs($0 - block.y) <= 12 }) { continue }
        seenTextRows[block.text, default: []].append(block.y)
        if joined.count >= maxTextChars { truncated = true; break }
        if !joined.isEmpty {
            joined += block.y >= lastRowBottom - 2 ? "\n" : " "
        }
        joined += block.text
        lastRowBottom = max(lastRowBottom, block.y + block.h)
    }
    if joined.count > maxTextChars {
        joined = String(joined.prefix(maxTextChars))
    }

    return WebDumpOutput(
        ok: true,
        trusted: true,
        capture_ms: elapsedMs(),
        nodes_visited: head,
        truncated: truncated,
        app: appInfo,
        window: context.windowInfo,
        web_area: webAreaInfo,
        elements: labelled,
        text_blocks: Array(ordered.prefix(400)),
        text: joined,
        error: nil
    )
}

/// Computes a readable label for one element, including descendant text for links and buttons.
private func resolvedWebLabel(_ element: AXUIElement) -> (role: String, subrole: String, label: String) {
    guard let values = copyWebBatch(element) else { return ("", "", "") }
    let role = extractString(values[WebAttr.role]) ?? ""
    let subrole = extractString(values[WebAttr.subrole]) ?? ""
    let label = webElementLabel(values: values, role: role)
    if !label.isEmpty { return (role, subrole, label) }

    var parts: [String] = []
    var queue = extractElements(values[WebAttr.children])
    var head = 0
    while head < queue.count && head < 40 {
        let child = queue[head]
        head += 1
        guard let childValues = copyWebBatch(child) else { continue }
        let childRole = extractString(childValues[WebAttr.role]) ?? ""
        if webTextRoles.contains(childRole),
           let text = extractString(childValues[WebAttr.value]) ?? extractString(childValues[WebAttr.title]) {
            parts.append(text)
        }
        queue.append(contentsOf: extractElements(childValues[WebAttr.children]))
    }
    return (role, subrole, cleanLabel(parts.joined(separator: " "), maxLen: 120))
}

private func normalizedLabel(_ text: String) -> String {
    text.lowercased()
        .replacingOccurrences(of: "[^\\p{L}\\p{N}]+", with: " ", options: .regularExpression)
        .trimmingCharacters(in: .whitespaces)
}

private func labelMatchScore(candidate: String, expected: String) -> Int {
    let lhs = normalizedLabel(candidate)
    let rhs = normalizedLabel(expected)
    guard !lhs.isEmpty, !rhs.isEmpty else { return 0 }
    if lhs == rhs { return 3 }
    if lhs.hasPrefix(rhs) || rhs.hasPrefix(lhs) { return 2 }
    if lhs.contains(rhs) { return 1 }
    return 0
}

private func elementAtPath(_ webArea: AXUIElement, path: String) -> AXUIElement? {
    if path.isEmpty { return webArea }
    var current = webArea
    for component in path.split(separator: ".") {
        guard let index = Int(component),
              let childrenObj = copySingleAttribute(current, kAXChildrenAttribute as CFString) else { return nil }
        let children = extractElements(childrenObj)
        guard index >= 0, index < children.count else { return nil }
        current = children[index]
    }
    return current
}

private func searchWebElement(
    in webArea: AXUIElement,
    expectedRole: String?,
    expectedLabel: String,
    nodeBudget: Int
) -> AXUIElement? {
    var queue: [AXUIElement] = [webArea]
    var visited: Set<AXElementKey> = [AXElementKey(element: webArea)]
    var head = 0
    var best: AXUIElement? = nil
    var bestScore = 0
    while head < queue.count && head < nodeBudget {
        let current = queue[head]
        head += 1
        guard let values = copyWebBatch(current) else { continue }
        let role = extractString(values[WebAttr.role]) ?? ""
        if webInteractiveRoles.contains(role) && (expectedRole == nil || expectedRole == role) {
            let label = resolvedWebLabel(current).label
            let score = labelMatchScore(candidate: label, expected: expectedLabel)
            if score > bestScore {
                bestScore = score
                best = current
                if score == 3 { break }
            }
        }
        for child in extractElements(values[WebAttr.children]) {
            if visited.insert(AXElementKey(element: child)).inserted {
                queue.append(child)
            }
        }
    }
    return best
}

private func elementFrame(_ element: AXUIElement) -> CGRect? {
    guard let values = copyWebBatch(element),
          let pos = extractPoint(values[WebAttr.position]),
          let size = extractSize(values[WebAttr.size]) else { return nil }
    return CGRect(origin: pos, size: size)
}

private func performWebAct(
    hint: BrowserTargetHint,
    path: String?,
    action: String,
    value: String?,
    expectedRole: String?,
    expectedLabel: String?,
    confirmed: Bool
) -> WebActOutput {
    let startTime = CFAbsoluteTimeGetCurrent()
    func output(
        ok: Bool, blocked: Bool = false, reason: String? = nil, label: String? = nil, role: String? = nil,
        resolvedBy: String? = nil, frame: CGRect? = nil, valueAfter: String? = nil, delivery: String? = nil,
        detail: String? = nil
    ) -> WebActOutput {
        WebActOutput(
            ok: ok, action: action, blocked: blocked, reason: reason, matched_label: label, matched_role: role,
            resolved_by: resolvedBy,
            x: frame.map { Double($0.origin.x) }, y: frame.map { Double($0.origin.y) },
            w: frame.map { Double($0.width) }, h: frame.map { Double($0.height) },
            value_after: valueAfter, delivery: delivery, detail: detail,
            duration_ms: ((CFAbsoluteTimeGetCurrent() - startTime) * 1000.0 * 100).rounded() / 100
        )
    }

    guard AXIsProcessTrusted() else { return output(ok: false, reason: "accessibility_not_trusted") }
    guard let context = resolveBrowserWindow(hint), context.window != nil else {
        return output(ok: false, reason: "no_browser_window")
    }
    guard let webArea = context.webArea else {
        return output(ok: false, reason: "no_web_area")
    }

    var target: AXUIElement? = nil
    var resolvedBy = "path"
    if let path, let candidate = elementAtPath(webArea, path: path) {
        let info = resolvedWebLabel(candidate)
        let roleOK = expectedRole == nil || expectedRole == info.role
        let labelOK = expectedLabel == nil || labelMatchScore(candidate: info.label, expected: expectedLabel!) > 0
        if roleOK && labelOK { target = candidate }
    }
    if target == nil, let expectedLabel, !expectedLabel.isEmpty {
        target = searchWebElement(in: webArea, expectedRole: expectedRole, expectedLabel: expectedLabel, nodeBudget: 4000)
        resolvedBy = "label_search"
    }
    guard let element = target else {
        return output(ok: false, reason: "element_not_found", detail: "No web element matched path/label.")
    }

    let info = resolvedWebLabel(element)
    if action == "set-value" || action == "focus" {
        if isSecureNode(role: info.role, subrole: info.subrole) || isSensitiveFieldLabel(info.label) {
            return output(
                ok: false, blocked: true, reason: "sensitive_field_never_typed", label: info.label, role: info.role,
                resolvedBy: resolvedBy, detail: "BIP never types passwords, codes or card numbers."
            )
        }
    }
    if action == "press", !confirmed, let matched = findDestructiveMatch(in: info.label) {
        return output(
            ok: false, blocked: true, reason: "destructive_action_requires_confirmation",
            label: "\(matched) (ax: \(info.label))", role: info.role, resolvedBy: resolvedBy,
            detail: "Pass --confirmed to execute destructive web action."
        )
    }

    // Bring offscreen elements into view first so CGEvent fallbacks and pointing land on them.
    AXUIElementPerformAction(element, "AXScrollToVisible" as CFString)
    let frame = elementFrame(element)

    switch action {
    case "locate":
        return output(ok: true, label: info.label, role: info.role, resolvedBy: resolvedBy, frame: frame, delivery: "ax_locate")

    case "press":
        let actions = copyActionNames(element)
        if actions.contains(kAXPressAction as String),
           AXUIElementPerformAction(element, kAXPressAction as CFString) == .success {
            return output(ok: true, label: info.label, role: info.role, resolvedBy: resolvedBy, frame: frame, delivery: "ax_press")
        }
        guard let frame else {
            return output(ok: false, reason: "press_failed_no_frame", label: info.label, role: info.role, resolvedBy: resolvedBy)
        }
        let center = CGPoint(x: frame.midX, y: frame.midY)
        let click = performClick(
            x: Double(center.x), y: Double(center.y), doubleClick: false, rightClick: false,
            confirmed: true, labelHint: info.label, explicitPID: context.runningApp.processIdentifier, preferAXPress: false
        )
        return output(
            ok: click.ok, reason: click.reason, label: info.label, role: info.role, resolvedBy: resolvedBy,
            frame: frame, delivery: click.delivery ?? "cgevent"
        )

    case "focus":
        let err = AXUIElementSetAttributeValue(element, kAXFocusedAttribute as CFString, kCFBooleanTrue)
        return output(
            ok: err == .success, reason: err == .success ? nil : "focus_failed_\(err.rawValue)",
            label: info.label, role: info.role, resolvedBy: resolvedBy, frame: frame, delivery: "ax_focus"
        )

    case "set-value":
        guard let value else { return output(ok: false, reason: "missing_value") }
        guard webFillableRoles.contains(info.role) else {
            return output(ok: false, reason: "not_a_text_field", label: info.label, role: info.role, resolvedBy: resolvedBy)
        }
        AXUIElementSetAttributeValue(element, kAXFocusedAttribute as CFString, kCFBooleanTrue)
        let setErr = AXUIElementSetAttributeValue(element, kAXValueAttribute as CFString, value as CFString)
        usleep(40_000)
        var after = extractString(copySingleAttribute(element, kAXValueAttribute as CFString))
        var delivery = "ax_set_value"
        if setErr != .success || after != value {
            // Fallback for pages that ignore AXValue writes: select the field's text and type it.
            // Keystrokes reach whatever is frontmost, so only type into this browser's focused field.
            let fieldFocused = extractBool(copySingleAttribute(element, kAXFocusedAttribute as CFString), defaultValue: false)
            guard currentFrontmostPID() == context.runningApp.processIdentifier, fieldFocused else {
                return output(
                    ok: false, reason: "value_not_applied_browser_not_front", label: info.label, role: info.role,
                    resolvedBy: resolvedBy, frame: frame, valueAfter: after, delivery: "ax_set_value"
                )
            }
            _ = performHotkey(combo: "cmd+a", confirmed: true)
            usleep(30_000)
            _ = performType(text: value, confirmed: true)
            usleep(60_000)
            after = extractString(copySingleAttribute(element, kAXValueAttribute as CFString))
            delivery = "keyboard_fallback"
        }
        let ok = after == value
        return output(
            ok: ok, reason: ok ? nil : "value_not_applied", label: info.label, role: info.role, resolvedBy: resolvedBy,
            frame: frame, valueAfter: after, delivery: delivery
        )

    default:
        return output(ok: false, reason: "unknown_web_action")
    }
}

// MARK: - Browser Instances, Raising and Tabs (pid-targeted, no AppleScript)
//
// Several processes can share one browser bundle id (for example headless automation
// Chromes next to the person's own Chrome). AppleScript and LaunchServices then pick an
// arbitrary instance, so browser mode resolves the visible instance itself and drives it by pid.

struct BrowserInstance: Codable {
    let pid: Int32
    let name: String
    let bundle_id: String
    let frontmost: Bool
    let hidden: Bool
    let windows: Int
}

struct BrowserPickOutput: Codable {
    let ok: Bool
    let instances: [BrowserInstance]
    let picked: BrowserInstance?
    let error: String?
}

struct AppFrontOutput: Codable {
    let ok: Bool
    let pid: Int32
    let frontmost: Bool
    let raised_window: String?
    let duration_ms: Double
    let error: String?
}

struct BrowserTabNode: Codable {
    let index: Int
    let title: String
    let selected: Bool
    let x: Int
    let y: Int
    let w: Int
    let h: Int
}

struct BrowserTabsOutput: Codable {
    let ok: Bool
    let pid: Int32?
    let tabs: [BrowserTabNode]
    let selected_index: Int?
    let pressed: Bool
    let error: String?
}

private func standardWindowCount(_ appElement: AXUIElement) -> Int {
    guard let windowsObj = copySingleAttribute(appElement, kAXWindowsAttribute as CFString) else { return 0 }
    var count = 0
    for window in extractElements(windowsObj) {
        let subrole = extractString(copySingleAttribute(window, kAXSubroleAttribute as CFString)) ?? ""
        if subrole == "AXStandardWindow" { count += 1 }
    }
    return count
}

private func pickBrowserInstance(bundleID: String) -> BrowserPickOutput {
    guard AXIsProcessTrusted() else {
        return BrowserPickOutput(ok: false, instances: [], picked: nil, error: "Accessibility permission not granted.")
    }
    let frontPID = NSWorkspace.shared.frontmostApplication?.processIdentifier
    let instances: [BrowserInstance] = NSRunningApplication.runningApplications(withBundleIdentifier: bundleID).map { app in
        let element = AXUIElementCreateApplication(app.processIdentifier)
        return BrowserInstance(
            pid: app.processIdentifier,
            name: app.localizedName ?? bundleID,
            bundle_id: bundleID,
            frontmost: app.processIdentifier == frontPID,
            hidden: app.isHidden,
            windows: standardWindowCount(element)
        )
    }
    // Frontmost instance with a real window, else the one with the most windows; headless ones have none.
    let visible = instances.filter { $0.windows > 0 }
    let picked = visible.first(where: { $0.frontmost }) ?? visible.max(by: { $0.windows < $1.windows })
    return BrowserPickOutput(
        ok: picked != nil, instances: instances, picked: picked,
        error: picked == nil ? (instances.isEmpty ? "not_running" : "no_visible_window") : nil
    )
}

private func currentFrontmostPID() -> Int32? {
    // NSWorkspace only refreshes frontmostApplication while the run loop turns.
    RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.03))
    return NSWorkspace.shared.frontmostApplication?.processIdentifier
}

/// Brings one browser process (and its page window) to the front through AX, which works
/// from a background helper where `NSRunningApplication.activate` is refused.
private func bringAppToFront(pid: Int32) -> AppFrontOutput {
    let startTime = CFAbsoluteTimeGetCurrent()
    func elapsed() -> Double { ((CFAbsoluteTimeGetCurrent() - startTime) * 1000.0 * 100).rounded() / 100 }
    guard AXIsProcessTrusted() else {
        return AppFrontOutput(ok: false, pid: pid, frontmost: false, raised_window: nil, duration_ms: elapsed(), error: "accessibility_not_trusted")
    }
    guard NSRunningApplication(processIdentifier: pid) != nil else {
        return AppFrontOutput(ok: false, pid: pid, frontmost: false, raised_window: nil, duration_ms: elapsed(), error: "not_running")
    }
    let context = resolveBrowserWindow(BrowserTargetHint(pid: pid), attempts: 1)
    let appElement = context?.appElement ?? AXUIElementCreateApplication(pid)
    if let window = context?.window {
        AXUIElementSetAttributeValue(window, kAXMainAttribute as CFString, kCFBooleanTrue)
        AXUIElementPerformAction(window, kAXRaiseAction as CFString)
    }
    AXUIElementSetAttributeValue(appElement, kAXFrontmostAttribute as CFString, kCFBooleanTrue)
    var frontmost = currentFrontmostPID() == pid
    var waited = 0
    while !frontmost && waited < 20 {
        usleep(25_000)
        waited += 1
        frontmost = currentFrontmostPID() == pid
    }
    return AppFrontOutput(
        ok: frontmost, pid: pid, frontmost: frontmost, raised_window: context?.windowInfo?.title,
        duration_ms: elapsed(), error: frontmost ? nil : "could_not_activate"
    )
}

/// Opens or activates an installed macOS application bundle via NSWorkspace, raising it via AX
/// when Accessibility permission is granted so background helper invocations always focus cleanly.
private func openOrActivateApp(bundlePath: String?, bundleIDs: [String], resolveOnly: Bool = false) -> AppOpenOutput {
    let startTime = CFAbsoluteTimeGetCurrent()
    func elapsed() -> Double { ((CFAbsoluteTimeGetCurrent() - startTime) * 1000.0 * 100).rounded() / 100 }

    var resolvedURL: URL? = nil
    var matchedBundleID: String? = bundleIDs.first
    if let bundlePath, !bundlePath.isEmpty {
        let candidate = URL(fileURLWithPath: bundlePath)
        if FileManager.default.fileExists(atPath: candidate.path),
           !candidate.path.lowercased().contains("/.trash/") {
            resolvedURL = candidate
        }
    }
    if resolvedURL == nil {
        for bid in bundleIDs where !bid.isEmpty {
            if let candidate = NSWorkspace.shared.urlForApplication(withBundleIdentifier: bid),
               FileManager.default.fileExists(atPath: candidate.path),
               !candidate.path.lowercased().contains("/.trash/") {
                resolvedURL = candidate
                matchedBundleID = bid
                break
            }
        }
    }

    guard let appURL = resolvedURL else {
        return AppOpenOutput(
            ok: false,
            action: "open_app",
            app: nil,
            path: bundlePath,
            already_running: false,
            duration_ms: elapsed(),
            delivery: nil,
            error: "application_not_found"
        )
    }

    let bundle = Bundle(url: appURL)
    let resolvedBundleID = bundle?.bundleIdentifier ?? matchedBundleID ?? ""
    let displayName = (bundle?.object(forInfoDictionaryKey: "CFBundleDisplayName") as? String)
        ?? (bundle?.object(forInfoDictionaryKey: "CFBundleName") as? String)
        ?? appURL.deletingPathExtension().lastPathComponent

    let existingRunning: NSRunningApplication? = {
        if !resolvedBundleID.isEmpty,
           let match = NSRunningApplication.runningApplications(withBundleIdentifier: resolvedBundleID).first(where: { !$0.isTerminated }) {
            return match
        }
        return NSWorkspace.shared.runningApplications.first(where: {
            !$0.isTerminated && $0.bundleURL?.standardizedFileURL == appURL.standardizedFileURL
        })
    }()

    if resolveOnly {
        let info = AppInfo(
            name: existingRunning?.localizedName ?? displayName,
            bundle_id: resolvedBundleID,
            pid: existingRunning?.processIdentifier ?? 0
        )
        return AppOpenOutput(
            ok: true,
            action: "open_app",
            app: info,
            path: appURL.path,
            already_running: existingRunning != nil,
            duration_ms: elapsed(),
            delivery: "nsworkspace_resolve",
            error: nil
        )
    }

    // Fast path (~5-15 ms): if the app is already running with at least one standard window
    // and Accessibility is trusted, raise and focus it directly without LaunchServices IPC wait.
    if let running = existingRunning, AXIsProcessTrusted() {
        let appElement = AXUIElementCreateApplication(running.processIdentifier)
        if standardWindowCount(appElement) > 0 {
            _ = running.activate()
            if let windowsObj = copySingleAttribute(appElement, kAXWindowsAttribute as CFString),
               let firstWin = extractElements(windowsObj).first {
                AXUIElementSetAttributeValue(firstWin, kAXMainAttribute as CFString, kCFBooleanTrue)
                AXUIElementPerformAction(firstWin, kAXRaiseAction as CFString)
            }
            AXUIElementSetAttributeValue(appElement, kAXFrontmostAttribute as CFString, kCFBooleanTrue)
            let info = AppInfo(
                name: running.localizedName ?? displayName,
                bundle_id: running.bundleIdentifier ?? resolvedBundleID,
                pid: running.processIdentifier
            )
            return AppOpenOutput(
                ok: true,
                action: "open_app",
                app: info,
                path: appURL.path,
                already_running: true,
                duration_ms: elapsed(),
                delivery: "nsworkspace",
                error: nil
            )
        }
    }

    let config = NSWorkspace.OpenConfiguration()
    config.activates = true

    var openedApp: NSRunningApplication? = nil
    var openError: Error? = nil
    var finished = false

    NSWorkspace.shared.openApplication(at: appURL, configuration: config) { running, err in
        openedApp = running
        openError = err
        finished = true
    }

    let deadline = Date(timeIntervalSinceNow: 3.0)
    while !finished && Date() < deadline {
        RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.008))
    }

    let targetApp = openedApp ?? existingRunning
    if let targetApp {
        _ = targetApp.activate()
        if AXIsProcessTrusted() {
            let appElement = AXUIElementCreateApplication(targetApp.processIdentifier)
            AXUIElementSetAttributeValue(appElement, kAXFrontmostAttribute as CFString, kCFBooleanTrue)
        }
        let info = AppInfo(
            name: targetApp.localizedName ?? displayName,
            bundle_id: targetApp.bundleIdentifier ?? resolvedBundleID,
            pid: targetApp.processIdentifier
        )
        return AppOpenOutput(
            ok: true,
            action: "open_app",
            app: info,
            path: appURL.path,
            already_running: existingRunning != nil,
            duration_ms: elapsed(),
            delivery: "nsworkspace",
            error: nil
        )
    }

    let errMsg = openError?.localizedDescription ?? (finished ? "open_failed" : "open_timeout")
    return AppOpenOutput(
        ok: false,
        action: "open_app",
        app: nil,
        path: appURL.path,
        already_running: existingRunning != nil,
        duration_ms: elapsed(),
        delivery: nil,
        error: errMsg
    )
}

private func browserTabs(pid: Int32?, select: Int?) -> BrowserTabsOutput {
    guard AXIsProcessTrusted() else {
        return BrowserTabsOutput(ok: false, pid: pid, tabs: [], selected_index: nil, pressed: false, error: "accessibility_not_trusted")
    }
    guard let context = resolveBrowserWindow(BrowserTargetHint(pid: pid), attempts: 1), let window = context.window else {
        return BrowserTabsOutput(ok: false, pid: pid, tabs: [], selected_index: nil, pressed: false, error: "no_browser_window")
    }
    // Tab buttons live in the window chrome, outside the AXWebArea, so skip page content.
    var queue: [AXUIElement] = [window]
    var visited: Set<AXElementKey> = [AXElementKey(element: window)]
    var head = 0
    var tabElements: [AXUIElement] = []
    var tabs: [BrowserTabNode] = []
    while head < queue.count && head < 1500 {
        let current = queue[head]
        head += 1
        guard let values = copyBatch(current) else { continue }
        let role = extractString(values[0]) ?? ""
        let subrole = extractString(values[1]) ?? ""
        if role == "AXWebArea" { continue }
        if subrole == "AXTabButton" {
            let pos = extractPoint(values[5]) ?? .zero
            let size = extractSize(values[6]) ?? .zero
            let selectedValue = values[4]
            let selected = (selectedValue as? NSNumber)?.intValue == 1
            tabElements.append(current)
            tabs.append(
                BrowserTabNode(
                    index: tabs.count + 1,
                    title: cleanLabel(extractString(values[2]) ?? extractString(values[3]) ?? "", maxLen: 120),
                    selected: selected,
                    x: Int(pos.x.rounded()), y: Int(pos.y.rounded()), w: Int(size.width.rounded()), h: Int(size.height.rounded())
                )
            )
            continue
        }
        for child in extractElements(values[8]) where visited.insert(AXElementKey(element: child)).inserted {
            queue.append(child)
        }
    }
    // Reading order of the tab strip is left to right.
    let order = tabs.indices.sorted { tabs[$0].x == tabs[$1].x ? tabs[$0].y < tabs[$1].y : tabs[$0].x < tabs[$1].x }
    let sortedTabs = order.enumerated().map { position, original in
        let tab = tabs[original]
        return BrowserTabNode(index: position + 1, title: tab.title, selected: tab.selected, x: tab.x, y: tab.y, w: tab.w, h: tab.h)
    }
    let sortedElements = order.map { tabElements[$0] }
    var pressed = false
    if let select, select >= 1, select <= sortedElements.count {
        pressed = AXUIElementPerformAction(sortedElements[select - 1], kAXPressAction as CFString) == .success
    }
    return BrowserTabsOutput(
        ok: !sortedTabs.isEmpty, pid: context.runningApp.processIdentifier, tabs: sortedTabs,
        selected_index: sortedTabs.first(where: { $0.selected })?.index, pressed: pressed,
        error: sortedTabs.isEmpty ? "no_tabs_found" : nil
    )
}

struct WebNavOutput: Codable {
    let ok: Bool
    let pid: Int32
    let url: String
    let field: String?
    let delivery: String?
    let duration_ms: Double
    let error: String?
}

/// Finds the browser's address bar: Safari tags it WEB_BROWSER_ADDRESS_AND_SEARCH; Chromium
/// browsers expose the omnibox as the toolbar text field labelled "Address and search bar".
private func findAddressField(in window: AXUIElement) -> AXUIElement? {
    var queue: [(AXUIElement, Bool)] = [(window, false)]
    var visited: Set<AXElementKey> = [AXElementKey(element: window)]
    var head = 0
    var toolbarField: AXUIElement? = nil
    while head < queue.count && head < 600 {
        let (current, insideToolbar) = queue[head]
        head += 1
        guard let values = copyBatch(current) else { continue }
        let role = extractString(values[0]) ?? ""
        if role == "AXWebArea" { continue }
        if role == "AXTextField" || role == "AXComboBox" {
            let identifier = extractString(values[9]) ?? ""
            let label = [extractString(values[2]), extractString(values[3])].compactMap { $0 }.joined(separator: " ").lowercased()
            if identifier == "WEB_BROWSER_ADDRESS_AND_SEARCH" || label.contains("address") || label.contains("adress")
                || label.contains("suchleiste") || label.contains("smart search") || label.contains("suchfeld") {
                return current
            }
            if insideToolbar && toolbarField == nil { toolbarField = current }
        }
        let childInToolbar = insideToolbar || role == "AXToolbar"
        for child in extractElements(values[8]) where visited.insert(AXElementKey(element: child)).inserted {
            queue.append((child, childInToolbar))
        }
    }
    return toolbarField
}

/// Safari shows "mail.google.com" after "https://mail.google.com/" is written, so compare loosely.
private func addressValueMatches(_ shown: String, _ wanted: String) -> Bool {
    func simplify(_ raw: String) -> String {
        var text = raw.lowercased().trimmingCharacters(in: .whitespacesAndNewlines)
        for prefix in ["https://", "http://"] where text.hasPrefix(prefix) { text.removeFirst(prefix.count) }
        if text.hasPrefix("www.") { text.removeFirst(4) }
        while text.hasSuffix("/") { text.removeLast() }
        return text
    }
    let lhs = simplify(shown), rhs = simplify(wanted)
    return !lhs.isEmpty && (lhs == rhs || rhs.hasPrefix(lhs) || lhs.hasPrefix(rhs))
}

private func findNewTabButton(in window: AXUIElement) -> AXUIElement? {
    var queue: [AXUIElement] = [window]
    var visited: Set<AXElementKey> = [AXElementKey(element: window)]
    var head = 0
    while head < queue.count && head < 800 {
        let current = queue[head]
        head += 1
        guard let values = copyBatch(current) else { continue }
        let role = extractString(values[0]) ?? ""
        if role == "AXWebArea" { continue }
        if role == "AXButton" {
            let identifier = extractString(values[9]) ?? ""
            let label = [extractString(values[2]), extractString(values[3])].compactMap { $0 }.joined(separator: " ").lowercased()
            if identifier == "NewTabButton" || label == "new tab" || label == "neuer tab" || label == "neuen tab öffnen" {
                return current
            }
        }
        for child in extractElements(values[8]) where visited.insert(AXElementKey(element: child)).inserted {
            queue.append(child)
        }
    }
    return nil
}

private func postKey(_ keyCode: CGKeyCode, flags: CGEventFlags = [], toPID pid: Int32) {
    guard let source = CGEventSource(stateID: .hidSystemState) else { return }
    let down = CGEvent(keyboardEventSource: source, virtualKey: keyCode, keyDown: true)
    let up = CGEvent(keyboardEventSource: source, virtualKey: keyCode, keyDown: false)
    down?.flags = flags
    up?.flags = flags
    down?.postToPid(pid)
    usleep(8_000)
    up?.postToPid(pid)
}

/// Loads `url` in the front tab (or a new tab) of one browser process without AppleScript.
private func navigateBrowser(pid: Int32, url: String, newTab: Bool) -> WebNavOutput {
    let startTime = CFAbsoluteTimeGetCurrent()
    func elapsed() -> Double { ((CFAbsoluteTimeGetCurrent() - startTime) * 1000.0 * 100).rounded() / 100 }
    func fail(_ error: String, field: String? = nil) -> WebNavOutput {
        WebNavOutput(ok: false, pid: pid, url: url, field: field, delivery: nil, duration_ms: elapsed(), error: error)
    }
    guard AXIsProcessTrusted() else { return fail("accessibility_not_trusted") }
    let front = bringAppToFront(pid: pid)
    guard front.frontmost else { return fail(front.error ?? "could_not_activate") }

    let appElement = AXUIElementCreateApplication(pid)
    var windowCount = standardWindowCount(appElement)
    if windowCount == 0 {
        postKey(45, flags: .maskCommand, toPID: pid)  // Cmd+N: the browser runs without windows.
        for _ in 0..<20 where windowCount == 0 {
            usleep(100_000)
            windowCount = standardWindowCount(appElement)
        }
        guard windowCount > 0 else { return fail("no_window_after_cmd_n") }
    }

    // Work on the page window, not the focused one: permission sheets and dialogs can hold focus.
    func pageWindow() -> AXUIElement? {
        resolveBrowserWindow(BrowserTargetHint(pid: pid), attempts: 1)?.window
    }
    if newTab, windowCount > 0, let window = pageWindow() {
        let tabsBefore = browserTabs(pid: pid, select: nil).tabs.count
        if let newTabButton = findNewTabButton(in: window),
           AXUIElementPerformAction(newTabButton, kAXPressAction as CFString) == .success {
            usleep(250_000)
        } else {
            postKey(17, flags: .maskCommand, toPID: pid)  // Cmd+T
            usleep(250_000)
        }
        var tabsAfter = browserTabs(pid: pid, select: nil).tabs.count
        for _ in 0..<12 where tabsAfter <= tabsBefore {
            usleep(100_000)
            tabsAfter = browserTabs(pid: pid, select: nil).tabs.count
        }
        if tabsAfter <= tabsBefore {
            return fail("new_tab_not_opened")
        }
    }

    var field: AXUIElement? = nil
    for attempt in 0..<10 where field == nil {
        if attempt > 0 { usleep(80_000) }
        if let window = pageWindow() {
            field = findAddressField(in: window)
        }
    }
    guard let field else { return fail("address_field_not_found") }
    let fieldLabel = cleanLabel(
        extractString(copySingleAttribute(field, kAXDescriptionAttribute as CFString))
            ?? extractString(copySingleAttribute(field, kAXTitleAttribute as CFString)) ?? "address bar",
        maxLen: 60
    )

    AXUIElementSetAttributeValue(field, kAXFocusedAttribute as CFString, kCFBooleanTrue)
    usleep(60_000)
    // Writing AXValue replaces the text without triggering inline autocomplete, so confirming opens exactly `url`.
    let setErr = AXUIElementSetAttributeValue(field, kAXValueAttribute as CFString, url as CFString)
    usleep(60_000)
    var delivery = "ax_address_bar"
    let current = extractString(copySingleAttribute(field, kAXValueAttribute as CFString)) ?? ""
    if setErr != .success || !addressValueMatches(current, url) {
        // Typing is the fallback, and only into the address field itself: keystrokes go to whatever has focus.
        let focused = extractBool(copySingleAttribute(field, kAXFocusedAttribute as CFString), defaultValue: false)
        guard focused else { return fail("address_field_not_focused", field: fieldLabel) }
        postKey(0, flags: .maskCommand, toPID: pid)  // Cmd+A, then type the URL.
        usleep(30_000)
        _ = performType(text: url, confirmed: true)
        usleep(60_000)
        delivery = "keyboard_address_bar"
    }
    // Return goes to the raised browser; Chromium ignores AXConfirm on its omnibox.
    postKey(36, toPID: pid)
    return WebNavOutput(ok: true, pid: pid, url: url, field: fieldLabel, delivery: delivery, duration_ms: elapsed(), error: nil)
}

struct WebHistoryOutput: Codable {
    let ok: Bool
    let action: String
    let button: String?
    let delivery: String?
    let error: String?
}

/// Localised toolbar labels; matching the button beats shortcuts, which move with the keyboard layout.
private let historyButtonLabels: [String: [String]] = [
    "back": ["back", "zurück", "précédent", "retour", "atrás", "indietro", "terug", "geri"],
    "forward": ["forward", "vorwärts", "weiter", "suivant", "avancer", "adelante", "avanti", "vooruit", "ileri"],
    "reload": ["reload", "neu laden", "seite neu laden", "reload this page", "actualiser", "recargar", "ricarica", "opnieuw laden", "yeniden yükle"],
]

private func pressHistoryButton(pid: Int32, action: String) -> WebHistoryOutput {
    guard AXIsProcessTrusted() else { return WebHistoryOutput(ok: false, action: action, button: nil, delivery: nil, error: "accessibility_not_trusted") }
    guard let labels = historyButtonLabels[action] else { return WebHistoryOutput(ok: false, action: action, button: nil, delivery: nil, error: "unknown_action") }
    guard let window = resolveBrowserWindow(BrowserTargetHint(pid: pid), attempts: 1)?.window else {
        return WebHistoryOutput(ok: false, action: action, button: nil, delivery: nil, error: "no_browser_window")
    }
    var queue: [AXUIElement] = [window]
    var visited: Set<AXElementKey> = [AXElementKey(element: window)]
    var head = 0
    while head < queue.count && head < 800 {
        let current = queue[head]
        head += 1
        guard let values = copyBatch(current) else { continue }
        let role = extractString(values[0]) ?? ""
        if role == "AXWebArea" { continue }
        if role == "AXButton" {
            let candidates = [extractString(values[2]), extractString(values[3])].compactMap { $0?.lowercased() }
            let identifier = extractString(values[9]) ?? ""
            let identifierMatch = ["back": "BackButton", "forward": "ForwardButton", "reload": "ReloadButton"][action] == identifier
            let labelMatch = candidates.contains { label in
                labels.contains { label == $0 || label.hasPrefix($0 + " ") || ($0.contains(" ") && label.contains($0)) }
            }
            if identifierMatch || labelMatch {
                let enabled = extractBool(values[7], defaultValue: true)
                guard enabled else {
                    return WebHistoryOutput(ok: false, action: action, button: candidates.first, delivery: nil, error: "button_disabled")
                }
                let err = AXUIElementPerformAction(current, kAXPressAction as CFString)
                return WebHistoryOutput(
                    ok: err == .success, action: action, button: candidates.first, delivery: "ax_toolbar_button",
                    error: err == .success ? nil : "press_failed_\(err.rawValue)"
                )
            }
        }
        for child in extractElements(values[8]) where visited.insert(AXElementKey(element: child)).inserted {
            queue.append(child)
        }
    }
    return WebHistoryOutput(ok: false, action: action, button: nil, delivery: nil, error: "button_not_found")
}

// MARK: - CLI Entrypoint

private func printJSON<T: Encodable>(_ value: T) {
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.withoutEscapingSlashes]
    if let data = try? encoder.encode(value), let str = String(data: data, encoding: .utf8) {
        print(str)
    }
}

let args = Array(CommandLine.arguments.dropFirst())
let command = args.first ?? "dump"

switch command {
case "status":
    var statusPID: Int32? = nil
    if let pidIdx = args.firstIndex(of: "--pid"), pidIdx + 1 < args.count {
        statusPID = Int32(args[pidIdx + 1])
    }
    let app = resolveFrontmostApp(explicitPID: statusPID).map {
        AppInfo(name: $0.localizedName ?? "Unknown", bundle_id: $0.bundleIdentifier ?? "", pid: $0.processIdentifier)
    }
    printJSON(StatusOutput(ok: true, trusted: AXIsProcessTrusted(), app: app))

case "dump":
    var maxNodes = 150
    var maxElements = 60
    var pid: Int32? = nil
    var idx = 1
    while idx < args.count {
        if args[idx] == "--max-nodes", idx + 1 < args.count, let val = Int(args[idx + 1]) {
            maxNodes = max(10, min(val, 500))
            idx += 2
        } else if args[idx] == "--max-elements", idx + 1 < args.count, let val = Int(args[idx + 1]) {
            maxElements = max(1, min(val, 200))
            idx += 2
        } else if args[idx] == "--pid", idx + 1 < args.count, let val = Int32(args[idx + 1]) {
            pid = val
            idx += 2
        } else {
            idx += 1
        }
    }
    let output = dumpAccessibilityTree(maxNodes: maxNodes, maxElements: maxElements, explicitPID: pid)
    printJSON(output)
    exit(output.ok ? 0 : 1)

case "click", "press":
    guard args.count >= 3, let x = Double(args[1]), let y = Double(args[2]) else {
        fputs("Usage: plov-ax click|press <x> <y> [--double] [--right] [--confirmed] [--cgevent-only] [--pid <pid>] [--label <text>]\n", stderr)
        exit(1)
    }
    let doubleClick = args.contains("--double")
    let rightClick = args.contains("--right")
    let confirmed = args.contains("--confirmed")
    let preferAXPress = !args.contains("--cgevent-only")
    var labelHint: String? = nil
    if let labelIdx = args.firstIndex(of: "--label"), labelIdx + 1 < args.count {
        labelHint = args[labelIdx + 1]
    }
    var explicitPID: Int32? = nil
    if let pidIdx = args.firstIndex(of: "--pid"), pidIdx + 1 < args.count, let parsedPid = Int32(args[pidIdx + 1]) {
        explicitPID = parsedPid
    }
    let result = performClick(
        x: x,
        y: y,
        doubleClick: doubleClick,
        rightClick: rightClick,
        confirmed: confirmed,
        labelHint: labelHint,
        explicitPID: explicitPID,
        preferAXPress: preferAXPress
    )
    printJSON(result)
    exit(result.ok ? 0 : (result.blocked ? 2 : 1))

case "type":
    guard args.count >= 2 else {
        fputs("Usage: plov-ax type <text> [--focus <x> <y>] [--pid <pid>] [--replace] [--confirmed]\n", stderr)
        exit(1)
    }
    let confirmed = args.contains("--confirmed")
    var focusPoint: CGPoint? = nil
    var typePID: Int32? = nil
    var textParts: [String] = []
    var argIdx = 1
    while argIdx < args.count {
        let arg = args[argIdx]
        if arg == "--confirmed" || arg == "--replace" {
            argIdx += 1
        } else if arg == "--focus", argIdx + 2 < args.count, let fx = Double(args[argIdx + 1]), let fy = Double(args[argIdx + 2]) {
            focusPoint = CGPoint(x: fx, y: fy)
            argIdx += 3
        } else if arg == "--pid", argIdx + 1 < args.count, let parsed = Int32(args[argIdx + 1]) {
            typePID = parsed
            argIdx += 2
        } else {
            textParts.append(arg)
            argIdx += 1
        }
    }
    let text = textParts.joined(separator: " ")
    let result = performType(text: text, confirmed: confirmed, focusPoint: focusPoint, explicitPID: typePID, replace: args.contains("--replace"))
    printJSON(result)
    exit(result.ok ? 0 : (result.blocked ? 2 : 1))

case "hotkey":
    guard args.count >= 2 else {
        fputs("Usage: plov-ax hotkey <combo> [--confirmed]\n", stderr)
        exit(1)
    }
    let confirmed = args.contains("--confirmed")
    let result = performHotkey(combo: args[1], confirmed: confirmed)
    printJSON(result)
    exit(result.ok ? 0 : (result.blocked ? 2 : 1))

case "scroll":
    guard args.count >= 4, let x = Double(args[1]), let y = Double(args[2]), let dy = Int32(args[3]) else {
        fputs("Usage: plov-ax scroll <x> <y> <dy> [dx]\n", stderr)
        exit(1)
    }
    let dx: Int32 = (args.count >= 5 ? Int32(args[4]) : nil) ?? 0
    let result = performScroll(x: x, y: y, dy: dy, dx: dx)
    printJSON(result)
    exit(result.ok ? 0 : 1)

case "browser-pick":
    guard let bundleIdx = args.firstIndex(of: "--bundle"), bundleIdx + 1 < args.count else {
        fputs("Usage: plov-ax browser-pick --bundle <bundle-id>\n", stderr)
        exit(1)
    }
    let output = pickBrowserInstance(bundleID: args[bundleIdx + 1])
    printJSON(output)
    exit(output.ok ? 0 : 1)

case "app-front":
    guard let pidIdx = args.firstIndex(of: "--pid"), pidIdx + 1 < args.count, let frontPID = Int32(args[pidIdx + 1]) else {
        fputs("Usage: plov-ax app-front --pid <pid>\n", stderr)
        exit(1)
    }
    let output = bringAppToFront(pid: frontPID)
    printJSON(output)
    exit(output.ok ? 0 : 1)

case "app-open":
    var openPath: String? = nil
    var openBundles: [String] = []
    var idx = 1
    while idx < args.count {
        if args[idx] == "--path", idx + 1 < args.count {
            openPath = args[idx + 1]
            idx += 2
        } else if args[idx] == "--bundle", idx + 1 < args.count {
            openBundles.append(args[idx + 1])
            idx += 2
        } else {
            idx += 1
        }
    }
    if openPath == nil && openBundles.isEmpty {
        fputs("Usage: plov-ax app-open [--path <app-path>] [--bundle <bundle-id> ...] [--resolve-only]\n", stderr)
        exit(1)
    }
    let output = openOrActivateApp(
        bundlePath: openPath,
        bundleIDs: openBundles,
        resolveOnly: args.contains("--resolve-only")
    )
    printJSON(output)
    exit(output.ok ? 0 : 1)

case "web-tabs":
    var tabsPID: Int32? = nil
    var selectIndex: Int? = nil
    if let pidIdx = args.firstIndex(of: "--pid"), pidIdx + 1 < args.count { tabsPID = Int32(args[pidIdx + 1]) }
    if let selIdx = args.firstIndex(of: "--select"), selIdx + 1 < args.count { selectIndex = Int(args[selIdx + 1]) }
    let output = browserTabs(pid: tabsPID, select: selectIndex)
    printJSON(output)
    exit(output.ok ? 0 : 1)

case "web-nav":
    guard let pidIdx = args.firstIndex(of: "--pid"), pidIdx + 1 < args.count, let navPID = Int32(args[pidIdx + 1]),
          let urlIdx = args.firstIndex(of: "--url"), urlIdx + 1 < args.count else {
        fputs("Usage: plov-ax web-nav --pid <pid> --url <url> [--new-tab]\n", stderr)
        exit(1)
    }
    let output = navigateBrowser(pid: navPID, url: args[urlIdx + 1], newTab: args.contains("--new-tab"))
    printJSON(output)
    exit(output.ok ? 0 : 1)

case "web-history":
    guard let pidIdx = args.firstIndex(of: "--pid"), pidIdx + 1 < args.count, let historyPID = Int32(args[pidIdx + 1]),
          let actionIdx = args.firstIndex(of: "--action"), actionIdx + 1 < args.count else {
        fputs("Usage: plov-ax web-history --pid <pid> --action back|forward|reload\n", stderr)
        exit(1)
    }
    let output = pressHistoryButton(pid: historyPID, action: args[actionIdx + 1])
    printJSON(output)
    exit(output.ok ? 0 : 1)

case "web-dump":
    var maxNodes = 2500
    var maxElements = 120
    var maxTextChars = 6000
    var deadlineMs = 1500.0
    var pid: Int32? = nil
    let includeOffscreen = args.contains("--all")
    var idx = 1
    while idx < args.count {
        let flag = args[idx]
        let next = idx + 1 < args.count ? args[idx + 1] : nil
        if flag == "--max-nodes", let next, let val = Int(next) {
            maxNodes = max(50, min(val, 8000)); idx += 2
        } else if flag == "--max-elements", let next, let val = Int(next) {
            maxElements = max(1, min(val, 400)); idx += 2
        } else if flag == "--max-text-chars", let next, let val = Int(next) {
            maxTextChars = max(200, min(val, 40000)); idx += 2
        } else if flag == "--deadline-ms", let next, let val = Double(next) {
            deadlineMs = max(100, min(val, 8000)); idx += 2
        } else if flag == "--pid", let next, let val = Int32(next) {
            pid = val; idx += 2
        } else {
            idx += 1
        }
    }
    func dumpFlag(_ name: String) -> String? {
        guard let flagIdx = args.firstIndex(of: name), flagIdx + 1 < args.count else { return nil }
        return args[flagIdx + 1]
    }
    let output = webDump(
        hint: BrowserTargetHint(
            pid: pid, bundleID: dumpFlag("--bundle"), preferURL: dumpFlag("--prefer-url"), preferTitle: dumpFlag("--prefer-title")
        ),
        maxNodes: maxNodes,
        maxElements: maxElements,
        maxTextChars: maxTextChars,
        includeOffscreen: includeOffscreen,
        deadlineMs: deadlineMs
    )
    printJSON(output)
    exit(output.ok ? 0 : 1)

case "web-act":
    func flagValue(_ name: String) -> String? {
        guard let flagIdx = args.firstIndex(of: name), flagIdx + 1 < args.count else { return nil }
        return args[flagIdx + 1]
    }
    guard let webAction = flagValue("--action") else {
        fputs("Usage: plov-ax web-act --action press|focus|set-value|locate [--path <p>] [--expect-role <r>] [--expect-label <l>] [--value <v>] [--pid <pid>] [--confirmed]\n", stderr)
        exit(1)
    }
    let result = performWebAct(
        hint: BrowserTargetHint(
            pid: flagValue("--pid").flatMap { Int32($0) }, bundleID: flagValue("--bundle"),
            preferURL: flagValue("--prefer-url"), preferTitle: flagValue("--prefer-title")
        ),
        path: flagValue("--path"),
        action: webAction,
        value: flagValue("--value"),
        expectedRole: flagValue("--expect-role"),
        expectedLabel: flagValue("--expect-label"),
        confirmed: args.contains("--confirmed")
    )
    printJSON(result)
    exit(result.ok ? 0 : (result.blocked ? 2 : 1))

default:
    fputs("Usage: plov-ax <dump|status|click|type|hotkey|scroll|web-dump|web-act|web-nav|web-history|web-tabs|browser-pick|app-front|app-open> [args...]\n", stderr)
    exit(1)
}
