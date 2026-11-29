import Foundation

// MARK: - Mascot Style Catalog (pure metadata shared with the menu bar and tests)

public struct MascotCatalogDescriptor: Sendable, Equatable, Identifiable {
    public let id: String
    public let displayName: String
    public let menuDisplayName: String
    public let isSwitchable: Bool

    public init(id: String, displayName: String, menuDisplayName: String, isSwitchable: Bool) {
        self.id = id
        self.displayName = displayName
        self.menuDisplayName = menuDisplayName
        self.isSwitchable = isSwitchable
    }
}

public enum BipMascotCatalog {
    public static let defaultID = "dot"
    public static let userDefaultsKey = "BipMascotRendererID"

    public static let descriptors: [MascotCatalogDescriptor] = [
        MascotCatalogDescriptor(
            id: "dot",
            displayName: "Bip (blue dot)",
            menuDisplayName: "Blue Dot",
            isSwitchable: true
        ),
        MascotCatalogDescriptor(
            id: "switchback",
            displayName: "Switchback",
            menuDisplayName: "Switchback",
            isSwitchable: true
        ),
        MascotCatalogDescriptor(
            id: "placeholder",
            displayName: "Bip (placeholder)",
            menuDisplayName: "Placeholder",
            isSwitchable: false
        ),
        // Opt-in only (`BIP_MASCOT=loaf`): the team's Loaf cat with live eyes; not in the style cycle.
        MascotCatalogDescriptor(
            id: "loaf",
            displayName: "Loaf (team cat)",
            menuDisplayName: "Loaf",
            isSwitchable: false
        ),
        // Opt-in only (`BIP_MASCOT=notch`): the team's latest UI, a black notch with only the live eyes.
        MascotCatalogDescriptor(
            id: "notch",
            displayName: "Notch eyes (team UI)",
            menuDisplayName: "Notch",
            isSwitchable: false
        ),
    ]

    public static var switchableIDs: [String] {
        descriptors.filter(\.isSwitchable).map(\.id)
    }

    public static func resolve(_ id: String?) -> MascotCatalogDescriptor {
        let wanted = id?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return descriptors.first { $0.id == wanted }
            ?? descriptors.first { $0.id == defaultID }
            ?? descriptors[0]
    }

    public static func nextSwitchableID(after currentID: String) -> String {
        let cycle = switchableIDs
        guard !cycle.isEmpty else { return defaultID }
        let normalized = currentID.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard let index = cycle.firstIndex(of: normalized) else {
            return cycle[0]
        }
        return cycle[(index + 1) % cycle.count]
    }

    /// Resolves the initial mascot renderer ID: explicit CLI/env `--mascot` wins, otherwise persisted
    /// `UserDefaults` (`"BipMascotRendererID"`), falling back to `defaultID` (`"dot"`).
    public static func initialID(
        launchConfigID: String?,
        defaults: UserDefaults = .standard
    ) -> String {
        if let forced = launchConfigID?.trimmingCharacters(in: .whitespacesAndNewlines), !forced.isEmpty {
            return resolve(forced).id
        }
        if let saved = defaults.string(forKey: userDefaultsKey), !saved.isEmpty {
            return resolve(saved).id
        }
        return defaultID
    }
}

// MARK: - Static Stack Facts Shown in the Menu

public struct BipStackInfo: Sendable, Equatable {
    /// Shown until the first `latency` event names the model actually running.
    public var defaultModel: String
    public var voiceName: String
    public var voiceID: String

    public init(
        defaultModel: String = "distil-qwen35-2b-q8",
        voiceName: String = "Playful Best Friend",
        voiceID: String = "CUBXfiuKCI89YAL4"
    ) {
        self.defaultModel = defaultModel
        self.voiceName = voiceName
        self.voiceID = voiceID
    }
}

// MARK: - Menu Presentation Model

/// Picks the glyph and color of the status row's circle.
public enum MenuBarStatusTone: String, Sendable, Equatable, CaseIterable {
    /// Offline and ready.
    case ready
    /// Mid-turn: listening, thinking, acting or speaking.
    case active
    /// Cloud assist is on.
    case cloud
    /// Crimson Lock Shield is up.
    case blocked
    /// No core daemon on `ui.sock` yet.
    case waiting
    /// Master switch is off.
    case paused
}

