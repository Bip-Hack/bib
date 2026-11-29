import AppKit
@preconcurrency import ApplicationServices
import CoreGraphics
import Foundation

/// Executes Accessibility reads (`dump`) and UI actions (`click`, `type`, `hotkey`, `scroll`)
/// directly inside the signed `Bib.app` process so macOS TCC attributes Accessibility trust
/// to `Bib.app` itself — even when `start-sample.sh` and the Python engine were launched from
/// Terminal, Ghostty, or SSH.
///
/// Strictly checks `AXIsProcessTrusted()` before posting any `CGEvent`, so untrusted calls
/// never silently drop events while reporting success.
enum BibAppAXExecutor {
    private static let interactiveRoles: Set<String> = [
        "AXButton", "AXLink", "AXTextField", "AXTextArea", "AXSearchField",
        "AXComboBox", "AXPopUpButton", "AXCheckBox", "AXRadioButton",
        "AXMenuItem", "AXMenuBarItem", "AXTab", "AXRow", "AXOutlineRow",
        "AXCell", "AXSlider", "AXDisclosureTriangle", "AXIncrementor",
        "AXSegmentedControl", "AXToolbarButton", "AXMenuButton", "AXSecureTextField"
    ]

    private static let contextualRoles: Set<String> = [
        "AXStaticText", "AXHeading", "AXImage", "AXTabGroup"
    ]

    private static let destructiveKeywords: [String] = [
        "empty trash", "delete permanently", "erase", "format disk", "wipe",
        "send wire", "wire transfer", "transfer money", "pay now", "place order",
        "buy now", "purchase", "confirm payment", "delete account", "delete key",
        "rm -rf", "sudo ", "mkfs", "drop table",
        "papierkorb leeren", "unwiderruflich löschen", "überweisen", "jetzt bezahlen", "kaufen"
    ]

    private static let keyCodeMap: [String: CGKeyCode] = [
        "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9,
        "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19,
        "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26, "-": 27, "8": 28,
        "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35, "return": 36,
        "enter": 36, "l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43,
        "/": 44, "n": 45, "m": 46, ".": 47, "tab": 48, "space": 49, "`": 50,
        "backspace": 51, "delete": 51, "esc": 53, "escape": 53,
        "left": 123, "right": 124, "down": 125, "up": 126
    ]

    nonisolated static func isAccessibilityTrusted() -> Bool {
        AXIsProcessTrusted()
    }

    @MainActor
    @discardableResult
    static func promptAccessibilityIfNeeded() -> Bool {
        if AXIsProcessTrusted() { return true }
        let key = kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String
        let options = [key: true] as CFDictionary
        return AXIsProcessTrustedWithOptions(options)
    }

    /// Dispatches a proxied AX request from the local engine and returns a JSON-serializable result dictionary.
    nonisolated static func handleProxyRequest(
        command: String,
        params: [String: Any]
    ) -> [String: Any] {
        let start = CFAbsoluteTimeGetCurrent()
        let cmd = command.lowercased()

        if cmd == "status" {
            let trusted = AXIsProcessTrusted()
            return [
                "ok": true,
                "trusted": trusted,
                "backend": "bib-app"
            ]
        }

        if cmd == "dump" {
            let maxNodes = max(10, min(500, intValue(params["max_nodes"]) ?? 150))
            let maxElements = max(1, min(200, intValue(params["max_elements"]) ?? 60))
            let explicitPID = intValue(params["pid"]).map { Int32($0) }
            return dumpTree(maxNodes: maxNodes, maxElements: maxElements, explicitPID: explicitPID)
        }

        guard AXIsProcessTrusted() else {
            return deniedResult(action: cmd, start: start)
        }

        let confirmed = boolValue(params["confirmed"]) ?? false
        switch cmd {
        case "click", "double_click", "right_click":
            guard let x = doubleValue(params["x"]), let y = doubleValue(params["y"]) else {
                return failureResult(action: cmd, reason: "missing_coordinates", start: start)
            }
            let label = params["label"] as? String
            let pid = intValue(params["pid"]).map { Int32($0) }
            return performClick(
                x: x,
                y: y,
                doubleClick: cmd == "double_click",
                rightClick: cmd == "right_click",
                confirmed: confirmed,
                labelHint: label,
                explicitPID: pid
            )

        case "type":
            guard let text = params["text"] as? String, !text.isEmpty else {
                return failureResult(action: "type", reason: "missing_text", start: start)
            }
            let focusPoint: CGPoint?
            if let x = doubleValue(params["x"]), let y = doubleValue(params["y"]) {
                focusPoint = CGPoint(x: x, y: y)
            } else {
                focusPoint = nil
            }
            let pid = intValue(params["pid"]).map { Int32($0) }
            let replace = boolValue(params["replace"]) ?? false
            return performType(
                text: text,
                confirmed: confirmed,
                focusPoint: focusPoint,
                explicitPID: pid,
                replace: replace
            )

        case "hotkey":
            let combo = (params["keys"] as? String) ?? (params["hotkey"] as? String) ?? ""
            guard !combo.isEmpty else {
                return failureResult(action: "hotkey", reason: "missing_hotkey", start: start)
            }
            return performHotkey(combo: combo, confirmed: confirmed)

        case "scroll":
            guard let x = doubleValue(params["x"]), let y = doubleValue(params["y"]) else {
                return failureResult(action: "scroll", reason: "missing_coordinates", start: start)
            }
            let dy = Int32(intValue(params["dy"]) ?? -4)
            let dx = Int32(intValue(params["dx"]) ?? 0)
            return performScroll(x: x, y: y, dy: dy, dx: dx)

        default:
            return failureResult(action: cmd, reason: "unsupported_command", start: start)
        }
    }

