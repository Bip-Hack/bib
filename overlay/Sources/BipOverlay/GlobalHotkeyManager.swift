import Carbon
import Foundation

/// Registers global `⌥⌘L` ("Lights Out") hotkey via Carbon `RegisterEventHotKey`
/// without stealing focus or requiring Input Monitoring permissions.
@MainActor
final class GlobalHotkeyManager {
    private var hotKeyRef: EventHotKeyRef?
    private var eventHandlerRef: EventHandlerRef?
    private var callbackBox: CallbackBox?

    /// Strong reference holder bridged to the Carbon C callback via `Unmanaged`.
    private final class CallbackBox: @unchecked Sendable {
        let onTrigger: @MainActor @Sendable () -> Void

        init(onTrigger: @escaping @MainActor @Sendable () -> Void) {
            self.onTrigger = onTrigger
        }
    }

    init() {}

    /// Registers `⌥⌘L` globally. Returns true if Carbon registration succeeded.
    @discardableResult
    func registerLightsOutHotkey(onTrigger: @escaping @MainActor @Sendable () -> Void) -> Bool {
        unregister()

        let box = CallbackBox(onTrigger: onTrigger)
        self.callbackBox = box

        var eventType = EventTypeSpec(
            eventClass: OSType(kEventClassKeyboard),
            eventKind: UInt32(kEventHotKeyPressed)
        )

        let userData = Unmanaged.passUnretained(box).toOpaque()
        var handler: EventHandlerRef?
        let installStatus = InstallEventHandler(
            GetApplicationEventTarget(),
            GlobalHotkeyManager.carbonHandler,
            1,
            &eventType,
            userData,
            &handler
        )
        guard installStatus == noErr, let handler else {
            self.callbackBox = nil
            return false
        }
        self.eventHandlerRef = handler

        // Signature 'BIPL' (0x4249504C), ID 1 -> ⌥⌘L (kVK_ANSI_L = 0x25)
        let hotKeyID = EventHotKeyID(signature: OSType(0x4249_504C), id: 1)
        var hotKey: EventHotKeyRef?
        let registerStatus = RegisterEventHotKey(
            UInt32(kVK_ANSI_L),
            UInt32(optionKey | cmdKey),
            hotKeyID,
            GetApplicationEventTarget(),
            0,
            &hotKey
        )
        guard registerStatus == noErr, let hotKey else {
            RemoveEventHandler(handler)
            self.eventHandlerRef = nil
            self.callbackBox = nil
            return false
        }

        self.hotKeyRef = hotKey
        return true
    }

    func unregister() {
        if let hotKeyRef {
            UnregisterEventHotKey(hotKeyRef)
            self.hotKeyRef = nil
        }
        if let eventHandlerRef {
            RemoveEventHandler(eventHandlerRef)
            self.eventHandlerRef = nil
        }
        callbackBox = nil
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
        guard status == noErr, hotKeyID.id == 1 else {
            return OSStatus(eventNotHandledErr)
        }

        let box = Unmanaged<CallbackBox>.fromOpaque(userData).takeUnretainedValue()
        Task { @MainActor in
            box.onTrigger()
        }
        return noErr
    }
}