/// Everything the native Bip menu shows, as plain data (top to bottom).
public struct MenuBarPresentation: Sendable, Equatable {
    // Header: name and master switch
    public let title: String
    /// What Bip is doing: `Ready`, `Listening`, `Blocked`, `Paused`, `Waiting for Bip core`.
    public let stateText: String
    public let tone: MenuBarStatusTone
    public let isActive: Bool
    /// Compact emerald pill in the menu header when Hands-Free Mode is active (`"Hands-Free ON"`).
    public let handsFreeHeaderBadge: String?

    /// `Offline · 0 B uploaded`
    public let privacyText: String
    /// True only while offline with nothing uploaded this session.
    public let isPrivacyClean: Bool

    // Model line with its latency badge, voice line
    public let modelName: String
    /// Raw model id as reported on `ui.sock` (tooltip).
    public let modelID: String
    /// Trailing badge on the model line: inference time of the latest turn, e.g. `148 ms`.
    public let latencyBadge: String?
    public let latencyDetail: String?
    public let voiceName: String
    public let voiceID: String

    // Companion switches
    public let handsFreeEnabled: Bool
    public let followupListening: Bool
    public let handsFreeSubtitle: String
    public let mascotEnabled: Bool
    public let wanderingPetEnabled: Bool
    public let wanderingPetSubtitle: String
    public let speechBubblesEnabled: Bool
    public let mascotStyleID: String
    public let mascotStyleName: String

    // Feed (newest first, at most four)
    public let recentActions: [RecentAction]
}

public struct RecentAction: Sendable, Equatable, Identifiable {
    public enum Outcome: String, Sendable, Equatable {
        case running
        case ok
        case denied
        case error
        case blocked

        public init(toolStatus: String) {
            switch toolStatus.lowercased() {
            case "running": self = .running
            case "denied": self = .denied
            case "error": self = .error
            default: self = .ok
            }
        }
    }

    public let id: String
    public let tool: String
    public let symbol: String
    public let label: String
    public let ms: Int?
    public let outcome: Outcome
    public let at: Date

    public init(id: String, tool: String, symbol: String, label: String, ms: Int?, outcome: Outcome, at: Date) {
        self.id = id
        self.tool = tool
        self.symbol = symbol
        self.label = label
        self.ms = ms
        self.outcome = outcome
        self.at = at
    }

    /// Exact duration as reported on `ui.sock`.
    public var msText: String {
        switch outcome {
        case .blocked: return "blocked"
        case .denied: return "denied"
        default: return ms.map { "\($0) ms" } ?? "…"
        }
    }
}

// MARK: - Pure Menu Bar State & Formatting

/// Everything the Bip menu shows that the choreography engine does not already own:
/// the three user switches, the recent-actions feed and the upload / model counters.
/// `presentation` turns it into plain display data. Pure value type: no AppKit, no SwiftUI.
public struct MenuBarViewModel: Sendable, Equatable {
    public static let recentActionLimit = 4
    public static let wanderingPetDefaultsKey = "BipWanderingPetEnabled"

    /// Reads the persisted `Wandering Pet` toggle from `UserDefaults`, defaulting to `true` when unset.
    public static func loadWanderingPetEnabled(defaults: UserDefaults = .standard) -> Bool {
        guard defaults.object(forKey: wanderingPetDefaultsKey) != nil else {
            return true
        }
        return defaults.bool(forKey: wanderingPetDefaultsKey)
    }

    /// Persists the `Wandering Pet` toggle to `UserDefaults` under `"BipWanderingPetEnabled"`.
    public static func saveWanderingPetEnabled(_ enabled: Bool, defaults: UserDefaults = .standard) {
        defaults.set(enabled, forKey: wanderingPetDefaultsKey)
    }

    // User switches
    /// Master switch: off hides every Bip visual (cursor overlay and mascot) while events keep flowing.
    public var isActive: Bool
    public var mascotEnabled: Bool
    public var wanderingPetEnabled: Bool
    public var speechBubblesEnabled: Bool
    public var mascotRendererID: String
    /// Hands-Free Mode (`always_listen`): talk continuously without saying "Hey Bip".
    public private(set) var handsFreeEnabled: Bool = false
    /// Active post-turn follow-up listening window reported by `always_listen_state`.
    public private(set) var followupListening: Bool = false

    // Live telemetry folded from `ui.sock`
    public private(set) var recentActions: [RecentAction]
    public private(set) var sessionBytesUploaded: Int
    public private(set) var latestModel: String?
    public private(set) var latestModelMs: Int?
    public private(set) var latestTotalMs: Int?

    public let stack: BipStackInfo

