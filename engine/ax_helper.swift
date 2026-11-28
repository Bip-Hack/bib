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
        pressed_label: String? = nil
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
    }
}

struct StatusOutput: Codable {
    let ok: Bool
    let trusted: Bool
    let app: AppInfo?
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
    let app = NSWorkspace.shared.frontmostApplication.map {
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

default:
    fputs("Usage: plov-ax <dump|status|click|type|hotkey|scroll> [args...]\n", stderr)
    exit(1)
}
