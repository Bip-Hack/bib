/// System-wide hotkeys of the overlay. Registered through Carbon `RegisterEventHotKey`, so they fire
/// from any focused app (full-screen ones included) and need no Input Monitoring permission.
public enum GlobalHotkey: UInt32, Sendable, Equatable, CaseIterable {
    /// `⌥⌘L`: drop or lift the Lights Out curtain.
    case lightsOut = 1
    /// `⌥B` ("B for Bip"): push-to-talk, the same as "Listen Now" in the menu.
    /// Not `⌥Space`: app launchers commonly claim that one.
    case pushToTalk = 2
    /// `⌃⌥Space`: second push-to-talk key for hands that expect the space bar.
    case pushToTalkAlternate = 3
    /// `⌥⌘B`: open or dismiss the floating glass Command Bar ("Ask Bip…").
    case commandBar = 4

    /// Carbon virtual key code (`kVK_ANSI_L`, `kVK_ANSI_B`, `kVK_Space`).
    public var keyCode: UInt32 {
        switch self {
        case .lightsOut: return 0x25
        case .pushToTalk: return 0x0B
        case .pushToTalkAlternate: return 0x31
        case .commandBar: return 0x0B
        }
    }

    /// Carbon modifier mask (`cmdKey` is `0x0100`, `optionKey` is `0x0800`, `controlKey` is `0x1000`).
    public var carbonModifiers: UInt32 {
        switch self {
        case .lightsOut: return 0x0100 | 0x0800
        case .pushToTalk: return 0x0800
        case .pushToTalkAlternate: return 0x1000 | 0x0800
        case .commandBar: return 0x0100 | 0x0800
        }
    }

    /// Key equivalent as menus show it.
    public var display: String {
        switch self {
        case .lightsOut: return "⌥⌘L"
        case .pushToTalk: return "⌥B"
        case .pushToTalkAlternate: return "⌃⌥Space"
        case .commandBar: return "⌥⌘B"
        }
    }
}