    private var actionSequence: Int
    private let badgeFormatter = BadgeTextFormatter()
    private let anchorMapper = SemanticAnchorMapper()

    public init(
        isActive: Bool = true,
        mascotEnabled: Bool = true,
        wanderingPetEnabled: Bool = true,
        speechBubblesEnabled: Bool = true,
        mascotRendererID: String = BipMascotCatalog.defaultID,
        handsFreeEnabled: Bool = false,
        followupListening: Bool = false,
        stack: BipStackInfo = BipStackInfo()
    ) {
        self.isActive = isActive
        self.mascotEnabled = mascotEnabled
        self.wanderingPetEnabled = wanderingPetEnabled
        self.speechBubblesEnabled = speechBubblesEnabled
        self.mascotRendererID = BipMascotCatalog.resolve(mascotRendererID).id
        self.handsFreeEnabled = handsFreeEnabled
        self.followupListening = followupListening
        self.recentActions = []
        self.sessionBytesUploaded = 0
        self.latestModel = nil
        self.latestModelMs = nil
        self.latestTotalMs = nil
        self.stack = stack
        self.actionSequence = 0
    }

    public mutating func setWanderingPet(_ enabled: Bool, defaults: UserDefaults? = nil) {
        wanderingPetEnabled = enabled
        if let defaults {
            Self.saveWanderingPetEnabled(enabled, defaults: defaults)
        }
    }

    @discardableResult
    public mutating func toggleWanderingPet(defaults: UserDefaults? = nil) -> Bool {
        wanderingPetEnabled.toggle()
        if let defaults {
            Self.saveWanderingPetEnabled(wanderingPetEnabled, defaults: defaults)
        }
        return wanderingPetEnabled
    }

    public mutating func setHandsFree(_ enabled: Bool) {
        handsFreeEnabled = enabled
    }

    @discardableResult
    public mutating func toggleHandsFree() -> Bool {
        handsFreeEnabled.toggle()
        return handsFreeEnabled
    }

    @discardableResult
    public mutating func cycleMascotStyle() -> String {
        let next = BipMascotCatalog.nextSwitchableID(after: mascotRendererID)
        mascotRendererID = next
        return next
    }

    // MARK: Event Folding

    public mutating func apply(_ event: IPCEvent, now: Date) {
        switch event {
        case let .toolEvent(toolEvent):
            let tool = toolEvent.tool.lowercased()
            let key = toolEvent.turnId.isEmpty ? nil : "\(toolEvent.turnId)#\(toolEvent.step)#\(tool)"
            record(
                key: key,
                tool: tool,
                symbol: anchorMapper.symbolName(forTool: tool, args: toolEvent.args),
                label: badgeFormatter.badge(for: toolEvent),
                ms: toolEvent.ms,
                outcome: RecentAction.Outcome(toolStatus: toolEvent.status),
                now: now
            )

        case let .securityAlert(alert):
            guard alert.blocked else { return }
            let isInjection = alert.rule.lowercased().contains("injection")
            record(
                key: alert.turnId.isEmpty ? nil : "\(alert.turnId)#security#\(alert.rule)",
                tool: "security_alert",
                symbol: "lock.shield.fill",
                label: isInjection ? "Blocked · Prompt Injection" : "Blocked · Security Guard",
                ms: nil,
                outcome: .blocked,
                now: now
            )

        case let .latency(latency):
            if !latency.model.isEmpty {
                latestModel = latency.model
            }
            if latency.llmMs > 0 {
                latestModelMs = latency.llmMs
            }
            if latency.totalPostReleaseMs > 0 {
                latestTotalMs = latency.totalPostReleaseMs
            }
            if let bytes = latency.bytesUploaded, bytes > 0 {
                sessionBytesUploaded += bytes
            }

        case let .telemetrySnapshot(snapshot):
            if let bytes = snapshot.bytesUploaded {
                sessionBytesUploaded = max(sessionBytesUploaded, bytes)
            }

        case let .status(status):
            if let alwaysListen = status.alwaysListen {
                handsFreeEnabled = alwaysListen
            }

        case let .alwaysListenState(state):
            handsFreeEnabled = state.enabled
            followupListening = state.followupActive

        case .transcript, .confirmRequest, .timerUpdate, .answerCard, .guardrail:
            break
        }
    }