    // MARK: - Batched Accessibility Snapshot (max 150 nodes)

    private nonisolated static func dumpTree(
        maxNodes: Int,
        maxElements: Int,
        explicitPID: Int32?
    ) -> [String: Any] {
        let start = CFAbsoluteTimeGetCurrent()
        guard AXIsProcessTrusted() else {
            return [
                "ok": false,
                "trusted": false,
                "permission_required": "accessibility",
                "capture_ms": elapsedMs(since: start),
                "nodes_visited": 0,
                "elements": [],
                "error": "BIP needs Accessibility permission in System Settings (AXIsProcessTrusted() == false)."
            ]
        }

        let app: NSRunningApplication?
        if let pid = explicitPID, let explicit = NSRunningApplication(processIdentifier: pid) {
            app = explicit
        } else {
            app = NSWorkspace.shared.frontmostApplication
        }
        guard let runningApp = app else {
            return [
                "ok": false,
                "trusted": true,
                "capture_ms": elapsedMs(since: start),
                "nodes_visited": 0,
                "elements": [],
                "error": "No frontmost application found."
            ]
        }

        let appElement = AXUIElementCreateApplication(runningApp.processIdentifier)
        AXUIElementSetAttributeValue(appElement, "AXEnhancedUserInterface" as CFString, kCFBooleanTrue)
        AXUIElementSetAttributeValue(appElement, "AXManualAccessibility" as CFString, kCFBooleanTrue)

        var rootElement: AXUIElement = appElement
        var windowDict: [String: Any]?
        var focusedWindowRef: CFTypeRef?
        if AXUIElementCopyAttributeValue(appElement, kAXFocusedWindowAttribute as CFString, &focusedWindowRef) == .success,
           let winRef = focusedWindowRef,
           CFGetTypeID(winRef) == AXUIElementGetTypeID() {
            let winEl = unsafeDowncast(winRef, to: AXUIElement.self)
            rootElement = winEl
            windowDict = windowInfo(for: winEl)
        }

        let batchAttrs: [CFString] = [
            kAXRoleAttribute as CFString,
            kAXTitleAttribute as CFString,
            kAXDescriptionAttribute as CFString,
            kAXValueAttribute as CFString,
            kAXPositionAttribute as CFString,
            kAXSizeAttribute as CFString,
            kAXEnabledAttribute as CFString,
            kAXChildrenAttribute as CFString,
            kAXHelpAttribute as CFString
        ]

        var queue: [AXUIElement] = [rootElement]
        var qHead = 0
        var visited = 0
        var elements: [[String: Any]] = []
        var seenSignatures = Set<String>()

        while qHead < queue.count && visited < maxNodes && elements.count < maxElements {
            let node = queue[qHead]
            qHead += 1
            visited += 1

            var valuesRef: CFArray?
            let err = AXUIElementCopyMultipleAttributeValues(node, batchAttrs as CFArray, [], &valuesRef)
            guard err == .success, let arr = valuesRef as? [Any], arr.count == batchAttrs.count else {
                continue
            }

            let role = stringAttr(arr[0]) ?? ""
            let isSecure = role == "AXSecureTextField"
            let rawTitle = stringAttr(arr[1])
            let rawDesc = stringAttr(arr[2])
            let rawVal = isSecure ? nil : stringAttr(arr[3])
            let rawHelp = stringAttr(arr[8])
            let enabled = boolAttr(arr[6]) ?? true

            if let children = arr[7] as? [AXUIElement], queue.count < maxNodes * 3 {
                for child in children {
                    if queue.count >= maxNodes * 3 { break }
                    queue.append(child)
                }
            }

            guard interactiveRoles.contains(role) || contextualRoles.contains(role) else { continue }
            guard let pos = pointAttr(arr[4]), let size = sizeAttr(arr[5]) else { continue }
            guard size.width >= 4, size.height >= 4, size.width <= 5000, size.height <= 5000 else { continue }

            var label = [rawTitle, rawDesc, rawVal, rawHelp]
                .compactMap { $0?.trimmingCharacters(in: .whitespacesAndNewlines) }
                .first { !$0.isEmpty } ?? ""
            if isSecure && label.isEmpty {
                label = "Password"
            }
            label = label
                .replacingOccurrences(of: "\n", with: " ")
                .replacingOccurrences(of: "\r", with: " ")
            if label.count > 120 {
                label = String(label.prefix(120))
            }
            if label.isEmpty && !enabled { continue }
            if contextualRoles.contains(role) && label.isEmpty { continue }

            let sig = "\(role)|\(label)|\(Int(pos.x))|\(Int(pos.y))|\(Int(size.width))|\(Int(size.height))"
            if seenSignatures.contains(sig) { continue }
            seenSignatures.insert(sig)

            let nextID = elements.count + 1
            elements.append([
                "id": nextID,
                "role": role,
                "title": label,
                "x": Int(pos.x.rounded()),
                "y": Int(pos.y.rounded()),
                "w": Int(size.width.rounded()),
                "h": Int(size.height.rounded()),
                "enabled": enabled
            ])
        }

        var result: [String: Any] = [
            "ok": true,
            "trusted": true,
            "capture_ms": elapsedMs(since: start),
            "nodes_visited": visited,
            "app": [
                "name": runningApp.localizedName ?? "Unknown",
                "bundle_id": runningApp.bundleIdentifier ?? "",
                "pid": Int(runningApp.processIdentifier)
            ],
            "elements": elements
        ]
        if let windowDict {
            result["window"] = windowDict
        }
        return result
    }

