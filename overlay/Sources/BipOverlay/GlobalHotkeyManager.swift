import BipOverlayCore
import Carbon
import Foundation

/// Registers the overlay's global hotkeys (`⌥⌘L` Lights Out, `⌥B` and `⌃⌥Space` push-to-talk) via Carbon
/// `RegisterEventHotKey` without stealing focus or requiring Input Monitoring permissions.
@MainActor
final class GlobalHotkeyManager {
    /// Signature 'BIPL' shared by every Bip hotkey.
    nonisolated private static let signature: OSType = 0x4249_504C

    private var hotKeyRefs: [UInt32: EventHotKeyRef] = [:]
    private var eventHandlerRef: EventHandlerRef?
    private let handlers = HandlerBox()

    /// Handlers by hotkey id, bridged to the Carbon C callback via `Unmanaged`. Touched on the main actor only.
    private final class HandlerBox: @unchecked Sendable {
        var byID: [UInt32: @MainActor @Sendable () -> Void] = [:]
        var releaseByID: [UInt32: @MainActor @Sendable () -> Void] = [:]
    }

    init() {}

    /// Registers `hotkey` globally. Returns true if Carbon registration succeeded.
    @discardableResult
    func register(
        _ hotkey: GlobalHotkey,
        onRelease: (@MainActor @Sendable () -> Void)? = nil,
        onTrigger: @escaping @MainActor @Sendable () -> Void
    ) -> Bool {
        unregister(hotkey)
        guard installEventHandlerIfNeeded() else { return false }

        let hotKeyID = EventHotKeyID(signature: Self.signature, id: hotkey.rawValue)
        var hotKey: EventHotKeyRef?
        let status = RegisterEventHotKey(
            hotkey.keyCode,
            hotkey.carbonModifiers,
            hotKeyID,
            GetApplicationEventTarget(),
            0,
            &hotKey
        )
        guard status == noErr, let hotKey else { return false }

        hotKeyRefs[hotkey.rawValue] = hotKey
        handlers.byID[hotkey.rawValue] = onTrigger
        handlers.releaseByID[hotkey.rawValue] = onRelease
        return true
    }

    /// Registers `⌥⌘L` globally. Returns true if Carbon registration succeeded.
    @discardableResult
    func registerLightsOutHotkey(onTrigger: @escaping @MainActor @Sendable () -> Void) -> Bool {
        register(.lightsOut, onTrigger: onTrigger)
    }

    func unregister(_ hotkey: GlobalHotkey) {
        handlers.byID[hotkey.rawValue] = nil
        handlers.releaseByID[hotkey.rawValue] = nil
        if let hotKeyRef = hotKeyRefs.removeValue(forKey: hotkey.rawValue) {
            UnregisterEventHotKey(hotKeyRef)
        }
    }

    func unregister() {
        for hotkey in GlobalHotkey.allCases {
            unregister(hotkey)
        }
        if let eventHandlerRef {
            RemoveEventHandler(eventHandlerRef)
            self.eventHandlerRef = nil
        }
    }

    private func installEventHandlerIfNeeded() -> Bool {
        if eventHandlerRef != nil { return true }

        var eventTypes = [
            EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed)),
            EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyReleased)),
        ]
        var handler: EventHandlerRef?
        let status = InstallEventHandler(
            GetApplicationEventTarget(),
            GlobalHotkeyManager.carbonHandler,
            2,
            &eventTypes,
            Unmanaged.passUnretained(handlers).toOpaque(),
            &handler
        )
        guard status == noErr, let handler else { return false }
        eventHandlerRef = handler
        return true
    }

    nonisolated private static let carbonHandler: EventHandlerUPP = { _, event, userData in
        guard let event, let userData else { return OSStatus(eventNotHandledErr) }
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
        guard status == noErr, hotKeyID.signature == GlobalHotkeyManager.signature else {
            return OSStatus(eventNotHandledErr)
        }

        let id = hotKeyID.id
        let released = GetEventKind(event) == UInt32(kEventHotKeyReleased)
        let box = Unmanaged<HandlerBox>.fromOpaque(userData).takeUnretainedValue()
        Task { @MainActor in
            if released {
                box.releaseByID[id]?()
            } else {
                box.byID[id]?()
            }
        }
        return noErr
    }
}