    private mutating func record(
        key: String?,
        tool: String,
        symbol: String,
        label: String,
        ms: Int?,
        outcome: RecentAction.Outcome,
        now: Date
    ) {
        actionSequence += 1
        let id = key ?? "seq#\(actionSequence)"

        // `running` -> `ok` for the same step updates its row in place; anything else is a new row on top.
        if let index = recentActions.firstIndex(where: { $0.id == id }) {
            if recentActions[index].outcome == .running {
                recentActions[index] = RecentAction(
                    id: id, tool: tool, symbol: symbol, label: label, ms: ms, outcome: outcome, at: now
                )
                return
            }
            recentActions.remove(at: index)
        }
        recentActions.insert(
            RecentAction(id: id, tool: tool, symbol: symbol, label: label, ms: ms, outcome: outcome, at: now),
            at: 0
        )
        if recentActions.count > Self.recentActionLimit {
            recentActions.removeLast(recentActions.count - Self.recentActionLimit)
        }
    }

    // MARK: Visibility Rules

    /// The cursor overlay (glowing cursor, effects, HUD pill, Lights Out curtain) follows the master switch.
    public var isOverlayVisible: Bool {
        isActive
    }

    /// The answer toast only appears when the mascot's speech bubble cannot carry the answer,
    /// and then it docks bottom-right, never over bottom-center app input bars.
    public func isAnswerToastVisible(engine: ChoreographyEngine) -> Bool {
        isActive && !areBubblesVisible(engine: engine)
    }

    /// The corner mascot goes dark with the `⌥⌘L` Lights Out curtain and comes back when it lifts.
    public func isMascotVisible(engine: ChoreographyEngine) -> Bool {
        isActive && mascotEnabled && !engine.lightsOutEnabled
    }

    public func areBubblesVisible(engine: ChoreographyEngine) -> Bool {
        isMascotVisible(engine: engine) && speechBubblesEnabled
    }

    // MARK: Header

    /// What Bip is doing, in a word: `Ready`, `Listening`, `Blocked`, …
    public func stateText(engine: ChoreographyEngine, mood: MascotMood) -> String {
        guard isActive else { return "Paused" }
        let state: String
        switch mood {
        case .blocked: state = "Blocked"
        case .listening: state = "Listening"
        case .thinking: state = "Thinking"
        case .acting: state = "Acting"
        case .speaking: state = "Speaking"
        case .idle:
            switch engine.connectionState {
            case .connecting, .disconnected:
                return "Waiting for Bip core"
            case .connected, .mock:
                state = "Ready"
            }
        }
        return state
    }

    public func statusTone(engine: ChoreographyEngine, mood: MascotMood) -> MenuBarStatusTone {
        guard isActive else { return .paused }
        switch mood {
        case .blocked:
            return .blocked
        case .listening, .thinking, .acting, .speaking:
            return engine.isOffline ? .active : .cloud
        case .idle:
            switch engine.connectionState {
            case .connecting, .disconnected:
                return .waiting
            case .connected, .mock:
                return engine.isOffline ? .ready : .cloud
            }
        }
    }

    // MARK: Privacy & Speed

    /// `Offline · 0 B uploaded` while nothing has left the Mac; never claims `0 B` for an online turn of unknown size.
    public func privacyText(engine: ChoreographyEngine) -> String {
        if engine.isOffline {
            return "Offline · \(Self.formatBytes(sessionBytesUploaded)) uploaded"
        }
        if sessionBytesUploaded > 0 {
            return "Online · \(Self.formatBytes(sessionBytesUploaded)) uploaded"
        }
        return "Online · cloud assist"
    }

    public func activeModel(engine: ChoreographyEngine) -> String {
        if let latestModel, !latestModel.isEmpty { return latestModel }
        if let engineModel = engine.latestModel, !engineModel.isEmpty { return engineModel }
        return stack.defaultModel
    }

    // MARK: Presentation

