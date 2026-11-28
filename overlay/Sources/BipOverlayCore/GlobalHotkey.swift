/// System-wide hotkeys of the overlay. Registered through Carbon `RegisterEventHotKey`, so they fire
/// from any focused app (full-screen ones included) and need no Input Monitoring permission.
public enum GlobalHotkey: UInt32, Sendable, Equatable, CaseIterable {
    /// `⌥⌘L`: drop or lift the Lights Out curtain.
    case lightsOut = 1
    /// `⌥Space`: push-to-talk, the same as "Listen Now" in the menu.
    case pushToTalk = 2

    /// Carbon virtual key code (`kVK_ANSI_L`, `kVK_Space`).
    public var keyCode: UInt32 {
        switch self {
        case .lightsOut: return 0x25
        case .pushToTalk: return 0x31
        }
    }

    /// Carbon modifier mask (`cmdKey` is `0x0100`, `optionKey` is `0x0800`).
    public var carbonModifiers: UInt32 {
        switch self {
        case .lightsOut: return 0x0100 | 0x0800
        case .pushToTalk: return 0x0800
        }
    }

    /// Key equivalent as menus show it.
    public var display: String {
        switch self {
        case .lightsOut: return "⌥⌘L"
        case .pushToTalk: return "⌥Space"
        }
    }
}
