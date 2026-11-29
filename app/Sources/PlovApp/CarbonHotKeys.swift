import AppKit
import Carbon.HIToolbox
import PlovCore

/// System-wide hotkeys through Carbon's `RegisterEventHotKey`.
///
/// Why: `NSEvent.addGlobalMonitorForEvents` only receives key events from other apps when the
/// process is trusted for Accessibility, and an ad-hoc signed `Bib.app` loses that trust every
/// time its code hash changes. Registered hotkeys need no permission at all, deliver both press
/// and release (so push-to-talk can tell a tap from a hold), and swallow the keystroke so ⌥Space
/// never types a non-breaking space into the app in front.
@MainActor
final class CarbonHotKeyCenter {
    static let shared = CarbonHotKeyCenter()

    private struct Registration {
        let ref: EventHotKeyRef
        let onDown: @MainActor () -> Void
        let onUp: @MainActor () -> Void
    }

    private var registrations: [UInt32: Registration] = [:]
    private var handlerRef: EventHandlerRef?
    private var nextID: UInt32 = 1

    /// Registers a hotkey. Returns false when another app already owns the combination.
    @discardableResult
    func register(
        keyCode: UInt16,
        modifiers: BibHotkeyCombo.Modifiers,
        onDown: @escaping @MainActor () -> Void,
        onUp: @escaping @MainActor () -> Void = {}
    ) -> Bool {
        installHandlerIfNeeded()
        let id = nextID
        nextID += 1
        var ref: EventHotKeyRef?
        let hotKeyID = EventHotKeyID(signature: OSType(0x4249_5048), id: id) // 'BIPH'
        let status = RegisterEventHotKey(
            UInt32(keyCode),
            Self.carbonModifiers(modifiers),
            hotKeyID,
            GetApplicationEventTarget(),
            0,
            &ref
        )
        guard status == noErr, let ref else {
            NSLog("[bip] hotkey keyCode=\(keyCode) could not be registered (status \(status)); another app may own it")
            return false
        }
        registrations[id] = Registration(ref: ref, onDown: onDown, onUp: onUp)
        return true
    }

    func unregisterAll() {
        for registration in registrations.values {
            UnregisterEventHotKey(registration.ref)
        }
        registrations.removeAll()
    }

    fileprivate func fire(id: UInt32, pressed: Bool) {
        guard let registration = registrations[id] else { return }
        if pressed { registration.onDown() } else { registration.onUp() }
    }

    private func installHandlerIfNeeded() {
        guard handlerRef == nil else { return }
        var eventTypes = [
            EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed)),
            EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyReleased)),
        ]
        InstallEventHandler(
            GetApplicationEventTarget(),
            { _, event, _ -> OSStatus in
                guard let event else { return OSStatus(eventNotHandledErr) }
                var hotKeyID = EventHotKeyID()
                let status = GetEventParameter(
                    event,
                    EventParamName(kEventParamDirectObject),
                    EventParamType(typeEventHotKeyID),
                    nil,
                    MemoryLayout<EventHotKeyID>.size,
                    nil,
                    &hotKeyID
                )
                guard status == noErr else { return status }
                let pressed = GetEventKind(event) == UInt32(kEventHotKeyPressed)
                let id = hotKeyID.id
                // Carbon delivers application-target events on the main thread.
                MainActor.assumeIsolated {
                    CarbonHotKeyCenter.shared.fire(id: id, pressed: pressed)
                }
                return noErr
            },
            eventTypes.count,
            &eventTypes,
            nil,
            &handlerRef
        )
    }

    private static func carbonModifiers(_ modifiers: BibHotkeyCombo.Modifiers) -> UInt32 {
        var result: UInt32 = 0
        if modifiers.contains(.option) { result |= UInt32(optionKey) }
        if modifiers.contains(.command) { result |= UInt32(cmdKey) }
        if modifiers.contains(.control) { result |= UInt32(controlKey) }
        if modifiers.contains(.shift) { result |= UInt32(shiftKey) }
        return result
    }
}