    public func presentation(engine: ChoreographyEngine, mood: MascotMood) -> MenuBarPresentation {
        let modelMs = latestModelMs
        let turnMs = latestTotalMs ?? engine.latestLatencyMs
        var latencyParts: [String] = []
        if let modelMs { latencyParts.append("Model \(modelMs) ms") }
        if let turnMs { latencyParts.append("Turn \(turnMs) ms") }

        let style = BipMascotCatalog.resolve(mascotRendererID)
        return MenuBarPresentation(
            title: "Bip",
            stateText: stateText(engine: engine, mood: mood),
            tone: statusTone(engine: engine, mood: mood),
            isActive: isActive,
            handsFreeHeaderBadge: handsFreeEnabled ? "Hands-Free ON" : nil,
            privacyText: privacyText(engine: engine),
            isPrivacyClean: engine.isOffline && sessionBytesUploaded == 0,
            modelName: Self.displayModelName(activeModel(engine: engine)),
            modelID: activeModel(engine: engine),
            latencyBadge: (modelMs ?? turnMs).map { "\($0) ms" },
            latencyDetail: latencyParts.isEmpty ? nil : latencyParts.joined(separator: " · "),
            voiceName: stack.voiceName,
            voiceID: stack.voiceID,
            handsFreeEnabled: handsFreeEnabled,
            followupListening: followupListening,
            handsFreeSubtitle: handsFreeEnabled ? "Listening continuously" : "Talk without Hey Bip",
            mascotEnabled: mascotEnabled,
            wanderingPetEnabled: wanderingPetEnabled,
            wanderingPetSubtitle: wanderingPetEnabled ? "Walks & naps when idle" : "Pinned to corner",
            speechBubblesEnabled: speechBubblesEnabled,
            mascotStyleID: style.id,
            mascotStyleName: style.menuDisplayName,
            recentActions: recentActions
        )
    }

    // MARK: Formatting Helpers

    public static func formatBytes(_ bytes: Int) -> String {
        let clamped = max(0, bytes)
        if clamped < 1024 {
            return "\(clamped) B"
        }
        let units = ["KB", "MB", "GB", "TB"]
        var value = Double(clamped) / 1024.0
        var unitIndex = 0
        while value >= 1024.0, unitIndex < units.count - 1 {
            value /= 1024.0
            unitIndex += 1
        }
        return String(format: "%.1f %@", value, units[unitIndex])
    }

    /// Human-readable model name: `distil-qwen35-2b-q8` -> `Distil Qwen3.5 2B Q8`.
    public static func displayModelName(_ model: String) -> String {
        let tokens = model
            .split(whereSeparator: { !($0.isLetter || $0.isNumber || $0 == ".") })
            .map(String.init)
        guard !tokens.isEmpty else { return "Local model" }

        let acronyms: Set<String> = ["mlx", "gguf", "slm", "llm", "hf", "bf16", "fp16"]
        return tokens.map { token -> String in
            let lower = token.lowercased()
            if acronyms.contains(lower) {
                return lower.uppercased()
            }
            let letters = lower.prefix(while: \.isLetter)
            let rest = lower.dropFirst(letters.count)
            // Family + packed version: `qwen35` -> `Qwen3.5`
            if letters.count >= 3, rest.count == 2, rest.allSatisfy(\.isNumber) {
                return letters.capitalized + "\(rest.prefix(1)).\(rest.suffix(1))"
            }
            // Size or quantization tags: `2b` -> `2B`, `q8` -> `Q8` (but `phi4` -> `Phi4`)
            if lower.count <= 4, letters.count <= 1, lower.contains(where: \.isNumber) {
                return lower.uppercased()
            }
            return lower.capitalized
        }.joined(separator: " ")
    }
}

// MARK: - chDB Dashboard Lookup

/// Finds the local, zero-CDN `out/stage_dashboard.html` next to the running binary.
public enum DashboardLocator {
    public static let relativePath = "out/stage_dashboard.html"

    public static func candidatePaths(
        executablePath: String,
        currentDirectory: String,
        environment: [String: String]
    ) -> [String] {
        var candidates: [String] = []

        func add(_ root: String) {
            let path = (root as NSString).appendingPathComponent(relativePath)
            if !candidates.contains(path) {
                candidates.append(path)
            }
        }

        if let root = environment["BIP_ROOT"], !root.isEmpty {
            add((root as NSString).expandingTildeInPath)
        }

        // <root>/overlay/.build/<triple>/release/BipOverlay -> walk up to <root>.
        var directory = ((executablePath as NSString).resolvingSymlinksInPath as NSString).deletingLastPathComponent
        for _ in 0..<8 where !directory.isEmpty && directory != "/" {
            add(directory)
            directory = (directory as NSString).deletingLastPathComponent
        }

        var working = currentDirectory
        for _ in 0..<4 where !working.isEmpty && working != "/" {
            add(working)
            working = (working as NSString).deletingLastPathComponent
        }
        return candidates
    }

    public static func resolve(
        executablePath: String,
        currentDirectory: String,
        environment: [String: String],
        fileExists: (String) -> Bool
    ) -> String? {
        candidatePaths(
            executablePath: executablePath,
            currentDirectory: currentDirectory,
            environment: environment
        ).first(where: fileExists)
    }
}
