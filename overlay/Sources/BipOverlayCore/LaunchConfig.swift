import Foundation

public struct LaunchConfig: Sendable, Equatable {
    public let socketPath: String
    public let mockMode: Bool
    public let loopMock: Bool
    public let lightsOutOnStart: Bool
    public let showHelp: Bool

    public init(
        socketPath: String = UISocketClient.defaultSocketPath,
        mockMode: Bool = false,
        loopMock: Bool = false,
        lightsOutOnStart: Bool = false,
        showHelp: Bool = false
    ) {
        self.socketPath = socketPath
        self.mockMode = mockMode
        self.loopMock = loopMock
        self.lightsOutOnStart = lightsOutOnStart
        self.showHelp = showHelp
    }

    public static func parse(arguments: [String]) -> LaunchConfig {
        var socketPath = UISocketClient.defaultSocketPath
        var mockMode = false
        var loopMock = false
        var lightsOutOnStart = false
        var showHelp = false

        var index = 1
        while index < arguments.count {
            let arg = arguments[index]
            switch arg {
            case "--mock":
                mockMode = true
            case "--loop":
                loopMock = true
            case "--lights-out":
                lightsOutOnStart = true
            case "--help", "-h":
                showHelp = true
            case "--socket":
                if index + 1 < arguments.count {
                    index += 1
                    socketPath = arguments[index]
                }
            default:
                if arg.hasPrefix("--socket=") {
                    socketPath = String(arg.dropFirst("--socket=".count))
                }
            }
            index += 1
        }

        return LaunchConfig(
            socketPath: socketPath,
            mockMode: mockMode,
            loopMock: loopMock,
            lightsOutOnStart: lightsOutOnStart,
            showHelp: showHelp
        )
    }

    public static var usageText: String {
        """
        BipOverlay — Floating Click-Through Visual Overlay for Bip

        Usage:
          BipOverlay [--socket <path>] [--mock] [--loop] [--lights-out]

        Options:
          --socket <path>   Unix domain socket path (default: ~/Library/Caches/Bip/ui.sock)
          --mock            Replay the 7-beat self-test cursor choreography on screen
          --loop            Loop the --mock choreography continuously
          --lights-out      Start with the pitch-black Lights Out curtain enabled (toggle: ⌥⌘L)
          -h, --help        Show this help message
        """
    }
}