    // MARK: - Actions (AXPress first, CGEvent fallback)

    private nonisolated static func performClick(
        x: Double,
        y: Double,
        doubleClick: Bool,
        rightClick: Bool,
        confirmed: Bool,
        labelHint: String?,
        explicitPID: Int32?
    ) -> [String: Any] {
        let start = CFAbsoluteTimeGetCurrent()
        let actionName = rightClick ? "right_click" : (doubleClick ? "double_click" : "click")
        let point = CGPoint(x: x, y: y)

        if !confirmed, let hint = labelHint?.lowercased(),
           let hit = destructiveKeywords.first(where: { hint.contains($0) }) {
            return [
                "ok": false,
                "blocked": true,
                "action": actionName,
                "reason": "destructive_action_requires_confirmation",
                "matched_label": hit,
                "duration_ms": elapsedMs(since: start)
            ]
        }

        if !doubleClick && !rightClick {
            if let pressedLabel = tryAXPress(at: point, explicitPID: explicitPID) {
                return [
                    "ok": true,
                    "blocked": false,
                    "trusted": true,
                    "action": "click",
                    "delivery": "ax_press",
                    "pressed_label": pressedLabel,
                    "x": x,
                    "y": y,
                    "duration_ms": elapsedMs(since: start)
                ]
            }
        }

        guard let source = CGEventSource(stateID: .hidSystemState) else {
            return failureResult(action: actionName, reason: "failed_to_create_event_source", start: start)
        }
        CGEvent(mouseEventSource: source, mouseType: .mouseMoved, mouseCursorPosition: point, mouseButton: .left)?
            .post(tap: .cghidEventTap)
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

        return [
            "ok": true,
            "blocked": false,
            "trusted": true,
            "action": actionName,
            "delivery": (!doubleClick && !rightClick) ? "cgevent_fallback" : "cgevent",
            "x": x,
            "y": y,
            "duration_ms": elapsedMs(since: start)
        ]
    }

    private nonisolated static func tryAXPress(at point: CGPoint, explicitPID: Int32?) -> String? {
        var roots: [AXUIElement] = []
        if let pid = explicitPID {
            roots.append(AXUIElementCreateApplication(pid))
        }
        roots.append(AXUIElementCreateSystemWide())

        for root in roots {
            var hitRef: AXUIElement?
            guard AXUIElementCopyElementAtPosition(root, Float(point.x), Float(point.y), &hitRef) == .success,
                  var current = hitRef else {
                continue
            }
            for _ in 0..<4 {
                var actionsRef: CFArray?
                if AXUIElementCopyActionNames(current, &actionsRef) == .success,
                   let actions = actionsRef as? [String],
                   actions.contains(kAXPressAction as String),
                   AXUIElementPerformAction(current, kAXPressAction as CFString) == .success {
                    return elementLabel(current) ?? ""
                }
                var parentRef: CFTypeRef?
                guard AXUIElementCopyAttributeValue(current, kAXParentAttribute as CFString, &parentRef) == .success,
                      let pRef = parentRef,
                      CFGetTypeID(pRef) == AXUIElementGetTypeID() else {
                    break
                }
                current = unsafeDowncast(pRef, to: AXUIElement.self)
            }
        }
        return nil
    }

