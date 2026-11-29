import Foundation

public struct LaunchConfig: Sendable, Equatable {
    public let socketPath: String
    public let mockMode: Bool
    public let loopMock: Bool
    public let lightsOutOnStart: Bool
    public let showHelp: Bool

    // Menu bar extra + corner mascot (all on by default; each has a stage kill switch)
    public let menuBarEnabled: Bool
    public let mascotEnabled: Bool
    public let speechBubblesEnabled: Bool
    /// Renderer id from the mascot catalog; `nil` uses the catalog default.
    public let mascotRendererID: String?
    /// Legacy bottom-center HUD pill. Off by default: it floated over app input bars;
    /// its status now lives in the menu bar menu and the corner mascot.
    public let hudPillEnabled: Bool
    /// When set, render the mascot states and the menu to PNG sheets in this directory and exit
    /// (offscreen: works over SSH and on a locked screen).
    public let snapshotDirectory: String?

    public init(
        socketPath: String = UISocketClient.defaultSocketPath,
        mockMode: Bool = false,
        loopMock: Bool = false,
        lightsOutOnStart: Bool = false,
        showHelp: Bool = false,
        menuBarEnabled: Bool = true,
        mascotEnabled: Bool = true,
        speechBubblesEnabled: Bool = true,
        mascotRendererID: String? = nil,
        hudPillEnabled: Bool = false,
        snapshotDirectory: String? = nil
    ) {
        self.socketPath = socketPath
        self.mockMode = mockMode
        self.loopMock = loopMock
        self.lightsOutOnStart = lightsOutOnStart
        self.showHelp = showHelp
        self.menuBarEnabled = menuBarEnabled
        self.mascotEnabled = mascotEnabled
        self.speechBubblesEnabled = speechBubblesEnabled
        self.mascotRendererID = mascotRendererID
        self.hudPillEnabled = hudPillEnabled
        self.snapshotDirectory = snapshotDirectory
    }

    /// Parses command-line flags. Environment switches (`BIP_OVERLAY_MASCOT=0`, `BIP_OVERLAY_BUBBLES=0`,
    /// `BIP_OVERLAY_MENUBAR=0`, `BIP_OVERLAY_MASCOT_ID=<id>` or its short alias `BIP_MASCOT=<id>`, e.g. `loaf`,
    /// `BIP_OVERLAY_HUD=1`) change the companion UI
    /// without touching the launcher script; an explicit flag wins over the environment.
    public static func parse(arguments: [String], environment: [String: String] = [:]) -> LaunchConfig {
        var socketPath = UISocketClient.defaultSocketPath
        var mockMode = false
        var loopMock = false
        var lightsOutOnStart = false
        var showHelp = false
        var menuBarEnabled = envFlag(environment["BIP_OVERLAY_MENUBAR"]) ?? true
        var mascotEnabled = envFlag(environment["BIP_OVERLAY_MASCOT"]) ?? true
        var speechBubblesEnabled = envFlag(environment["BIP_OVERLAY_BUBBLES"]) ?? true
        var mascotRendererID = (environment["BIP_OVERLAY_MASCOT_ID"].flatMap { $0.isEmpty ? nil : $0 })
            ?? (environment["BIP_MASCOT"].flatMap { $0.isEmpty ? nil : $0 })
        var hudPillEnabled = envFlag(environment["BIP_OVERLAY_HUD"]) ?? false
        var snapshotDirectory: String?

        var index = 1
        while index < arguments.count {
            let arg = arguments[index]
            switch arg {
            case "--mock", "--mock-overlay":
                mockMode = true
            case "--loop":
                loopMock = true
            case "--lights-out":
                lightsOutOnStart = true
            case "--help", "-h":
                showHelp = true
            case "--no-menu-bar":
                menuBarEnabled = false
            case "--no-mascot":
                mascotEnabled = false
            case "--no-bubbles":
                speechBubblesEnabled = false
            case "--hud-pill":
                hudPillEnabled = true
            case "--socket":
                if index + 1 < arguments.count {
                    index += 1
                    socketPath = arguments[index]
                }
            case "--mascot":
                if index + 1 < arguments.count {
                    index += 1
                    mascotRendererID = arguments[index]
                }
            case "--snapshot":
                if index + 1 < arguments.count {
                    index += 1
                    snapshotDirectory = arguments[index]
                }
            default:
                if arg.hasPrefix("--socket=") {
                    socketPath = String(arg.dropFirst("--socket=".count))
                } else if arg.hasPrefix("--mascot=") {
                    mascotRendererID = String(arg.dropFirst("--mascot=".count))
                } else if arg.hasPrefix("--snapshot=") {
                    snapshotDirectory = String(arg.dropFirst("--snapshot=".count))
                }
            }
            index += 1
        }

        return LaunchConfig(
            socketPath: socketPath,
            mockMode: mockMode,
            loopMock: loopMock,
            lightsOutOnStart: lightsOutOnStart,
            showHelp: showHelp,
            menuBarEnabled: menuBarEnabled,
            mascotEnabled: mascotEnabled,
            speechBubblesEnabled: speechBubblesEnabled,
            mascotRendererID: mascotRendererID,
            hudPillEnabled: hudPillEnabled,
            snapshotDirectory: snapshotDirectory
        )
    }

    private static func envFlag(_ raw: String?) -> Bool? {
        guard let value = raw?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased(), !value.isEmpty else {
            return nil
        }
        switch value {
        case "0", "false", "off", "no": return false
        case "1", "true", "on", "yes": return true
        default: return nil
        }
    }

    public static var usageText: String {
        """
        BipOverlay — Floating Click-Through Visual Overlay, Menu Bar Extra and Corner Mascot for Bip

        Usage:
          BipOverlay [--socket <path>] [--mock] [--loop] [--lights-out]
                     [--no-mascot] [--no-bubbles] [--no-menu-bar] [--mascot <id>]
                     [--hud-pill] [--snapshot <dir>]

        Options:
          --socket <path>   Unix domain socket path (default: ~/Library/Caches/Bip/ui.sock)
          --mock            Replay the 7-beat self-test: cursor choreography, all 6 mascot states,
                            Crimson Lock Shield (alias: --mock-overlay)
          --loop            Loop the --mock choreography continuously
          --lights-out      Start with the pitch-black Lights Out curtain enabled (toggle: ⌥⌘L)
          --no-mascot       Start with the desktop corner mascot hidden
          --no-bubbles      Start with the mascot's speech bubbles off
          --no-menu-bar     Do not add the menu bar icon and its menu
          --mascot <id>     Mascot renderer to draw (default: the catalog's default renderer)
          --hud-pill        Bring back the legacy bottom-center HUD pill (off by default)
          --snapshot <dir>  Render the mascot states and the menu to PNG sheets in <dir>, then exit
          -h, --help        Show this help message

        Hotkeys (system-wide, from any app):
          ⌥B                Listen now (push-to-talk); ⌃⌥Space does the same
          ⌥⌘B               Ask Bip… floating command bar
          ⌥⌘L               Lights Out curtain

        Environment:
          BIP_OVERLAY_MASCOT=0 | BIP_OVERLAY_BUBBLES=0 | BIP_OVERLAY_MENUBAR=0 | BIP_OVERLAY_HUD=1
          BIP_OVERLAY_MASCOT_ID=<id> | BIP_MASCOT=<id> (dot, switchback, loaf)
        """
    }
}