    private nonisolated static func performType(
        text: String,
        confirmed: Bool,
        focusPoint: CGPoint?,
        explicitPID: Int32?,
        replace: Bool
    ) -> [String: Any] {
        let start = CFAbsoluteTimeGetCurrent()
        if !confirmed {
            let lower = text.lowercased()
            if let hit = destructiveKeywords.first(where: { lower.contains($0) }) {
                return [
                    "ok": false,
                    "blocked": true,
                    "action": "type",
                    "reason": "destructive_text_requires_confirmation",
                    "matched_label": hit,
                    "duration_ms": elapsedMs(since: start)
                ]
            }
        }
        guard let source = CGEventSource(stateID: .hidSystemState) else {
            return failureResult(action: "type", reason: "failed_to_create_event_source", start: start)
        }

        if let focusPoint {
            _ = performClick(
                x: Double(focusPoint.x),
                y: Double(focusPoint.y),
                doubleClick: false,
                rightClick: false,
                confirmed: true,
                labelHint: nil,
                explicitPID: explicitPID
            )
            usleep(60_000)
            if replace {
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
            down?.flags = []
            up?.flags = []
            down?.post(tap: .cghidEventTap)
            usleep(6_000)
            up?.post(tap: .cghidEventTap)
            usleep(6_000)
        }

        return [
            "ok": true,
            "blocked": false,
            "trusted": true,
            "action": "type",
            "delivery": focusPoint == nil ? "keystrokes" : "focus_then_keystrokes",
            "duration_ms": elapsedMs(since: start)
        ]
    }

    private nonisolated static func performHotkey(combo: String, confirmed: Bool) -> [String: Any] {
        let start = CFAbsoluteTimeGetCurrent()
        let normalized = combo.lowercased().replacingOccurrences(of: " ", with: "")
        let destructiveHotkeys: Set<String> = ["cmd+shift+delete", "cmd+option+shift+delete", "cmd+q"]
        if !confirmed && destructiveHotkeys.contains(normalized) {
            return [
                "ok": false,
                "blocked": true,
                "action": "hotkey",
                "reason": "destructive_hotkey_requires_confirmation",
                "matched_label": normalized,
                "duration_ms": elapsedMs(since: start)
            ]
        }

        var flags: CGEventFlags = []
        var keyName: String?
        for part in normalized.split(separator: "+").map(String.init) {
            switch part {
            case "cmd", "command", "meta", "super": flags.insert(.maskCommand)
            case "shift": flags.insert(.maskShift)
            case "alt", "opt", "option": flags.insert(.maskAlternate)
            case "ctrl", "control": flags.insert(.maskControl)
            default: keyName = part
            }
        }
        guard let key = keyName, let keyCode = keyCodeMap[key],
              let source = CGEventSource(stateID: .hidSystemState) else {
            return failureResult(action: "hotkey", reason: "unknown_key_\(combo)", start: start)
        }
        let down = CGEvent(keyboardEventSource: source, virtualKey: keyCode, keyDown: true)
        let up = CGEvent(keyboardEventSource: source, virtualKey: keyCode, keyDown: false)
        down?.flags = flags
        up?.flags = flags
        down?.post(tap: .cghidEventTap)
        usleep(12_000)
        up?.post(tap: .cghidEventTap)
        return [
            "ok": true,
            "blocked": false,
            "trusted": true,
            "action": "hotkey",
            "delivery": "cgevent",
            "detail": "Sent hotkey \(normalized)",
            "duration_ms": elapsedMs(since: start)
        ]
    }

    private nonisolated static func performScroll(x: Double, y: Double, dy: Int32, dx: Int32) -> [String: Any] {
        let start = CFAbsoluteTimeGetCurrent()
        guard let source = CGEventSource(stateID: .hidSystemState) else {
            return failureResult(action: "scroll", reason: "failed_to_create_event_source", start: start)
        }
        CGEvent(mouseEventSource: source, mouseType: .mouseMoved, mouseCursorPosition: CGPoint(x: x, y: y), mouseButton: .left)?
            .post(tap: .cghidEventTap)
        usleep(10_000)
        CGEvent(scrollWheelEvent2Source: source, units: .line, wheelCount: 2, wheel1: dy, wheel2: dx, wheel3: 0)?
            .post(tap: .cghidEventTap)
        return [
            "ok": true,
            "blocked": false,
            "trusted": true,
            "action": "scroll",
            "delivery": "cgevent",
            "duration_ms": elapsedMs(since: start)
        ]
    }

    // MARK: - Helpers

    private nonisolated static func deniedResult(action: String, start: CFAbsoluteTime) -> [String: Any] {
        [
            "ok": false,
            "blocked": false,
            "trusted": false,
            "permission_required": "accessibility",
            "action": action,
            "reason": "accessibility_permission_required",
            "error": "BIP needs Accessibility permission in System Settings (AXIsProcessTrusted() == false).",
            "duration_ms": elapsedMs(since: start)
        ]
    }

    private nonisolated static func failureResult(action: String, reason: String, start: CFAbsoluteTime) -> [String: Any] {
        [
            "ok": false,
            "blocked": false,
            "action": action,
            "reason": reason,
            "duration_ms": elapsedMs(since: start)
        ]
    }

    private nonisolated static func elapsedMs(since start: CFAbsoluteTime) -> Double {
        ((CFAbsoluteTimeGetCurrent() - start) * 1000.0 * 100.0).rounded() / 100.0
    }

    private nonisolated static func windowInfo(for window: AXUIElement) -> [String: Any] {
        var titleRef: CFTypeRef?
        var posRef: CFTypeRef?
        var sizeRef: CFTypeRef?
        AXUIElementCopyAttributeValue(window, kAXTitleAttribute as CFString, &titleRef)
        AXUIElementCopyAttributeValue(window, kAXPositionAttribute as CFString, &posRef)
        AXUIElementCopyAttributeValue(window, kAXSizeAttribute as CFString, &sizeRef)
        let title = (titleRef as? String) ?? ""
        let pos = posRef.flatMap { pointAttr($0) } ?? .zero
        let size = sizeRef.flatMap { sizeAttr($0) } ?? .zero
        return [
            "title": title,
            "x": Int(pos.x.rounded()),
            "y": Int(pos.y.rounded()),
            "w": Int(size.width.rounded()),
            "h": Int(size.height.rounded())
        ]
    }

    private nonisolated static func elementLabel(_ element: AXUIElement) -> String? {
        for attr in [kAXTitleAttribute, kAXDescriptionAttribute] {
            var ref: CFTypeRef?
            if AXUIElementCopyAttributeValue(element, attr as CFString, &ref) == .success,
               let str = ref as? String, !str.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                return str.trimmingCharacters(in: .whitespacesAndNewlines)
            }
        }
        return nil
    }

    private nonisolated static func stringAttr(_ raw: Any) -> String? {
        if let str = raw as? String { return str }
        return nil
    }

    private nonisolated static func boolAttr(_ raw: Any) -> Bool? {
        if let num = raw as? NSNumber { return num.boolValue }
        return nil
    }

    private nonisolated static func pointAttr(_ raw: Any) -> CGPoint? {
        let cf = raw as AnyObject
        guard CFGetTypeID(cf) == AXValueGetTypeID() else { return nil }
        let axVal = unsafeDowncast(cf, to: AXValue.self)
        var pt = CGPoint.zero
        return AXValueGetValue(axVal, .cgPoint, &pt) ? pt : nil
    }

    private nonisolated static func sizeAttr(_ raw: Any) -> CGSize? {
        let cf = raw as AnyObject
        guard CFGetTypeID(cf) == AXValueGetTypeID() else { return nil }
        let axVal = unsafeDowncast(cf, to: AXValue.self)
        var sz = CGSize.zero
        return AXValueGetValue(axVal, .cgSize, &sz) ? sz : nil
    }

    private nonisolated static func intValue(_ raw: Any?) -> Int? {
        if let i = raw as? Int { return i }
        if let n = raw as? NSNumber { return n.intValue }
        if let s = raw as? String { return Int(s) }
        return nil
    }

    private nonisolated static func doubleValue(_ raw: Any?) -> Double? {
        if let d = raw as? Double { return d }
        if let n = raw as? NSNumber { return n.doubleValue }
        if let s = raw as? String { return Double(s) }
        return nil
    }

    private nonisolated static func boolValue(_ raw: Any?) -> Bool? {
        if let b = raw as? Bool { return b }
        if let n = raw as? NSNumber { return n.boolValue }
        return nil
    }
}
